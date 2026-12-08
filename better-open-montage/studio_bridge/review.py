"""Persist review drafts, approvals and explicitly requested narration work."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import tempfile
import uuid

from fastapi import HTTPException
from pydantic import BaseModel, Field

from lib.checkpoint import get_pipeline_stages, write_checkpoint
from .projects import pending_drafts, project_file, read, revision_tag, view
from lib.review_state import active_stale_stages, checkpoint_digest, stale_checkpoints


class ShotEdit(BaseModel):
    sceneId: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=6000)
    notes: str | None = Field(default=None, max_length=6000)
    narration: str | None = Field(default=None, min_length=1, max_length=12000)
    plan: str | None = Field(default=None, max_length=400)


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def atomic(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.' + path.name, dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def save(path: Path, data: dict):
    atomic(path, (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode())


@contextmanager
def project_write(project: Path):
    lock = project / 'studio-review/.write.lock'
    lock.parent.mkdir(exist_ok=True)
    with lock.open('a') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        recovery = project / 'studio-review/pending.json'
        if recovery.exists():
            raise HTTPException(409, '项目有未完成的写入。请先检查 studio-review/pending.json 和对应修订备份。')
        yield


def require_tag(project, plan, tag):
    if not tag:
        raise HTTPException(428, '请先读取当前版本')
    if tag != f'"{revision_tag(project, plan)}"':
        raise HTTPException(412, '项目版本已变化，草稿仍可查看。请刷新后对比，再保存新草稿。')


def draft_path(project, draft_id):
    if not isinstance(draft_id, str) or len(draft_id) != 32 or any(c not in '0123456789abcdef' for c in draft_id):
        raise HTTPException(404, '草稿不存在')
    return project / 'studio-review/drafts' / f'{draft_id}.json'


def create_draft(project, edit: ShotEdit, expected):
    with project_write(project):
        data = view(project, edit.plan)
        require_tag(project, data['plan'], expected)
        shot = next((item for item in data['scenes'] if item['id'] == edit.sceneId), None)
        if not shot:
            raise HTTPException(404, '该分镜不在这个版本内')
        changes = {}
        for key in ('description', 'notes', 'narration'):
            value = getattr(edit, key)
            if value is None or value.strip() == shot[key].strip():
                continue
            if not value.strip() and key != 'notes':
                raise HTTPException(422, '请填写画面描述或旁白')
            if key == 'narration' and not shot['sectionId']:
                raise HTTPException(422, '此镜头没有明确绑定旁白段落')
            if key == 'notes' and data['kind'] != 'storyboard':
                raise HTTPException(422, '此剪辑版本支持画面修改说明')
            changes[key] = {'before': shot[key], 'after': value.strip()}
        if not changes:
            raise HTTPException(422, '当前没有修改可保存')
        affected = [item['id'] for item in data['scenes']
                    if item['id'] == shot['id'] or ('narration' in changes and
                                                   item['sectionId'] == shot['sectionId'])]
        draft = {'id': uuid.uuid4().hex, 'state': 'draft', 'createdAt': timestamp(),
                 'base': data['tag'], 'plan': data['plan'], 'sceneId': shot['id'],
                 'sectionId': shot['sectionId'], 'changes': changes, 'affectedScenes': affected}
        save(draft_path(project, draft['id']), draft)
        return draft


def update_checkpoint(project, stage, status, entry=None, review=None):
    meta = read(project / 'project.json')
    old = read(project / f'checkpoint_{stage}.json')
    if not old or stage not in get_pipeline_stages(meta['pipeline_type']):
        raise HTTPException(422, '这个阶段没有可审核的制作检查点')
    payload = old.get('artifacts', {}).copy()
    if entry is not None:
        payload[stage] = entry
    return write_checkpoint(project.parent, project.name, stage, status, payload,
                            pipeline_type=meta['pipeline_type'],
                            checkpoint_policy=old.get('checkpoint_policy', 'guided'),
                            human_approval_required=old.get('human_approval_required', False),
                            human_approved=status == 'completed',
                            review={**(old.get('review') or {}), **(review or {})},
                            metadata={**(old.get('metadata') or {}), 'studio_reviewed_at': timestamp()},
                            cost_snapshot=old.get('cost_snapshot'))


@contextmanager
def transaction(project, revision, filenames):
    """Save originals and leave an explicit recovery marker on abrupt shutdown."""
    backup = revision / 'previous'
    before = {}
    for filename in sorted(set(filenames)):
        file = project / filename
        raw = file.read_bytes() if file.is_file() else None
        before[filename] = raw
        if raw is not None:
            atomic(backup / filename, raw)
    pending = project / 'studio-review/pending.json'
    save(pending, {'revision': revision.relative_to(project).as_posix(),
                   'originals': {key: value is not None for key, value in before.items()}})
    try:
        yield
    except Exception:
        for filename, raw in before.items():
            file = project / filename
            if raw is None:
                file.unlink(missing_ok=True)
            else:
                atomic(file, raw)
        pending.unlink()
        raise
    else:
        pending.unlink()


def apply_draft(project, draft_id, expected):
    with project_write(project):
        receipt = draft_path(project, draft_id)
        draft = read(receipt)
        if not draft:
            raise HTTPException(404, '草稿不存在')
        if draft['state'] == 'applied':
            return draft
        if draft['state'] != 'draft':
            raise HTTPException(409, '这条草稿已归档')
        plan = draft['plan']
        require_tag(project, plan, expected)
        if draft['base'] != revision_tag(project, plan):
            raise HTTPException(412, '草稿基于旧版本。请刷新对比后保存新草稿。')
        changes = draft['changes']
        directory = project / 'studio-review/revisions' / draft['id']
        updated = {**draft, 'state': 'applied', 'appliedAt': timestamp(),
                   'next': 'shot-rerun' if 'narration' not in changes else 'narration-align'}
        paths = [receipt.relative_to(project).as_posix(), 'studio-review/latest.json']
        if plan:
            original = project_file(project, plan)
            if not original:
                raise HTTPException(404, '剪辑版本已移除')
            value = read(original)
            scene = next((shot for shot in value['shots'] if shot.get('id') == draft['sceneId']), None)
            if scene is None:
                raise HTTPException(404, '该分镜已移除')
            scene['description'] = changes['description']['after']
            version_path = directory / 'master-plan.json'
            with transaction(project, directory, paths + ['studio-review/frame-plan.json']):
                save(version_path, value)
                updated['newPlan'] = version_path.relative_to(project).as_posix()
                save(project / 'studio-review/frame-plan.json',
                     {'path': updated['newPlan'], 'source': plan, 'updatedAt': timestamp()})
                save(receipt, updated)
                save(project / 'studio-review/latest.json', updated)
            return updated

        script = read(project / 'artifacts/script.json')
        scene_plan = read(project / 'artifacts/scene_plan.json')
        scene = next((scene for scene in scene_plan['scenes'] if scene.get('id') == draft['sceneId']), None)
        if scene is None:
            raise HTTPException(404, '该分镜已移除')
        for key, field in [('description', 'description'), ('notes', 'overlay_notes')]:
            if key in changes:
                scene[field] = changes[key]['after']
        source_stage = 'script' if 'narration' in changes else 'scene_plan'
        if source_stage == 'script':
            section = next((row for row in script['sections'] if row['id'] == draft['sectionId']), None)
            if not section:
                raise HTTPException(422, '未找到要改的旁白段落')
            section['text'] = changes['narration']['after']
        stages = get_pipeline_stages(read(project / 'project.json').get('pipeline_type'))
        stale = {stage: value for stage, value in stale_checkpoints(project).items()
                 if stage in active_stale_stages(project)}
        for stage in stages[stages.index(source_stage) + 1:]:
            mark = checkpoint_digest(project / f'checkpoint_{stage}.json')
            if mark:
                stale[stage] = mark
        stale.pop(source_stage, None)
        before = paths + ['artifacts/scene_plan.json', f'checkpoint_{source_stage}.json', 'studio-review/stale.json']
        if source_stage == 'script':
            before.append('artifacts/script.json')
        updated['requiresReview'] = source_stage
        with transaction(project, directory, before):
            if source_stage == 'script':
                save(project / 'artifacts/script.json', script)
            if 'description' in changes or 'notes' in changes:
                save(project / 'artifacts/scene_plan.json', scene_plan)
            update_checkpoint(project, source_stage, 'awaiting_human',
                              script if source_stage == 'script' else scene_plan,
                              review={'studio_revision': draft_id, 'affected_scenes': draft['affectedScenes']})
            save(project / 'studio-review/stale.json', {'checkpoints': stale, 'revision': draft_id})
            save(receipt, updated)
            save(project / 'studio-review/latest.json', updated)
        return updated


def archive_draft(project, draft_id, expected):
    with project_write(project):
        receipt = draft_path(project, draft_id)
        draft = read(receipt)
        if not draft:
            raise HTTPException(404, '草稿不存在')
        require_tag(project, draft['plan'], expected)
        if draft['state'] == 'applied':
            raise HTTPException(409, '已应用的修改不能归档为草稿')
        if draft['state'] == 'draft':
            draft.update(state='archived', archivedAt=timestamp())
            save(receipt, draft)
        return draft


def add_script_note(project, plan, section, note, expected):
    with project_write(project):
        data = view(project, plan)
        require_tag(project, data['plan'], expected)
        if section and not any(row['id'] == section for row in data['script']):
            raise HTTPException(422, '找不到该脚本段落')
        if not note.strip():
            raise HTTPException(422, '请填写审阅意见')
        path = project / 'studio-review/script-notes.json'
        entries = read(path).get('entries', [])
        entry = {'id': uuid.uuid4().hex, 'at': timestamp(), 'tag': data['tag'],
                 'plan': data['plan'], 'section': section, 'note': note.strip()}
        save(path, {'entries': [*entries, entry]})
        return entry


def approve(project, stage, expected, plan=None):
    with project_write(project):
        require_tag(project, plan, expected)
        for draft in pending_drafts(project, plan):
            if stage == 'scene_plan' or 'narration' in draft['changes']:
                raise HTTPException(409, '请先应用或归档待处理草稿，再通过这一阶段。')
        if plan:
            data = view(project, plan)
            if stage == 'script' and not data['script']:
                raise HTTPException(422, '这个剪辑版本暂无可审核的分章脚本')
            approvals = project / 'studio-review/approvals.json'
            records = read(approvals)
            records.setdefault(stage, {})[data['tag']] = {'plan': plan, 'approvedAt': timestamp()}
            save(approvals, records)
            return {'stage': stage, 'tag': data['tag']}
        path = project / f'artifacts/{stage}.json'
        artifact = read(path)
        if not artifact:
            raise HTTPException(422, '这个阶段没有可通过的文件')
        old = read(project / f'checkpoint_{stage}.json')
        approved_sha = hashlib.sha256(path.read_bytes()).hexdigest()
        if (old.get('status') == 'completed' and stage not in active_stale_stages(project)
                and (old.get('review') or {}).get('approved_artifact_sha256') == approved_sha):
            return {'stage': stage, 'tag': revision_tag(project), 'alreadyApproved': True}
        update_checkpoint(project, stage, 'completed', artifact,
                          review={'source': 'studio', 'approved_artifact_sha256': approved_sha})
        return {'stage': stage, 'tag': revision_tag(project)}


def approve_audio(project, path, sha256, note):
    if not note.strip():
        raise HTTPException(422, '请填写试听意见')
    with project_write(project):
        choices = view(project)['audio']
        item = next((item for item in choices if item['path'] == path), None)
        file = project_file(project, path) if item else None
        if not file:
            raise HTTPException(404, '没有这条旁白')
        actual = hashlib.sha256(file.read_bytes()).hexdigest()
        if sha256 != actual:
            raise HTTPException(412, '试听文件已更新，请重新试听')
        audio_reviews = project / 'studio-review/listening.json'
        previous = read(audio_reviews)
        existing = previous.get(path, {})
        history = existing.get('history') or ([existing] if existing.get('sha256') == actual else [])
        if existing.get('sha256') != actual:
            history = []
        record = {'sha256': actual, 'notes': note, 'approvedAt': timestamp()}
        previous[path] = {**record, 'history': [*history, record]}
        save(audio_reviews, previous)
        # Update eligible chapter plan approval for the exact existing sample.
        marker = read(project / 'project.json')
        chapter = project_file(project, f'artifacts/{marker.get("chapter_plan_file", "")}')
        if chapter:
            config = read(chapter)
            sample = config.get('sample') or {}
            if sample.get('audio') == path and not sample.get('listening'):
                sample['listening'] = {'status': 'pass', 'audio_sha256': actual, 'notes': note}
                save(chapter, config)
        return {'path': path, 'sha256': actual}

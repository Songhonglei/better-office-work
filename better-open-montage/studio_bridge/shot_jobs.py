"""Single-shot production handoff through OpenMontage's recoverable MacH3 batches."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from lib.checkpoint import get_pipeline_stages
from lib.review_state import active_stale_stages, checkpoint_digest, stale_checkpoints
from scripts.mach3_batch import Batch
from tools.base_tool import ToolStatus
from tools.video.mach3_metal_video import MacH3MetalVideo

from .projects import media_ref, pending_drafts, project_file, read, view
from .review import project_write, require_tag, save, timestamp, transaction, update_checkpoint

JOB_ID = re.compile(r'webshot-[0-9a-f]{24}\Z')
TERMINAL = {'failed', 'collected', 'not_submitted', 'submission_unknown'}
MODEL = 'MiniMax-H3 Metal'
SHOT = 'take'


class ShotRequest(BaseModel):
    plan: str | None = Field(default=None, max_length=400)
    sceneId: str = Field(min_length=1, max_length=200)
    mode: Literal['base', 'turbo']
    duration: float = Field(ge=.25, le=15, allow_inf_nan=False)
    aspect: Literal['16:9', '9:16', '1:1'] = '16:9'
    resolution: Literal['544P', '768P'] = '544P'
    prompt: str | None = Field(default=None, min_length=1, max_length=12000)


def signature(shot):
    source = {key: shot[key] for key in ('id', 'description', 'start', 'end', 'notes')}
    source['media'] = (shot['media'] or {}).get('path')
    return hashlib.sha256(json.dumps(source, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def job_file(project: Path, job_id: str):
    if not JOB_ID.fullmatch(job_id):
        raise HTTPException(404, '镜头任务不存在')
    return project / 'studio-review/shot-jobs' / f'{job_id}.json'



def prompt_for(project, scene_id, plan, data=None):
    data = data if data is not None else view(project, plan)
    shot = next((shot for shot in data['scenes'] if shot['id'] == scene_id), None)
    if not shot:
        raise HTTPException(404, '该镜头不在当前版本中')
    # Existing MacH3 projects store the actual production prompt alongside each shot.
    old = project_file(project, f'artifacts/video-{scene_id}-request.json') if re.fullmatch(
        r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}', scene_id) else None
    record = read(old) if old else {}
    prompt = record.get('prompt')
    if not isinstance(prompt, str) or not prompt.strip():
        return {'text': shot['description'], 'source': '当前分镜描述', 'mode': None}
    originals = record.get('mode') if record.get('mode') in {'base', 'turbo'} else None
    edits = sorted((read(path) for path in (project / 'studio-review/drafts').glob('*.json')),
                   key=lambda item: item.get('appliedAt', ''), reverse=True)
    revised = next((entry for entry in edits if entry.get('state') == 'applied'
                    and entry.get('sceneId') == scene_id
                    and entry.get('changes', {}).get('description', {}).get('after') == shot['description']), None)
    if revised and shot['description'].strip():
        prompt += '\n\nApply this revision to the existing visual brief: ' + shot['description'].strip()
    return {'text': prompt[:12000], 'source': '原镜头制作提示词' + ('及当次修订' if revised else ''),
            'mode': originals, 'resolution': record.get('resolution'), 'aspect': record.get('aspect_ratio')}

def model_health():
    available = MacH3MetalVideo().get_status() == ToolStatus.AVAILABLE
    return {'model': MODEL, 'available': available,
            'detail': '本机 ComfyUI 节点在线' if available else '本机 ComfyUI 中缺少可用的 MacH3 节点'}


def shot_context(project, plan, scene_id, expected):
    data = view(project, plan)
    require_tag(project, data['plan'], expected)
    if not data['isCurrentPlan']:
        raise HTTPException(409, '请切回当前剪辑版本再制作')
    shot = next((shot for shot in data['scenes'] if shot['id'] == scene_id), None)
    if not shot:
        raise HTTPException(404, '该镜头不在当前版本中')
    if not shot['description'].strip():
        raise HTTPException(422, '请先填写并应用这个镜头的画面描述')
    if data['approval'].get('scene_plan') != 'completed' or 'scene_plan' in data['stale']:
        raise HTTPException(409, '请先通过当前分镜版本')
    if any(draft['sceneId'] == scene_id for draft in pending_drafts(project, data['plan'])):
        raise HTTPException(409, '请先处理此镜头的待应用草稿')
    return data, shot


def job_summary(project, metadata, row=None):
    batch = Batch(project, metadata['id'])
    if row is None:
        model = read(batch.state)
        row = batch._summary(model)['shots'][0] if model else {}
    return {
        **metadata, 'state': row.get('state', 'planned'), 'preview': media_ref(project, row.get('video')),
        'error': row.get('error'), 'queuePosition': row.get('queue_position'), 'attempts': row.get('attempts', 0),
        'actualSeconds': row.get('actual_seconds'), 'takeReviewed': row.get('review'),
    }


def get_job(project, job_id, *, sync=False):
    metadata = read(job_file(project, job_id))
    if not metadata:
        raise HTTPException(404, '镜头任务不存在')
    current = job_summary(project, metadata)
    if sync and current['state'] not in TERMINAL | {'planned'} and not metadata.get('adoptedAt'):
        try:
            row = Batch(project, job_id).operate('collect', shot_id=SHOT)['shots'][0]
        except ValueError as error:
            if str(error) != 'Another command is updating this batch':
                raise
        else:
            current = job_summary(project, metadata, row)
    return current


def scene_jobs(project, scene_id, plan):
    metadata = (read(path) for path in (project / 'studio-review/shot-jobs').glob('*.json'))
    jobs = [row for row in metadata if row.get('sceneId') == scene_id and
            (row.get('plan') == plan or (plan and row.get('adoptedPlan') == plan))]
    return [job_summary(project, row) for row in sorted(jobs, key=lambda row: row['createdAt'], reverse=True)]


def start_job(project, request, expected):
    if not model_health()['available']:
        raise HTTPException(503, '本机 MacH3 当前不可用')
    with project_write(project):
        data, shot = shot_context(project, request.plan, request.sceneId, expected)
        if data['kind'] == 'storyboard' and not project_file(project, 'artifacts/asset_manifest.json'):
            raise HTTPException(409, '此项目还没有原生素材清单，请先完成 OpenMontage 的素材阶段')
        prompt = (request.prompt if request.prompt is not None else
                  prompt_for(project, request.sceneId, request.plan, data)['text']).strip()
        if not prompt:
            raise HTTPException(422, '请填写生成提示词')
        request_data = request.model_dump(exclude={'prompt'})
        digest = signature(shot)
        job_id = 'webshot-' + hashlib.sha256(
            json.dumps([request_data, digest, prompt], sort_keys=True).encode()).hexdigest()[:24]
        path = job_file(project, job_id)
        metadata = read(path)
        if metadata and job_summary(project, metadata)['state'] != 'planned':
            return job_summary(project, metadata)
        other = scene_jobs(project, request.sceneId, request.plan)
        if any(job['id'] != job_id and job['state'] not in TERMINAL | {'planned'} for job in other):
            raise HTTPException(409, '此镜头已有任务，完成后再提交')
        if not metadata:
            metadata = {'id': job_id, 'plan': data['plan'], 'sceneId': shot['id'],
                        'fingerprint': digest, 'createdAt': timestamp(), 'model': MODEL}
        batch = Batch(project, job_id)
        if not batch.state.exists():
            params = {'prompt': prompt, 'duration': request.duration,
                      'aspect_ratio': request.aspect, 'resolution': request.resolution, 'mode': request.mode,
                      'seed': int(job_id[-12:], 16)}
            batch.initialize({'shots': [{'id': SHOT, 'request': params}]})
        metadata['settings'] = request_data
        metadata['prompt'] = prompt
        save(path, metadata)
        row = batch.operate('submit', shot_id=SHOT, queue=True)['shots'][0]
        return job_summary(project, metadata, row)


def retry_job(project, job_id, expected):
    if not model_health()['available']:
        raise HTTPException(503, '本机 MacH3 当前不可用')
    with project_write(project):
        meta = read(job_file(project, job_id))
        if not meta:
            raise HTTPException(404, '镜头任务不存在')
        _, shot = shot_context(project, meta['plan'], meta['sceneId'], expected)
        current = job_summary(project, meta)
        if signature(shot) != meta['fingerprint']:
            raise HTTPException(409, '分镜已经修改，请在当前版本重新发起生成')
        if current['state'] not in {'failed', 'not_submitted', 'planned'}:
            raise HTTPException(409, '当前任务还没有确认失败，不能重复提交')
        action = 'retry' if current['state'] == 'failed' else 'submit'
        row = Batch(project, job_id).operate(action, shot_id=SHOT, queue=True)['shots'][0]
        return job_summary(project, meta, row)


def adopt_job(project, job_id, expected):
    with project_write(project):
        path = job_file(project, job_id)
        meta = read(path)
        if not meta:
            raise HTTPException(404, '镜头任务不存在')
        if meta.get('adoptedAt'):
            return job_summary(project, meta)
        data, shot = shot_context(project, meta['plan'], meta['sceneId'], expected)
        if signature(shot) != meta['fingerprint']:
            raise HTTPException(409, '当前镜头已经改动，请重新对比并生成候选')
        current = job_summary(project, meta)
        preview = current['preview']
        if current['state'] != 'collected' or not preview or current['takeReviewed'] == 'stale':
            raise HTTPException(409, '没有通过媒体校验的候选')
        duration = (shot['end'] or 0) - (shot['start'] or 0)
        if (current['actualSeconds'] or 0) + 1e-6 < duration:
            raise HTTPException(422, '候选短于剪辑时长。请生成更长的版本，或在原制作流程中重新定时。')
        directory = project / 'studio-review/revisions' / job_id
        latest_path = project / 'studio-review/latest.json'
        receipt = {'id': job_id, 'sceneId': shot['id'], 'affectedScenes': [shot['id']],
                   'state': 'adopted', 'next': 'recompose', 'appliedAt': timestamp(),
                   'candidate': preview['path'], 'plan': data['plan']}
        writes = {path: meta, latest_path: receipt}
        if data['plan']:
            plan = read(project_file(project, data['plan']))
            item = next(item for item in plan['shots'] if item['id'] == shot['id'])
            item.update(source=preview['path'], source_in_ms=0, still=False)
            target = directory / 'master-plan.json'
            receipt['newPlan'] = target.relative_to(project).as_posix()
            meta['adoptedPlan'] = receipt['newPlan']
            writes[target] = plan
            writes[directory / 'take.json'] = receipt
            writes[project / 'studio-review/frame-plan.json'] = {
                'path': receipt['newPlan'], 'source': data['plan'], 'updatedAt': timestamp()}
        else:
            manifest_path = project_file(project, 'artifacts/asset_manifest.json')
            if not manifest_path or not project_file(project, 'checkpoint_assets.json'):
                raise HTTPException(409, '原生素材清单或检查点已移除')
            manifest = read(manifest_path)
            asset = {'id': job_id, 'scene_id': shot['id'], 'type': 'video', 'path': preview['path'],
                     'source_tool': 'mach3_metal_video', 'provider': 'mach3_metal', 'model': MODEL,
                     'prompt': meta.get('prompt', shot['description']), 'duration_seconds': current['actualSeconds'], 'format': 'mp4'}
            manifest['assets'] = [row for row in manifest['assets'] if row['id'] != job_id] + [asset]
            writes[manifest_path] = manifest
            stage_list = get_pipeline_stages(data['pipeline'])
            stale = {stage: digest for stage, digest in stale_checkpoints(project).items()
                     if stage in active_stale_stages(project) and stage != 'assets'}
            for stage in stage_list[stage_list.index('assets') + 1:]:
                if digest := checkpoint_digest(project / f'checkpoint_{stage}.json'):
                    stale[stage] = digest
            writes[project / 'studio-review/stale.json'] = {'checkpoints': stale, 'revision': job_id}
        meta['adoptedAt'] = receipt['appliedAt']
        Batch(project, job_id).operate('review', shot_id=SHOT, verdict='approved', note='工作台确认采用此候选')
        backups = [file.relative_to(project).as_posix() for file in writes]
        if not data['plan']:
            backups.append('checkpoint_assets.json')
        with transaction(project, directory, backups):
            if not data['plan']:
                # Preserve older known-good takes and ask the pipeline to recheck all affected assets.
                update_checkpoint(project, 'assets', 'awaiting_human', manifest,
                                  review={'studio_revision': job_id, 'affected_scenes': [shot['id']]})
            for file, value in writes.items():
                save(file, value)
        return job_summary(project, meta)

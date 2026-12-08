"""Build a small, read-only view of each supported OpenMontage project."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from urllib.parse import quote

from backlot.state import load_board_state
from fastapi import HTTPException

from lib.review_state import active_stale_stages

AUDIO_EXTENSIONS = {'.wav', '.mp3', '.aac', '.m4a', '.ogg', '.flac', '.opus'}
VIDEO_EXTENSIONS = {'.mp4', '.webm', '.mov', '.m4v'}
IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.avif'}


def read(path: Path) -> dict:
    try:
        value = json.loads(path.read_bytes())
    except FileNotFoundError:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f'{path.name} 需要是 JSON 对象')
    return value


def project_path(root: Path, project_id: str) -> Path:
    if not project_id or project_id.startswith('.') or any(c in project_id for c in '/\\:'):
        raise HTTPException(404, '项目不存在')
    project = (root / project_id).resolve()
    if project.parent != root.resolve() or not project.is_dir():
        raise HTTPException(404, '项目不存在')
    return project


def project_file(project: Path, value: object) -> Path | None:
    if not isinstance(value, str) or not value or '://' in value:
        return None
    raw = Path(value)
    path = (project / raw).resolve()
    if (not path.is_file() or not path.is_relative_to(project)) and not raw.is_absolute():
        path = (project.parent.parent / raw).resolve()
    return path if path.is_relative_to(project) and path.is_file() else None


def media_ref(project: Path, value: object, *, allow_audio=True) -> dict | None:
    path = project_file(project, value)
    if not path:
        return None
    ext = path.suffix.lower()
    if ext in VIDEO_EXTENSIONS:
        kind = 'video'
    elif ext in IMAGE_EXTENSIONS:
        kind = 'image'
    elif allow_audio and ext in AUDIO_EXTENSIONS:
        kind = 'audio'
    else:
        return None
    rel = path.relative_to(project).as_posix()
    tail = f'{quote(project.name, safe="")}/{quote(rel)}'
    return {'path': rel, 'kind': kind, 'url': f'/media/{tail}',
            'poster': f'/thumb/{tail}?w=960' if kind != 'audio' else None}


def frame_plans(project: Path) -> dict[str, dict]:
    paths = [project / 'artifacts/master-frame-plan.json']
    paths.extend(sorted((project / 'artifacts').glob('revision-*/master-plan.json'),
                        key=lambda path: path.stat().st_mtime))
    revisions = project / 'studio-review/revisions'
    paths.extend(sorted(revisions.glob('*/master-plan.json'), key=lambda path: path.stat().st_mtime))
    active = read(project / 'studio-review/frame-plan.json').get('path')
    if active:
        chosen = project_file(project, active)
        if chosen and chosen.is_relative_to(project / 'studio-review/revisions'):
            paths = [item for item in paths if item != chosen]
            paths.append(chosen)
    plans = {}
    for path in paths:
        if not project_file(project, str(path)):
            continue
        plan = read(path)
        if plan.get('fps') and isinstance(plan.get('shots'), list) and plan['shots']:
            plans[path.relative_to(project).as_posix()] = plan
    return plans


def scene_card(project, scene, index, board, asset_rows, sections):
    key = scene.get('id') or f'scene-{index + 1}'
    link = scene.get('script_section_id')
    section = sections.get(link)
    visual = board.get(key, {}).get('visual') or {}
    if not visual.get('path'):
        visual = next((asset for asset in asset_rows if asset.get('scene_id') == key and
                       media_ref(project, asset.get('path'), allow_audio=False)), {})
    return {
        'id': key, 'label': scene.get('title') or f'第 {index + 1} 镜',
        'description': scene.get('description') or '', 'notes': scene.get('overlay_notes') or '',
        'start': scene.get('start_seconds'), 'end': scene.get('end_seconds'),
        'narration': (section or {}).get('text') or board.get(key, {}).get('narration') or scene.get('narration') or '',
        'sectionId': str(link) if section else None,
        'media': media_ref(project, visual.get('path'), allow_audio=False),
    }


def frame_cards(project, selected):
    shots = selected['shots']
    fps = selected['fps']
    return [{
        'id': shot['id'], 'label': f'第 {index + 1} 镜',
        'description': shot.get('description') or '', 'notes': '',
        'start': shot.get('at_frame', 0) / fps,
        'end': (shots[index + 1].get('at_frame', 0) if index + 1 < len(shots)
                else selected.get('duration_frames', shot.get('at_frame', 0))) / fps,
        'narration': '', 'sectionId': None, 'sourceIn': (shot.get('source_in_ms') or 0) / 1000, 'media': media_ref(project, shot.get('source'), allow_audio=False),
    } for index, shot in enumerate(shots)]


def audio_choices(project, production, active):
    choices = {}
    listened = read(project / 'studio-review/listening.json')
    select = production.get('selection', {})
    sample = production.get('sample') or {}
    def add(value, label, voice=None, category='track'):
        if isinstance(value, dict):
            value = value.get('audio') or value.get('path')
        candidate = media_ref(project, value)
        if candidate and candidate['kind'] == 'audio' and candidate['path'] not in choices:
            path = project / candidate['path']
            status = listened.get(candidate['path'], {})
            fingerprint = hashlib.sha256(path.read_bytes()).hexdigest() if status else ''
            choices[candidate['path']] = {**candidate, 'label': label, 'voice': voice, 'category': category,
                                           'reviewed': bool(status and status.get('sha256') == fingerprint),
                                           'listening': (status.get('history') or [status])
                                           if status and status.get('sha256') == fingerprint else []}
    add(sample, '正式选用样音', select.get('voice'), 'sample')
    add(production.get('mix'), '当前正式混音', select.get('voice'), 'mix')
    if active:
        manifest_path = project_file(project, active.get('manifest'))
        revision = read(manifest_path) if manifest_path else {}
        add(revision.get('mix'), '活动版本混音', category='mix')
        add(revision.get('files', {}).get('narration'), '活动版本旁白')
    for path in sorted((project / 'assets/audio/auditions').glob('*/take.wav')):
        receipt = read(path.parent / 'recognition-input.json')
        add(str(path), path.parent.name, receipt.get('voice'), 'sample')
    for path in sorted((project / 'assets/audio').glob('*')):
        if path.suffix.lower() in AUDIO_EXTENSIONS:
            category = ('mix' if 'mix' in path.stem else 'track' if path.stem.startswith('narration') else 'raw')
            add(str(path), path.stem, category=category)
    return list(choices.values())


def document_paths(project, plan):
    paths = ['project.json', 'artifacts/script.json', 'artifacts/scene_plan.json',
             'artifacts/asset_manifest.json', 'artifacts/narration-active.json', 'artifacts/production-narration.json',
             'studio-review/frame-plan.json', 'studio-review/stale.json',
             'checkpoint_script.json', 'checkpoint_scene_plan.json']
    if plan:
        marker = read(project / 'project.json')
        chapter_file = marker.get('chapter_plan_file')
        paths += [plan]
        if chapter_file:
            paths.append(f'artifacts/{chapter_file}')
            chapter = project_file(project, paths[-1])
            if chapter:
                for item in read(chapter).get('chapters', []):
                    transcript = item.get('request') or item.get('edit_request')
                    if transcript:
                        paths.append(transcript)
    return paths


def revision_tag(project, plan=None):
    result = hashlib.sha256()
    for entry in document_paths(project, plan):
        file = project_file(project, entry)
        result.update(entry.encode() + b'\0')
        if file:
            result.update(hashlib.sha256(file.read_bytes()).digest())
    return result.hexdigest()


def plan_label(project, path):
    if path == 'artifacts/master-frame-plan.json':
        return '主剪辑计划'
    if path.startswith('studio-review/revisions/'):
        if take := read(project / Path(path).parent / 'take.json'):
            return f'候选已采用 · {take.get("sceneId", "分镜")}'
        revision = Path(path).parent.name
        entry = read(project / 'studio-review/drafts' / f'{revision}.json')
        return f'审片修订 · {entry.get("sceneId", revision[:8])}'
    return Path(path).parent.name


def pending_drafts(project, plan):
    entries = (project / 'studio-review/drafts').glob('*.json')
    drafts = [read(path) for path in entries]
    return sorted((draft for draft in drafts if draft.get('state') == 'draft' and draft.get('plan') == plan),
                  key=lambda draft: (draft.get('createdAt', ''), draft['id']), reverse=True)


def view(project: Path, requested_plan: str | None = None):
    marker = read(project / 'project.json')
    state = load_board_state(project)
    script = read(project / 'artifacts/script.json')
    scene_plan = read(project / 'artifacts/scene_plan.json')
    production = read(project / 'artifacts/production-narration.json')
    active = read(project / 'artifacts/narration-active.json')
    scenes = scene_plan.get('scenes') or []
    plans = frame_plans(project) if not scenes else {}
    if requested_plan and requested_plan not in plans:
        raise HTTPException(404, '找不到指定剪辑版本')
    selected = requested_plan or (next(reversed(plans)) if plans else None)
    board_cards = {scene['id']: scene for scene in (state.get('storyboard') or {}).get('scenes', [])}
    sections = {section['id']: section for section in script.get('sections', [])}
    assets = ((state.get('artifacts') or {}).get('asset_manifest') or {}).get('assets', [])
    cards = [scene_card(project, shot, index, board_cards, assets, sections) for index, shot in enumerate(scenes)]
    if selected:
        cards = frame_cards(project, plans[selected])
        chapter_key = marker.get('chapter_plan_file')
        chapter_path = project_file(project, f'artifacts/{chapter_key}') if chapter_key else None
        chapters = (read(chapter_path).get('chapters') or []) if chapter_path else []
        sections = {}
        for chapter in chapters:
            request = project_file(project, chapter.get('request') or chapter.get('edit_request'))
            text = read(request).get('input', {}).get('text') if request else None
            if text:
                sections[chapter['id']] = {'id': chapter['id'], 'text': text,
                    'start_seconds': chapter['start_ms'] / 1000 if 'start_ms' in chapter else None}
    media = [x for item in state.get('media', {}).get('renders', [])
             if (x := media_ref(project, item.get('path')))]
    stale = active_stale_stages(project)
    version = revision_tag(project, selected)
    if selected:
        records = read(project / 'studio-review/approvals.json')
        approvals = {stage: ('completed' if version in records.get(stage, {}) else 'awaiting_human')
                     for stage in ('script', 'scene_plan') if stage != 'script' or sections}
    else:
        approvals = {stage: read(project / f'checkpoint_{stage}.json').get('status')
                     for stage in ('script', 'scene_plan')}
    latest = read(project / 'studio-review/latest.json')
    plan_current = not selected or selected == next(reversed(plans))
    selection = production.get('selection') or script.get('voice_performance') or {}
    return {
        'id': project.name, 'title': state['title'], 'pipeline': marker.get('pipeline_type'),
        'kind': 'film' if selected else 'storyboard' if scenes else 'archive',
        'tag': version,
        'plans': [{'id': item, 'label': plan_label(project, item)} for item in plans], 'plan': selected, 'scenes': cards, 'script': list(sections.values()),
        'audio': audio_choices(project, production, active), 'renders': media,
        'poster': media_ref(project, state.get('poster')), 'approval': approvals,
        'stale': sorted(stale), 'drafts': pending_drafts(project, selected),
        'isCurrentPlan': plan_current,
        'scriptNotes': read(project / 'studio-review/script-notes.json').get('entries', [])[-30:],
        'voice': selection.get('voice') or selection.get('voice_id'), 'speechModel': selection.get('model'),
        'review': latest if not selected or latest.get('newPlan') == selected else {},
    }

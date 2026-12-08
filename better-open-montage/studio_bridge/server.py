"""ASGI entry point for the integrated local workbench."""
from __future__ import annotations

from contextlib import asynccontextmanager
import hashlib
import json
import os
from pathlib import Path
from typing import Literal
from uuid import uuid4
from urllib.parse import quote, urlsplit

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
import httpx
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backlot.server import app as backlot, _cached_summaries, _ui_html
from lib.checkpoint import CheckpointValidationError, init_project
from lib.paths import PROJECTS_DIR
from .projects import frame_plans, media_ref, project_path, project_file, read, revision_tag, view
from .review import (ShotEdit, add_script_note, apply_draft, approve, approve_audio, archive_draft,
                     create_draft, save)
from .shot_jobs import ShotRequest, adopt_job, get_job, model_health, prompt_for, retry_job, scene_jobs, start_job
from lib.review_state import active_stale_stages

ROOT = PROJECTS_DIR.resolve()
UI = Path(__file__).parent / 'ui'
HOP_HEADERS = {'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization',
               'te', 'trailer', 'transfer-encoding', 'upgrade'}
UPSTREAM = os.environ.get('OPENMONTAGE_STUDIO_UPSTREAM', 'http://127.0.0.1:33322')
if urlsplit(UPSTREAM).hostname not in ('localhost', '127.0.0.1'):
    raise RuntimeError('Studio upstream must be local')


@asynccontextmanager
async def lifespan(app):
    async with backlot.router.lifespan_context(backlot):
        async with httpx.AsyncClient(follow_redirects=False, trust_env=False,
                                    timeout=httpx.Timeout(65, connect=3, read=None)) as client:
            app.state.studio_http = client
            yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost'])


@app.exception_handler(CheckpointValidationError)
async def checkpoint_error(_request, error):
    return JSONResponse({'detail': str(error)}, status_code=422)


@app.exception_handler(ValueError)
async def invalid_document(_request, error):
    return JSONResponse({'detail': str(error)}, status_code=422)


class Approval(BaseModel):
    plan: str | None = Field(default=None, max_length=400)


class Listening(BaseModel):
    path: str
    sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    note: str = Field(min_length=1, max_length=1000)


class Audition(BaseModel):
    text: str = Field(min_length=1, max_length=360)
    direction: str = Field(default='', max_length=560)


def same_origin(request: Request):
    origin = request.headers.get('origin')
    if origin != f'{request.url.scheme}://{request.headers.get("host")}' or \
       not request.headers.get('content-type', '').lower().startswith('application/json'):
        raise HTTPException(403, '请从本机工作台提交此操作')


def response(data, *, status=200):
    headers = {'Cache-Control': 'no-store'}
    if 'tag' in data:
        headers['ETag'] = f'"{data["tag"]}"'
    return JSONResponse(data, status_code=status, headers=headers)


@app.get('/api/openmontage/health')
def bridge_health():
    return {'app': 'openmontage-studio', 'projects_root': str(ROOT), 'upstream': UPSTREAM}


@app.get('/api/openmontage/projects/{project_id}')
def get_project(project_id: str, plan: str | None = None):
    project = project_path(ROOT, project_id)
    data = view(project, plan)
    data['audition'] = audition_config(project) is not None
    return response(data)


@app.get('/api/openmontage/projects/{project_id}/audio')
def get_audio(project_id: str, path: str):
    project = project_path(ROOT, project_id)
    audio = next((item for item in view(project)['audio'] if item['path'] == path), None)
    selected = project_file(project, path) if audio else None
    if not selected:
        raise HTTPException(404, '没有这条旁白')
    return response({'sha256': hashlib.sha256(selected.read_bytes()).hexdigest()})


@app.post('/api/openmontage/projects/{project_id}/listening')
def listen(request: Request, project_id: str, audition: Listening):
    same_origin(request)
    return response(approve_audio(project_path(ROOT, project_id), audition.path, audition.sha256, audition.note.strip()))


@app.post('/api/openmontage/projects/{project_id}/drafts')
def save_draft(request: Request, project_id: str, edit: ShotEdit):
    same_origin(request)
    return response(create_draft(project_path(ROOT, project_id), edit, request.headers.get('if-match')), status=201)


@app.post('/api/openmontage/projects/{project_id}/drafts/{draft_id}/apply')
def submit_draft(request: Request, project_id: str, draft_id: str):
    same_origin(request)
    return response(apply_draft(project_path(ROOT, project_id), draft_id, request.headers.get('if-match')))


class ScriptNote(Approval):
    section: str | None = Field(default=None, max_length=200)
    note: str = Field(min_length=1, max_length=2000)


@app.post('/api/openmontage/projects/{project_id}/drafts/{draft_id}/archive')
def close_draft(request: Request, project_id: str, draft_id: str):
    same_origin(request)
    return response(archive_draft(project_path(ROOT, project_id), draft_id, request.headers.get('if-match')))


@app.post('/api/openmontage/projects/{project_id}/script-notes')
def script_note(request: Request, project_id: str, note: ScriptNote):
    same_origin(request)
    return response(add_script_note(project_path(ROOT, project_id), note.plan, note.section, note.note,
                                    request.headers.get('if-match')), status=201)


@app.post('/api/openmontage/projects/{project_id}/approve/{stage}')
def mark_approved(request: Request, project_id: str, stage: str, approval: Approval):
    same_origin(request)
    if stage not in ('script', 'scene_plan'):
        raise HTTPException(404, '阶段不可审核')
    return response(approve(project_path(ROOT, project_id), stage, request.headers.get('if-match'), approval.plan))


def audition_config(project):
    production = read(project / 'artifacts/production-narration.json')
    sample = project_file(project, (production.get('sample') or {}).get('request'))
    if sample:
        base = read(sample)
        if base.get('model') and base.get('input', {}).get('voice'):
            return base
    return None


def audition_job(project, ident, config, receipt):
    from scripts.narration_revision import project_root
    from scripts.chapter_narration import audition
    request_path = receipt.parent / 'request.json'
    save(request_path, config)
    try:
        result = audition(project_root(project), ident, request_path)
    except Exception as exc:
        save(receipt, {'state': 'failed', 'id': ident, 'detail': str(exc)})
    else:
        save(receipt, {'state': 'done', 'id': ident, 'audio': result.get('audio')})


@app.post('/api/openmontage/projects/{project_id}/auditions')
def start_audition(request: Request, project_id: str, audio: Audition, tasks: BackgroundTasks):
    same_origin(request)
    project = project_path(ROOT, project_id)
    config = audition_config(project)
    if not config:
        raise HTTPException(422, '此项目暂无可复用的正式试听配置')
    config['input']['text'] = audio.text.strip()
    if not config['input']['text']:
        raise HTTPException(422, '请填写试听台词')
    if audio.direction.strip():
        config['input']['instruction'] = audio.direction.strip()
    ident = 'studio-' + hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()[:22]
    receipt = project / 'studio-review/auditions' / ident / 'state.json'
    receipt.parent.mkdir(parents=True, exist_ok=True)
    try:
        with receipt.open('x') as file:
            json.dump({'state': 'running', 'id': ident}, file)
    except FileExistsError:
        return response(read(receipt), status=202)
    tasks.add_task(audition_job, project, ident, config, receipt)
    return response({'state': 'running', 'id': ident}, status=202)


@app.get('/api/openmontage/projects/{project_id}/auditions/{ident}')
def audition_status(project_id: str, ident: str):
    if len(ident) != 29 or not ident.startswith('studio-') or any(c not in '0123456789abcdef' for c in ident[7:]):
        raise HTTPException(404, '样音任务不存在')
    project = project_path(ROOT, project_id)
    result = read(project / 'studio-review/auditions' / ident / 'state.json')
    if not result:
        raise HTTPException(404, '样音任务不存在')
    return response(result)


@app.get('/api/openmontage/generation')
def generation_health():
    return response(model_health())


@app.get('/api/openmontage/projects/{project_id}/shot-jobs')
def shot_jobs(project_id: str, scene: str, plan: str | None = None):
    project = project_path(ROOT, project_id)
    return response({'jobs': scene_jobs(project, scene, plan), 'prompt': prompt_for(project, scene, plan)})


@app.post('/api/openmontage/projects/{project_id}/shot-jobs')
def enqueue_shot(request: Request, project_id: str, item: ShotRequest):
    same_origin(request)
    return response(start_job(project_path(ROOT, project_id), item, request.headers.get('if-match')), status=202)


@app.get('/api/openmontage/projects/{project_id}/shot-jobs/{job_id}')
def shot_job(project_id: str, job_id: str):
    return response(get_job(project_path(ROOT, project_id), job_id, sync=True))


@app.post('/api/openmontage/projects/{project_id}/shot-jobs/{job_id}/retry')
def retry_shot(request: Request, project_id: str, job_id: str):
    same_origin(request)
    return response(retry_job(project_path(ROOT, project_id), job_id, request.headers.get('if-match')), status=202)


@app.post('/api/openmontage/projects/{project_id}/shot-jobs/{job_id}/adopt')
def adopt_shot(request: Request, project_id: str, job_id: str):
    same_origin(request)
    return response(adopt_job(project_path(ROOT, project_id), job_id, request.headers.get('if-match')))


class NativeProject(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    pipeline: Literal['cinematic', 'documentary-montage']


@app.post('/api/openmontage/projects')
def create_project(request: Request, item: NativeProject):
    same_origin(request)
    title = item.title.strip()
    if not title:
        raise HTTPException(422, '请填写片名')
    project_id = 'film-' + uuid4().hex[:12]
    init_project(project_id, title=title, pipeline_type=item.pipeline, pipeline_dir=ROOT)
    return response({'project_id': project_id}, status=201)


@app.get('/api/projects')
def board_library():
    rows = []
    for entry in _cached_summaries():
        row = dict(entry)
        project = project_path(ROOT, row['project_id'])
        stale = active_stale_stages(project)
        pending = read(project / 'studio-review/latest.json')
        if stale or (pending.get('newPlan') and not pending.get('consumedAt')):
            row['studio_pending'] = True
        row['studio_review_due'] = bool(row.get('awaiting_human'))
        if not row.get('has_pipeline_state') and row.get('render_count'):
            plans = frame_plans(project)
            if plans:
                current = next(reversed(plans))
                shots = plans[current]['shots']
                approved = read(project / 'studio-review/approvals.json').get('scene_plan', {})
                row['studio_review_due'] = revision_tag(project, current) not in approved
                cover = media_ref(project, shots[0].get('source'), allow_audio=False)
                if cover and cover['kind'] == 'image':
                    row['studio_poster'] = cover['path']
        rows.append(row)
    return rows


@app.get('/api/project/{project_id}/state')
def board_state(project_id: str):
    from backlot.state import load_board_state
    project = project_path(ROOT, project_id)
    state = load_board_state(project)
    stale = active_stale_stages(project)
    for item in state['stages']:
        if item['name'] in stale and item['status'] == 'completed':
            item['status'] = 'pending'
    return state


@app.get('/')
def library(request: Request):
    if request.query_params.get('view') in ('series', 'legacy') or 'series' in request.query_params:
        return _ui_html('index.html', ('board.css', 'library.js'))
    return HTMLResponse((UI / 'library.html').read_text(), headers={'Cache-Control': 'no-cache'})


@app.get('/p/{project_id}')
def board(project_id: str):
    project_path(ROOT, project_id)
    old = _ui_html('board.html', ('board.css', 'board.js')).body.decode()
    top = ('<header class="studio-nav"><a href="/" class="studio-wordmark">OpenMontage<span> / 片场</span></a>'
           '<nav><a href="/">项目库</a><a aria-current="page" href="'
           f'/p/{quote(project_id, safe="")}">制作看板</a>'
           f'<a class="studio-cta" href="/studio/openmontage/{quote(project_id, safe="")}">审片与改稿 <span aria-hidden="true">↗</span></a>'
           '</nav></header>')
    old = old.replace('<html lang="en">', '<html lang="zh-CN">')
    old = old.replace('</head>', '<link rel="stylesheet" href="/workbench/board.css"></head>')
    old = old.replace('<body>', '<body class="studio-board">' + top)
    return HTMLResponse(old, headers={'Cache-Control': 'no-cache'})


@app.api_route('/studio', methods=['GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'])
@app.api_route('/studio/{rest:path}', methods=['GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'])
async def forward_studio(request: Request, rest: str = ''):
    raw = request.scope.get('raw_path', request.url.path.encode()).decode('ascii')
    if request.url.query:
        raw += '?' + request.url.query
    client = request.app.state.studio_http
    headers = [(key, value) for key, value in request.headers.items() if key.lower() not in HOP_HEADERS]
    content = request.stream() if request.method not in ('GET', 'HEAD') else None
    upstream = client.build_request(request.method, UPSTREAM + raw, headers=headers, content=content)
    try:
        remote = await client.send(upstream, stream=True)
    except httpx.RequestError:
        return HTMLResponse('<html lang="zh-CN"><h1>审片台暂时无法连接</h1><a href="/">返回项目库</a></html>', status_code=503)
    body = StreamingResponse(remote.aiter_raw(), status_code=remote.status_code)
    body.raw_headers = [(key, value) for key, value in remote.headers.raw if key.decode().lower() not in HOP_HEADERS]
    async def close():
        await remote.aclose()
    from starlette.background import BackgroundTask
    body.background = BackgroundTask(close)
    return body


app.mount('/workbench', StaticFiles(directory=UI), name='workbench')
app.mount('/', backlot)

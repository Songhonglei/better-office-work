#!/usr/bin/env python3
"""Audition named voices and prepare, mix or verify immutable narration revisions."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


def digest(path: Path) -> str:
    with path.open('rb') as stream:
        h = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def read(path: Path) -> dict:
    return json.loads(path.read_text())


def atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        json.dump(value, stream, ensure_ascii=False, indent=2)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def project_lock(project: Path):
    path = project / '.narration-revision.lock'
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise ValueError('Revision writer already active; inspect .narration-revision.lock before retrying') from exc
    try:
        os.close(fd)
        yield
    finally:
        path.unlink(missing_ok=True)


def project_root(path: Path) -> Path:
    path = path.resolve()
    if not (path / 'project.json').is_file():
        raise ValueError('Use the project directory containing project.json')
    return path


def active_revision(project: Path) -> tuple[Path, dict]:
    project = project_root(project)
    active = read(project / 'artifacts/narration-active.json')
    path = (project / active['manifest']).resolve()
    if not path.is_relative_to(project):
        raise ValueError('Revision manifest escapes project')
    if digest(path) != active['manifest_sha256']:
        raise ValueError('Revision manifest changed; rebuild or restore it')
    manifest = read(path)
    for name, entry in manifest['files'].items():
        if digest(Path(entry['path'])) != entry['sha256']:
            raise ValueError(f'Stale revision input/output: {name}; create a new revision')
    if manifest.get('mix') and digest(Path(manifest['mix']['path'])) != manifest['mix']['sha256']:
        raise ValueError('Stale revision mix; create a new revision before rendering')
    return path, manifest


def activate(project: Path, path: Path, manifest: dict) -> None:
    atomic_json(path, manifest)
    atomic_json(project / 'artifacts/narration-active.json', {
        'revision': manifest['revision'], 'manifest': str(path.relative_to(project)),
        'manifest_sha256': digest(path),
        'invalidate': ['edit anchors', 'mix', 'render', 'numerical receipt', 'visual/listening review'],
    })


def timing_comparison(request: dict, native: dict, asr: dict, offset_ms: int, replacements: dict | None = None) -> dict:
    """Compare measured phrase edges; never interpolate within an ASR unit."""
    from scripts.align_narration import aligned_phrases, normalize
    replacements = replacements or {}
    pages = aligned_phrases(request, native, asr, offset_ms, replacements)
    final = [e['output']['sentence']['words'] for e in native['events']
             if e.get('output', {}).get('type') == 'sentence-end'][-1]
    starts, ends, cursor = {}, {}, 0
    for word in final:
        text = normalize(word['text'], replacements)
        if text:
            start, end = float(word['begin_time']), float(word['end_time'])
            if not math.isfinite(start) or not math.isfinite(end) or not 0 <= start < end:
                raise ValueError('Invalid native TTS timing; inspect source response')
            if ends and start + offset_ms < max(ends.values()):
                raise ValueError('Overlapping native TTS timing; inspect source response')
            starts[cursor] = start + offset_ms
            cursor += len(text)
            ends[cursor] = end + offset_ms
    rows, cursor = [], 0
    for page in pages:
        stop = cursor + len(normalize(page['word'], replacements))
        rows.append({'text': page['word'], 'native_start_ms': starts[cursor], 'native_end_ms': ends[stop],
                     'asr_start_ms': page['startMs'], 'asr_end_ms': page['endMs'],
                     'start_difference_ms': page['startMs'] - starts[cursor],
                     'end_difference_ms': page['endMs'] - ends[stop]})
        cursor = stop
    return {'selected_source': 'asr', 'rows': rows,
            'review_required': any(abs(r[k]) > 150 for r in rows for k in ['start_difference_ms', 'end_difference_ms']),
            'note': 'Disagreement triggers waveform inspection; neither source is always correct. No automatic timing correction.'}


def prepare(args) -> Path:
    project = project_root(args.project)
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}', args.revision):
        raise ValueError('revision must be a short alphanumeric ID, optionally with dash/underscore')
    if not math.isfinite(args.duration) or args.duration <= 0 or args.offset_ms < 0:
        raise ValueError('duration must be finite and positive; offset-ms must be nonnegative')
    inputs = {name: getattr(args, name).resolve() for name in ['audio', 'tts_request', 'tts_response', 'asr_response']}
    for name in ('normalization_json', 'timing_review'):
        if getattr(args, name, None):
            inputs[name] = getattr(args, name).resolve()
    initial = {name: {'path': str(path), 'sha256': digest(path)} for name, path in inputs.items()}
    comparison = timing_comparison(read(inputs['tts_request']), read(inputs['tts_response']), read(inputs['asr_response']), args.offset_ms, read(inputs['normalization_json']) if 'normalization_json' in inputs else {})
    if 'timing_review' in inputs:
        comparison['reviewed_cue_edges'] = read(inputs['timing_review'])['changes']
    directory = project / 'revisions' / args.revision
    if not directory.resolve().is_relative_to(project):
        raise ValueError('Revision path escapes project')
    with project_lock(project):
        directory.mkdir(parents=True, exist_ok=False)
        command = [sys.executable, str(Path(__file__).with_name('align_narration.py')), '--project', str(directory),
                   '--duration', str(args.duration), '--offset-ms', str(args.offset_ms)]
        for name, path in inputs.items():
            command += ['--' + name.replace('_', '-'), str(path)]
        try:
            subprocess.run(command, check=True, capture_output=True, text=True, timeout=120)
        except subprocess.SubprocessError as exc:
            detail = str(getattr(exc, "stderr", "") or "")[-500:]
            raise ValueError(f"Alignment failed; previous active revision preserved. {detail}") from exc
        for name, entry in initial.items():
            if digest(inputs[name]) != entry['sha256']:
                raise ValueError('Input changed during alignment; previous active revision preserved')
        for name, relative in [('narration', 'assets/audio/narration.wav'), ('subtitles', 'assets/subtitles.srt'),
                               ('timing', 'artifacts/caption-timing.json'), ('transcript', 'artifacts/narration-transcript.json')]:
            path = directory / relative
            initial[name] = {'path': str(path), 'sha256': digest(path)}
        manifest = {'version': '1.0', 'revision': args.revision, 'files': initial,
                    'timing_comparison': comparison, 'mix': None, 'downstream_review': 'unverified'}
        path = directory / 'revision.json'
        activate(project, path, manifest)
    return path


def mix(project: Path, music: Path | None, volume: float) -> Path:
    """Mix the active revision dry narration, optionally with one music track."""
    if not math.isfinite(volume) or not 0 <= volume <= 1:
        raise ValueError('music-volume must be between zero and one')
    from tools.tool_registry import registry
    project = project_root(project)
    with project_lock(project):
        path, manifest = active_revision(project)
        output = path.parent / 'mix.wav'
        if output.exists():
            raise ValueError('Revision mix already exists; preserve it and use a new revision for changes')
        tracks = [{'path': manifest['files']['narration']['path'], 'role': 'speech'}]
        music_entry = None
        if music:
            music = music.resolve()
            music_entry = {'path': str(music), 'sha256': digest(music)}
            tracks.append({'path': str(music), 'role': 'music', 'volume': volume})
        import wave
        with wave.open(manifest['files']['narration']['path']) as voice:
            duration = voice.getnframes() / voice.getframerate()
        registry.discover()
        result = registry.get('audio_mixer').execute({'operation': 'full_mix', 'tracks': tracks,
            'normalize': True, 'target_duration': duration, 'output_path': str(output)})
        if not result.success:
            raise ValueError(f'Audio mixer failed: {result.error}')
        manifest['mix'] = {'path': str(output), 'sha256': digest(output),
                           'narration_sha256': manifest['files']['narration']['sha256'], 'music': music_entry}
        if music_entry:
            manifest['files']['music'] = music_entry
        activate(project, path, manifest)
        if manifest.get('production_narration'):
            evidence = dict(manifest['production_narration'], revision=manifest['revision'])
            for role, entry in (('mix', manifest['mix']), ('subtitles', manifest['files']['subtitles'])):
                evidence[role] = {'path': str(Path(entry['path']).relative_to(project)), 'sha256': entry['sha256']}
            atomic_json(project / 'artifacts/production-narration.json', evidence)
    return output


def validate_render_inputs(inputs: dict) -> None:
    """Fail before render when an opted-in project uses a stale voice, mix or captions.

    Legacy projects without narration-active.json retain their existing contract.
    """
    if not inputs.get('output_path'):
        return
    output = Path(inputs['output_path']).resolve()
    project = next((p for p in output.parents if (p / 'project.json').is_file()), None)
    if project is None or not (project / 'artifacts/narration-active.json').is_file():
        return
    _, manifest = active_revision(project)
    edit = inputs.get('edit_decisions') or {}
    if edit.get('metadata', {}).get('narration_revision') != manifest['revision']:
        raise ValueError('edit metadata.narration_revision must match the active revision; rebuild edit anchors')
    if manifest.get('production_narration'):
        evidence = read(project / 'artifacts/production-narration.json')
        if evidence.get('revision') != manifest['revision']:
            raise ValueError('Production evidence must be exported from the active chapter mix')
    track = manifest.get('mix')
    if not track or Path(inputs.get('audio_path', '')).resolve() != Path(track['path']) or digest(Path(track['path'])) != track['sha256']:
        raise ValueError('Use the active revision mix via audio_path; run narration_revision.py mix first')
    expected = Path(manifest['files']['subtitles']['path'])
    if Path(edit.get('subtitles', {}).get('source', '')).resolve() != expected:
        raise ValueError('Use the active revision subtitle source')
    bespoke = edit.get('bespoke', {})
    if edit.get('composition_mode') == 'atelier':
        props = read(Path(bespoke['props_path']))
        actual = [(c.get('text', c.get('word')), c['startMs'], c['endMs']) for c in props.get('captions', [])]
        pages = read(Path(manifest['files']['timing']['path']))['caption_pages']
        expected_pages = [(c['word'], c['startMs'], c['endMs']) for c in pages]
        if actual != expected_pages:
            raise ValueError('Atelier props.captions must use the active revision measured pages')


def measured_props(project: Path, plan: dict, public_dir: Path) -> dict:
    """Build one Remotion timebase from active captions and reviewed source windows."""
    import wave

    from scripts.verify_media_sync import probe_video

    _, manifest = active_revision(project)
    if not manifest.get("mix"):
        raise ValueError("Prepare the active narration mix before building render props")
    captions = read(Path(manifest["files"]["timing"]["path"]))["caption_pages"]
    with wave.open(manifest["files"]["narration"]["path"], "rb") as audio:
        samples, sample_rate = audio.getnframes(), audio.getframerate()
    fps = plan.get("fps", 30)
    if type(fps) is not int or fps < 1 or samples * fps % sample_rate:
        raise ValueError("Use an integer FPS and a narration duration divisible into whole frames")
    total = samples * fps // sample_rate
    public_dir = public_dir.resolve()

    def public_file(name: str) -> Path:
        path = (public_dir / name).resolve()
        if Path(name).is_absolute() or not path.is_relative_to(public_dir) or not path.is_file():
            raise ValueError(f"Expected a staged asset under the public directory: {name}")
        return path

    audio_name = plan.get("audio", "mix.wav")
    if digest(public_file(audio_name)) != manifest["mix"]["sha256"]:
        raise ValueError("Public audio does not match the active mix")
    sources = plan["shots"]
    if not sources:
        raise ValueError("Supply at least one shot")
    starts = [0]
    for row in sources[1:]:
        cue = row["start_cue"]
        lead = row.get("lead_ms", 0)
        if type(cue) is not int or not 1 <= cue <= len(captions) or type(lead) is not int:
            raise ValueError("Expected a one-based start_cue and integer lead_ms")
        edge = captions[cue - 1]["startMs"] - lead
        starts.append((edge * fps + 999) // 1000)
    ends = starts[1:] + [total]
    shots = []
    ids = set()
    for row, start, end in zip(sources, starts, ends):
        sid = row["id"]
        if sid in ids or not 0 <= start < end <= total:
            raise ValueError(f"Duplicate shot ID or invalid timeline window: {sid}")
        ids.add(sid)
        duration, native_fps = probe_video(public_file(row["src"]))
        source_in = float(row.get("source_in_seconds", 0))
        source_out = float(row.get("source_out_seconds", duration))
        if not 0 <= source_in < source_out <= duration + 1e-6:
            raise ValueError(f"Shot source window is outside measured video: {sid}")
        safe_out = min(source_out, duration - 1 / native_fps)
        source_start = math.ceil(source_in * fps - 1e-7)
        if end - start > 1 and safe_out <= source_start / fps:
            raise ValueError(f"Insufficient source frames for {sid}")
        rate = (safe_out * fps - source_start) / (end - start - 1) if end - start > 1 else 1.0
        shots.append({
            "id": sid, "src": row["src"], "startFrame": start,
            "durationFrames": end - start, "sourceStartFrame": source_start,
            "playbackRate": rate,
        })
    return {
        "shots": shots, "captions": captions, "audio": audio_name,
        "fps": fps, "durationInFrames": total, "narration_revision": manifest["revision"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='operation', required=True)
    audition_parser = sub.add_parser('audition', help='Generate or reuse a named Qwen audition from Token Plan')
    audition_parser.add_argument('--project', type=Path, required=True)
    audition_parser.add_argument('--sample-id', required=True)
    audition_parser.add_argument('--request', type=Path, required=True)
    audition_parser.add_argument('--env-file', type=Path)
    take_parser = sub.add_parser('generate-take', help='Generate and independently recognize one approved Qwen chapter take')
    take_parser.add_argument('--project', type=Path, required=True)
    take_parser.add_argument('--take-id', required=True)
    take_parser.add_argument('--plan', required=True, help='Project-relative or absolute chapter plan with approved sample')
    take_parser.add_argument('--request', type=Path, required=True)
    take_parser.add_argument('--env-file', type=Path)
    chapters_parser = sub.add_parser('prepare-chapters', help='Assemble cached, measured chapter takes without speeding them up')
    chapters_parser.add_argument('--project', type=Path, required=True)
    chapters_parser.add_argument('--revision', required=True)
    chapters_parser.add_argument('--plan', required=True, help='Project-relative or absolute path to the chapter plan')
    prepare_parser = sub.add_parser('prepare', help='Align cached inputs into a new immutable revision; no API calls')
    prepare_parser.add_argument('--project', type=Path, required=True, help='Project directory with project.json')
    prepare_parser.add_argument('--revision', required=True, help='New unique revision ID; existing output is never overwritten')
    for flag in ['audio', 'tts-request', 'tts-response', 'asr-response']:
        prepare_parser.add_argument('--' + flag, type=Path, required=True, help='Existing cached input file')
    prepare_parser.add_argument('--normalization-json', type=Path, help='Optional verified text equivalents JSON; no automatic substitutions')
    prepare_parser.add_argument('--timing-review', type=Path, help='Reviewed global cue edges with ASR hash and evidence')
    prepare_parser.add_argument('--duration', type=float, required=True, help='Exact complete timeline duration in seconds')
    prepare_parser.add_argument('--offset-ms', type=int, default=600, help='Leading silence in milliseconds, default600')
    mix_parser = sub.add_parser('mix', help='Mix active narration via the registered local audio_mixer')
    mix_parser.add_argument('--project', type=Path, required=True)
    mix_parser.add_argument('--music', type=Path, help='Optional authorized local music; omitted means speech only')
    mix_parser.add_argument('--music-volume', type=float, default=.3, help='Music gain0..1 before ducking, default0.3')
    check_parser = sub.add_parser('check', help='Validate active manifest and all retained input/output hashes')
    check_parser.add_argument('--project', type=Path, required=True)
    props_parser = sub.add_parser('props', help='Build Remotion props from measured cue anchors and probed shot windows')
    props_parser.add_argument('--project', type=Path, required=True)
    props_parser.add_argument('--plan', type=Path, required=True)
    props_parser.add_argument('--public-dir', type=Path, required=True)
    props_parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.operation == 'audition':
            from scripts.chapter_narration import audition
            result = audition(args.project, args.sample_id, args.request, args.env_file)
        elif args.operation == 'generate-take':
            from scripts.chapter_narration import generate_take
            result = generate_take(args.project, args.take_id, args.plan, args.request, args.env_file)
        elif args.operation == 'prepare-chapters':
            from scripts.chapter_narration import prepare_chapters
            result = str(prepare_chapters(args.project, args.revision, args.plan))
        elif args.operation == 'prepare': result = str(prepare(args))
        elif args.operation == 'mix': result = str(mix(args.project, args.music, args.music_volume))
        elif args.operation == 'props':
            atomic_json(args.output, measured_props(args.project, read(args.plan), args.public_dir))
            result = str(args.output)
        else:
            _, result = active_revision(project_root(args.project))
        print(json.dumps({'operation': args.operation, 'result': result}, ensure_ascii=False))
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f'Cannot {args.operation} narration: {exc}\n')


if __name__ == '__main__':
    # Direct script invocation needs the repository for scripts.* and tools.* imports.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    raise SystemExit(main())

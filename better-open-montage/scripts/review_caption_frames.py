#!/usr/bin/env python3
"""Extract encoded cue boundary frames for human/optional OCR review.

Python + numpy (requirements-sync.txt), ffmpeg/ffprobe. No cloud or OCR required.
Output is evidence awaiting review, never an automatic visual/emotion pass.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys

try:
    from .verify_media_sync import read_srt, probe_video
except ImportError:
    from verify_media_sync import read_srt, probe_video


def _select_frames(indices: list[int]) -> str:
    """Avoid FFmpeg's expression depth limit with long cue lists."""
    if len(indices) == 1:
        return f"eq(n,{indices[0]})"
    midpoint = len(indices) // 2
    return f"({_select_frames(indices[:midpoint])})+({_select_frames(indices[midpoint:])})"


def extract(video: Path, subtitles: Path, output: Path, crop_bottom: float = .25, max_cues: int = 100) -> dict:
    """Write a NEW output directory. crop_bottom0=whole frame, otherwise fraction0..1.

    Includes previous/first/last/next encoded frame for every cue; a touching next
    cue is expected on screen at its predecessor's end (not an empty gap).
    """
    video, subtitles, output = video.resolve(), subtitles.resolve(), output.resolve()
    if not math.isfinite(crop_bottom) or not 0 <= crop_bottom <= 1 or max_cues < 1:
        raise ValueError('crop-bottom must be0..1; max-cues must be positive')
    if output.exists():
        raise ValueError('Output exists; choose a new review directory')
    cues = read_srt(subtitles)
    duration, fps = probe_video(video)
    if len(cues) > max_cues:
        raise ValueError('Cue count exceeds max-cues; raise the limit explicitly or select a shorter subtitle file')
    count = math.ceil(duration * fps - 1e-7)
    cases = []
    for i, cue in enumerate(cues, 1):
        if not 0 <= cue['start'] < cue['end'] <= duration:
            raise ValueError('Cue outside video timeline')
        start, end = [math.ceil(cue[k] * fps - 1e-7) for k in ['start', 'end']]
        for mode, frame in [('before', start - 1), ('on', start), ('last', end - 1), ('off', end)]:
            if not 0 <= frame < count:
                continue
            time = frame / fps
            expected = next((c['text'] for c in cues if c['start'] <= time + 1e-9 < c['end']), '')
            cases.append({'cue': i, 'mode': mode, 'frame': frame, 'time_seconds': time, 'expected_text': expected})
    indices = sorted({c['frame'] for c in cases})
    if not indices:
        raise ValueError('No encoded frames intersect the cue boundaries')
    selector = _select_frames(indices)
    filters = f"select='{selector}'"
    if crop_bottom:
        filters += f',crop=iw:ih*{crop_bottom}:0:ih*(1-{crop_bottom})'
    output.mkdir(parents=True, exist_ok=False)
    try:
        subprocess.run(['ffmpeg', '-v', 'error', '-i', str(video), '-vf', filters,
                        '-fps_mode', 'vfr', str(output / 'frame-%04d.png')], check=True, capture_output=True, timeout=180)
    except subprocess.SubprocessError as exc:
        raise ValueError("Frame extraction failed; inspect incomplete output and retry into a new directory") from exc
    for case in cases:
        case['file'] = f"frame-{indices.index(case['frame'])+1:04d}.png"
        if not (output / case['file']).is_file():
            raise ValueError('Missing encoded frame; incomplete evidence must not pass')
    report = {'status': 'unverified', 'review_required': True, 'video_sha256': hashlib.sha256(video.read_bytes()).hexdigest(),
              'subtitles_sha256': hashlib.sha256(subtitles.read_bytes()).hexdigest(), 'fps': fps,
              'crop_bottom': crop_bottom, 'cases': cases,
              'note': 'Inspect text visibility/readability and semantic frames. OCR false positives need visual resolution. Audio requires actual listening.'}
    (output / 'review.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--video', type=Path, required=True, help='Final encoded MP4 to inspect')
    parser.add_argument('--subtitles', type=Path, required=True, help='Measured SRT used by that render')
    parser.add_argument('--output', type=Path, required=True, help='New evidence directory; existing directories are refused')
    parser.add_argument('--crop-bottom', type=float, default=.25, help='Bottom image fraction0..1;0means full frame, default0.25')
    parser.add_argument('--max-cues', type=int, default=100, help='Explicit extraction size cap, default100')
    args = parser.parse_args()
    try:
        report = extract(args.video, args.subtitles, args.output, args.crop_bottom, args.max_cues)
        print(json.dumps({'status': report['status'], 'cases': len(report['cases']), 'output': str(args.output)}, ensure_ascii=False))
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f'Cannot extract caption review frames: {exc}\n')


if __name__ == '__main__':
    raise SystemExit(main())

#!/usr/bin/env python3
"""Validate a production quality receipt / append a platform publish receipt."""
import argparse
import json
from pathlib import Path
import time
from production_common import file_hash, read_json


def validate(video, report=None):
    video = Path(video).resolve()
    path = Path(report) if report else video.parent / 'quality_report.json'
    production = video.parent.parent / 'production.json'
    state = read_json(production, {})
    if any(s.get('status') in ('running', 'failed') for s in state.get('stages', {}).values()):
        raise ValueError('Production has a running or failed stage; complete it before release')
    illustrated = (video.parent / 'plan.json').is_file() and (video.parent / 'book.json').is_file()
    if not path.exists():
        if report or production.exists() or illustrated:
            raise ValueError('Production quality report missing; run quality_check.py before release')
        return  # Standalone pre-existing videos remain supported.
    data = read_json(path)
    if not data.get('passed') or data.get('video_sha256') != file_hash(video):
        raise ValueError('Quality report failed or video changed; rerun production QA')
    if illustrated and data.get('schema') != 'illustrated-film/v1':
        raise ValueError('Expected an illustrated film quality report')
    if data.get('schema') == 'illustrated-film/v1':
        sync = read_json(video.parent / 'sync.json', {})
        if sync.get('automated_status') != 'pass' or any(
            sync.get('inputs', {}).get(key, {}).get('sha256') != data.get(key + '_sha256')
            for key in ('video', 'subtitles')
        ):
            raise ValueError('Illustrated film sync report missing or stale')
        for key, name in [('timeline', 'timeline.json'), ('plan', 'plan.json'), ('subtitles', 'film.srt')]:
            if data.get(key + '_sha256') != file_hash(video.parent / name):
                raise ValueError('Illustrated film changed after quality verification: ' + name)
        return
    timeline = video.parent.parent / 'timeline.json'
    if timeline.exists() and data.get('timeline_sha256') != file_hash(timeline):
        raise ValueError('Timeline changed after quality verification')
    script = video.parent.parent / 'voice_script.json'
    if script.exists() and data.get('script_sha256') != file_hash(script):
        raise ValueError('Script changed after quality verification')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('command', choices=['validate', 'record'])
    ap.add_argument('--video', required=True)
    ap.add_argument('--report')
    ap.add_argument('--platform')
    ap.add_argument('--mode')
    ap.add_argument('--state')
    ap.add_argument('--risk', choices=['standard', 'uncertain', 'sensitive'])
    ap.add_argument('--audience-checks', type=int, default=0)
    ap.add_argument('--exit', type=int, default=0)
    ap.add_argument('--url', default='')
    a = ap.parse_args()
    if a.command == 'validate':
        validate(a.video, a.report)
    else:
        video = Path(a.video).resolve()
        row = {'time': time.time(), 'platform': a.platform, 'mode': a.mode,
               'state': a.state, 'exit': a.exit, 'url': a.url,
               'video': str(video), 'video_sha256': file_hash(video)}
        if a.risk:
            row.update(content_risk=a.risk,
                       required_visibility='self' if a.risk != 'standard' else 'default',
                       editor_self_checks=a.audience_checks)
        with (video.parent / 'publish_log.jsonl').open('a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')


if __name__ == '__main__':
    main()

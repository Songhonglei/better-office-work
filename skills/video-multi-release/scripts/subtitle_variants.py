#!/usr/bin/env python3
"""Reburn one clean render into per-platform subtitle versions.

The primary out/final.mp4 keeps the strictest bottom edge (小红书). 抖音 and 视频号
have shallower caption zones, so the same bottom_edge makes subtitles look stranded
mid-frame. This script reuses the clean (subtitle-free) render from the primary
receipt and burns platform variants without re-rendering cards or re-mixing audio.
"""
import argparse
import shutil
from pathlib import Path

from production_common import file_hash, read_json, write_json
from quality_check import check
from subtitle_track import bottom_edge_for, burn, known_platforms

PRIMARY = 'out/final.mp4'


def clean_source(project):
    receipt = read_json(project / 'out/subtitles/render_receipt.json', {})
    clean = Path(receipt.get('clean_video', ''))
    if clean.is_file() and file_hash(clean) == receipt.get('clean_sha256'):
        return clean
    silence = project / 'out/silent.mp4'
    if silence.is_file():
        return silence
    raise ValueError('No verified clean render; run the subtitles stage first')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--project', default='.')
    ap.add_argument('--platforms', default='douyin,channels',
                    help='Comma separated; each must exist in platform-ui-anchors.json')
    ap.add_argument('--timeline', default='timeline.json')
    ap.add_argument('--qa', action='store_true', help='Run quality check on every variant')
    a = ap.parse_args()

    project = Path(a.project).resolve()
    timeline = project / a.timeline
    clean = clean_source(project)
    results = []
    for platform in [p.strip() for p in a.platforms.split(',') if p.strip()]:
        if platform not in known_platforms():
            raise ValueError('Unknown platform: ' + platform)
        target = project / ('out/final-%s.mp4' % platform)
        # Subtitle burn is in place, so always start from a clean copy.
        shutil.copy2(clean, target)
        receipt = burn(target, timeline, project / 'out' / ('subtitles-%s' % platform),
                       platform=platform)
        row = {'platform': platform, 'video': str(target),
               'bottom_edge': receipt['bottom_edge'],
               'cues': len(receipt['cues'])}
        if a.qa:
            report = check(target, timeline, project / 'out' / ('quality_report-%s.json' % platform),
                           project / 'out' / ('subtitles-%s/render_receipt.json' % platform))
            row['passed'] = report['passed']
            row['blockers'] = report['blockers']
        results.append(row)
        print('READY %s bottom_edge=%.2f cues=%d%s' %
              (target.name, receipt['bottom_edge'], len(receipt['cues']),
               '' if not a.qa else (' passed' if row['passed'] else ' FAILED ' + ','.join(row['blockers']))))
    write_json(project / 'out/platform_variants.json', {'clean_sha256': file_hash(clean),
                                                       'variants': results})


if __name__ == '__main__':
    main()

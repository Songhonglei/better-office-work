#!/usr/bin/env python3
"""竖屏字幕安全区检查：量成片里字幕实际落在哪，再按平台锚点表判定。

用法：
  python3 check.py <video> --platform xhs
  python3 check.py a.mp4 b.mp4 c.mp4          # 自动从文件名后缀猜平台
"""
import argparse
import json
import os
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from detect import scan, cluster  # noqa: E402

HERE = Path(__file__).resolve().parent.parent
DEFAULT_ANCHORS = HERE / 'references' / 'platform-ui-anchors.json'
EDGE_TOLERANCE = 0.02       # 检出值与档位的允许偏差（与 quality_check 一致）
GAP_TARGET = 0.03           # 理想余量：字幕底边距平台首行 UI 约 3% 画面高


def anchors_path():
    return Path(os.environ.get('SUBTITLE_ANCHORS', str(DEFAULT_ANCHORS)))


def anchors():
    return json.loads(anchors_path().read_text(encoding='utf-8'))


def platform_spec(name):
    return anchors().get('platforms', {}).get(name or '', {})


def guess_platform(video):
    stem = Path(video).stem.lower()
    for key in (anchors().get('platforms') or {}):
        if key in stem:
            return key
    return None


def ui_first_top(spec):
    """平台首行 UI 相对画面高的位置：取 ui_stack 里带 top 的最小值。"""
    tops = [float(i['top']) for i in spec.get('ui_stack', []) if isinstance(i.get('top'), (int, float))]
    return min(tops) if tops else None


def judge(measured, spec, platform):
    edge_anchor = spec.get('bottom_edge')
    lo = spec.get('min_bottom')
    hi = spec.get('max_bottom')
    width_cap = spec.get('max_width_ratio')
    problems = []

    if edge_anchor is None:
        return dict(platform=platform, verdict='unknown_anchor', problems=['锚点表里没有这个平台'])
    if measured is None:
        return dict(platform=platform, verdict='no_band',
                    problems=['没检测到字幕底板：可能整片无字幕，或字幕被画面压得看不出来'])

    if abs(measured - float(edge_anchor)) > EDGE_TOLERANCE:
        problems.append('edge_off_anchor: 检出 %.3f，档位 %.3f' % (measured, float(edge_anchor)))
    if hi is not None and measured > float(hi):
        problems.append('over_ui: 检出 %.3f 越过 max_bottom %.3f，会压平台 UI' % (measured, float(hi)))
    if lo is not None and measured < float(lo):
        problems.append('too_high: 检出 %.3f 低于 min_bottom %.3f，字幕悬在画面中部' % (measured, float(lo)))

    return dict(platform=platform, verdict='pass' if not problems else 'fail',
                measured_edge=measured, anchor_edge=float(edge_anchor),
                range=[lo, hi], max_width_ratio=width_cap, problems=problems)


def check_video(video, platform=None, samples=12):
    platform = platform or guess_platform(video)
    spec = platform_spec(platform) if platform else {}
    data = scan(video, samples=samples)
    per_frame = [f['bands'][-1] for f in data['frames'] if f['bands']]
    edges = [b['bottom_edge'] for b in per_frame]
    widths = [b['width_ratio'] for b in per_frame]
    groups = cluster(edges) if edges else []
    main = groups[0] if groups else None
    median_edge = main['edge'] if main else None
    median_width = round(statistics.median(widths), 4) if widths else None

    result = judge(median_edge, spec, platform or 'custom')
    result['video'] = data['video']
    result['size'] = data['size']
    result['duration'] = data['duration']
    result['frames_hit'] = '%d/%d' % (len(per_frame), len(data['frames']))
    result['edge_clusters'] = groups
    result['measured_width_ratio'] = median_width
    result['ui_first_top'] = ui_first_top(spec)
    if groups and len(groups) > 1:
        others = [g for g in groups if g is not main]
        result['problems'].append('unstable: 检出 %d 个底边簇 %s，字幕档位可能不统一'
                                  % (len(groups), [g['edge'] for g in groups]))
        if result['verdict'] == 'pass':
            result['verdict'] = 'warn'
    if median_width is not None and spec.get('max_width_ratio'):
        if median_width > float(spec['max_width_ratio']) + 0.04:
            result['problems'].append('too_wide: 底板宽 %.3f 超过 %.2f，会碰到右侧按钮列'
                                      % (median_width, float(spec['max_width_ratio'])))
            if result['verdict'] == 'pass':
                result['verdict'] = 'fail'
    result['suggest_edge'] = float(spec['bottom_edge']) if spec.get('bottom_edge') is not None else None
    return result


def suggest_edge(spec, measured):
    """给出建议档位：既守锚点，又尽量贴近理想余量。"""
    anchor = spec.get('bottom_edge')
    ui_top = ui_first_top(spec)
    if anchor is None:
        return None
    if ui_top is None or measured is None:
        return float(anchor)
    lo, hi = spec.get('min_bottom'), spec.get('max_bottom')
    wanted = round(float(ui_top) - GAP_TARGET, 3)
    if lo is not None:
        wanted = max(wanted, float(lo))
    if hi is not None:
        wanted = min(wanted, float(hi))
    return wanted


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('videos', nargs='+')
    ap.add_argument('--platform', choices=None, help='xhs / douyin / channels；缺省从文件名猜')
    ap.add_argument('--samples', type=int, default=12)
    a = ap.parse_args()
    out = []
    for v in a.videos:
        out.append(check_video(v, a.platform, a.samples))
    print(json.dumps(out if len(out) > 1 else out[0], ensure_ascii=False, indent=1))
    failed = [r for r in out if r['verdict'] == 'fail']
    raise SystemExit(1 if failed else 0)


if __name__ == '__main__':
    main()

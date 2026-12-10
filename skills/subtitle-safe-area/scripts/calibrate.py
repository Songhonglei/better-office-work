#!/usr/bin/env python3
"""真机截图标定：从一张手机截屏反推"画面映射 + 字幕到 UI 的余量 + 推荐档位"。

为什么需要它：档位是相对"视频画面高度"的比例，而截图是整块手机屏幕。两者之间隔着
"画面在屏幕上的顶边 y0 和显示高度"。这个映射每个平台都不一样（视频号详情页有导航栏、
小红书/抖音是全屏沉浸），拿别的平台的 y0 直接套会把档位算错 0.05～0.1。

用法：
  # 只知道当前烧的档位，先看映射和字幕在屏幕上的位置
  python3 calibrate.py shot.jpg --current 0.76 --platform xhs

  # 再从截图上读出平台首行 UI 的像素 y（昵称行/时间码行），让它给推荐档位
  python3 calibrate.py shot.jpg --current 0.76 --platform xhs --ui-top 1618
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from detect import detect_bands, video_size  # noqa: E402

HERE = Path(__file__).resolve().parent.parent
ANCHORS = HERE / 'references' / 'platform-ui-anchors.json'
GAP_TARGET = 0.03     # 字幕底边到平台首行 UI 的目标余量（占画面高）


def anchors():
    return json.loads(ANCHORS.read_text(encoding='utf-8'))


def spec(platform):
    return anchors().get('platforms', {}).get(platform or '', {})


def calibrate(shot, current, platform='xhs', ui_top=None, frame=(1080, 1920)):
    sw, sh = video_size(shot)
    bands = detect_bands(shot, 0, low=0.30, high=0.99)
    fw, fh = frame
    # 竖屏视频满宽显示时，画面在屏幕上的高度 = 屏宽 × 画幅比；与缩放无关。
    vh = sw * fh / fw
    # 截图里除了字幕，底部 tab 栏、权限行也长得像"白字黑条"。
    # 用已知档位反推画面顶边，落在合理范围的才认——画面顶边不可能顶到屏幕下半屏。
    usable = []
    for b in bands:
        y_top = b['bottom'] - current * vh
        if -0.02 * sh <= y_top <= 0.25 * sh:
            usable.append((b, y_top))
    if not usable:
        return {'shot': str(shot), 'screen': [sw, sh],
                'error': '截图里没检测到像字幕的底板（底部 tab 栏不算）'}
    band, y0 = max(usable, key=lambda p: p[0]['bottom'])
    out = {
        'shot': str(shot), 'screen': [sw, sh], 'frame': [fw, fh],
        'band_screen': {'top': band['top'], 'bottom': band['bottom'],
                        'left': band['left'], 'right': band['right']},
        'current_edge': current,
        'video_area': {'top': round(y0, 1), 'bottom': round(y0 + vh, 1), 'height': round(vh, 1)},
        'ratio_of_screen': round(vh / sh, 3),
        'out_of_frame': bool(y0 < 0 or y0 + vh > sh + 2),
    }
    sp = spec(platform)
    if ui_top is not None:
        gap = ui_top - band['bottom']
        # 纯几何的"贴到 3% 余量"档位，只作参考：它算不出底部渐变压暗区，
        # 真按它烧会把字幕泡进暗部。正式推荐仍以锚点表为准。
        theory = (ui_top - GAP_TARGET * vh - y0) / vh
        lo, hi = sp.get('min_bottom'), sp.get('max_bottom')
        if lo is not None:
            theory = max(theory, float(lo))
        if hi is not None:
            theory = min(theory, float(hi))
        out['ui_stack'] = {
            'ui_top_screen': ui_top,
            'gap_px': round(gap, 1),
            'gap_ratio': round(gap / vh, 4),
            'theory_edge': round(theory, 3),
            'recommend_edge': sp.get('bottom_edge'),
            'range': [lo, hi],
        }
        if gap / vh > 0.10:
            out['verdict'] = 'too_high: 字幕离首行 UI 有 %.0f%% 画面高，看着悬空' % (gap / vh * 100)
        elif gap < 0:
            out['verdict'] = 'over_ui: 字幕已经压到首行 UI'
        else:
            out['verdict'] = 'ok: 余量 %.0f%% 画面高' % (gap / vh * 100)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('shot')
    ap.add_argument('--current', type=float, required=True,
                    help='这张截图里的视频是按哪个档位烧的（例如 0.76）')
    ap.add_argument('--platform', default='xhs')
    ap.add_argument('--ui-top', type=int, help='平台首行 UI（昵称行/时间码行）在截图上的像素 y')
    ap.add_argument('--frame', default='1080x1920', help='成片画幅，默认 1080x1920')
    a = ap.parse_args()
    fw, fh = [int(x) for x in a.frame.lower().split('x')]
    r = calibrate(a.shot, a.current, a.platform, a.ui_top, (fw, fh))
    print(json.dumps(r, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()

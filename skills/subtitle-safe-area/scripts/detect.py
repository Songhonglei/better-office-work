#!/usr/bin/env python3
"""字幕底板检测：从成片帧里找出字幕黑底条的位置。

不依赖渲染回执——回执只能说"我按 0.82 烧了"，这里量的是"画面里实际在哪"。

判定靠四个特征叠加：局部压暗（半透明黑底）、条内白字、白字带深色描边、
水平居中且够长的横条。单靠"暗带 + 亮点"会把画面暗部、白衣服、平台 UI 一起算进来。
"""
import json
import subprocess
from pathlib import Path

DARK_DROP = 18          # 行亮度相对上下背景下降多少算"被压暗"
WHITE_MIN = 190         # 字像素亮度下限
STROKE_MAX = 70         # 描边暗度上限
WHITE_RATIO = 0.012     # 条内白像素占比下限（一行字大约 2%–8%）
BAND_MIN_H = 0.014      # 墨迹高度下限（占画面高）
BAND_MAX_H = 0.115      # 墨迹高度上限（3 行字）
CENTER_TOL = 0.10       # 墨迹水平中心允许偏离画面中心的比例
MIN_WIDTH = 0.22        # 墨迹宽度下限（占画面宽）


def _run(cmd, what):
    """跑外部命令并把失败翻译成人话—— CalledProcessError 的 traceback 看不出是 ffmpeg 挂了还是参数错。"""
    try:
        return subprocess.run(cmd, capture_output=True, check=True)
    except FileNotFoundError:
        raise SystemExit('%s 不存在或不在 PATH：%s' % (what, cmd[0]))
    except subprocess.CalledProcessError as e:
        detail = (e.stderr or b'').decode('utf-8', 'replace').strip().splitlines()
        raise SystemExit('%s 失败（exit %s）：%s' % (what, e.returncode, detail[-1] if detail else ' '.join(cmd)))


def video_size(video):
    out = _run(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
              '-show_entries', 'stream=width,height', '-of', 'json', str(video)], 'ffprobe').stdout
    s = json.loads(out)['streams'][0]
    return int(s['width']), int(s['height'])


def video_duration(video):
    out = _run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                '-of', 'csv=p=0', str(video)], 'ffprobe').stdout
    return float(out.decode().strip())


def gray_frame(video, seconds):
    path = Path(video)
    if path.suffix.lower() in ('.png', '.jpg', '.jpeg', '.webp', '.bmp'):
        # 截图走 PIL：ffmpeg 对单张图配 -ss 会取不到帧。
        from PIL import Image
        im = Image.open(path).convert('L')
        w, h = im.size
        raw = im.tobytes()
        return w, h, [raw[y * w:(y + 1) * w] for y in range(h)]
    w, h = video_size(video)
    cmd = ['ffmpeg', '-v', 'error', '-ss', str(seconds), '-i', str(video),
           '-frames:v', '1', '-f', 'rawvideo', '-pix_fmt', 'gray', '-']
    raw = _run(cmd, 'ffmpeg 抽帧').stdout
    if len(raw) < w * h:
        return w, h, None
    return w, h, [raw[y * w:(y + 1) * w] for y in range(h)]


def _median(vals):
    s = sorted(vals)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def _has_stroke(rows, y, x, h, w, reach=6):
    """白字必带黑描边：上下 ±reach 内同列存在深色像素。"""
    for yy in (y - reach, y + reach, y):
        if 0 <= yy < h and 0 <= x < w and rows[yy][x] < STROKE_MAX:
            return True
    return False


def detect_bands(video, seconds, low=0.35, high=0.96):
    """返回该帧的所有候选底板（可能为空）。"""
    w, h, rows = gray_frame(video, seconds)
    if rows is None:
        return []
    x0, x1 = int(w * 0.04), int(w * 0.96)
    step = 2
    med = [_median(list(r[x0:x1:step])) for r in rows]

    span = max(10, int(h * 0.035))
    bg = [0.0] * h
    for y in range(h):
        lo, hi = max(0, y - span * 4), min(h, y + span * 4)
        near = med[lo:max(lo, y - span)] + med[min(hi, y + span + 1):hi]
        bg[y] = _median(near) if near else med[y]
    drop = [bg[y] - med[y] for y in range(h)]

    size = round(w * 0.043)
    pad_v, pad_h = round(size * 0.42), round(size * 0.60)

    out = []
    y = int(h * low)
    limit = int(h * high)
    while y < limit:
        if drop[y] <= DARK_DROP:
            y += 1
            continue
        start = y
        while y < limit and drop[y] > DARK_DROP * 0.6:
            y += 1
        end = y - 1
        # 段内找带描边的白字行
        white_rows = []
        for yy in range(start, end + 1):
            row = rows[yy]
            cnt = 0
            for x in range(x0, x1, 4):
                if row[x] > WHITE_MIN and _has_stroke(rows, yy, x, h, w):
                    cnt += 1
            if cnt >= 3:
                white_rows.append(yy)
        if len(white_rows) < 3:
            continue
        ink_top, ink_bottom = white_rows[0], white_rows[-1]
        ink_h = ink_bottom - ink_top + 1
        if not (BAND_MIN_H * h <= ink_h <= BAND_MAX_H * h):
            continue
        xs = []
        for yy in white_rows[::2]:
            row = rows[yy]
            for x in range(x0, x1, 2):
                if row[x] > WHITE_MIN and _has_stroke(rows, yy, x, h, w):
                    xs.append(x)
        if not xs:
            continue
        ink_left, ink_right = min(xs), max(xs)
        if abs((ink_left + ink_right) / 2 - w / 2) > w * CENTER_TOL:
            continue
        if (ink_right - ink_left) < w * MIN_WIDTH:
            continue
        out.append(dict(
            top=max(0, ink_top - pad_v), bottom=min(h - 1, ink_bottom + pad_v),
            left=max(0, ink_left - pad_h), right=min(w - 1, ink_right + pad_h),
            ink=[ink_left, ink_top, ink_right, ink_bottom],
            height=h,
        ))
    for b in out:
        b['bottom_edge'] = round((b['bottom'] + 1) / h, 4)
        b['width_ratio'] = round((b['right'] - b['left'] + 1) / w, 4)
        b['frame'] = seconds
    return out


def scan(video, samples=12, low=0.35, high=0.96):
    """均匀抽帧，每帧取最靠下的候选（字幕一般在画面下部），汇总。"""
    w, h = video_size(video)
    dur = video_duration(video)
    frames = []
    for i in range(samples):
        t = round(dur * (i + 0.5) / samples, 2)
        bands = detect_bands(video, t, low, high)
        frames.append({'t': t, 'bands': bands})
    return {'video': str(Path(video).resolve()), 'size': [w, h],
            'duration': round(dur, 2), 'frames': frames}


def cluster(edge_values, tol=0.01):
    """把各帧检出的底边聚成簇，返回按帧数排序的 [{edge, count, values}]。"""
    vals = sorted(edge_values)
    groups = []
    for v in vals:
        if groups and v - groups[-1][-1] <= tol:
            groups[-1].append(v)
        else:
            groups.append([v])
    return sorted(({'edge': round(_median(g), 4), 'count': len(g), 'values': g} for g in groups),
                  key=lambda g: (-g['count'], -g['edge']))


if __name__ == '__main__':
    import sys
    for p in sys.argv[1:]:
        print(json.dumps(scan(p), ensure_ascii=False, indent=1))

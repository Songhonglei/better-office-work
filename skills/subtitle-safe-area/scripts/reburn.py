#!/usr/bin/env python3
"""按平台档位重烧字幕：从 clean（无字幕）成片 + srt 出发，只重烧字幕，不碰画面与音轨。

用法：
  python3 reburn.py --clean clean.mp4 --srt subs.srt --platform xhs --out fixed.mp4
  python3 reburn.py --clean clean.mp4 --srt subs.srt --edge 0.86 --out fixed.mp4
  python3 reburn.py --srt subs.srt --width 1080 --height 1920 --dry-run   # 只算 bbox

为什么必须从 clean 出发：在已带字幕的成片上再叠一层，旧字幕会露在下面，
位置只会更乱。没有 clean 版就别重烧——回原工程重出，或用 check.py 的建议值让人手动改。
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

DEFAULT_BAR_ALPHA = 120
NO_LINE_START = '，。！？；：、）》」』”’…—,.!?;:)]}'
HERE = Path(__file__).resolve().parent.parent
ANCHORS = HERE / 'references' / 'platform-ui-anchors.json'


def spec(platform):
    data = json.loads(ANCHORS.read_text(encoding='utf-8'))
    return data.get('platforms', {}).get(platform or '', {})


def pick_font(explicit=None):
    for p in [explicit, '/System/Library/Fonts/STHeiti Medium.ttc',
              '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc']:
        if p and Path(p).is_file():
            return p
    raise SystemExit('找不到中文字体，用 --font 指定一个 .ttc/.ttf')


def parse_srt(path):
    raw = Path(path).read_text(encoding='utf-8-sig').replace('\r\n', '\n')
    cues = []
    for block in re.split(r'\n\s*\n', raw.strip()):
        lines = [l for l in block.split('\n') if l.strip()]
        if len(lines) < 2:
            continue
        idx = 0
        if re.match(r'^\d+$', lines[0].strip()):
            idx = 1
        m = re.match(r'(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})',
                     lines[idx])
        if not m:
            continue
        g = [int(x) for x in m.groups()]
        start = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
        end = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
        text = ' '.join(lines[idx + 1:]).strip()
        if text:
            cues.append({'start': round(start, 3), 'end': round(end, 3), 'text': text})
    return cues


def timestamp(t):
    ms = round(t * 1000)
    return '%02d:%02d:%02d,%03d' % (ms // 3600000, ms // 60000 % 60, ms // 1000 % 60, ms % 1000)


def wrap(text, font, draw, text_w):
    lines, line = [], ''
    for char in text:
        overflow = line and draw.textlength(line + char, font=font) > text_w
        if char == '\n' or overflow:
            if char != '\n' and char in NO_LINE_START and len(line) > 1:
                lines.append(line[:-1])
                line = line[-1] + char
            else:
                lines.append(line)
                line = '' if char == '\n' else char
        else:
            line += char
    if line:
        lines.append(line)
    return lines


def rasterize(text, out, width, height, font_path, bottom_edge, max_width_ratio=None,
              bar_alpha=DEFAULT_BAR_ALPHA):
    """渲一张透明底字幕层，返回 bbox。文字按墨迹在底板里双居中。"""
    from PIL import Image, ImageDraw, ImageFont
    size = max(16, round(width * 0.043))
    font = ImageFont.truetype(font_path, size)
    stroke = max(1, round(size / 18))
    margin = round(width * 0.07)
    pad_v, pad_h = round(size * 0.42), round(size * 0.60)
    avail = width - margin * 2
    if max_width_ratio:
        avail = min(avail, round(width * float(max_width_ratio)))
    text_w = avail - pad_h * 2
    scratch = ImageDraw.Draw(Image.new('RGBA', (1, 1)))
    lines = wrap(text, font, scratch, text_w)
    if not lines or len(lines) > 3:
        raise ValueError('单条字幕 1–3 行，超了要拆 cue：%s' % text[:20])
    line_height = round(size * 1.4)

    layer = Image.new('RGBA', (width, line_height * len(lines) + size * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for i, line in enumerate(lines):
        d.text((width // 2, i * line_height), line, font=font, anchor='mt',
               fill='white', stroke_width=stroke, stroke_fill='black')
    ink = layer.getbbox()
    if ink is None:
        raise ValueError('空字幕')
    ink_w, ink_h = ink[2] - ink[0], ink[3] - ink[1]
    box_h = ink_h + pad_v * 2
    if box_h > height * 0.3:
        raise ValueError('字幕盒超过画面高 30%，拆 cue')
    top = height - round(height * (1 - bottom_edge)) - box_h
    img = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    dd = ImageDraw.Draw(img)
    box_w = min(ink_w + pad_h * 2, avail)
    left = (width - box_w) // 2
    dd.rounded_rectangle((left, top, left + box_w, top + box_h),
                         radius=size // 3, fill=(0, 0, 0, bar_alpha))
    img.alpha_composite(layer, (left + (box_w - ink_w) // 2 - ink[0],
                                top + (box_h - ink_h) // 2 - ink[1]))
    img.save(out)
    return [left, top, box_w, box_h]


def _run(cmd, what):
    """跑外部命令并把失败翻译成人话—— CalledProcessError 的 traceback 看不出是 ffmpeg 挂了还是参数错。"""
    try:
        return subprocess.run(cmd, capture_output=True, check=True)
    except FileNotFoundError:
        raise SystemExit('%s 不存在或不在 PATH：%s' % (what, cmd[0]))
    except subprocess.CalledProcessError as e:
        detail = (e.stderr or b'').decode('utf-8', 'replace').strip().splitlines()
        raise SystemExit('%s 失败（exit %s）：%s' % (what, e.returncode, detail[-1] if detail else ' '.join(cmd)))


def probe(video):
    out = _run(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
              '-show_entries', 'stream=width,height', '-of', 'json', str(video)], 'ffprobe').stdout
    s = json.loads(out)['streams'][0]
    return int(s['width']), int(s['height'])


def burn(clean, cues, out, width, height, font_path, bottom_edge, max_width_ratio=None,
         batch_size=24):
    work = Path(tempfile.mkdtemp(prefix='subreburn-'))
    for i, cue in enumerate(cues):
        png = work / ('cue-%04d.png' % i)
        cue['overlay'] = str(png)
        cue['bbox'] = rasterize(cue['text'], png, width, height, font_path, bottom_edge,
                                max_width_ratio)
    source = Path(clean)
    for b in range(0, len(cues), batch_size):
        batch = cues[b:b + batch_size]
        target = work / ('batch-%04d.mp4' % b)
        cmd = ['ffmpeg', '-y', '-v', 'error', '-i', str(source)]
        for cue in batch:
            cmd += ['-i', cue['overlay']]
        filters, label = [], '[0:v]'
        for i, cue in enumerate(batch, 1):
            nxt = '[v%d]' % i
            filters.append("%s[%d:v]overlay=0:0:enable='gte(t,%.6f)*lt(t,%.6f)'%s"
                           % (label, i, cue['start'], cue['end'], nxt))
            label = nxt
        cmd += ['-filter_complex', ';'.join(filters), '-map', label, '-map', '0:a?',
                '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18', '-pix_fmt', 'yuv420p',
                '-c:a', 'copy', '-movflags', '+faststart', str(target)]
        _run(cmd, 'ffmpeg 烧录字幕')
        source = target
    final = Path(out)
    shutil.copy2(source, final)
    shutil.rmtree(work, ignore_errors=True)
    return final


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--srt', required=True)
    ap.add_argument('--clean', help='无字幕成片；缺省时只做 dry-run 计算 bbox')
    ap.add_argument('--out')
    ap.add_argument('--platform', default='xhs')
    ap.add_argument('--edge', type=float, help='直接指定底边档位，覆盖平台档位')
    ap.add_argument('--max-width-ratio', type=float)
    ap.add_argument('--bar-alpha', type=int, default=DEFAULT_BAR_ALPHA)
    ap.add_argument('--font')
    ap.add_argument('--width', type=int, default=1080)
    ap.add_argument('--height', type=int, default=1920)
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--receipt', help='把每条 cue 的 bbox 写成 json')
    a = ap.parse_args()

    cues = parse_srt(a.srt)
    if not cues:
        raise SystemExit('srt 里没解析出字幕：%s' % a.srt)
    sp = spec(a.platform)
    edge = a.edge if a.edge is not None else sp.get('bottom_edge')
    if edge is None:
        raise SystemExit('未知平台 %s，用 --edge 直接给档位' % a.platform)
    ratio = a.max_width_ratio if a.max_width_ratio is not None else sp.get('max_width_ratio')
    font = pick_font(a.font)

    if a.dry_run or not a.clean:
        work = Path(tempfile.mkdtemp(prefix='subreburn-dry-'))
        bboxes = []
        for i, cue in enumerate(cues):
            b = rasterize(cue['text'], work / ('c%03d.png' % i), a.width, a.height, font,
                          edge, ratio, a.bar_alpha)
            bboxes.append({'start': cue['start'], 'end': cue['end'], 'text': cue['text'],
                           'bbox': b, 'bottom_edge': round((b[1] + b[3]) / a.height, 4)})
        shutil.rmtree(work, ignore_errors=True)
        report = {'platform': a.platform, 'edge': edge, 'max_width_ratio': ratio,
                  'count': len(bboxes), 'cues': bboxes}
        print(json.dumps(report, ensure_ascii=False, indent=1)[:4000])
        if a.receipt:
            Path(a.receipt).write_text(json.dumps(report, ensure_ascii=False, indent=1),
                                       encoding='utf-8')
        return

    w, h = probe(a.clean)
    if (w, h) != (a.width, a.height):
        a.width, a.height = w, h
        print('成片实际尺寸 %dx%d，按它重算' % (w, h))
    out = a.out or str(Path(a.clean).with_name(Path(a.clean).stem + '-%s.mp4' % a.platform))
    burn(a.clean, cues, out, a.width, a.height, font, edge, ratio, a.bar_alpha)
    print('Burned %d cues → %s (edge=%.3f%s)' % (len(cues), out, edge,
                                                 ', max_width=%s' % ratio if ratio else ''))
    if a.receipt:
        Path(a.receipt).write_text(json.dumps({'platform': a.platform, 'edge': edge,
                                               'video': out, 'cues': cues},
                                              ensure_ascii=False, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()

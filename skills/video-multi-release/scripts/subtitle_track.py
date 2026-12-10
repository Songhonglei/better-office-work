#!/usr/bin/env python3
"""Build narration-covering subtitle cues and burn them using transparent PNGs.

Pillow is needed only to rasterize Chinese text. No libass FFmpeg build required.
Timing is proportional to characters unless explicit relative cue times are supplied;
this is not forced word alignment or speech recognition.
"""
import argparse
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from production_common import (digest, file_hash, local_config, positive, probe,
                               read_json, run, write_json)

# 字幕档位的唯一真源是 references/platform-ui-anchors.json（实测锚点表），
# 这里只留一份兜底副本，避免锚点文件缺失时脚本直接崩。
# 值表示「字幕盒底边占画面高度的比例」，比例按视频画面高算，不是整屏高。
ANCHORS_PATH = Path(__file__).resolve().parent.parent / 'references/platform-ui-anchors.json'
BOTTOM_EDGE_BY_PLATFORM = {
    'xhs': 0.86,
    'douyin': 0.85,
    'channels': 0.83,
}
DEFAULT_BOTTOM_EDGE = 0.86
# 不出现在行首的标点：撞上就把上一行末字一起带到下一行，避免「，笑不出来」这种断行。
NO_LINE_START = '，。！？；：、）》」』”’…—,.!?;:)]}'


def anchors():
    return read_json(ANCHORS_PATH, {}).get('platforms', {})


def platform_spec(platform):
    return anchors().get(platform or '', {}) if platform else {}


def data_config():
    """数据目录的 config.json（与 release.sh 同一份，账号/字幕覆盖都在这）。"""
    root = Path(os.environ.get('WB_SKILLS_DATA', Path.home() / 'space/skills-data'))
    return read_json(root / 'video-multi-release/config.json', {})


def bottom_edge_for(platform):
    """档位优先级：本地 config.json 覆盖 > 锚点表 > 兜底副本。"""
    override = ((data_config().get('subtitles') or {}).get('bottom_edge_by_platform') or {}).get(platform or '')
    if override is not None:
        return float(override)
    spec = platform_spec(platform)
    if spec.get('bottom_edge') is not None:
        return float(spec['bottom_edge'])
    return BOTTOM_EDGE_BY_PLATFORM.get(platform or '', DEFAULT_BOTTOM_EDGE)


def max_width_for(platform):
    """底板最大宽度占画面宽比例；None 表示只受左右 margin 约束。"""
    return platform_spec(platform).get('max_width_ratio')


def known_platforms():
    return sorted(set(BOTTOM_EDGE_BY_PLATFORM) | set(anchors()))
# 兼容旧引用：距底 = 1 - 默认底边。
SUBTITLE_BOTTOM_MARGIN = 1 - DEFAULT_BOTTOM_EDGE

# 底板不透明度（0-255）。200 在竖屏上是纯黑条，压画面、抢注意力；
# 120 约等于半透明烟灰，白字带黑描边仍清晰。需要覆盖时用 VIDEO_SUBTITLE_BAR_ALPHA。
DEFAULT_BAR_ALPHA = 120


def bar_alpha():
    raw = os.environ.get('VIDEO_SUBTITLE_BAR_ALPHA') or str(DEFAULT_BAR_ALPHA)
    try:
        return max(0, min(255, int(raw)))
    except ValueError:
        return DEFAULT_BAR_ALPHA


def cues_for(timeline):
    result = []
    for clip in timeline['clips']:
        text = clip['text']
        custom = clip.get('subtitles')
        if custom is not None:
            for cue in custom:
                start, end = float(cue['start']), float(cue['end'])
                if not (0 <= start < end <= clip['audio_dur'] + 0.001):
                    raise ValueError('Subtitle times must be relative to narration and within audio_dur')
                result.append(dict(segment_id=clip['id'], text=cue['text'],
                                   start=clip['start'] + start, end=clip['start'] + end))
            continue
        parts = re.findall(r'.{1,18}(?:[，。！？；、,.!?;]|$)|.{1,18}', text)
        parts = [s.strip() for s in parts if s.strip()]
        length = sum(len(s) for s in parts)
        t = clip['start']
        for part in parts:
            end = t + clip['audio_dur'] * len(part) / length
            result.append(dict(segment_id=clip['id'], text=part, start=t, end=end))
            t = end
    return result


def timestamp(t):
    ms = round(t * 1000)
    return '%02d:%02d:%02d,%03d' % (ms // 3600000, ms // 60000 % 60, ms // 1000 % 60, ms % 1000)


def rasterize(text, out, width, height, font_path=None, bottom_edge=DEFAULT_BOTTOM_EDGE,
              max_width_ratio=None):
    from PIL import Image, ImageDraw, ImageFont
    choices = [font_path, '/System/Library/Fonts/STHeiti Medium.ttc',
               '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc']
    selected = next((p for p in choices if p and Path(p).is_file()), None)
    if selected is None:
        raise ValueError('Provide a CJK font via --font / VIDEO_SUBTITLE_FONT')
    size = max(16, round(width * 0.043))
    font = ImageFont.truetype(selected, size)
    stroke = max(1, round(size / 18))
    margin = round(width * .07)
    pad_v = round(size * .42)   # 底板上下内边距，以字形墨迹为基准，四条边留白一致
    pad_h = round(size * .60)
    # 可用宽度：默认只让开左右 margin；平台有竖排按钮列时按 max_width_ratio 再收窄，
    # 收窄后靠换行而不是把字压到按钮上（宁可两行，不越界）。
    avail = width - margin * 2
    if max_width_ratio:
        avail = min(avail, round(width * float(max_width_ratio)))
    text_w = avail - pad_h * 2
    lines, line = [], ''
    scratch = ImageDraw.Draw(Image.new('RGBA', (1, 1)))
    for char in text:
        overflow = line and scratch.textlength(line + char, font=font) > text_w
        if char == '\n' or overflow:
            if char != '\n' and char in NO_LINE_START and len(line) > 1:
                # 标点不出现在行首：把上一行最后一个字一起带到下一行。
                lines.append(line[:-1])
                line = line[-1] + char
            else:
                lines.append(line)
                line = '' if char == '\n' else char
        else:
            line += char
    if line:
        lines.append(line)
    if not lines or len(lines) > 3:
        raise ValueError('Subtitle needs 1–3 lines; split the cue')
    line_height = round(size * 1.4)

    # 先把文字画到临时层上再量真实墨迹（含描边）。按 em 框估算会把汉字摆高一截：
    # 视频号成片实测文字中心比底板中心高约 0.26em，肉眼看就是「字浮在条上面」。
    text_layer = Image.new('RGBA', (width, line_height * len(lines) + size * 2), (0, 0, 0, 0))
    tdraw = ImageDraw.Draw(text_layer)
    for i, line in enumerate(lines):
        tdraw.text((width // 2, i * line_height), line, font=font, anchor='mt',
                   fill='white', stroke_width=stroke, stroke_fill='black')
    ink = text_layer.getbbox()
    if ink is None:
        raise ValueError('Empty subtitle raster')
    ink_w, ink_h = ink[2] - ink[0], ink[3] - ink[1]
    if ink_w + pad_h * 2 > avail:
        raise ValueError('Subtitle line wider than allowed width; split the cue')
    box_h = ink_h + pad_v * 2
    if box_h > height * .3:
        raise ValueError('Subtitle box exceeds safe screen height')
    top = height - round(height * (1 - bottom_edge)) - box_h
    image = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    # 底板跟着文字宽度走并整体居中：全宽黑条横穿画面会压住主体，也显不出居中。
    box_w = min(ink_w + pad_h * 2, avail)
    left = (width - box_w) // 2
    draw.rounded_rectangle((left, top, left + box_w, top + box_h),
                           radius=size // 3, fill=(0, 0, 0, bar_alpha()))
    # 墨迹中心对准底板中心（水平、垂直都按墨迹算），文字块整体平移贴上去。
    offset = (left + (box_w - ink_w) // 2 - ink[0], top + (box_h - ink_h) // 2 - ink[1])
    image.alpha_composite(text_layer, offset)
    image.save(out)
    return [left, top, box_w, box_h]


def raster_python():
    cfg = read_json(local_config(), {})
    override = os.environ.get('VIDEO_RASTER_PYTHON') or cfg.get('raster_python')
    choices = [override, sys.executable]
    for exe in choices:
        if not exe:
            continue
        try:
            ok = subprocess.run([exe, '-c', 'import PIL'], stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL).returncode == 0
        except OSError:
            ok = False   # 解释器路径不存在/不可执行，试下一个候补
        if ok:
            return exe
    raise RuntimeError('Chinese subtitle rasterization needs Pillow. Set VIDEO_RASTER_PYTHON to an existing Pillow environment.')


def burn(video, timeline_path, out_dir=None, font=None, platform=None, bottom_edge=None,
         max_width_ratio=None):
    video, timeline_path = Path(video).resolve(), Path(timeline_path).resolve()
    project = timeline_path.parent
    timeline = read_json(timeline_path)
    info = probe(video)
    stream = next(s for s in info['streams'] if s['codec_type'] == 'video')
    width, height = stream['width'], stream['height']
    if bottom_edge is None:
        bottom_edge = bottom_edge_for(platform)
    if max_width_ratio is None:
        max_width_ratio = max_width_for(platform)
    bottom_edge = max(0.5, min(0.95, float(bottom_edge)))
    cues = cues_for(timeline)
    if not cues:
        raise ValueError('No subtitle cues')
    dest = Path(out_dir or project / 'out/subtitles').resolve()
    dest.mkdir(parents=True, exist_ok=True)
    baseline = project / '.cache' / 'qa' / (file_hash(video) + '.mp4')
    baseline.parent.mkdir(parents=True, exist_ok=True)
    receipt_path = dest / 'render_receipt.json'
    previous = read_json(receipt_path, {})
    settings = {'timeline': timeline, 'font': font, 'size': [width, height],
                'bottom_edge': round(bottom_edge, 4), 'bar_alpha': bar_alpha(),
                'max_width_ratio': max_width_ratio,
                'engine_sha256': file_hash(__file__), 'version': 4}
    key = digest(settings)
    if previous.get('key') == key and previous.get('video_sha256') == file_hash(video):
        print('CACHE subtitles')
        return previous
    # Reburn from the original clean render if only captions have changed.
    if previous.get('video_sha256') == file_hash(video) and Path(previous.get('clean_video', '')).is_file():
        baseline = Path(previous['clean_video'])
    elif not baseline.exists():
        shutil.copy2(video, baseline)
    exe = raster_python()
    for i, cue in enumerate(cues):
        png = dest / ('cue-%04d.png' % i)
        meta = png.with_suffix('.json')
        command = [exe, Path(__file__), 'raster', '--text', cue['text'],
                   '--out', png, '--width', width, '--height', height, '--meta', meta,
                   '--bottom-edge', str(bottom_edge)]
        if max_width_ratio:
            command += ['--max-width-ratio', str(max_width_ratio)]
        if font:
            command += ['--font', font]
        run(command)
        cue.update(overlay=str(png), bbox=read_json(meta)['bbox'], overlay_sha256=file_hash(png))
    # Bound input count by processing batches, with identical pixel geometry.
    # Inputs are static PNGs; overlay repeats their last frame through each cue.
    source = baseline
    intermediates = []
    for batch_start in range(0, len(cues), 24):
        batch = cues[batch_start:batch_start + 24]
        target = dest / ('batch-%04d.mp4' % batch_start)
        cmd = ['ffmpeg', '-y', '-v', 'error', '-i', source]
        for cue in batch:
            cmd += ['-i', cue['overlay']]
        filters = []
        label = '[0:v]'
        for i, cue in enumerate(batch, 1):
            nxt = '[v%d]' % i
            filters.append("%s[%d:v]overlay=0:0:enable='gte(t,%.6f)*lt(t,%.6f)'%s" %
                           (label, i, cue['start'], cue['end'], nxt))
            label = nxt
        cmd += ['-filter_complex', ';'.join(filters), '-map', label, '-map', '0:a?',
                '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18', '-pix_fmt', 'yuv420p',
                '-c:a', 'copy', '-movflags', '+faststart', target]
        run(cmd)
        source = target
        intermediates.append(target)
    tmp = video.with_name(video.stem + '.subtitled.tmp.mp4')
    shutil.copy2(source, tmp)
    tmp.replace(video)
    srt = '\n\n'.join('%d\n%s --> %s\n%s' % (i + 1, timestamp(c['start']),
                      timestamp(c['end']), c['text']) for i, c in enumerate(cues)) + '\n'
    (dest / 'captions.srt').write_text(srt, encoding='utf-8')
    receipt = {'key': key, 'timing_method': 'supplied-relative-cues-or-character-proportional',
               'video': str(video), 'video_sha256': file_hash(video),
               'timeline_sha256': file_hash(timeline_path), 'clean_video': str(baseline),
               'clean_sha256': file_hash(baseline), 'cues': cues, 'width': width, 'height': height,
               'platform': platform or 'custom', 'bottom_edge': round(bottom_edge, 4),
               'max_width_ratio': max_width_ratio, 'bar_alpha': bar_alpha()}
    write_json(receipt_path, receipt)
    for p in intermediates:
        p.unlink()
    print('Burned %d subtitle cues → %s' % (len(cues), video))
    return receipt


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest='command', required=True)
    b = sub.add_parser('burn')
    b.add_argument('--video', required=True)
    b.add_argument('--timeline', default='timeline.json')
    b.add_argument('--out-dir')
    font_env = os.environ.get('VIDEO_SUBTITLE_FONT') or ''
    b.add_argument('--font', default=font_env)
    b.add_argument('--platform', choices=known_platforms(), help='按平台选字幕底边档位与限宽')
    b.add_argument('--bottom-edge', type=float, help='覆盖平台档位：字幕盒底边占画面高度比例')
    b.add_argument('--max-width-ratio', type=float, help='覆盖平台限宽：底板最大宽度占画面宽比例')
    r = sub.add_parser('raster')
    r.add_argument('--text', required=True)
    r.add_argument('--out', required=True)
    r.add_argument('--meta', required=True)
    r.add_argument('--width', type=int, required=True)
    r.add_argument('--height', type=int, required=True)
    r.add_argument('--font')
    r.add_argument('--bottom-edge', type=float, default=DEFAULT_BOTTOM_EDGE)
    r.add_argument('--max-width-ratio', type=float)
    a = ap.parse_args()
    if a.command == 'burn':
        burn(a.video, a.timeline, a.out_dir, a.font, a.platform, a.bottom_edge, a.max_width_ratio)
    else:
        write_json(a.meta, {'bbox': rasterize(a.text, a.out, a.width, a.height, a.font,
                                              a.bottom_edge, a.max_width_ratio)})


if __name__ == '__main__':
    main()

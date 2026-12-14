#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
生成发布封面 —— 竖版 + 横版一次出全。

为什么单独一步：卡片是「视频里的一帧」，封面是「列表里的门面」。两者尺寸、文案、
文案密度都不同；抖音还是「竖版 3:4 + 横版 4:3」双封面，直接拿 card_01 当封面
会在个人主页被裁、横版位留空。

产出（文件名固定，release.sh 按名字自动探测）：
  covers/cover_3x4.png   1080x1440  小红书 / 视频号 / 抖音（竖）
  covers/cover_4x3.png   1440x1080  抖音（横）
  covers/cover_16x9.png  1920x1080  备用：视频号分享卡 / 公众号头图 / 网页

文案来源（优先级）：
  1. voice_script.json 的 cover 块：{"lines": [...], "subtitle": "...", "image": "..."}
  2. 第一段的 lines / quote / text（自动按第一个逗号拆两行）

背景图来源：cover.image > --image > --mapping 里第一段的图。
不直接用 assets/card_01.png —— 卡面已有页码与卡片排版，做封面太小、太挤。

用法:
  python3 gen_covers.py --script voice_script.json --mapping map.json --out-dir covers
  python3 gen_covers.py --script voice_script.json --image images_v2/图01.png --content-type history

依赖: xhs-image-note-release 的 card_generator.py（Chrome headless 渲染）
"""

import argparse
import json
import os
import subprocess
import sys

from production_common import file_hash, write_json

DEFAULT_GENERATOR = os.path.expanduser(
    '~/.workbuddy/skills/xhs-image-note-release/references/card-generator/card_generator.py')

# key -> (文件名, 宽, 高, 谁用)
DEFAULT_SIZES = [
    ('3x4',  'cover_3x4.png',  1080, 1440, '小红书 / 视频号 / 抖音(竖)'),
    ('4x3',  'cover_4x3.png',  1440, 1080, '抖音(横)'),
    ('16x9', 'cover_16x9.png', 1920, 1080, '备用：分享卡 / 公众号头图 / 网页'),
]

# 封面文字默认放上部：列表缩略图里，中部一律是脸，下部会被平台 UI 压。
# 上部上限 0.42 —— 超过就开始切到人物头部，宁可让字更靠上。
Y_MIN, Y_MAX = 0.12, 0.70
Y_DEFAULT, Y_UPPER_LIMIT = 0.26, 0.42

# 同一张竖构图的图裁成横版后，人物头部会被推到画面上方，标题放上面必压脸；
# 横版反而适合放画面下部（地面/身体下缘）。所以位置按尺寸分别定。
Y_BY_KEY = {'3x4': 0.28, '4x3': 0.68, '16x9': 0.68}


def load_config():
    root = os.environ.get('WB_SKILLS_DATA') or os.path.join(
        os.path.expanduser('~'), 'space', 'skills-data')
    p = os.path.join(root, 'video-multi-release', 'config.json')
    try:
        with open(p, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def split_lines(text):
    for sep in ('，', ',', '；'):
        i = text.find(sep)
        if i > 0:
            return [text[:i], text[i + 1:]]
    return [text]


def pick_copy(data, args):
    """封面文案：cover 块 > 第一段金句。返回 (lines, subtitle)。"""
    cover = data.get('cover') or {}
    lines = cover.get('lines')
    if not lines and cover.get('title'):
        lines = split_lines(cover['title'])
    if not lines:
        segs = data.get('segments') or []
        if not segs:
            sys.exit('voice_script.json 既没有 cover 块也没有 segments，无法确定封面文案')
        seg0 = segs[0]
        lines = seg0.get('lines') or split_lines(
            seg0.get('quote') or seg0.get('text') or '')
    lines = [str(x) for x in lines if str(x).strip()]
    if not lines:
        sys.exit('封面文案为空')
    if len(lines) > 2:
        print('  ⚠ 封面文案有 %d 行，建议压到 2 行（列表里缩略后只看得清两行）' % len(lines))
    subtitle = cover.get('subtitle') or args.subtitle
    return lines, subtitle


def pick_image(data, args, landscape=False, announce=True):
    cover = data.get('cover') or {}
    if landscape:
        if args.image_landscape:
            return args.image_landscape
        if cover.get('image_landscape'):
            return cover['image_landscape']
        # 没单独给横版图就退回竖版背景：竖构图裁横会切掉天空和地面，
        # 人物会顶到画面上沿，所以横版文字走下部（见 pick_position）
    if args.image:
        return args.image
    if cover.get('image'):
        return cover['image']
    if args.mapping:
        try:
            m = json.load(open(args.mapping, encoding='utf-8'))
        except (OSError, json.JSONDecodeError) as e:
            sys.exit('mapping 读取失败: %s' % e)
        segs = data.get('segments') or []
        if segs and segs[0].get('id') in m:
            return m[segs[0]['id']]
    segs = data.get('segments') or []
    if segs and segs[0].get('image'):
        return segs[0]['image']
    # 走 comfy 生成的素材：和 gen_cards 一样读 asset_manifest
    seg0 = segs[0]['id'] if segs else None
    if seg0:
        try:
            man = json.load(open('asset_manifest.json', encoding='utf-8'))
            p = (man.get('assets', {}).get(seg0) or {}).get('path')
            if p and os.path.exists(p):
                return p
        except (OSError, json.JSONDecodeError):
            pass
    if args.images and os.path.isdir(args.images):
        files = sorted((os.path.join(args.images, f) for f in os.listdir(args.images)
                        if f.lower().endswith(('.png', '.jpg', '.jpeg', '.webp'))),
                       key=os.path.getmtime)
        if files:
            if announce:
                print('  封面背景取自 %s 里最早的一张（按 mtime）: %s'
                      % (args.images, os.path.basename(files[0])))
            return files[0]
    sys.exit('没有可用的封面背景图：请写 cover.image、传 --image，或用 --mapping / --images')


def pick_position(image, args, key='3x4'):
    """单张封面的文字垂直位置。

    --text-y-ratio 显式给了就用（0.10~0.70），三张统一；
    否则竖版（3:4）走上部：在「上半部带」范围内采信自动留白检测，检测到中部/下部
    不采信（那里是脸）；横版（4:3、16:9）走下部：竖构图裁横后人物头部被推到上方，
    标题放上面必压脸。
    """
    if args.text_y_ratio is not None:
        return max(Y_MIN, min(Y_MAX, float(args.text_y_ratio))), 'arg'
    if key != '3x4':
        return Y_BY_KEY.get(key, 0.70), 'per-size'
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from find_safe_area import analyze_image
        r = analyze_image(image, 'vertical')
        y = float(r['y_ratio'])
        if y <= Y_UPPER_LIMIT:
            return max(Y_MIN, y), 'auto:' + r['band']
        print('  ⚠ 自动留白检测到 %s（y=%.2f）在画面中部/下部，竖版封面不采信——'
              '那里是脸和平台 UI。要放下面请显式传 --text-y-ratio。' % (r['band'], y))
        return Y_BY_KEY['3x4'], 'default'
    except Exception as e:                     # noqa: BLE001 检测失败不能挡住出图
        print('  ⚠ 留白检测失败(%s)，竖版封面文字回落 %.2f' % (e, Y_BY_KEY['3x4']))
        return Y_BY_KEY['3x4'], 'fallback'


def parse_sizes(arg, no_16x9):
    if not arg:
        sizes = list(DEFAULT_SIZES)
    else:
        sizes = []
        for item in arg.split(','):
            item = item.strip()
            if not item:
                continue
            try:
                key, wh = item.split(':')
                w, h = [int(x) for x in wh.lower().split('x')]
            except ValueError:
                sys.exit('--sizes 格式应为 "3x4:1080x1440,4x3:1440x1080"')
            if key == '3x4':
                fname, desc = 'cover_3x4.png', '小红书 / 视频号 / 抖音(竖)'
            elif key == '4x3':
                fname, desc = 'cover_4x3.png', '抖音(横)'
            elif key == '16x9':
                fname, desc = 'cover_16x9.png', '备用'
            else:
                fname, desc = 'cover_%s.png' % key, '-'
            sizes.append((key, fname, w, h, desc))
    if no_16x9:
        sizes = [s for s in sizes if s[0] != '16x9']
    return sizes


def build_sheet(out_dir, made):
    """三张封面拼成一张复核图：视觉不能只看单张，要横向比字重与留白。"""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        print('  ⚠ 未安装 Pillow，跳过封面复核图')
        return None
    ck = os.path.join(out_dir, '_check')
    os.makedirs(ck, exist_ok=True)
    th = 520
    ims = []
    for key, fname, w, h, _ in made:
        p = os.path.join(out_dir, fname)
        if not os.path.exists(p):
            continue
        im = Image.open(p).convert('RGB')
        im = im.resize((int(im.width * th / im.height), th))
        d = ImageDraw.Draw(im)
        d.rectangle((0, 0, 62, 26), fill=(0, 0, 0))
        d.text((7, 8), key, fill=(255, 255, 0))
        ims.append(im)
    if not ims:
        return None
    total = sum(i.width for i in ims) + 12 * (len(ims) - 1)
    sheet = Image.new('RGB', (total, th), (18, 18, 18))
    x = 0
    for im in ims:
        sheet.paste(im, (x, 0))
        x += im.width + 12
    out = os.path.join(ck, 'covers.png')
    sheet.save(out)
    return out


def main():
    ap = argparse.ArgumentParser(description='生成竖版 + 横版发布封面')
    ap.add_argument('--script', required=True, help='voice_script.json')
    ap.add_argument('--mapping', help='段落 id -> 背景图路径（取第一段的图做封面）')
    ap.add_argument('--images', help='背景图目录（无 mapping 时取这里最早的一张，与 gen_cards 一致）')
    ap.add_argument('--image', help='直接指定封面背景图（优先于 mapping）')
    ap.add_argument('--image-landscape', default=None,
                    help='横版封面(4:3/16:9)单独用图；不传就复用竖版背景（竖构图裁横会顶到人脸，'
                         '有条件就给一张横构图的）')
    ap.add_argument('--out-dir', default='covers', help='输出目录（默认 covers/）')
    ap.add_argument('--theme', default=None)
    ap.add_argument('--content-type', choices=['general', 'history'], default='general')
    ap.add_argument('--tag', default=None)
    ap.add_argument('--account', default=None)
    ap.add_argument('--subtitle', default=None, help='封面副标题（可选）')
    ap.add_argument('--font-main', default=None)
    ap.add_argument('--scrim', type=float, default=None, help='遮罩强度，封面一般比卡片轻')
    ap.add_argument('--text-y-ratio', type=float, default=None,
                    help='封面文字中心高度 0-1；不传就用自动留白检测')
    ap.add_argument('--sizes', default=None,
                    help='默认 "3x4:1080x1440,4x3:1440x1080,16x9:1920x1080"')
    ap.add_argument('--no-16x9', action='store_true', help='不出 16:9 备用图')
    ap.add_argument('--generator', default=DEFAULT_GENERATOR)
    ap.add_argument('--no-proof', action='store_true', help='不生成复核图')
    ap.add_argument('--dry-run', action='store_true')

    a = ap.parse_args()

    if not os.path.exists(a.generator):
        sys.exit('找不到卡片生成器: %s\n  它属于 xhs-image-note-release skill' % a.generator)
    try:
        with open(a.script, encoding='utf-8') as src:
            data = json.load(src)
    except (OSError, json.JSONDecodeError) as e:
        sys.exit('文案 JSON 读取失败: %s' % e)

    lines, subtitle = pick_copy(data, a)
    image = pick_image(data, a)
    image_l = pick_image(data, a, landscape=True, announce=False)
    for p in (image, image_l):
        if not os.path.exists(p):
            sys.exit('封面背景图不存在: %s' % p)

    cfg = load_config()
    theme = a.theme or ('history' if a.content_type == 'history' else None) or cfg.get('theme') or 'journal'
    tag = a.tag if a.tag is not None else cfg.get('tag')
    account = a.account if a.account is not None else cfg.get('account')
    font_main = a.font_main or cfg.get('font_main')

    sizes = parse_sizes(a.sizes, a.no_16x9)
    os.makedirs(a.out_dir, exist_ok=True)

    print('封面文案: %s' % ' / '.join(lines))
    print('背景: %s | 主题 %s' % (image, theme))
    # 位置先算一次：analyze_image 有成本，也因为重复调用会把告警打两遍
    positions = {key: pick_position(image, a, key) for key, _, _, _, _ in sizes}
    print('%-6s %-11s %-10s %-18s %s' % ('key', '尺寸', '文件', '文字位置', '用途'))
    for key, fname, w, h, desc in sizes:
        y_k, src_k = positions[key]
        print('%-6s %-11s %-10s %.2f (%s) %s'
              % (key, '%dx%d' % (w, h), fname, y_k, src_k, desc))
    if subtitle:
        print('副标题: %s' % subtitle)

    manifest = {'image': image, 'theme': theme, 'lines': lines,
                'subtitle': subtitle or None, 'covers': {}}
    failures = []

    for key, fname, w, h, desc in sizes:
        y, ysrc = positions[key]
        bg = image if key == '3x4' else image_l
        out = os.path.join(a.out_dir, fname)
        cmd = ['python3', a.generator,
               '--theme', theme,
               '--background', bg,
               '--lines', '\\n'.join(lines),
               '--width', str(w),
               '--height', str(h),
               '--hide-page-number',
               '--text-y-ratio', str(y),
               '--text-x-ratio', '0.5',
               '--text-anchor', 'middle',
               '--output', out]
        if subtitle:
            cmd += ['--subtitle', subtitle]
        if font_main:
            cmd += ['--font-main', font_main]
        if tag:
            cmd += ['--tag', tag]
        if account:
            cmd += ['--account', account]
        if a.scrim is not None:
            cmd += ['--scrim', str(a.scrim)]

        if a.dry_run:
            print('  (dry-run) %s' % ' '.join(cmd))
            continue
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as e:
            failures.append((key, str(e)))
            print('  ✗ %s 生成异常: %s' % (key, e))
            continue
        # 生成器被安全区夹住时会打 [warn]，别静默吞掉：换参数没变化多半就是它
        for line in (r.stderr or '').splitlines():
            if 'text-y-ratio' in line:
                print('  ⚠ ' + line.strip())
        if r.returncode != 0 or not os.path.exists(out):
            failures.append((key, (r.stderr or r.stdout)[-300:]))
            print('  ✗ %s 生成失败:\n%s' % (key, (r.stderr or r.stdout)[-400:]))
            continue
        try:
            checksum = file_hash(out)
        except RuntimeError as e:
            sys.exit('封面校验失败，请检查文件后重新生成：%s' % e)
        manifest['covers'][key] = {'file': fname, 'width': w, 'height': h,
                                   'background': bg, 'usage': desc,
                                   'text_y_ratio': round(y, 3),
                                   'sha256': checksum}
        print('  ✓ %s %dx%d' % (fname, w, h))

    if a.dry_run:
        print('dry-run 完成，未写入任何文件')
        return
    if failures:
        sys.exit('%d 张封面生成失败' % len(failures))

    manifest_path = os.path.join(a.out_dir, 'cover_manifest.json')
    try:
        write_json(manifest_path, manifest)
    except OSError as e:
        sys.exit('封面清单未更新，请检查目录权限和可用空间：%s (%s)' % (manifest_path, e))

    if not a.no_proof:
        sheet = build_sheet(a.out_dir, sizes)
        if sheet:
            print('封面复核图: %s（横向比字重/留白，别只看单张）' % sheet)

    print('封面就绪：%s/。release.sh 会自动探测 cover_3x4.png 与 cover_4x3.png；'
          '也可显式传 COVER / COVER_HORIZONTAL。' % a.out_dir)


if __name__ == '__main__':
    main()

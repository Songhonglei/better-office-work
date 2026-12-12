#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""标题带预检：把每张卡片的标题带裁出来拼成一张复核图，并给出可疑排序。

**这不是人脸检测。** 没有模型可用，脚本只算两个代理信号：

- `edge`：标题带内的边缘梯度 / 整图梯度中位数。人物（头发、五官、衣领）比天空墙面密。
- `skin`：标题带内符合肤色规则的像素占比。能抓到暖色调的人脸，但**木色书架、土墙、瓦片也会误报**。

所以它只做一件事：**把 12 张全检里最可能压人的几张排到前面，并把标题带裁出来一次看全**。
最终判定仍按 references/card-text-safety.md 第 1 节逐张过眼。

用法:
  python3 title_safe_check.py --cards assets --script voice_script.json --sheet /tmp/bands.png
  python3 title_safe_check.py --cards assets --ratio 0.20 --only 03,07,08

输出 verdict:
  review   edge>1.15 或 skin>0.15 —— 标题带比画面平均更密/更暖，必须看裁图
  pass     以上都不命中
加 --strict 时，review 也算失败（退出码 1）。
"""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from find_safe_area import H, W, read_gray, stats, structural_density  # noqa: E402

BAND_H = 0.22          # 两行大字约 16%，上下各留 3% 余量
X0, X1 = int(W * 0.08), int(W * 0.92)
EDGE_REVIEW = 1.15
SKIN_REVIEW = 0.15


def read_positions(script_path):
    try:
        with open(script_path, encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        sys.exit('读不了 %s：%s' % (script_path, e))
    out = {}
    for seg in data.get('segments', []):
        pos = seg.get('text_pos')
        y = pos.get('y') if isinstance(pos, dict) else None
        out[seg.get('id')] = float(y) if isinstance(y, (int, float)) else None
    return out


def baseline_edge(rows):
    samples = []
    step = 32
    for y0 in range(0, H - step, step):
        samples.append(structural_density(rows, y0, step))
    samples.sort()
    return samples[len(samples) // 2] if samples else 0.0


def skin_ratio(rows_rgb, y0, win):
    hit = total = 0
    for y in range(y0, min(y0 + win, H), 3):
        row = rows_rgb[y]
        for x in range(X0, X1, 3):
            r, g, b = row[x]
            mx, mn = max(r, g, b), min(r, g, b)
            if r > 95 and g > 40 and b > 20 and mx - mn > 15 and abs(r - g) > 15 and r > g and r > b:
                hit += 1
            total += 1
    return hit / total if total else 0.0


def read_rgb_rows(path):
    from PIL import Image
    im = Image.open(path).convert('RGB').resize((W, H))
    px = im.load()
    return [[px[x, y] for x in range(W)] for y in range(H)]


def check_card(path, y_ratio, dump_dir=None):
    gray = read_gray(str(path))
    rows = [gray[y * W:(y + 1) * W] for y in range(H)]
    win = int(H * BAND_H)
    center = min(max(y_ratio, 0.0), 1.0)
    y0 = max(0, min(int(round(center * H - win / 2)), H - win))

    edge = structural_density(rows, y0, win, X0, X1)
    base = baseline_edge(rows)
    ratio = (edge / base) if base else 0.0
    vals = [v for row in rows[y0:y0 + win] for v in row[X0:X1]]
    mean, sd = stats(vals)

    skin = 0.0
    try:
        skin = skin_ratio(read_rgb_rows(path), y0, win)
    except (ImportError, OSError):
        pass

    verdict = 'review' if (ratio > EDGE_REVIEW or skin > SKIN_REVIEW) else 'pass'
    crop = None
    if dump_dir:
        Path(dump_dir).mkdir(parents=True, exist_ok=True)
        crop = str(Path(dump_dir) / (Path(path).stem + '-band.png'))
        try:
            from PIL import Image
            img = Image.new('L', (W, win))
            img.putdata([v for row in rows[y0:y0 + win] for v in row])
            img.save(crop)
        except ImportError:
            crop = None

    return {'card': Path(path).name, 'title_center': round(center, 3),
            'band': [round(y0 / H, 3), round((y0 + win) / H, 3)],
            'edge_ratio': round(ratio, 2), 'skin': round(skin, 3),
            'luma': round(mean, 1), 'sd': round(sd, 1),
            'verdict': verdict, 'band_crop': crop}


def build_sheet(results, out_path):
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        print('⚠ 没有 Pillow，跳过复核图')
        return None
    crops = [r for r in results if r.get('band_crop') and Path(r['band_crop']).is_file()]
    if not crops:
        return None
    ims = []
    for r in crops:
        im = Image.open(r['band_crop']).convert('RGB')
        im = im.resize((400, max(1, int(im.height * 400 / im.width))))
        d = ImageDraw.Draw(im)
        d.rectangle((0, 0, 168, 16), fill=(0, 0, 0))
        d.text((4, 3), '%s e=%.2f s=%.2f' % (r['card'][5:7], r['edge_ratio'], r['skin']),
               fill=(255, 255, 0))
        ims.append(im)
    hh = ims[0].height
    sheet = Image.new('RGB', (400 * min(4, len(ims)),
                              hh * ((len(ims) + 3) // 4)), (15, 15, 15))
    for i, im in enumerate(ims):
        sheet.paste(im, ((i % 4) * 400, (i // 4) * hh))
    sheet.save(out_path)
    return out_path


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--cards', default='assets', help='卡片目录（card_*.png）')
    ap.add_argument('--script', help='voice_script.json，按段取 text_pos.y')
    ap.add_argument('--ratio', type=float, default=0.20, help='没有 text_pos 时的全局标题中心')
    ap.add_argument('--dump', help='标题带裁图目录')
    ap.add_argument('--sheet', help='把标题带拼成一张复核图存到这里')
    ap.add_argument('--report', help='写 JSON 报告')
    ap.add_argument('--only', help='只查指定卡片，如 03,07,08')
    ap.add_argument('--strict', action='store_true', help='review 也算失败')
    a = ap.parse_args()

    files = sorted(Path(a.cards).glob('card_*.png'))
    files = [f for f in files if not f.stem.endswith('_h')]
    if a.only:
        keep = {s.strip() for s in a.only.split(',') if s.strip()}
        files = [f for f in files if f.stem.split('_')[-1] in keep]
    if not files:
        sys.exit('没有可检查的卡片：%s' % a.cards)

    pos = read_positions(a.script) if a.script else {}
    dump = a.dump or (str(Path(a.sheet).with_suffix('')) + '_bands' if a.sheet else None)
    results = []
    for f in files:
        y = pos.get('s' + f.stem.split('_')[-1])
        results.append(check_card(f, y if y is not None else a.ratio, dump))

    print('%-12s %-7s %-6s %-6s %-6s %s' %
          ('card', 'edge', 'skin', 'luma', 'verdict', 'band'))
    for r in results:
        print('%-12s %-7s %-6s %-6s %-6s %s' %
              (r['card'], r['edge_ratio'], r['skin'], r['luma'], r['verdict'], r['band']))

    review = [r['card'] for r in results if r['verdict'] == 'review']
    if review:
        print('\n⚠ 标题带偏密/偏暖，先看裁图再决定：' + ', '.join(review))
        print('  书架、瓦片、土墙会误报；真压人按 card-text-safety.md 第 5.1 节修。')
    if a.sheet:
        p = build_sheet(results, a.sheet)
        if p:
            print('复核图: %s' % p)
    if a.report:
        Path(a.report).write_text(json.dumps(
            {'cards': results,
             'counts': {'review': len(review), 'total': len(results)}},
            ensure_ascii=False, indent=2), encoding='utf-8')
        print('报告: %s' % a.report)

    return 1 if (a.strict and review) else 0


if __name__ == '__main__':
    sys.exit(main())

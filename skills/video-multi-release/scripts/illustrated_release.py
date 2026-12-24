"""Offline cover and copy package for a verified illustrated film. Never uploads."""

import argparse
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps
from gen_covers import DEFAULT_SIZES, build_sheet
from production_common import file_hash, read_json, write_json
from release_receipt import validate
from visibility import resolve

SIZES = {key: (w, h) for key, _, w, h, _ in DEFAULT_SIZES}
SIZES["9x16"] = (1080, 1920)
LAYOUTS = {
    "douyin": ("3x4", "4x3", "9x16"),
    "xhs": ("3x4",),
    "channels": ("3x4", "9x16", "16x9"),
}
LIMITS = {"douyin": 30, "xhs": 20, "channels": 16}
PLATFORMS = re.compile(
    "公众号|微信|视频号|小红书|抖音|快手|哔哩哔哩|B站|知乎|微博|淘宝|京东|拼多多|YouTube|TikTok|Instagram|Facebook",
    re.I,
)


def check_copy(platform, data):
    title, desc, topics = data["title"], data["desc"], data["topics"]
    if (
        not isinstance(topics, list)
        or not topics
        or not all(
            isinstance(x, str) and x.strip() and not set(x) & set(",，#\n")
            for x in topics
        )
    ):
        raise ValueError("Use an array of plain topic names")
    if (
        not title.strip()
        or len(title) > LIMITS[platform]
        or not desc.strip()
        or "\n" in title
    ):
        raise ValueError(
            f"Check {platform} title (1–{LIMITS[platform]}) and description"
        )
    if PLATFORMS.search("\n".join([title, desc, *topics])):
        raise ValueError("Remove cross-platform mentions")
    return dict(TITLE=title, DESC=desc, TOPICS=",".join(topics), PLATFORMS=platform)


def cover(config, platform, key, source, out):
    w, h = SIZES[key]
    vertical = platform == "channels" or w > h
    with Image.open(source) as original:
        image = ImageOps.fit(
            ImageOps.exif_transpose(original).convert("RGB"),
            (w, h),
            Image.Resampling.LANCZOS,
            centering=(0.5, 0.5 if w > h else 0),
        )
    if config.get("column", "left") not in ("left", "right"):
        raise ValueError("column must be left or right")
    right = config.get("column", "left") == "right"
    shade = Image.linear_gradient("L")
    if vertical:
        shade = shade.transpose(
            Image.Transpose.ROTATE_90 if right else Image.Transpose.ROTATE_270
        )
    shade = shade.point(lambda x: max(0, min(235, (x - 102) * 1.7))).resize(image.size)
    image.paste((10, 18, 30), (0, 0, w, h), shade)
    draw = ImageDraw.Draw(image)

    def label(text, x, y, size, limit, down=False, gold=False):
        if not text or len(text) > 22 or "\n" in text:
            raise ValueError("Use short single-line cover text")
        if vertical and right:
            x = 1 - x
        while size >= 34:
            font = ImageFont.truetype(config["font"], size)
            if (
                len(text) * size if down else draw.textlength(text, font=font)
            ) <= limit:
                break
            size -= 2
        else:
            raise ValueError(f"Shorten cover text: {text}")
        for i, part in enumerate(text if down else [text]):
            cy = y * h + (i - (len(text) - 1) / 2) * size if down else y * h
            draw.text(
                (x * w, cy),
                part,
                font=font,
                anchor="mm",
                fill="#ffdb9e" if gold else "#fff1d3",
                stroke_width=max(1, size // 70),
                stroke_fill="#493325" if gold else "#271d18",
            )

    hook = config["copy"][platform]["hook"]
    if vertical:
        label(config["title"], 0.16, 0.49, 212, h * 0.72, True)
        label(config["series"], 0.30, 0.34, 46, h * 0.4, True, True)
        label(hook, 0.30, 0.695, 44, h * 0.30, True, True)
    else:
        label(config["title"], 0.5, 0.758, 205 if platform == "xhs" else 245, w * 0.82)
        label(hook, 0.5, 0.872, 59, w * 0.82, False, True)
        label(config["series"], 0.108, 0.31, 49, h * 0.36, True, True)
    image.save(out, quality=95, subsampling=0)


def verified_inputs(edition, sync):
    if edition:
        video = edition / "film.mp4"
        report = edition / "quality_report.json"
        if read_json(report, {}).get("schema") != "illustrated-film/v1":
            raise ValueError("Expected an illustrated film receipt")
        validate(video, report)
        return video, report
    data = read_json(sync)
    if data["automated_status"] != "pass":
        raise ValueError("Media sync failed")
    video, srt = (
        Path(data["inputs"][k]["path"]).resolve() for k in ("video", "subtitles")
    )
    if (video.parent / "plan.json").exists() and (video.parent / "book.json").exists():
        raise ValueError("Use --edition for an illustrated film")
    validate(video)
    for key, path in [("video", video), ("subtitles", srt)]:
        if not path.is_file() or data["inputs"][key]["sha256"] != file_hash(path):
            raise ValueError(f"Changed {key} since sync check")
    return video, None


def package(config_path, out, edition=None, sync=None):
    video, report = verified_inputs(edition, sync)
    config = read_json(config_path)
    forms = {p: check_copy(p, config["copy"][p]) for p in LAYOUTS}
    risk = resolve(video, video, config.get("content_risk", "uncertain"),
                   "\n".join([config["title"], str(config["copy"])]))
    covers = out / "covers"
    out.mkdir(parents=True, exist_ok=False)
    covers.mkdir()
    sizes = []
    hashes = {}
    for platform, keys in LAYOUTS.items():
        for key in keys:
            name = f"{platform}_{key}.jpg"
            w, h = SIZES[key]
            source = config_path.parent / config["landscape" if w > h else "portrait"]
            cover(config, platform, key, source, covers / name)
            sizes.append((platform[:2] + " " + key, name, w, h, platform))
            hashes[name] = file_hash(covers / name)
        form = forms[platform]
        form.update(
            VIDEO=str(video),
            CONTENT_RISK=risk,
            MAX_VIDEO_MB="0",
            COVER=str(covers / f"{platform}_3x4.jpg"),
        )
        if report:
            form.update(QUALITY_REPORT=str(report))
        if platform == "douyin":
            form.update(COVER_HORIZONTAL=str(covers / "douyin_4x3.jpg"))
    sheet = build_sheet(covers, sizes)
    with Image.open(sheet) as preview:
        preview.resize(
            (round(preview.width * 160 / preview.height), 160), Image.Resampling.LANCZOS
        ).save(covers / "_check/small.png")
    write_json(
        out / "upload.json",
        dict(
            video_sha256=file_hash(video),
            covers=hashes,
            platforms=forms,
            visual_review_required=True,
        ),
    )
    print(out / "upload.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--edition", type=Path)
    inputs.add_argument(
        "--sync", type=Path, help="Legacy OpenMontage media sync report"
    )
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    a = parser.parse_args()
    try:
        package(
            a.config.resolve(),
            a.out.resolve(),
            a.edition.resolve() if a.edition else None,
            a.sync,
        )
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        parser.error(str(exc))

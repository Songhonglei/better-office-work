"""Cinematic illustrated-book plates. All cue and camera offsets are scene-local."""

from functools import lru_cache
from pathlib import Path
import math
import subprocess as sp
import tempfile

import cv2 as cv
import numpy as np
from PIL import Image, ImageDraw, ImageFont, __version__ as pillow_version

from lib.illustrated_audio import FPS, digest, load, save, sha
from lib import illustrated_camera as camera

W, H = 1920, 1080
X, Y, A, B = 68, 38, 1362, 908
TEXT_Y, TEXT_H = 952, 118
GOLD, CREAM = (203, 173, 125), (247, 231, 199)


def label(draw, box, text, font_path, size, color=CREAM, anchor="lm"):
    x, y, width = box
    while size >= 28:
        font = ImageFont.truetype(str(font_path), size)
        if draw.textlength(text, font=font) <= width:
            draw.text(
                (x, y),
                text,
                font=font,
                fill=color,
                anchor=anchor,
                stroke_width=int(size >= 80),
            )
            return
        size -= 2
    raise ValueError(f"Shorten panel text: {text}")


def plate(plan, scene):
    img = Image.new("RGB", (W, H), (32, 30, 26))
    d = ImageDraw.Draw(img)
    d.rectangle((X - 2, Y - 2, X + A + 1, Y + B + 1), outline=(124, 105, 75), width=2)
    d.line((1476, 165, 1476, 879), fill=(99, 81, 60), width=2)
    d.line((1520, 761, 1828, 761), fill=(106, 84, 60), width=2)
    title = scene["heading"]
    font = plan["font"]
    label(d, (1520, 266, 331), scene["chapter"], font, 43, GOLD)
    rows = (
        [title]
        if len(title) <= 3
        else [title[: math.ceil(len(title) / 2)], title[math.ceil(len(title) / 2) :]]
    )
    for i, s in enumerate(rows):
        label(d, (1512, 418 + 125 * i, 339), s, font, 104)
    label(d, (1520, 666, 332), scene.get("credit", ""), font, 35, GOLD)
    label(d, (1520, 821, 332), scene["caption"], font, 40)
    return cv.cvtColor(np.asarray(img), cv.COLOR_RGB2BGR)


def caption(text, font):
    img = Image.new("RGB", (A, TEXT_H), (32, 30, 26))
    label(ImageDraw.Draw(img), (A // 2, 58, A - 45), text, font, 50, anchor="mm")
    return cv.cvtColor(np.asarray(img), cv.COLOR_RGB2BGR)


@lru_cache(10)
def picture(path, expected):
    if sha(path) != expected:
        raise ValueError(f"Picture changed: {path}")
    image = cv.imread(str(path))
    if image is None:
        raise ValueError(f"Cannot decode {path}")
    return image


def paint(src, shot, u, t, *, pose=None):
    h, w = src.shape[:2]
    first, last = shot.get("zoom", [1, 1.095])
    z = first + (last - first) * (0.5 - 0.5 * math.cos(math.pi * u))
    x, y = shot.get("focus", [0.5, 0.46])
    scale = max(A / w, B / h) * z
    dx, dy = (w * scale - A) * x, (h * scale - B) * y
    if pose is not None:
        scale, dx, dy = pose
    im = cv.warpAffine(
        src,
        np.float32([[scale, 0, -dx], [0, scale, -dy]]),
        (A, B),
        borderMode=cv.BORDER_REPLICATE,
    )
    fx = shot.get("effect")
    if fx in ("lamp", "sword"):
        a, b = shot["point"]
        if fx == "sword":
            c, d = shot["to"]
            v = min(1, t / 0.45)
            a, b = a + v * (c - a), b + v * (d - b)
            gain = math.sin(math.pi * v)
        else:
            gain = 0.18 + 0.025 * math.sin(7 * t) + 0.02 * math.cos(13 * t)
        spot = np.zeros((B, A, 3), "uint8")
        cv.circle(
            spot,
            (round(a * w * scale - dx), round(b * h * scale - dy)),
            48,
            (50, 150, 245) if fx == "lamp" else (250, 240, 220),
            -1,
        )
        small = cv.resize(spot, (227, 151))
        halo = cv.resize(cv.GaussianBlur(small, (0, 0), 7), (A, B))
        im = cv.addWeighted(im, 1, halo, gain, 0)
    elif fx == "rain":
        wet = im.copy()
        for a, b, c in RAIN:
            yy = int((b * 1000 + t * (900 + c * 480)) % 1000) - 48
            xx = int((a * 1450 - yy * 0.32) % 1450) - 40
            cv.line(wet, (xx, yy), (xx - 6, yy + 22), (220, 218, 210), 1, cv.LINE_AA)
        im = cv.addWeighted(im, 0.83, wet, 0.17, 0)
    return im


RAIN = np.random.default_rng(41).random((360, 3))


def encode(plan, scene, timing, images, cache, first, last):
    shots = scene["shots"]
    key = digest(
        [
            sha(Path(__file__)),
            sha(Path(camera.__file__)),
            cv.__version__,
            pillow_version,
            sha(Path(plan["font"])),
            FPS,
            {k: v for k, v in scene.items() if k != "lines"},
            timing["frames"],
            timing["cues"],
            first,
            last,
            [images[s["page"]][1] for s in shots],
        ]
    )
    path = cache / (key + ".mp4")
    stamp = cache / (key + ".json")
    if stamp.exists() and path.exists() and load(stamp)["sha256"] == sha(path):
        return path
    bg = plate(plan, scene)
    blank = bg[TEXT_Y : TEXT_Y + TEXT_H, X : X + A].copy()
    subtitles = [
        (c["first"], c["last"], caption(c["text"], plan["font"]))
        for c in timing["cues"]
    ]
    frames = timing["frames"]
    starts = camera.boundaries(shots, timing)
    moves = camera.windows(shots, starts)

    def frame(i, f):
        span = starts[i + 1] - starts[i]
        elapsed = min(span - 1, f - starts[i])
        source = picture(*images[shots[i]["page"]])
        pose = None
        if i in moves or i + 1 in moves or "end_focus" in shots[i]:
            h, w = source.shape[:2]
            pose = camera.pose(shots, starts, moves, i, starts[i] + elapsed, w, h, A, B)
        return paint(
            source, shots[i], elapsed / max(1, span - 1), elapsed / FPS, pose=pose
        )

    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        pending = Path(tmp) / "panel.mp4"
        cmd = [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "bgr24",
            "-s",
            "1920x1080",
            "-r",
            str(FPS),
            "-i",
            "-",
            "-filter_threads",
            "1",
            "-vf",
            "scale=out_color_matrix=bt709,format=yuv420p",
            "-c:v",
            "libx264",
            "-threads",
            "3",
            "-preset",
            "veryfast",
            "-crf",
            "16",
            "-g",
            "60",
            "-color_primaries",
            "bt709",
            "-colorspace",
            "bt709",
            "-color_trc",
            "bt709",
            "-video_track_timescale",
            "30000",
            pending,
        ]
        with sp.Popen(cmd, stdin=sp.PIPE) as proc:
            i = 0
            for f in range(frames):
                if f == starts[i + 1]:
                    i += 1
                im = frame(i, f)
                blend = (
                    0 if i in moves else min(camera.BLEND, starts[i + 1] - starts[i])
                )
                if i and f - starts[i] < blend and shots[i].get("dissolve", True):
                    a = (f - starts[i]) / blend
                    im = cv.addWeighted(frame(i - 1, f), 1 - a, im, a, 0)
                if first and f < 12:
                    im = cv.convertScaleAbs(im, alpha=f / 12)
                if last and frames - f < 45:
                    im = cv.convertScaleAbs(im, alpha=(frames - f) / 45)
                bg[Y : Y + B, X : X + A] = im
                bg[TEXT_Y : TEXT_Y + TEXT_H, X : X + A] = next(
                    (img for a, b, img in subtitles if a <= f < b), blank
                )
                proc.stdin.write(memoryview(bg))
            proc.stdin.close()
            if proc.wait():
                raise ValueError("Panel encoding failed")
        pending.replace(path)
        save(stamp, dict(sha256=sha(path)))
    return path


def verify_captions(video, timeline, font):
    """Compare every encoded subtitle band with its scheduled glyph mask."""
    count = 0
    worst = 1.0
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-xerror",
        "-i",
        video,
        "-an",
        "-vf",
        f"crop={A}:{TEXT_H}:{X}:{TEXT_Y},extractplanes=y",
        "-pix_fmt",
        "gray",
        "-f",
        "rawvideo",
        "-",
    ]
    with sp.Popen(cmd, stdout=sp.PIPE) as proc:
        for scene in timeline:
            masks = [
                (
                    c["first"],
                    c["last"],
                    cv.cvtColor(caption(c["text"], font), cv.COLOR_BGR2GRAY) > 100,
                )
                for c in scene["cues"]
            ]
            for f in range(scene["frames"]):
                data = proc.stdout.read(A * TEXT_H)
                if len(data) != A * TEXT_H:
                    raise ValueError("Missing encoded frames")
                observed = np.frombuffer(data, "uint8").reshape(TEXT_H, A) > 115
                expected = next((m for a, b, m in masks if a <= f < b), None)
                if expected is None:
                    score = float(not observed.any())
                else:
                    score = float(
                        (observed & expected).sum()
                        / max(1, (observed | expected).sum())
                    )
                if score < 0.85:
                    raise ValueError(f"Caption mismatch on frame {count}")
                worst = min(score, worst)
                count += 1
        if proc.stdout.read(1) or proc.wait():
            raise ValueError("Invalid encoded duration")
    return dict(frames=count, minimum_match=worst)

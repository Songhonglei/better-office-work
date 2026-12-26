"""Same-timeline A/B evidence for illustrated-film revisions. Inputs remain read-only."""

import hashlib
import html
import json
import os
import subprocess as sp
import sys
from fractions import Fraction
from itertools import pairwise
from pathlib import Path
from urllib.parse import quote

import cv2 as cv
import film_layers
import numpy as np
from film_timing import require

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "better-open-montage"))
from lib.illustrated_jitter import register


def metadata(path):
    streams = json.loads(
        sp.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", path])
    )["streams"]
    videos = [s for s in streams if s["codec_type"] == "video"]
    audio = [s for s in streams if s["codec_type"] == "audio"]
    require(len(videos) == 1 and len(audio) <= 1, "Use one picture and at most one audio track")
    v = videos[0]
    fps = Fraction(v["avg_frame_rate"])
    times = sorted(float(x.split(b",")[0]) for x in film_layers.pts(path, "v").splitlines() if x)
    require(
        fps > 0
        and times
        and all(abs(t - n / float(fps)) < 0.0001 for n, t in enumerate(times))
        and abs(float(v["duration"]) - len(times) / float(fps)) < 0.001,
        "Use zero-based CFR. Review VFR or retimed edits separately",
    )
    sound = None
    if audio:
        stream = audio[0]
        require(abs(float(stream.get("start_time", 0))) < 0.001, "Audio offset")
        sound = [int(stream["sample_rate"]), stream["channels"], stream.get("channel_layout")]
    return {
        "size": [v["width"], v["height"]],
        "frames": len(times),
        "fps": float(fps),
        "audio": sound,
        "pixel_format": v["pix_fmt"],
        "display": [
            v.get(k)
            for k in ("color_range", "color_space", "sample_aspect_ratio", "side_data_list")
        ],
    }


def decoded(path):
    lines = sp.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-xerror",
            "-i",
            path,
            "-map",
            "0:v:0",
            "-fps_mode",
            "passthrough",
            "-f",
            "framemd5",
            "-",
        ]
    )
    return [x.split(b",")[-1] for x in lines.splitlines() if not x.startswith(b"#")]


def protected_audio(before, after, meta, allowed, shots=(), evidence=None):
    if not meta["audio"]:
        return True
    rate, channels, _ = meta["audio"]
    edges = [(round(a * rate / meta["fps"]), round(b * rate / meta["fps"])) for a, b in allowed]
    if film_layers.pts(before, "a") != film_layers.pts(after, "a"):
        # Different packet sizes can still represent the same sample clock.
        for path in (before, after):
            times = [float(s.split(b",")[0]) for s in film_layers.pts(path, "a").splitlines() if s]
            if not times or any(y <= x for x, y in pairwise(times)):
                return False

    def audio(path):
        raw = sp.check_output(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-xerror",
                "-i",
                path,
                "-map",
                "0:a:0",
                "-af",
                "aresample=async=1:first_pts=0",
                "-f",
                "f32le",
                "-",
            ]
        )
        return np.frombuffer(raw, "<f4").reshape(-1, channels)

    n = round(meta["frames"] * rate / meta["fps"])
    x, y = audio(before), audio(after)
    if evidence is not None:
        for shot in shots:
            a, b = [round(i * rate / meta["fps"]) for i in shot["frames"]]
            evidence[shot["id"]] = [hashlib.sha256(track[a:b]).hexdigest() for track in (x, y)]
    if min(len(x), len(y)) < n - 1 or max(len(x), len(y)) > n + 2048:
        return False
    last = 0
    for a, b in sorted(edges) + [(n, n)]:
        if not np.array_equal(x[last:a], y[last:a]):
            return False
        last = b
    return True


def box(rect, size):
    require(len(rect) == 4 and all(type(n) is int for n in rect), "Use integer x,y,w,h")
    x, y, w, h = rect
    require(
        min(x, y) >= 0 and min(w, h) >= 8 and x + w <= size[0] and y + h <= size[1],
        "Inspection box outside frame",
    )
    return np.s_[y : y + h, x : x + w]


def thumb(frame):
    return cv.resize(cv.cvtColor(frame, cv.COLOR_BGR2GRAY), (48, 32), interpolation=cv.INTER_AREA)


def motion(prev, current):
    # Fit camera motion from distributed features. Textureless scenes are inconclusive.
    transform = register(prev, current)
    if transform is None:
        return float(cv.absdiff(prev, current).mean()), False
    h, w = prev.shape
    aligned = cv.warpAffine(prev, transform, (w, h), borderMode=cv.BORDER_REPLICATE)
    delta = cv.absdiff(aligned, current)[4:-4, 4:-4]
    return float(delta.mean()), True


def measure(path, span, fps, region, face):
    a, b = span
    cap = cv.VideoCapture(str(path))
    prev = None
    values, details, sample = [], [], {}
    indices = set(np.linspace(a, b - 1, min(9, b - a)).round().astype(int).tolist())
    static = longest = registered = 0
    try:
        if a:
            require(cap.set(cv.CAP_PROP_POS_FRAMES, a), "Seek failed")
        for n in range(a, b):
            ok, frame = cap.read()
            require(ok and round(cap.get(cv.CAP_PROP_POS_FRAMES)) == n + 1, "Frame read failed")
            target = frame[region]
            if n in indices:
                sample[n] = thumb(target)
            if face is not None:
                details.append(
                    float(
                        cv.Laplacian(cv.cvtColor(frame[face], cv.COLOR_BGR2GRAY), cv.CV_32F).var()
                    )
                )
            gray = cv.cvtColor(target, cv.COLOR_BGR2GRAY)
            scale = min(1, 320 / gray.shape[1])
            gray = cv.resize(
                gray,
                (max(16, round(gray.shape[1] * scale)), max(16, round(gray.shape[0] * scale))),
                interpolation=cv.INTER_AREA,
            )
            if prev is not None:
                m, track = motion(prev, gray)
                registered += int(track)
                values.append(m)
                static = static + 1 if m < 1.2 else 0
                longest = max(longest, static)
            prev = gray
    finally:
        cap.release()
    return {
        "motion": round(float(np.mean(values)), 4),
        "static_seconds": round(longest / fps, 4),
        "camera_coverage": round(registered / len(values), 3),
        "detail": round(float(np.median(details)), 3) if details else None,
    }, sample


def source_difference(file, take, samples):
    if take["kind"] == "image":
        im = cv.imread(str(file))
        require(im is not None, "Cannot read generated image")
        refs = [thumb(im)] * len(samples)
    else:
        a, b = take["used_frames"]
        cap = cv.VideoCapture(str(file))
        refs = []
        try:
            require(
                type(a) is int
                and type(b) is int
                and 0 <= a < b <= int(cap.get(cv.CAP_PROP_FRAME_COUNT)),
                "Invalid source video frame range",
            )
            start, end = min(samples), max(samples)
            for frame_id in samples:
                i = a + round((frame_id - start) * (b - a - 1) / (end - start))
                cap.set(cv.CAP_PROP_POS_FRAMES, int(i))
                ok, frame = cap.read()
                require(ok, "Cannot read selected source frame")
                refs.append(thumb(frame))
        finally:
            cap.release()
    return [round(float(cv.absdiff(a, b).mean()), 2) for a, b in zip(refs, samples.values())]


def player(out, paths, report, fps, total, context, verdict, issues):
    """Two native players, A/B audio monitor and bounded context; no network or re-encode."""
    urls = [html.escape(quote(os.path.relpath(p, out))) for p in paths]
    buttons = []
    for item in report:
        a, b = item["frames"]
        start, stop = max(0, a / fps - context), min(total / fps, b / fps + context)
        text = html.escape(f"{item['id']} · {a / fps:.2f}–{b / fps:.2f}s · {item['goal']}")
        source = item["source"]
        methods = ", ".join(source["methods"])
        models = ", ".join(t["model"] for t in source["takes"]) or "无新增模型回执"
        flags = " · ".join(item["blocked"] + item["missing"] + item["alerts"])
        metrics = (
            f"运动 {item['before']['motion']} → {item['after']['motion']}　放大 {item['scale']}×"
        )
        info = html.escape(f"{methods}　{models}　{metrics}　{flags}")
        buttons.append(
            f'<div><button data-a="{start}" data-b="{stop}">{text}</button> <small>{info}</small></div>'
        )
    content = """<!doctype html><html lang=zh-CN><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>镜头对照</title>
<style>body{color:#eee;background:#16191e;font:16px system-ui;margin:3vw}
main{display:flex;gap:1%}section{width:49.5%}video{width:100%;max-height:63vh;background:black}
button{font:inherit;color:inherit;background:#242c36;border:1px solid #708090;padding:9px;margin:5px;border-radius:6px}
button[aria-pressed=true],button:hover{border-color:#fc6;color:#fc6}</style>
<h2>原片与候选片 · __STATUS__</h2><main>
<section>原片<video playsinline preload=metadata src="__LEFT__"></video></section>
<section>候选片<video playsinline preload=metadata muted src="__RIGHT__"></video></section></main>
<p><button id=toggle>播放 / 暂停</button><button id=sound>监听原片</button>
<button id=rate>1×</button><output></output></p><nav>__BUTTONS__</nav>
<script>
const [a,b]=document.querySelectorAll('video'), q=s=>document.querySelector(s);
let start=0, stop=Infinity;
function pause(){a.pause();b.pause()}
async function play(){try{await Promise.all([a.play(),b.play()])}catch(e){pause();q('output').value=String(e)}}
q('#toggle').onclick=()=>{if(!a.paused)return pause();if(a.currentTime>=stop-.02)a.currentTime=start;b.currentTime=a.currentTime;play()};
q('#rate').onclick=()=>{a.playbackRate=b.playbackRate=a.playbackRate===1 ? 0.5 : 1;q('#rate').textContent=a.playbackRate+'×'};
q('#sound').onclick=()=>{a.muted=!a.muted;b.muted=!a.muted;q('#sound').textContent=a.muted?'监听候选片':'监听原片'};
for(const btn of document.querySelectorAll('nav button'))btn.onclick=()=>{
 for(const p of document.querySelectorAll('nav button'))p.setAttribute('aria-pressed',p===btn);
 start=+btn.dataset.a;stop=+btn.dataset.b;pause();a.currentTime=b.currentTime=start;play()};
function sync(){if(!a.paused){if(a.currentTime>=stop)pause();
 if(!b.seeking && Math.abs(a.currentTime-b.currentTime)>.08)b.currentTime=a.currentTime;
 q('output').value=a.currentTime.toFixed(3)+' s'}requestAnimationFrame(sync)}
a.onended=b.onended=pause;sync()</script></html>"""
    (out / "compare.html").write_text(
        content.replace("__STATUS__", html.escape(" · ".join([verdict] + issues)))
        .replace("__LEFT__", urls[0])
        .replace("__RIGHT__", urls[1])
        .replace("__BUTTONS__", "".join(buttons)),
        encoding="utf-8",
    )

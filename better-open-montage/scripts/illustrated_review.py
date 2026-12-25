"""Offline review of a delivered illustrated film, including variable frame rates.
Read-only with respect to the source. All automatic findings are review candidates.
"""

import argparse
import html
import json
import math
import subprocess as sp
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import itertools

from lib.illustrated_audio import sha
from lib.illustrated_detail import check_crops
from lib.illustrated_jitter import background_shift, hard_jumps, register
from lib.illustrated_motion import parse_time


def probe(path):
    doc = json.loads(
        sp.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-threads",
                "6",
                "-select_streams",
                "v:0",
                "-show_chapters",
                "-show_entries",
                "stream=width,height,duration,start_time:frame=best_effort_timestamp_time,duration_time",
                "-of",
                "json",
                path,
            ]
        )
    )
    track = doc["streams"][0]
    pts = np.array([float(r["best_effort_timestamp_time"]) for r in doc["frames"]])
    if not len(pts) or not np.isfinite(pts).all() or np.any(np.diff(pts) <= 0):
        raise ValueError("Expected increasing display times")
    origin = pts[0]
    pts -= origin
    end = float(track.get("duration", 0))
    # Some VFR muxers report decode length, shorter than the final PTS.
    if end <= pts[-1]:
        end = float(pts[-1]) + float(doc["frames"][-1].get("duration_time", 0))
    if not math.isfinite(end) or end <= pts[-1]:
        raise ValueError("Missing or inconsistent video duration")
    return pts, end, track, doc.get("chapters", [])


def at(pts, end, t):
    if not 0 <= t < end:
        raise ValueError(f"Time outside film: {t}")
    return int(np.searchsorted(pts, t + 1e-8, side="right") - 1)


def duration_audit(segments, end):
    """Half-open, final edit times. Unknown takes priority over guessing coverage."""
    if not segments:
        return {"status": "unverified"}
    if not math.isfinite(end) or end <= 0:
        raise ValueError("Invalid media duration")
    kinds = {"generated", "still", "camera", "other"}
    bounds = {0, end}
    for s in segments:
        a, b = s["start"], s["end"]
        if (
            not 0 <= a < b <= end + 0.01
            or a >= end
            or s["kind"] not in kinds
            or not s.get("source")
        ):
            raise ValueError(f"Invalid source span: {s}")
        bounds.update([a, min(b, end)])
    total = dict.fromkeys(sorted(kinds | {"unknown", "mixed"}), 0.0)
    order = sorted(bounds)
    for a, b in itertools.pairwise(order):
        active = {s["kind"] for s in segments if s["start"] <= a and s["end"] >= b}
        key = "mixed" if len(active) > 1 else next(iter(active), "unknown")
        total[key] += b - a
    return {
        "status": "partial" if total["unknown"] + total["mixed"] > 0.002 else "mapped",
        "seconds": total,
        "source_end_adjustment_ms": round(
            1000 * max(0, max(s["end"] for s in segments) - end), 4
        ),
        "generated_lower_bound": min(1.0, total["generated"] / end),
        "generated_upper_bound": min(
            1.0, (total["generated"] + total["unknown"] + total["mixed"]) / end
        ),
    }


def repeats(pts, thumbs, end, period=0.25, window=1.5, cuts=()):
    """Check multi-frame agreement, allowing a one-frame sampling error."""
    times = np.arange(0, end, period)
    count = round(window / period)
    if len(times) < 2 * count:
        return []
    idx = np.maximum(np.searchsorted(pts, times, side="right") - 1, 0)
    x = np.asarray(thumbs, np.float32)[idx]
    x -= x.mean(axis=1, keepdims=True)
    x /= np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1)
    # Avoid a full film-by-film matrix. Within the same shot, require a
    # substantial intervening change before treating a return as a loop.
    n = len(x) - count + 1
    cut_ids = np.searchsorted(sorted(cuts), idx, side="right")
    out = []
    for k in range(0, n, 128):
        stop = min(k + 128, n)
        sim = x[k : stop + count - 1] @ x.T
        score = sum(sim[i : i + stop - k, i : i + n] for i in range(count)) / count
        for row, j in zip(*np.where(np.triu(score, k + count + 1) > 0.984)):
            i = row + k
            if sim[row, i + count - 1] > 0.997 or x[j] @ x[j + count - 1] > 0.997:
                continue
            if cut_ids[i] == cut_ids[j] and sim[row, i:j].min() > 0.94:
                continue
            if any(
                abs(i - a) < count and abs(j - b) < count
                for a, b, _ in reversed(out)
                if a >= i - count
            ):
                continue
            out.append((i, j, round(float(score[row, j]), 4)))
    return [
        {"first": float(times[i]), "second": float(times[j]), "similarity": v}
        for i, j, v in out
    ]


def region_check(prev, frame, box):
    x, y, w, h = box
    crop = frame[y : y + h, x : x + w]
    sharp = float(cv2.Laplacian(crop, cv2.CV_32F).var())
    if prev is None:
        return sharp, None
    # Compare subject motion with an affine model of the surrounding background.
    mask = np.zeros_like(frame)
    mask[y : y + h, x : x + w] = 255

    def features(m):
        return cv2.goodFeaturesToTrack(prev, 60, 0.01, 4, mask=m)

    inside = features(mask)
    outside = features(255 - mask)
    if inside is None or outside is None or min(len(inside), len(outside)) < 6:
        return sharp, None
    points = np.vstack([inside, outside])
    moved, valid, err = cv2.calcOpticalFlowPyrLK(
        prev, frame, points, None, winSize=(13, 13), maxLevel=2
    )
    keep = (valid.ravel() == 1) & (err.ravel() < 18)
    foreground = np.arange(len(points)) < len(inside)
    fg = foreground & keep
    bg = (~foreground) & keep
    if min(fg.sum(), bg.sum()) < 6:
        return sharp, None
    affine, inliers = cv2.estimateAffinePartial2D(
        points[bg], moved[bg], ransacReprojThreshold=1.5
    )
    if affine is None or inliers.sum() < 6:
        return sharp, None
    dist = np.linalg.norm(cv2.transform(points[fg], affine) - moved[fg], axis=2)
    return sharp, float(np.median(dist))


def runs(mask, ends, minimum):
    edges = np.diff(np.r_[0, mask, 0].astype(int))
    return [
        [float(ends[i]), float(ends[j])]
        for i, j in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1))
        if ends[j] - ends[i] >= minimum
    ]


def scan(path, pts, end, rect, regions, cuts):
    x, y, w, h = rect
    width = 360
    height = max(32, round(width * h / w))
    size = width * height
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-noautorotate",
        "-i",
        path,
        "-map",
        "0:v:0",
        "-vf",
        f"crop={w}:{h}:{x}:{y}:exact=1,scale={width}:{height}:flags=area",
        "-fps_mode",
        "passthrough",
        "-pix_fmt",
        "gray",
        "-f",
        "rawvideo",
        "-",
    ]
    delta = []
    thumbs = []
    matrices = []
    anchors = {}
    measurements = []
    for r in regions:
        u, v, a, b = r["box"]
        if not (
            0 <= u < u + a <= 1
            and 0 <= v < v + b <= 1
            and 0 <= r["start"] < r["end"] <= end + 0.002
        ):
            raise ValueError("Invalid normalized review region or time")
        box = [round(t * s) for t, s in zip(r["box"], [width, height, width, height])]
        if min(box[2:]) < 8:
            raise ValueError("Review box too small")
        measurements.append((r, box, [], []))
    prev = None
    with sp.Popen(cmd, stdout=sp.PIPE) as p:
        try:
            for i, t in enumerate(pts):
                frame = np.frombuffer(p.stdout.read(size), np.uint8).reshape(
                    height, width
                )
                if prev is not None:
                    delta.append(float(cv2.absdiff(prev, frame).mean()))
                    # Declared cuts can include a jump within the very same take.
                    matrices.append(register(prev, frame))
                thumbs.append(
                    cv2.resize(frame, (24, 16), interpolation=cv2.INTER_AREA).flatten()
                )
                for k, (r, box, vals, shifts) in enumerate(measurements):
                    if r["start"] <= t < r["end"]:
                        if r.get("static_background"):
                            if k not in anchors or i in cuts:
                                anchors[k] = frame
                            else:
                                shift = background_shift(anchors[k], frame, box)
                                shifts.append((float(t), shift))
                        vals.append(
                            (
                                float(t),
                                *region_check(
                                    prev if vals and i not in cuts else None, frame, box
                                ),
                            )
                        )
                prev = frame
            if p.stdout.read(1) or p.wait():
                raise ValueError("ffprobe/decoder frame mismatch")
        except BaseException:
            p.kill()
            raise
    boxes = []
    for r, box, vals, shifts in measurements:
        scores = [v for _, v, _ in vals]
        baseline = float(np.median(scores)) if scores else 0
        boxes.append(
            dict(
                **{k: r[k] for k in ("name", "box", "start", "end")},
                samples=len(vals),
                tracked=sum(v is not None for _, _, v in vals),
                blur=[t for t, v, _ in vals if v < baseline * 0.45],
                drift=[t for t, _, v in vals if v is not None and v > 2.5],
                review="manual",
            )
        )
        if r.get("static_background"):
            valid = [(t, d) for t, d in shifts if d is not None]
            boxes[-1]["background"] = {
                "review_width": width,
                "tracked": len(valid),
                "pairs": len(shifts),
                "review": "manual"
                if valid and len(valid) >= len(shifts) / 2
                else "unverified",
                "p95_px": float(np.percentile([d for _, d in valid], 95))
                if valid
                else None,
                "candidates": [t for t, d in valid if d > 0.75],
            }
    delta = np.array(delta)
    low = delta < 0.26
    for n in cuts:
        if 0 < n < len(pts):
            low[n - 1] = False
    jumps = [
        {"frame": int(i + 1), "time": float(pts[i + 1]), "declared_cut": i + 1 in cuts}
        for i in np.flatnonzero(delta > 5)
        if delta[i] > 4 * np.median(delta[max(0, i - 6) : i + 7])
    ]
    return {
        "low_motion": runs(low, pts, 0.85),
        "jump_candidates": jumps,
        "hard_jitter": hard_jumps(matrices, pts, cuts, width, height),
        "similar_windows": repeats(pts, thumbs, end, cuts=cuts),
        "regions": boxes,
    }


def event_rows(events, pts, end):
    result = []
    for event in events:
        times = [event[k] for k in ("before", "contact", "after")]
        if not times[0] <= times[1] <= times[2]:
            raise ValueError("Event times out of order")
        frames = [at(pts, end, v) for v in times]
        row = {
            "name": event["name"],
            "frames": frames,
            "times": [float(pts[n]) for n in frames],
            "status": "pending",
            "expected": event.get("expected", ""),
        }
        if "sound" in event:
            at(pts, end, event["sound"])
            row["sound_offset_ms"] = round((event["sound"] - row["times"][1]) * 1000)
            row["sound_source"] = "provided cue, not waveform detection"
        result.append(row)
    return result


def evidence(path, out, rows, rect):
    # Extract exact frame numbers in a single pass, independent of frame rate.
    frames = sorted({n for row in rows for n in row["frames"]})
    if not frames:
        return
    x, y, w, h = rect

    # FFmpeg limits expression depth. Balance large sets of evidence frames.
    def select(lo, hi):
        if hi - lo == 1:
            return f"eq(n\\,{frames[lo]})"
        mid = (lo + hi) // 2
        return f"({select(lo, mid)}+{select(mid, hi)})"

    expr = select(0, len(frames))
    sp.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-noautorotate",
            "-i",
            path,
            "-map",
            "0:v:0",
            "-vf",
            f"select={expr},crop={w}:{h}:{x}:{y}:exact=1,scale='min(900,iw)':-2:flags=lanczos",
            "-fps_mode",
            "passthrough",
            "-q:v",
            "2",
            "-start_number",
            "0",
            out / "frame-%05d.jpg",
        ],
        check=True,
    )
    if not (out / f"frame-{len(frames) - 1:05d}.jpg").exists():
        raise ValueError("Review extraction incomplete")
    links = {n: f"frame-{i:05d}.jpg" for i, n in enumerate(frames)}
    for row in rows:
        row["images"] = [links[n] for n in row["frames"]]


def html_report(report):
    doc = [
        '<!doctype html><html lang="zh"><meta charset="utf-8"><title>成片复核</title>',
        "<style>body{margin:4%;background:#fcfaf4;color:#352e27;font:16px/1.7 system-ui}img{width:100%}section{display:flex;gap:6px}div{flex:1}h2{margin-top:2em}</style>",
        "<h1>成片复核 · " + html.escape(report["file"]) + "</h1>",
        "<p>按动作前、接触、结果依次查看。时间为当前成片显示秒数，帧号从零开始。自动检测只提供线索。</p>",
    ]
    status = report.get("dialogue_status", "pending")
    if status == "pending":
        doc.append("<p>口型待核对。本次只检查画面，不能作为对白验收。</p>")
    else:
        doc.append(f'<p>口型检查 {html.escape(status)} · <a href="dialogue-review.json">逐段开口和收口偏差</a> · 仍需带声复看。</p>')
    for label, key in [
        ("近静止区间", "low_motion"),
        ("同景硬抖动（含已标切点）", "hard_jitter"),
        ("跳变候选", "jump_candidates"),
        ("相似片段", "similar_windows"),
        ("局部稳定性", "regions"),
        ("素材覆盖", "coverage"),
        ("人物和参照物", "geometry"),
    ]:
        doc.append(
            f'<details><summary>{label}</summary><pre style="white-space:pre-wrap">'
            + html.escape(json.dumps(report[key], ensure_ascii=False, indent=2))
            + "</pre></details>"
        )
    for face in report.get("face_crops", []):
        title = html.escape(face["name"])
        flags = html.escape(", ".join(face["flags"]) or "人工复看")
        doc.append(f'<h3>{title} · {face["start"]:.3f}s · {face["scale"]:.2f}× · {flags}</h3>')
        for file in face["previews"]:
            doc.append(f'<a href="{file}"><img style="width:auto;max-width:100%" src="{file}"></a>')
    for row in report["events"]:
        doc.append(
            "<h2>" + html.escape(row["name"]) + "</h2>" + html.escape(row["expected"])
        )
        if "sound_offset_ms" in row:
            doc.append(
                f"<p>标记音效相对接触帧 {row['sound_offset_ms']:+d} 毫秒，需听审。</p>"
            )
        doc.append("<section>")
        for n, t, src in zip(row["frames"], row["times"], row["images"]):
            doc.append(
                f'<div><a href="{src}"><img loading="lazy" src="{src}"></a>{t:.3f} 秒 · 帧 {n}</div>'
            )
        doc.append("</section>")
    return "\n".join(doc) + "</html>"


def geometry(samples, pts, end):
    """Ratios of hand-marked vertical spans, valid only at matched depth."""
    result = []
    for mark in samples:
        head, foot = mark["subject"]
        top, base = mark["reference"]
        if not (0 <= head < foot <= 1 and 0 <= top < base <= 1):
            raise ValueError("Geometry spans must be normalized top to bottom")
        ratio = (foot - head) / (base - top)
        bounds = mark.get("ratio_range")
        if bounds is not None and not 0 < bounds[0] <= bounds[1]:
            raise ValueError("Invalid ratio range")
        result.append(
            {
                "name": mark["name"],
                "frame": at(pts, end, mark["time"]),
                "height_ratio": ratio,
                "ground_offset": (foot - base) / (base - top),
                "within_supplied_range": None
                if bounds is None
                else bounds[0] <= ratio <= bounds[1],
            }
        )
    return result


def dialogue_review(path, cfg, pts, voice, manifest):
    from scripts.verify_dialogue_rhythm import verify

    if voice is None or manifest is None:
        raise ValueError("Delivery requires --voice and --manifest for dialogue review")
    report = verify(path, voice, manifest, delivery=True)
    if (
        len(pts) != report["frames"]
        or np.max(np.abs(pts * report["fps"] - np.arange(len(pts)))) > 0.05
    ):
        raise ValueError(
            "Variable frame timing: provide a verified CFR edition for lip review"
        )
    if (
        cfg.get("dry_sha256", report["inputs"]["voice"]["sha256"])
        != report["inputs"]["voice"]["sha256"]
    ):
        raise ValueError("Wrong voice stem for this edition")
    # Compare with the render's independent take list, allowing visibility cuts.
    for take in cfg.get("dialogue_takes", []):
        a, b = take["start"], take["end"]
        matches = [c for c in report["cues"] if c["start"] < b and c["end"] > a]
        if (
            not matches
            or any(c["role"] != take["role"] for c in matches)
            or any(
                c["kind"] == "narration" and take["role"] not in ("N", "旁白")
                for c in matches
            )
        ):
            raise ValueError(f"Missing or reassigned voice take at frame {a}")
    return report


def review(path, out, cfg, times=(), *, delivery=False, voice=None, manifest=None):
    pts, end, stream, chapters = probe(path)
    fingerprint = sha(path)
    if cfg.get("video_sha256", fingerprint) != fingerprint:
        raise ValueError("Stale review configuration: video changed")
    dialogue = None
    if delivery:
        dialogue = dialogue_review(path, cfg, pts, voice, manifest)
        if dialogue["inputs"]["video"]["sha256"] != fingerprint:
            raise ValueError("Video changed during dialogue review")
    width, height = stream["width"], stream["height"]
    rect = cfg.get("panel", [0, 0, width, height])
    x, y, w, h = rect
    if not all(type(v) is int for v in rect) or not (
        0 <= x < x + w <= width and 0 <= y < y + h <= height
    ):
        raise ValueError("Invalid panel in encoded pixels")
    cuts = {int(pts.searchsorted(t - 0.00001)) for t in cfg.get("cuts", [])}
    cuts.update(
        int(pts.searchsorted(float(c["start_time"]) - 0.00001)) for c in chapters
    )
    events = list(cfg.get("events", []))
    for shot in cfg.get("shots", []):
        a, b = shot["start_frame"], shot["end_exclusive"]
        if not 0 <= a < b <= len(pts):
            raise ValueError("Stale shot bounds")
        cuts.add(a)
        rules = shot.get("checks") or {}
        events.append(
            {
                "name": f"场 {shot['scene']} · 镜 {shot['shot']} · 页 {shot['page']}",
                "before": float(pts[a]),
                "contact": float(pts[(a + b - 1) // 2]),
                "after": float(pts[b - 1]),
                "expected": " / ".join(rules.values())
                or "未提供规则，需补看原稿和动作。",
            }
        )
    for spec in times:
        t = parse_time(spec)
        i = at(pts, end, t)
        events.append(
            {
                "name": spec,
                "before": float(pts[max(0, i - 3)]),
                "contact": t,
                "after": float(pts[min(len(pts) - 1, i + 3)]),
            }
        )
    events.append(
        {
            "name": "片尾收势",
            "before": max(0, end - 5),
            "contact": max(0, end - 1),
            "after": float(pts[-1]),
            "expected": "对照末字，确认嘴形、视线、手势和定格帧。",
        }
    )
    rows = event_rows(events, pts, end)
    coverage = duration_audit(cfg.get("segments"), end)
    out.mkdir(parents=True, exist_ok=False)
    if dialogue:
        (out / "dialogue-review.json").write_text(
            json.dumps(dialogue, ensure_ascii=False, indent=2, allow_nan=False)
        )
    report = dict(
        dialogue_status=dialogue["status"] if dialogue else "pending",
        file=path.name,
        video_sha256=fingerprint,
        frames=len(pts),
        duration=end,
        panel=rect,
        events=rows,
        coverage=coverage,
        face_crops=check_crops(path, pts, rect, cfg.get("face_crops", []), out),
        geometry=geometry(cfg.get("geometry", []), pts, end),
        visual_review="pending",
        audio_review="pending",
        **scan(path, pts, end, rect, cfg.get("regions", []), cuts),
    )
    # Cap extra thumbnails only. Keep all numeric findings in review.json.
    for item in report["hard_jitter"]["candidates"][:24]:
        i = item["frame"]
        rows.extend(
            event_rows(
                [
                    {
                        "name": "硬抖动复核"
                        + (" · 已标切点" if item["declared_cut"] else ""),
                        "before": pts[i - 1],
                        "contact": pts[i],
                        "after": pts[min(i + 1, len(pts) - 1)],
                        "expected": "核对是否为有意换景。看背景、主体与画幅是否同时突移。",
                    }
                ],
                pts,
                end,
            )
        )
    evidence(path, out, rows, rect)
    if sha(path) != fingerprint:
        raise ValueError("Video changed during review")
    (out / "review.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    )
    (out / "index.html").write_text(html_report(report))
    print(out / "index.html")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--time", action="append", default=[])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--delivery",
        action="store_true",
        help="Run strict dialogue checks with the visual review",
    )
    mode.add_argument(
        "--draft",
        action="store_true",
        help="Visual diagnostics only, leaves dialogue pending",
    )
    parser.add_argument("--voice", type=Path)
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args()
    try:
        cfg = json.loads(args.config.read_text()) if args.config else {}
        if args.draft and (args.voice or args.manifest):
            parser.error("--draft cannot ignore supplied dialogue inputs")
        delivery = not args.draft and bool(
            args.delivery or args.voice or args.manifest or cfg.get("dialogue_required")
        )
        report = review(
            args.video,
            args.out,
            cfg,
            args.time,
            delivery=delivery,
            voice=args.voice,
            manifest=args.manifest,
        )
        print("dialogue", report["dialogue_status"])
        if report["dialogue_status"] == "review":
            raise SystemExit(1)
    except (ValueError, KeyError, OSError, sp.CalledProcessError) as exc:
        parser.error(str(exc))

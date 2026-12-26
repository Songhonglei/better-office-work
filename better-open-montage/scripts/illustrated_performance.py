#!/usr/bin/env python3
"""Offline, one continuous illustrated shot. Track, optionally enhance, articulate, remeasure."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

import cv2 as cv
import numpy as np

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib import illustrated_faces as faces, illustrated_lips as lips
from lib.illustrated_audio import load, save, sha
from scripts.verify_dialogue_rhythm import verify
from scripts.verify_media_sync import decode_audio, probe_video


def read_clip(path, span):
    cap = cv.VideoCapture(str(path))
    frames = []
    try:
        n = round(cap.get(cv.CAP_PROP_FRAME_COUNT))
        a, b = span if span is not None else (0, n)
        if type(a) != int or type(b) != int or not 0 <= a < b <= n or b - a < 2:
            raise ValueError("Invalid half-open native frame range")
        if a:
            cap.set(cv.CAP_PROP_POS_FRAMES, a)
        for i in range(a, b):
            ok, frame = cap.read()
            if not ok:
                raise ValueError(f"Cannot read source frame {i}")
            frames.append(frame)
    finally:
        cap.release()
    return frames, (a, b)


def contact(path, frames, poses):
    rows = []
    for role, track in poses.items():
        cells = []
        for n in np.linspace(0, len(track) - 1, min(len(track), 8)).round().astype(int):
            x, y, w, s, g, d = track[n]
            side = max(26, round(w * 3.6))
            crop = cv.getRectSubPix(
                frames[n], (side, side), (float(x), float(y - 0.21 * side))
            )
            im = cv.resize(crop, (176, 176), interpolation=cv.INTER_CUBIC)
            for sign in (-1, 1):
                cv.circle(
                    im,
                    (
                        round(88 + sign * 88 * w / side),
                        round(0.71 * 176 + sign * s * 88 * w / side),
                    ),
                    2,
                    (0, 248, 240),
                    -1,
                )
            cv.putText(
                im,
                str(n),
                (6, 17),
                cv.FONT_HERSHEY_SIMPLEX,
                0.5,
                (0, 248, 240),
                1,
                cv.LINE_AA,
            )
            cells.append(im)
        rows.append(np.hstack(cells))
    if not cv.imwrite(str(path), np.vstack(rows)):
        raise OSError("Unable to save tracking proof")


def encode(out, voice, images, poses, drive, specs, output_size):
    width, height = output_size
    fps = drive["fps"]
    speakers = {cue["role"] for cue in drive["cues"] if cue["kind"] == "visible"}
    refs = {role: [] for role in poses}
    rounded = {
        role: lips.rounding(drive["cues"], role, len(values), fps)
        for role, values in poses.items()
    }
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        "-n",
        "-f",
        "rawvideo",
        "-pixel_format",
        "bgr24",
        "-video_size",
        f"{width}x{height}",
        "-r",
        str(fps),
        "-i",
        "-",
        "-i",
        str(voice),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-filter_threads",
        "2",
        "-vf",
        "scale=out_color_matrix=bt709,format=yuv420p",
        "-colorspace",
        "bt709",
        "-color_trc",
        "bt709",
        "-color_primaries",
        "bt709",
        "-c:v",
        "libx264",
        "-crf",
        "14",
        "-threads",
        "4",
        "-preset",
        "veryfast",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(out),
    ]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as process:
        for n, (img, _, _) in enumerate(images):
            for role, track in poses.items():
                ref = lips.apply_lips(
                    img,
                    track[n],
                    drive["tracks"][role][n],
                    actor=role in speakers,
                    warm=specs[role].get("warm", False),
                    roundness=rounded[role][n],
                )
                refs[role].append(ref)
            process.stdin.write(memoryview(img))
    if process.returncode:
        raise ValueError("Encoding failed")
    return refs, speakers


def render(
    plan,
    out,
    *,
    track_only=False,
    weights=None,
    torch_python=sys.executable,
    device="cpu",
):
    start = perf_counter()
    plan, out = Path(plan).resolve(), Path(out).resolve()
    if weights:
        weights = Path(weights).resolve(strict=True)
    cfg = load(plan)
    source = plan.parent / cfg["video"]
    size = tuple(cfg["anchor_size"])
    specs = {row["role"]: row for row in cfg["faces"]}
    if (
        not specs
        or len(specs) != len(cfg["faces"])
        or any(not isinstance(r, str) or not r.strip() for r in specs)
    ):
        raise ValueError("Supply one unique annotation per visible role")
    if len(size) != 2 or any(type(x) != int or x <= 0 for x in size):
        raise ValueError("Invalid anchor_size")
    out.mkdir(parents=True, exist_ok=False)
    save(
        out / "settings.json",
        dict(
            cfg,
            video=str(source),
            **({"voice": str(plan.parent / cfg["voice"])} if "voice" in cfg else {}),
        ),
    )
    frames, span = read_clip(source, cfg.get("source_frames"))
    native = frames[0].shape[1::-1]
    gray = [cv.cvtColor(f, cv.COLOR_BGR2GRAY) for f in frames]
    tracks = {}
    low = {}
    for role, face in specs.items():
        tracks[role], low[role] = faces.track(gray, face, size)
    contact(out / "tracking.jpg", frames, tracks)
    save(
        out / "tracking.json",
        dict(
            video_sha256=sha(source),
            native_size=native,
            source_frames=span,
            low_support=low,
            poses={k: v.tolist() for k, v in tracks.items()},
        ),
    )
    track_end = perf_counter()
    if track_only:
        return {"status": "tracking_only", "low_support": low}
    voice = plan.parent / cfg["voice"]
    samples = decode_audio(voice)
    output_size = tuple(cfg.get("output_size", native))
    if (
        len(output_size) != 2
        or any(type(x) != int or x < 16 or x % 2 for x in output_size)
        or output_size[0] * native[1] != output_size[1] * native[0]
    ):
        raise ValueError("Use even output dimensions matching the source aspect ratio")
    fps = cfg.get("fps", 30)
    if type(fps) != int or not 12 <= fps <= 120:
        raise ValueError("Use integer fps from 12 through 120")
    if not cfg.get("cues"):
        raise ValueError("Supply dry-voice cues in output frame units")
    count = round(len(samples) * fps / lips.RATE)
    if count < 2:
        raise ValueError("Voice too short")
    positions = np.linspace(0, len(frames) - 1, count)
    poses = {}
    for role, track in tracks.items():
        values = np.stack(
            [np.interp(positions, np.arange(len(track)), col) for col in track.T],
            axis=1,
        )
        poses[role] = np.stack(
            [faces.remap_pose(p, native, output_size) for p in values]
        )
    drive, preflight = lips.drive(cfg["cues"], poses, samples, fps, count)
    save(out / "drive.json", drive)
    save(out / "preflight.json", preflight)
    if preflight["status"] == "review":
        raise ValueError(
            "Check voice cues and expression in preflight.json before rendering"
        )
    video = out / "shot.mp4"
    with TemporaryDirectory(dir=out) as work:
        detail = []
        for i, (role, face) in enumerate(specs.items()):
            strength = face.get("detail", 1 if weights else 0)
            if type(strength) not in (int, float) or not 0 <= strength <= 1:
                raise ValueError("Invalid detail strength")
            if not strength:
                continue
            if not weights:
                raise ValueError("Detail requires local --weights")
            folder = Path(work) / str(i)
            folder.mkdir()
            detail.append(
                (
                    faces.FaceDetail(
                        frames, tracks[role], folder, weights, torch_python, device
                    ),
                    strength,
                )
            )
        enhanced = perf_counter()
        images = faces.retime(frames, gray, output_size, count, detail)
        refs, speakers = encode(video, voice, images, poses, drive, specs, output_size)
        del detail, images
    encoded = perf_counter()
    measured, errors, listeners = lips.measure(
        video, drive["cues"], refs, speakers, fps, count, poses
    )
    save(out / "mouth-tracks.json", measured)
    save(out / "fit-errors.json", errors)
    report = verify(video, voice, out / "mouth-tracks.json", delivery=True)
    save(out / "dialogue-review.json", report)
    save(out / "poses.json", {k: v.tolist() for k, v in poses.items()})
    seconds, src_fps = probe_video(source)
    result = dict(
        status="review"
        if any(low.values()) or any(x["review"] for x in listeners.values())
        else report["status"],
        listeners=listeners,
        visual_review_required=True,
        low_support=low,
        source_seconds=seconds,
        source_fps=src_fps,
        used_source_seconds=(span[1] - span[0]) / src_fps,
        playback_rate=(span[1] - span[0]) * fps / (src_fps * count),
        source_frames=span,
        native_size=native,
        output_size=output_size,
        fps=fps,
        frames=count,
        voice_sha256=sha(voice),
        video_sha256=sha(video),
        detail_weights_sha256=sha(weights) if weights else None,
        device=device if weights else None,
        seconds=dict(
            track=track_end - start,
            prepare_and_restore=enhanced - track_end,
            interpolate_lips_encode=encoded - enhanced,
            review=perf_counter() - encoded,
        ),
    )
    save(out / "result.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--track-only", action="store_true")
    parser.add_argument("--weights", type=Path)
    parser.add_argument("--torch-python", default=sys.executable)
    parser.add_argument(
        "--device", choices=["cpu", "mps", "cuda", "auto"], default="cpu"
    )
    cv.setNumThreads(3)
    try:
        result = render(**vars(parser.parse_args()))
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        subprocess.SubprocessError,
        cv.error,
    ) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False))
    return int(result["status"] == "review" or any(result["low_support"].values()))


if __name__ == "__main__":
    sys.exit(main())

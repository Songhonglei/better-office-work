"""Check title timing and perceptual repeats in a compiled edit."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import subprocess

import numpy as np
from PIL import Image, ImageOps

from lib.documentary_assets import preview_image, project_path, video_fit_filter
from lib.documentary_sharpness import check_sharpness


MIN_TITLE_SECONDS = 3
SAMPLE_FPS = 5
MIN_MATCH_SAMPLES = 4
GRID = (24, 14)


def _title_check(timeline):
    report = {"status": "unverified", "min_full_seconds": MIN_TITLE_SECONDS, "titles": [], "issues": []}
    if "title_cues" not in timeline:
        report["note"] = "Declare title_cues to verify titles, including titles baked into footage"
        return report
    fps = timeline["fps"]
    cues = timeline["title_cues"]
    if not isinstance(cues, list):
        report["issues"].append("title_cues must be a list")
        return dict(report, status="fail")
    seen = set()
    for index, cue in enumerate(cues, 1):
        ident = cue.get("id") if isinstance(cue, dict) else None
        if not isinstance(ident, str) or not ident.strip() or ident in seen:
            report["issues"].append(f"Title {index}: a unique title ID is required")
            continue
        seen.add(ident)
        first, fade, end = (cue.get(key) for key in ("first_frame", "fade_from_frame", "end_frame"))
        if (any(type(value) is not int for value in (first, fade, end))
                or not 0 <= first <= fade <= end <= timeline["duration_frames"] or first == end):
            report["issues"].append(f"Title {ident}: invalid first, fade or end frame")
            continue
        holds = fade - first
        status = "pass" if holds >= MIN_TITLE_SECONDS * fps else "fail"
        timecode = _timecode(first / fps)
        report["titles"].append({"id": ident, "text": cue.get("text"), "timecode": timecode,
                                 "first_frame": first, "fade_from_frame": fade, "end_frame": end,
                                 "full_frames": holds, "full_seconds": round(holds / fps, 3), "status": status})
        if status == "fail":
            report["issues"].append(f"Title {ident} at {timecode}: held {holds / fps:.3f}s before fading; "
                                    f"minimum is {MIN_TITLE_SECONDS}s")
    return dict(report, status="fail" if report["issues"] else "pass")


def _timecode(seconds):
    minutes, milliseconds = divmod(round(seconds * 1000), 60000)
    return f"{minutes:02d}:{milliseconds / 1000:06.3f}"


def _proxy_size(target):
    scale = 160 / max(target)
    return tuple(max(2, round(edge * scale / 2) * 2) for edge in target)


def _sample_frames(path, shot, target, seconds, count):
    # Exclude the corners used for location cards and the lower subtitle band.
    width, height = _proxy_size(target)
    box = (round(width * .08), round(height * .22), round(width * .92), round(height * .80))
    left, top, right, bottom = box
    if shot["still"]:
        with Image.open(path) as image:
            proxy = preview_image(ImageOps.exif_transpose(image).convert("RGB"), (width, height), shot["crop"])
        rgb = np.asarray(proxy.resize(GRID, Image.Resampling.BOX, box=box))
        return np.broadcast_to(rgb, (count, *rgb.shape))

    fit = video_fit_filter(width, height, shot["crop"])
    hold = f",tpad=stop_mode=clone:stop_duration={seconds:.9f}" if shot["hold_last_frame"] else ""
    filters = (f"setpts=PTS-STARTPTS{hold},trim=duration={seconds:.9f},fps={SAMPLE_FPS}:start_time=0,"
               f"{fit}format=rgb24,crop={right-left}:{bottom-top}:{left}:{top},"
               f"scale={GRID[0]}:{GRID[1]}:flags=area")
    result = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-filter_threads", "1", "-threads", "2",
                             "-ss", str(shot["source_in_ms"] / 1000), "-i", str(path), "-map", "0:v:0",
                             "-vf", filters, "-frames:v", str(count), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                            capture_output=True, check=True, timeout=120)
    return np.frombuffer(result.stdout, dtype=np.uint8).reshape(-1, GRID[1], GRID[0], 3)


def _signature(rgb):
    colors = rgb.mean(axis=(1, 2), dtype=np.float32)
    gray = (rgb @ np.array([.299, .587, .114], dtype=np.float32)).reshape(len(rgb), -1)
    gray -= gray.mean(axis=1, keepdims=True)
    norms = np.linalg.norm(gray, axis=1, keepdims=True)
    # A fade to black or flat card has too little information for a match.
    gray /= np.maximum(norms, 8 * np.sqrt(gray.shape[1]))
    return gray, colors


def _longest_run(matches):
    prior = np.zeros_like(matches)
    prior[1:, 1:] = matches[:-1, :-1]
    best = (0, 0, 0)
    for first, second in np.argwhere(matches & ~prior):
        length = 1
        while (first + length < matches.shape[0] and second + length < matches.shape[1]
               and matches[first + length, second + length]):
            length += 1
        if length > best[2]:
            best = (int(first), int(second), length)
    return best


def _match_interval(shot, offset, count, fps):
    start = shot["at_frame"] / fps + offset / SAMPLE_FPS
    end = min(shot["end_frame"] / fps, start + count / SAMPLE_FPS)
    return {"shot_id": shot["id"], "source": shot["source"], "start_seconds": round(start, 3),
            "end_seconds": round(end, 3), "start_timecode": _timecode(start), "end_timecode": _timecode(end)}


def _repeat_check(project, timeline):
    fps = timeline["fps"]
    target = timeline["width"], timeline["height"]
    skipped = []
    shots = []
    for shot in timeline["shots"]:
        frames = shot["end_frame"] - shot["at_frame"]
        count = frames * SAMPLE_FPS // fps
        if count < MIN_MATCH_SAMPLES:
            skipped.append(shot["id"])
        else:
            shots.append((shot, frames / fps, count))

    def sample(entry):
        shot, seconds, count = entry
        try:
            frames = _sample_frames(project_path(project, shot["source"]), shot, target, seconds, count)
            if len(frames) < MIN_MATCH_SAMPLES or len(frames) < count - 1:
                return None, f"Only {len(frames)} of {count} expected samples could be decoded"
            return _signature(frames), None
        except subprocess.CalledProcessError as exc:
            return None, exc.stderr.decode(errors="replace").strip()[-400:] or str(exc)
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            return None, str(exc)

    with ThreadPoolExecutor(max_workers=4) as pool:
        samples = list(pool.map(sample, shots))

    findings, errors = [], []
    available = []
    for (shot, _, _), (signature, error) in zip(shots, samples):
        if error:
            errors.append({"shot_id": shot["id"], "error": error})
        else:
            available.append((shot, *signature))

    for i, (shot, gray, color) in enumerate(available):
        for other, other_gray, other_color in available[i + 1:]:
            # Match the same moving sequence at any trim offset. Use both luminance
            # structure and approximate color to reject unrelated similar layouts.
            matches = gray @ other_gray.T >= .97
            if np.count_nonzero(matches) < MIN_MATCH_SAMPLES:
                continue
            matches &= np.max(np.abs(color[:, None] - other_color), axis=2) <= 25
            first, second, length = _longest_run(matches)
            if length >= MIN_MATCH_SAMPLES:
                findings.append({"first": _match_interval(shot, first, length, fps),
                                 "second": _match_interval(other, second, length, fps),
                                 "matched_samples": length})
    status = "incomplete" if errors else "review" if findings else "pass"
    return {"status": status, "sample_fps": SAMPLE_FPS, "min_match_seconds": MIN_MATCH_SAMPLES / SAMPLE_FPS,
            "sampled_shots": len(available), "skipped_short_shots": skipped, "errors": errors, "findings": findings}


def check_edit(project, timeline, *, sharpness_evidence=None):
    titles = _title_check(timeline)
    locks = [{"shot_id": shot["id"], **entry, "first_frame": shot["at_frame"] + entry["first_frame"],
              "end_frame": shot["at_frame"] + entry["end_frame"]}
             for shot in timeline["shots"] for entry in shot.get("action_locks", [])]
    return {"status": "fail" if titles["issues"] else "pass", "titles": titles,
            "action_locks": {"status": "declared" if locks else "not_declared", "ranges": locks},
            "picture_repeats": _repeat_check(project, timeline),
            "local_sharpness": check_sharpness(project, timeline, sharpness_evidence)}

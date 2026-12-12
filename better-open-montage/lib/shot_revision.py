"""Stage a frame-bounded replacement and verify picture continuity in locked ranges."""
from __future__ import annotations

import numpy as np

from lib.documentary_assets import project_path
from lib.documentary_sharpness import file_sha, pixel_box, timeline_key
from lib.frame_timeline import _count_matches, _stream, probe, shot_picture_input
from scripts.narration_revision import read


def application_scope(shot, timeline, first, end, *, context=0):
    if (any(type(value) is not int for value in (first, end))
            or not shot["at_frame"] <= first < end <= shot["end_frame"]):
        raise ValueError("The application range must be entirely inside the selected shot")
    return {"shot_id": shot["id"], "shot_first_frame": shot["at_frame"], "shot_end_frame": shot["end_frame"],
            "first_frame": first, "end_frame": end,
            "preview_first_frame": max(shot["at_frame"], first - context),
            "preview_end_frame": min(shot["end_frame"], end + context),
            "picture_profile": {key: timeline[key] for key in ("width", "height", "fps")},
            "action_locks_sha256": timeline_key(shot.get("action_locks", []))}


def validate_applied_scope(project, timeline, shot, asset, source):
    receipt = read(project_path(project, asset["repair_record"]))
    proposed = receipt["proposal"]
    binding = proposed["finding"]
    scope = application_scope(shot, timeline, binding["first_frame"], binding["end_frame"],
                              context=6 if "trial" in proposed else 0)
    if (receipt["status"] != "confirmed" or receipt["confirmation_code"] != timeline_key(proposed)[:16]
            or proposed["application_scope"] != scope or receipt["applied_scope"] != scope
            or shot["source_in_ms"] or shot["hold_last_frame"] or shot["crop"] != {"mode": "contain"}
            or file_sha(source) != proposed["candidate_sha256"]):
        raise ValueError("The approved repair no longer matches its application range or video")


def _video_profile(timeline):
    return timeline["width"], timeline["height"], timeline["fps"]


def _check_count(path, count, timeline, label):
    if not _count_matches(path, count, *_video_profile(timeline)):
        raise ValueError(f"{label} must have exactly {count} frames at the plan's resolution and frame rate")


def stage_replacement(source, shot, timeline, incoming, scope, work, ffmpeg):
    begin = scope["first_frame"] - shot["at_frame"]
    finish = scope["end_frame"] - shot["at_frame"]
    count = shot["end_frame"] - shot["at_frame"]
    w, h, fps = _video_profile(timeline)
    _check_count(incoming, finish - begin, timeline, "The trial video")
    source_inputs, graph = shot_picture_input(source, shot, fps, (w, h), work)
    parts = []
    for first, end, label in [(0, begin, "head"), (finish, count, "tail")]:
        if first < end:
            parts.append((first, end, label))
    filters = [graph]
    if len(parts) == 2:
        filters.append("[base]split[basehead][basetail]")
    if not parts:
        filters.append("[base]nullsink")
    for first, end, label in parts:
        stream = f"base{label}" if len(parts) == 2 else "base"
        filters.append(f"[{stream}]trim=start_frame={first}:end_frame={end},setpts=PTS-STARTPTS[{label}]")
    filters.append(f"[1:v]settb=1/{fps},setpts=N,setsar=1,format=yuv420p[replacement]")
    ordered = (["[head]"] if begin else []) + ["[replacement]"] + (["[tail]"] if finish < count else [])
    filters.append("".join(ordered) + f"concat=n={len(ordered)}:v=1:a=0,settb=1/{fps},setpts=N[out]")
    candidate = work / "candidate.mp4"
    encoding = ["-an", "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p",
                "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
    ffmpeg([*source_inputs, "-i", str(incoming), "-filter_complex", ";".join(filters),
            "-map", "[out]", "-r", str(fps), *encoding, "-crf", "0", str(candidate)])
    _check_count(candidate, count, timeline, "The assembled shot")

    first = scope["preview_first_frame"] - shot["at_frame"]
    end = scope["preview_end_frame"] - shot["at_frame"]
    # Play the original at left and the staged replacement at right, including
    # context on both sides when the replacement is inside a longer shot.
    fit = f"trim=start_frame={first}:end_frame={end},setpts=PTS-STARTPTS,scale={w//2}:-2"
    comparison = work / "comparison.mp4"
    ffmpeg([*source_inputs, "-i", str(candidate), "-filter_complex",
            f"{graph};[base]{fit}[before];[1:v]{fit}[after];[before][after]hstack=shortest=1[v]",
            "-map", "[v]", "-frames:v", str(end - first), *encoding, "-crf", "17", str(comparison)])
    if _stream(probe(comparison), "video").get("nb_frames") != str(end - first):
        raise ValueError("Could not preview the whole application range")
    return candidate, comparison


def verify_action_locks(source, shot, timeline, candidate, work, ffmpeg):
    if not shot.get("action_locks"):
        return []
    origin = shot["at_frame"]
    w, h, fps = _video_profile(timeline)
    pw = 160
    ph = max(2, round(h * pw / w / 2) * 2)
    inputs, graph = shot_picture_input(source, shot, fps, (pw, ph), work)
    count = shot["end_frame"] - origin

    def decode(args):
        raw = ffmpeg([*args, "-frames:v", str(count), "-pix_fmt", "gray", "-threads", "1",
                      "-f", "rawvideo", "-"])
        if len(raw) != count * pw * ph:
            raise ValueError("Could not decode every action-lock frame")
        return np.frombuffer(raw, np.uint8).reshape(count, ph, pw).astype(np.float32)

    original = decode([*inputs, "-filter_complex", graph, "-map", "[base]"])
    after = decode(["-i", str(candidate), "-map", "0:v:0", "-vf", f"scale={pw}:{ph}:flags=area"])
    results = []
    for lock in shot["action_locks"]:
        x0, y0, x1, y1 = pixel_box(lock.get("box", (0, 0, 1, 1)), (pw, ph))
        if min(x1 - x0, y1 - y0) < 4:
            raise ValueError(f"Action lock {lock['id']} has too small a box to compare")
        before_roi, after_roi = (a[:, y0:y1, x0:x1] for a in (original, after))
        # Compare low-resolution picture structure, allowing an overall luma
        # shift from enhancement. Reject a resolvable offset even if close.
        before_roi = before_roi - before_roi.mean(axis=(1, 2), keepdims=True)
        after_roi = after_roi - after_roi.mean(axis=(1, 2), keepdims=True)
        first, end = lock["first_frame"], lock["end_frame"]
        largest = 0.
        for n in range(first, end):
            nearby = np.arange(max(0, n - 2), min(count, n + 3))
            distance = np.abs(before_roi[nearby] - after_roi[n]).mean(axis=(1, 2))
            current = float(distance[n - nearby[0]])
            if current > 8 or current - distance.min() >= 1.5:
                raise ValueError(f"Action lock {lock['id']} changed at timeline frame {origin + n}")
            largest = max(current, largest)
        results.append({"id": lock["id"], "first_frame": origin + first, "end_frame": origin + end,
                        "checked_frames": end - first, "largest_luma_error": round(largest, 3)})
    return results

"""Offline motion review for the fixed 30 fps illustrated-film picture panel."""

from copy import deepcopy
import math
import re
import subprocess as sp

import numpy as np

from lib.illustrated_audio import FPS, cue_time, load, sha

# Match illustrated_panels.encode. The encoded midpoint check also tests that
# the timeline prediction is actually visible in the delivered picture.
BLEND = 14
WIDTH, HEIGHT = 342, 228


def parse_time(value):
    if not re.fullmatch(r"(?:\d+:){0,2}\d+(?:\.\d+)?", value):
        raise ValueError(f"Expected seconds, MM:SS or HH:MM:SS: {value}")
    seconds = 0.0
    for i, field in enumerate(value.split(":")):
        if i and float(field) >= 60:
            raise ValueError(f"Invalid time: {value}")
        seconds = seconds * 60 + float(field)
    if not math.isfinite(seconds):
        raise ValueError("Invalid time")
    return seconds


def selected_scenes(timeline, scenes, times):
    """Numbers are one-based. A reported time selects the whole dialogue scene."""
    chosen = set(scenes or [])
    if any(n < 1 or n > len(timeline) for n in chosen):
        raise ValueError("Invalid scene selection")
    for value in times or []:
        frame = math.floor(parse_time(value) * FPS + 1e-7)
        for number, row in enumerate(timeline, 1):
            if row["start"] <= frame < row["start"] + row["frames"]:
                chosen.add(number)
                break
        else:
            raise ValueError(f"Time outside film: {value}")
    return sorted(chosen) or list(range(1, len(timeline) + 1))


def _frames(path, start, count):
    from lib.illustrated_panels import A, B, X, Y

    # No subtitles, credit panel, resampling in time or frame interpolation.
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-ss",
        f"{start / FPS:.9f}",
        "-i",
        path,
        "-an",
        "-frames:v",
        str(count),
        "-vf",
        f"crop={A}:{B}:{X}:{Y},extractplanes=y,scale={WIDTH}:{HEIGHT}:flags=area",
        "-fps_mode",
        "passthrough",
        "-pix_fmt",
        "gray",
        "-f",
        "rawvideo",
        "-",
    ]
    with sp.Popen(cmd, stdout=sp.PIPE) as proc:
        for index in range(count):
            data = proc.stdout.read(WIDTH * HEIGHT)
            if len(data) != WIDTH * HEIGHT:
                raise ValueError(f"Missing picture at frame {start + index}")
            yield np.frombuffer(data, np.uint8)
        if proc.wait():
            raise ValueError("Motion review decode failed")


def _change(a, b):
    return float(np.abs(a.astype(np.int16) - b).mean())


def _protected(shot):
    return shot.get("effect") or shot.get("motion_lock")


def _event(row, frame, kind, **details):
    absolute = row["start"] + frame
    seconds = absolute / FPS
    return dict(
        kind=kind,
        frame=absolute,
        time=f"{int(seconds // 60):02}:{seconds % 60:06.3f}",
        **details,
    )


def inspect_scene(scene, timing, frames, *, first=False, last=False):
    """Look for double exposures and isolated jumps inside uninterrupted moves."""
    shots = scene["shots"]
    n = timing["frames"]
    # The opening and closing fades affect every pixel, including static scenes.
    visible_start, visible_end = (12 if first else 0), (n - 45 if last else n)
    starts = [0] + [round(cue_time(timing, q) * FPS) for q in shots[1:]] + [n]
    if any(b <= a for a, b in zip(starts, starts[1:])):
        raise ValueError("Invalid shot boundaries")
    samples = set()
    transitions = []
    spans = []
    for i, shot in enumerate(shots):
        a, b = starts[i : i + 2]
        blend = min(BLEND, b - a) if i and shot.get("dissolve", True) else 0
        if not shot.get("effect"):
            spans.append((i, max(a + blend, visible_start), min(b, visible_end)))
        if blend and shot["page"] == shots[i - 1]["page"]:
            end = min(a + blend, b - 1)
            samples.update((a, (a + end) // 2, end))
            transitions.append((i, a, end))
    saved = {}
    prev = None
    delta = np.zeros(n)
    for j in range(n):
        frame = next(frames)
        if j in samples:
            saved[j] = frame
        if prev is not None:
            delta[j] = _change(frame, prev)
        prev = frame

    issues = []
    for i, a, end in transitions:
        left, right = shots[i - 1], shots[i]
        mid = (a + end) // 2
        distance = _change(saved[a], saved[end])
        average = (saved[a].astype(np.int16) + saved[end]) // 2
        residual = _change(average, saved[mid])
        # Ordinary slow motion and identical framings have little separation.
        # Distinct endpoints plus a near-average midpoint indicate ghosting.
        if distance < 4 and end - a >= 6:
            continue
        same_pose = left.get("zoom", [1, 1.095])[1] == right.get("zoom", [1, 1.095])[
            0
        ] and left.get("focus", [0.5, 0.46]) == right.get("focus", [0.5, 0.46])
        confirmed = (
            not same_pose
            and visible_start <= a
            and end < visible_end
            and end - a == BLEND
            and distance >= 4
            and residual < distance * 0.35
        )
        issues.append(
            _event(
                timing,
                a,
                "same_page_ghost" if confirmed else "check_transition",
                shot=i + 1,
                page=right["page"],
                end_frame=timing["start"] + end,
                endpoint_mad=round(distance, 3),
                midpoint_error=round(residual, 3),
                repairable=bool(
                    confirmed and not _protected(left) and not _protected(right)
                ),
            )
        )

    # Ignore scene boundaries, cuts, fades and animated effects. Spikes are
    # review-only: they can also come from deliberate action or compression.
    for i, a, b in spans:
        if b - a < 7:
            continue
        for j in np.flatnonzero(delta[a + 1 : b] > 5) + a + 1:
            local = delta[max(a + 1, j - 6) : min(j + 7, b)]
            if len(local) >= 6 and delta[j] > 4 * np.median(local):
                issues.append(
                    _event(
                        timing,
                        int(j),
                        "frame_jump",
                        shot=i + 1,
                        page=shots[i]["page"],
                        step_mad=round(float(delta[j]), 3),
                        repairable=False,
                    )
                )
    return dict(
        start=timing["start"],
        frames=n,
        peak_step_mad=round(float(delta.max()), 3),
        findings=sorted(issues, key=lambda x: x["frame"]),
    )


def inspect_video(folder, plan, timeline, selected, video_sha):
    from lib.illustrated_panels import A, B, X, Y

    if not timeline or len(plan["scenes"]) != len(timeline):
        raise ValueError("Scene count does not match timeline")
    cursor = 0
    for timing in timeline:
        if timing["start"] != cursor or timing["frames"] < 1:
            raise ValueError("Non-contiguous scene timeline")
        cursor += timing["frames"]
    rows = []
    # Decode consecutive scenes in a single pass, seeking only across gaps.
    groups = []
    for number in selected:
        if not groups or groups[-1][-1] + 1 != number:
            groups.append([])
        groups[-1].append(number)
    for group in groups:
        start = timeline[group[0] - 1]["start"]
        count = sum(timeline[i - 1]["frames"] for i in group)
        frames = _frames(folder / "film.mp4", start, count)
        try:
            for number in group:
                row = inspect_scene(
                    plan["scenes"][number - 1],
                    timeline[number - 1],
                    frames,
                    first=number == 1,
                    last=number == len(timeline),
                )
                rows.append(dict(scene=number, **row))
            next(frames, None)  # collect FFmpeg exit status
        finally:
            frames.close()
    total = sum(len(r["findings"]) for r in rows)
    return dict(
        schema="illustrated-motion/v1",
        status="review" if total else "clear",
        video_sha256=video_sha,
        plan_sha256=sha(folder / "plan.json"),
        timeline_sha256=sha(folder / "timeline.json"),
        fps=FPS,
        picture_crop=[X, Y, A, B],
        sample_size=[WIDTH, HEIGHT],
        frames_checked=sum(r["frames"] for r in rows),
        finding_count=total,
        scenes=rows,
    )


def review_revision(folder, scenes=None, times=None):
    quality = load(folder / "quality_report.json")
    if (
        quality.get("schema") != "illustrated-film/v1"
        or quality.get("passed") is not True
    ):
        raise ValueError("Expected a technically verified illustrated-film revision")
    for key, name in [
        ("video", "film.mp4"),
        ("plan", "plan.json"),
        ("timeline", "timeline.json"),
        ("subtitles", "film.srt"),
    ]:
        if quality[key + "_sha256"] != sha(folder / name):
            raise ValueError(f"Changed revision input: {name}")
    plan = load(folder / "plan.json")
    clock = load(folder / "timeline.json")
    if clock["fps"] != FPS:
        raise ValueError("Expected illustrated-film 30 fps timeline")
    timeline = clock["scenes"]
    selected = selected_scenes(timeline, scenes, times)
    return plan, inspect_video(
        folder, plan, timeline, selected, quality["video_sha256"]
    )


def repair(plan, report):
    """Collapse only consecutive confirmed same-page blends. Keep entry cues."""
    result = deepcopy(plan)
    changed = []
    for row in report["scenes"]:
        number = row["scene"]
        shots = result["scenes"][number - 1]["shots"]
        joins = {
            x["shot"] - 1
            for x in row["findings"]
            if x["kind"] == "same_page_ghost" and x["repairable"]
        }
        if not joins:
            continue
        if min(joins) < 1 or max(joins) >= len(shots):
            raise ValueError("Invalid motion repair boundary")
        kept = []
        for i, shot in enumerate(shots):
            if i not in joins:
                kept.append(shot)
                continue
            first = kept[-1]
            if (
                shot["page"] != first["page"]
                or not shot.get("dissolve", True)
                or _protected(first)
                or _protected(shot)
            ):
                raise ValueError("Unsafe motion repair boundary")
            # One continuous camera move. Preserve the initial focus and
            # the start/end zoom of the run, dropping intermediate crops.
            kept[-1] = dict(
                first,
                zoom=[
                    first.get("zoom", [1, 1.095])[0],
                    shot.get("zoom", [1, 1.095])[1],
                ],
            )
        result["scenes"][number - 1]["shots"] = kept
        changed.append(number)
    if not changed:
        raise ValueError("No repairable same-page blends in the selected scenes")
    return result, changed

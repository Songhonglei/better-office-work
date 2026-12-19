"""Offline motion review for the fixed 30 fps illustrated-film picture panel."""

from copy import deepcopy
import math
import re
import subprocess as sp

import numpy as np

from lib.illustrated_audio import FPS, load, sha
from lib import illustrated_camera as camera
from lib import illustrated_framing as framing

# Match illustrated_panels.encode. The encoded midpoint check also tests that
# the timeline prediction is actually visible in the delivered picture.
BLEND = camera.BLEND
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


def inspect_scene(
    scene, timing, frames, *, first=False, last=False, pictures=None, proof=None
):
    """Look for double exposures and isolated jumps inside uninterrupted moves."""
    shots = scene["shots"]
    n = timing["frames"]
    # The opening and closing fades affect every pixel, including static scenes.
    visible_start, visible_end = (12 if first else 0), (n - 45 if last else n)
    starts = camera.boundaries(shots, timing)
    moves = camera.windows(shots, starts)
    samples = set()
    transitions = []
    spans = []
    for i, shot in enumerate(shots):
        a, b = starts[i : i + 2]
        blend = (
            min(BLEND, b - a)
            if i and i not in moves and shot.get("dissolve", True)
            else 0
        )
        if not shot.get("effect"):
            if i in moves:
                prior, begin, _ = spans[-1]
                spans[-1] = (prior, begin, min(b, visible_end))
            else:
                spans.append((i, max(a + blend, visible_start), min(b, visible_end)))
        if blend and shot["page"] == shots[i - 1]["page"]:
            end = min(a + blend, b - 1)
            samples.update((a, (a + end) // 2, end))
            transitions.append((i, a, end))
    # For a fixed or ordinary shot with a marked subject, sample the stable
    # interval after any incoming dissolve and before the next camera move.
    holds = {}
    for i, shot in enumerate(shots):
        if "keep_in_frame" not in shot or i in moves:
            continue
        start = max(
            visible_start,
            starts[i] + (BLEND if i and shot.get("dissolve", True) else 0),
        )
        end = min(
            visible_end - 1, moves[i + 1][0] if i + 1 in moves else starts[i + 1] - 1
        )
        if start <= end:
            holds[i] = (start, end)
    checks = {}
    if pictures is not None:
        for i, (a, b) in moves.items():
            for f in (a, (a + b) // 2, b):
                if visible_start <= f < visible_end:
                    checks[f] = i
        for i, (a, b) in holds.items():
            if not shots[i].get("effect"):
                for f in (a, (a + b) // 2, b):
                    checks.setdefault(f, i)
        samples.update(checks)
    views = {}
    if proof is not None:
        for i, (a, b) in moves.items():
            # Show the landing and the last held frame before the next move.
            end = moves[i + 1][0] if i + 1 in moves else starts[i + 1] - 1
            views[i] = (a, (a + b) // 2, b, max(b, min(end, visible_end - 1)))
            samples.update(views[i])
        for i, (a, b) in holds.items():
            views[i] = (a, a + (b - a) // 3, a + 2 * (b - a) // 3, b)
            samples.update(views[i])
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

    for i, indices in views.items():
        proof(
            i + 1,
            [timing["start"] + j for j in indices],
            [saved[j] for j in indices],
            hold=i in holds,
        )
    issues = []
    pose_errors = {}
    for f, i in checks.items():
        error = pose_error(saved[f], pictures, shots, starts, moves, i, f)
        pose_errors.setdefault(i, []).append(round(error, 3))
        if error > 8:
            issues.append(
                _event(
                    timing,
                    f,
                    "camera_mismatch",
                    shot=i + 1,
                    page=shots[i]["page"],
                    mean_error=round(error, 3),
                    repairable=False,
                )
            )
    for i in moves:
        if not pose_errors.get(i):
            issues.append(
                _event(
                    timing,
                    starts[i],
                    "camera_unverified",
                    shot=i + 1,
                    page=shots[i]["page"],
                    repairable=False,
                )
            )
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
        ] and left.get("end_focus", left.get("focus", [0.5, 0.46])) == right.get(
            "focus", [0.5, 0.46]
        )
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
                        shot=int(np.searchsorted(starts, j, side="right")),
                        page=shots[i]["page"],
                        step_mad=round(float(delta[j]), 3),
                        repairable=False,
                    )
                )
    return dict(
        start=timing["start"],
        frames=n,
        subject_holds=[
            dict(
                shot=i + 1,
                first=timing["start"] + a,
                last=timing["start"] + b,
                pose_errors=pose_errors.get(i, []),
            )
            for i, (a, b) in holds.items()
        ],
        camera_moves=[
            dict(
                shot=i + 1,
                page=shots[i]["page"],
                first=timing["start"] + a,
                pose_errors=pose_errors.get(i, []),
                cue=timing["start"] + starts[i],
                last=timing["start"] + b,
            )
            for i, (a, b) in moves.items()
        ],
        peak_step_mad=round(float(delta.max()), 3),
        findings=sorted(issues, key=lambda x: x["frame"]),
    )


def pose_error(actual, pictures, shots, starts, moves, i, frame):
    """Compare encoded luma to a single source crop at the intended camera pose."""
    from lib import illustrated_panels as panels

    cv = panels.cv
    src = panels.picture(*pictures[shots[i]["page"]])
    h, w = src.shape[:2]
    pose = camera.pose(shots, starts, moves, i, frame, w, h, panels.A, panels.B)
    expected = panels.paint(src, shots[i], 0, 0, pose=pose)
    small = cv.resize(expected, (WIDTH, HEIGHT), interpolation=cv.INTER_AREA)
    y = small @ np.array([0.0722, 0.7152, 0.2126])
    return float(np.abs(16 + y * (219 / 255) - actual.reshape(HEIGHT, WIDTH)).mean())


def proof_writer(folder, number, records):
    from PIL import Image, ImageDraw

    def write(shot, indices, frames, *, hold=False):
        labels = (
            ("Start", "1/3", "2/3", "End")
            if hold
            else ("Start", "Middle", "Arrival", "Hold end")
        )
        strip = Image.new("L", (4 * WIDTH, HEIGHT + 24), 28)
        draw = ImageDraw.Draw(strip)
        for j, (label, index, pixels) in enumerate(zip(labels, indices, frames)):
            draw.text(
                (j * WIDTH + 6, 5), f"{label}   #{index}   {index / FPS:.3f}s", fill=242
            )
            crop = Image.fromarray(pixels.reshape(HEIGHT, WIDTH))
            strip.paste(crop, (j * WIDTH, 24))
        rel = f"motion-frames/scene-{number:03d}-shot-{shot:03d}.png"
        path = folder / rel
        path.parent.mkdir(exist_ok=True)
        strip.save(path)
        records.append(dict(scene=number, shot=shot, frames=indices, path=rel))

    return write


def inspect_video(
    folder, plan, timeline, selected, video_sha, *, pictures=None, proof_dir=None
):
    from lib.illustrated_panels import A, B, X, Y

    if not timeline or len(plan["scenes"]) != len(timeline):
        raise ValueError("Scene count does not match timeline")
    cursor = 0
    for timing in timeline:
        if timing["start"] != cursor or timing["frames"] < 1:
            raise ValueError("Non-contiguous scene timeline")
        cursor += timing["frames"]
    selected = list(selected)
    layout = framing.review(plan, timeline, pictures, selected)
    proofs = []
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
                    pictures=pictures,
                    proof=proof_writer(proof_dir, number, proofs)
                    if proof_dir is not None
                    else None,
                )
                for item in layout:
                    if item["scene"] == number:
                        row["findings"].append(
                            _event(
                                timeline[number - 1],
                                item["local_frame"],
                                item["kind"],
                                shot=item["shot"],
                                page=item["page"],
                                repairable=item["repairable"],
                            )
                        )
                row["findings"].sort(key=lambda x: x["frame"])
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
        proof_frames=proofs,
        scenes=rows,
    )


def review_revision(folder, scenes=None, times=None, *, pictures=None, proof_dir=None):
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
    if proof_dir is not None:
        if proof_dir.resolve().is_relative_to(folder.resolve()):
            raise ValueError(
                "Keep the source revision read-only. Choose a new external proof directory"
            )
        proof_dir.mkdir(parents=True, exist_ok=False)
    return plan, inspect_video(
        folder,
        plan,
        timeline,
        selected,
        quality["video_sha256"],
        pictures=pictures,
        proof_dir=proof_dir,
    )


def prepare(plan, timeline, report=None, *, pictures=None):
    """Retain target shots, protect marked subjects and connect camera poses."""
    result = deepcopy(plan)
    changes = []
    allowed = (
        None
        if report is None
        else {
            (row["scene"], f["shot"], f["kind"])
            for row in report["scenes"]
            for f in row["findings"]
            if f["repairable"]
        }
    )
    if len(timeline) != len(result["scenes"]):
        raise ValueError("Scene count does not match timeline")
    for n, scene in enumerate(result["scenes"], 1):
        shots = scene["shots"] = list(scene["shots"])
        starts = camera.boundaries(shots, timeline[n - 1])
        for i in range(1, len(shots)):
            left, right = shots[i - 1 : i + 1]
            if allowed is not None and (n, i + 1, "same_page_ghost") not in allowed:
                continue
            if right.get("camera_move") or not camera.eligible(left, right):
                continue
            shots[i] = dict(right, camera_move=True)
            try:
                camera.windows(shots, starts)
            except ValueError:
                shots[i] = right
                continue
            changes.append(
                dict(scene=n, shot=i + 1, page=right["page"], kind="camera_move")
            )
    selected = (
        range(1, len(timeline) + 1)
        if report is None
        else [row["scene"] for row in report["scenes"]]
    )
    events = framing.review(
        result, timeline, pictures, selected, apply=True, allowed=allowed
    )
    changes.extend(
        e
        for e in events
        if e["repairable"]
        and (allowed is None or (e["scene"], e["shot"], e["kind"]) in allowed)
    )
    return result, changes


def repair(plan, report, timeline, *, pictures=None):
    result, changes = prepare(plan, timeline, report, pictures=pictures)
    if not changes:
        raise ValueError(
            "No repairable motion or framing issues in the selected scenes"
        )
    return result, sorted({item["scene"] for item in changes})

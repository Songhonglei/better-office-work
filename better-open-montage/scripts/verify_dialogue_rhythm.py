"""Offline illustrated dialogue triage. Never certifies acting or phonetic accuracy."""

import argparse
import json
import math
from pathlib import Path

import numpy as np

if __package__:
    from .dialogue_expression import assess_expression
    from .verify_media_sync import (
        RATE,
        check_waveform,
        decode_audio,
        file_receipt,
        local_match,
        probe_video,
    )
else:
    from dialogue_expression import assess_expression
    from verify_media_sync import (
        RATE,
        check_waveform,
        decode_audio,
        file_receipt,
        local_match,
        probe_video,
    )


def runs(mask):
    edges = np.flatnonzero(np.diff(np.r_[False, mask, False].astype(int)))
    return list(zip(edges[::2].tolist(), edges[1::2].tolist()))


def beats(signal, prominence=0.16):
    """Count a new gesture only after the preceding peak has visibly receded."""
    peaks = []
    trough = high = float(signal[0])
    rising = False
    for i, x in enumerate(signal):
        if not rising:
            trough = min(trough, x)
            if x - trough >= prominence:
                rising, high, peak = True, x, i
        elif x > high:
            high, peak = x, i
        elif high - x >= prominence:
            peaks.append(peak)
            rising, trough = False, x
    if rising:
        peaks.append(peak)
    return peaks


def speech_ranges(power, fps, pause):
    if not power.size or power.max() < 1e-5:
        return []
    active = power > max(1e-5, np.percentile(power, 95) * 0.05)
    groups = []
    for start, end in runs(active):
        if groups and (start - groups[-1][1]) / fps < pause:
            groups[-1][1] = end
        else:
            groups.append([start, end])
    return groups


def measure_edges(track, start, end, margin, fps):
    """Compare half-open intervals. Follow an open mouth beyond both cue edges."""
    active = np.flatnonzero(track[start:end] >= 0.16)
    if not active.size:
        return None, ["missing_open"]
    first, stop = start + int(active[0]), start + int(active[-1]) + 1
    while first and track[first - 1] >= 0.16:
        first -= 1
    while stop < len(track) and track[stop] >= 0.16:
        stop += 1
    errors = [first - start, stop - end]
    flags = []
    for error, edge in zip(errors, ("open", "close")):
        if abs(error) > margin:
            flags.append(("early_" if error < 0 else "late_") + edge)
    return {
        "movement": [first, stop],
        "delta_frames": errors,
        "delta_ms": [round(d * 1000 / fps, 2) for d in errors],
    }, flags


def visibility_issues(data, tracks, frames):
    """Require a shot inventory independent of who is talking, also in silence."""
    spans = data.get("visibility")
    if not spans:
        return [{"code": "missing_visibility", "start": 0, "end": frames}]
    issues = []
    visible = {}
    last = 0
    for span in spans:
        a, b, roles = span["start"], span["end"], span["roles"]
        if (
            type(a) is not int
            or type(b) is not int
            or a != last
            or not a < b <= frames
            or not isinstance(roles, list)
            or not all(isinstance(r, str) and r.strip() for r in roles)
            or len(set(roles)) != len(roles)
        ):
            raise ValueError(
                "Expected contiguous visibility intervals with unique roles"
            )
        last = b
        for role in roles:
            if role not in visible:
                visible[role] = np.zeros(frames, bool)
            visible[role][a:b] = True
            if role not in tracks or not np.isfinite(tracks[role][a:b]).all():
                issues.append(
                    {
                        "code": "missing_visible_track",
                        "role": role,
                        "start": a,
                        "end": b,
                    }
                )
    if last != frames:
        issues.append({"code": "missing_visibility", "start": last, "end": frames})
    for role, signal in tracks.items():
        for a, b in runs(
            np.isfinite(signal) & ~visible.get(role, np.zeros(frames, bool))
        ):
            issues.append(
                {"code": "undeclared_track", "role": role, "start": a, "end": b}
            )
    for cue in data["cues"]:
        a, b, role = cue["start"], cue["end"], cue["role"]
        if cue["kind"] == "visible":
            if role not in visible or not visible[role][a:b].all():
                issues.append(
                    {"code": "speaker_not_visible", "role": role, "start": a, "end": b}
                )
        elif (
            cue["kind"] in ("offscreen", "occluded")
            and role in visible
            and visible[role][a:b].any()
        ):
            issues.append(
                {"code": "conflicting_visibility", "role": role, "start": a, "end": b}
            )
        elif not str(cue.get("reason") or "").strip():
            issues.append(
                {"code": "missing_skip_reason", "role": role, "start": a, "end": b}
            )
    return issues


def audit(
    data,
    samples,
    fps,
    frames,
    low=1.5,
    high=2.7,
    pause=0.28,
    tolerance=0.16,
    *,
    require_expression=False,
    delivery=False,
):
    if not (0 < low <= high < fps / 2 and 0 < pause < 2 and 0 < tolerance < 1):
        raise ValueError("Invalid rhythm parameters")
    if not math.isclose(data["fps"], fps, abs_tol=0.001):
        raise ValueError("Wrong timebase")
    if data["source"] not in ("measured", "drive"):
        raise ValueError("Specify measured or drive")
    if abs(len(samples) / RATE - frames / fps) > 1 / fps:
        raise ValueError("The voice stem must span the video, including pauses")
    if not data["cues"]:
        raise ValueError("Provide dialogue or mark non-visible lines explicitly")
    tracks = {}
    for role, raw in data["tracks"].items():
        if (
            not role
            or len(raw) != frames
            or any(
                x is not None and (type(x) not in (float, int) or not 0 <= x <= 1)
                for x in raw
            )
        ):
            raise ValueError(f"Invalid aperture track for {role}")
        tracks[role] = np.asarray(raw, dtype=float)
    edges = np.minimum(
        np.rint(np.arange(frames + 1) * RATE / fps).astype(int), len(samples)
    )
    integral = np.r_[0.0, np.cumsum(np.square(samples, dtype=float))]
    power = np.sqrt(np.diff(integral[edges]) / np.maximum(1, np.diff(edges)))
    rows, skipped, issues = [], [], []
    allowed = {role: np.zeros(frames, bool) for role in tracks}
    talking = np.zeros(frames, bool)
    covered = np.zeros(frames, bool)
    # Limit edge error separately from stress matching and gesture counting.
    margin = math.floor(min(0.08, tolerance) * fps + 1e-9)
    if delivery:
        require_expression = True
        if data["source"] != "measured":
            issues.append({"code": "unmeasured_delivery", "start": 0, "end": frames})
    last = 0
    for index, cue in enumerate(data["cues"], 1):
        start, end, role = cue["start"], cue["end"], cue["role"]
        if (
            type(start) is not int
            or type(end) is not int
            or not last <= start < end <= frames
        ):
            raise ValueError("Provide ordered non-overlapping frame intervals")
        last = end
        covered[start:end] = True
        if cue["kind"] in ("narration", "offscreen", "occluded", "still"):
            skipped.append({"cue": index, "reason": cue["kind"]})
            continue
        if cue["kind"] != "visible" or not role:
            raise ValueError("Expected explicit cue kind and speaking role")
        groups = speech_ranges(power[start:end], fps, pause)
        if not groups:
            issues.append(
                {
                    "cue": index,
                    "role": role,
                    "start": start,
                    "end": end,
                    "code": "no_voice",
                }
            )
        # A pause can be too short to split the rhythm count but still require
        # a close and a fresh onset. Check the two sides independently.
        parts = speech_ranges(power[start:end], fps, min(0.18, pause))
        for a, b in groups:
            a, b = start + a, start + b
            talking[a:b] = True
            span = (b - a) / fps
            bounds = [
                max(1, math.floor(span * low + 0.5)),
                max(1, math.ceil(span * high)),
            ]
            row = {
                "cue": index,
                "role": role,
                "text": cue.get("text", ""),
                "start": a,
                "end": b,
                "seconds": round(a / fps, 3),
                "expected": bounds,
                "edges": [],
                "peaks": [],
                "flags": [],
            }
            rows.append(row)
            if role not in tracks:
                row["flags"].append("no_track")
                continue
            signal = tracks[role][a:b]
            if not np.isfinite(signal).all():
                row["flags"].append("incomplete_visibility")
                continue
            # Require a real rise. A held-open mouth must not count as repeated gestures.
            peaks = [a + i - 1 for i in beats(np.r_[0.0, signal])]
            row["peaks"] = peaks
            flags = row["flags"]
            for left, right in parts:
                left, right = start + left, start + right
                if not a <= left < right <= b:
                    continue
                allowed[role][max(0, left - margin) : right + margin] = True
                measured, flags_at_edge = measure_edges(
                    tracks[role], left, right, margin, fps
                )
                row["edges"].append(
                    dict(audio=[left, right], **(measured or {}), flags=flags_at_edge)
                )
                flags.extend(f for f in flags_at_edge if f not in flags)
            if not np.any(signal >= 0.16) or np.ptp(signal) < 0.08:
                flags.append("static_or_held")
            else:
                if len(peaks) < bounds[0]:
                    flags.append("too_sparse")
                if len(peaks) > bounds[1]:
                    flags.append("too_dense")
    if delivery:
        issues.extend(visibility_issues(data, tracks, frames))
    # An omitted cue must not disappear just because its role was never declared.
    # Do not count the silent gap between two labelled recordings as unassigned audio.
    for a, b in speech_ranges(power, fps, 0 if delivery else pause):
        for start, stop in runs(~covered[a:b]):
            if delivery or (stop - start) / fps >= tolerance:
                issues.append(
                    {"start": a + start, "end": a + stop, "code": "unmapped_audio"}
                )
    # Ignore tiny lip movements and allow anticipation and release at phrase edges.
    for role, signal in tracks.items():
        for a, b in runs((signal >= (0.16 if delivery else 0.18)) & ~allowed[role]):
            if b - a >= (
                max(2, margin + 1) if delivery else max(2, math.ceil(0.10 * fps))
            ):
                code = "listener_motion" if talking[a:b].any() else "open_in_pause"
                issues.append(
                    {
                        "role": role,
                        "start": a,
                        "end": b,
                        "seconds": round(a / fps, 3),
                        "code": code,
                    }
                )
    expression, extra = assess_expression(
        data["cues"], rows, power, tracks, fps, tolerance, require_expression
    )
    issues.extend(extra)
    for issue in issues:
        issue["seconds"] = round(issue["start"] / fps, 3)
    findings = len(issues) + sum(bool(row["flags"]) for row in rows)
    status = "review" if findings else "clear" if rows else "not_applicable"
    if data["source"] == "drive" and status == "clear":
        status = "plan_only"
    return {
        "status": status,
        "source": data["source"],
        "delivery": delivery,
        "fps": fps,
        "frames": frames,
        "thresholds": {
            "low": low,
            "high": high,
            "pause": pause,
            "tolerance": tolerance,
            "edge_frames": margin,
            "edge_pause": min(0.18, pause),
        },
        "groups": rows,
        "expression": expression,
        "skipped": skipped,
        "findings": issues,
        "review_count": findings,
        "gesture_count": sum(len(row["peaks"]) for row in rows),
        "visual_review_required": True,
        "listening_required": True,
    }


def check_lines(cues, voice, mix, fps):
    """Catch a single shifted or replaced take between whole-film sample windows."""
    results = []
    for index, cue in enumerate(cues, 1):
        i = round(cue["start"] * RATE / fps)
        j = min(len(voice), round(cue["end"] * RATE / fps))
        lag, confidence = local_match(voice, mix, i, j - i, RATE // 2)
        status = (
            "inconclusive"
            if confidence < 0.75
            else "fail"
            if abs(lag) > RATE / fps
            else "pass"
        )
        results.append(
            {
                "cue": index,
                "role": cue["role"],
                "seconds": round(i / RATE, 3),
                "lag_ms": round(lag * 1000 / RATE, 2),
                "correlation": round(confidence, 5),
                "status": status,
            }
        )
    return results


def verify(video, voice_path, manifest, **options):
    inputs = {
        name: file_receipt(path)
        for name, path in (
            ("video", video),
            ("voice", voice_path),
            ("manifest", manifest),
        )
    }
    data = json.loads(manifest.read_text(encoding="utf-8"))
    if data["video_sha256"] != inputs["video"]["sha256"]:
        raise ValueError("Stale mouth tracks for this video")
    duration, fps = probe_video(video)
    voice, mix = decode_audio(voice_path), decode_audio(video)
    report = audit(
        data,
        voice,
        fps,
        round(duration * fps),
        **options,
    )
    report["cues"] = data["cues"]
    report["inputs"] = inputs
    report["audio"] = check_waveform(voice, mix, 1 / fps)
    report["line_audio"] = check_lines(data["cues"], voice, mix, fps)
    if any(row["status"] != "pass" for row in report["line_audio"]):
        report["status"] = "review"
    if abs(len(mix) / RATE - duration) > 1 / fps:
        report["audio"]["status"] = "fail"
        report["audio"]["issues"].append("Audio and video duration mismatch")
    if report["audio"]["status"] != "pass":
        report["status"] = "review"
    if any(
        file_receipt(Path(v["path"]))["sha256"] != v["sha256"] for v in inputs.values()
    ):
        raise ValueError("Dialogue inputs changed during review")
    return report


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ("video", "voice", "manifest", "output"):
        cli.add_argument("--" + arg, required=True, type=Path)
    for key, default in {
        "low": 1.5,
        "high": 2.7,
        "pause": 0.28,
        "tolerance": 0.16,
    }.items():
        cli.add_argument("--" + key, type=float, default=default)
    cli.add_argument(
        "--require-expression",
        action="store_true",
        help="Flag visible cues without an expression direction",
    )
    cli.add_argument(
        "--delivery",
        action="store_true",
        help="Require measured tracks, expression and full visibility coverage",
    )
    args = cli.parse_args()
    report = verify(
        args.video,
        args.voice,
        args.manifest,
        low=args.low,
        high=args.high,
        pause=args.pause,
        tolerance=args.tolerance,
        require_expression=args.require_expression,
        delivery=args.delivery,
    )
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(report, out, ensure_ascii=False, indent=2)
    print(
        report["status"],
        "audio",
        report["audio"]["status"],
        "gestures",
        report["gesture_count"],
        "expression_scored",
        report["expression"]["scored"],
        "review",
        report["review_count"],
    )
    return 1 if report["status"] == "review" else 0


if __name__ == "__main__":
    raise SystemExit(main())

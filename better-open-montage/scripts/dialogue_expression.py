"""Suggest and audit peak apertures without moving or adding speech gestures."""

from collections import defaultdict
import math

import numpy as np


# Starting points for calibrated 0..1 animation tracks, not emotion classifiers.
# (typical aperture, maximum contribution from relative voice level)
DELIVERY = {
    "breath": (0.27, 0.03),
    "soft": (0.37, 0.06),
    "restrained": (0.45, 0.07),
    "normal": (0.50, 0.10),
    "firm": (0.59, 0.10),
    "heated": (0.68, 0.11),
}


def _validate(spec, cue):
    fields = {"delivery", "profile", "mouth_width_px", "accents", "breaths"}
    if not isinstance(spec, dict) or set(spec) - fields:
        raise ValueError("Invalid expression fields")
    if not isinstance(spec.get("delivery"), str) or spec["delivery"] not in DELIVERY:
        raise ValueError("Unknown expression delivery")
    width = spec.get("mouth_width_px", 1)
    if type(width) not in (int, float) or not math.isfinite(width) or width <= 0:
        raise ValueError("Expected positive mouth_width_px")
    if type(spec.get("profile", False)) is not bool:
        raise ValueError("Expected boolean profile")
    start, end = cue["start"], cue["end"]
    accents, breaths = spec.get("accents", []), spec.get("breaths", [])
    if not isinstance(accents, list) or not isinstance(breaths, list):
        raise ValueError("Expected lists of accents and breaths")
    last = start
    for pair in breaths:
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or not all(type(i) is int for i in pair)
            or not last <= pair[0] < pair[1] <= end
        ):
            raise ValueError("Invalid breath interval")
        last = pair[1]
    last = start - 1
    for frame in accents:
        if (
            type(frame) is not int
            or not last < frame < end
            or spec["delivery"] == "breath"
            or any(a <= frame < b for a, b in breaths)
        ):
            raise ValueError("Invalid accent frame")
        last = frame


def _level(values):
    return 20 * math.log10(max(1e-6, float(np.percentile(values, 75))))


def suggested_aperture(spec, delivery, relative_db, accent):
    """A soft cap keeps gain changes or close microphones from dictating acting."""
    base, limit = DELIVERY[delivery]
    boost = 0.0
    if delivery not in ("soft", "restrained", "breath"):
        boost += 0.04 if spec.get("profile") else 0
        boost += 0.04 if spec.get("mouth_width_px", math.inf) < 48 else 0
    if accent:
        boost += 0.06 if delivery in ("soft", "restrained") else 0.10
    delta = limit * max(-1.0, min(relative_db / 10, 1.0))
    return round(min(0.92, base + boost + delta), 3)


def assess_expression(cues, rows, power, tracks, fps, tolerance, required):
    """Compare local vocal intensity to this speaker, using only visible lines."""
    specs = {}
    levels = defaultdict(list)
    issues = []
    missing = []
    for i, cue in enumerate(cues, 1):
        if cue["kind"] != "visible":
            continue
        spec = cue.get("expression")
        if spec is None:
            missing.append(i)
            if required:
                issues.append(
                    {
                        "cue": i,
                        "role": cue["role"],
                        "start": cue["start"],
                        "code": "missing_expression",
                    }
                )
        else:
            _validate(spec, cue)
            specs[i] = spec
        if spec and spec["delivery"] == "breath":
            continue
        a, b = cue["start"], cue["end"]
        voice = power[a:b].copy()
        for x, y in (spec or {}).get("breaths", []):
            voice[x - a : y - a] = 0
        active = voice[voice > max(1e-5, np.percentile(voice, 95) * 0.05)]
        if active.size:
            levels[cue["role"]].append(_level(active))
    reference = {role: float(np.median(values)) for role, values in levels.items()}

    radius = max(1, round(fps * 0.08))
    matched = set()
    reviewed, scored = set(), set()
    for row in rows:
        i, role = row["cue"], row["role"]
        if i not in specs:
            continue
        spec = specs[i]
        events = []
        row["expression"] = events
        for peak in row["peaks"]:
            a, b = max(row["start"], peak - radius), min(row["end"], peak + radius + 1)
            level = _level(power[a:b])
            delivery = spec["delivery"]
            if any(x <= peak < y for x, y in spec.get("breaths", [])):
                delivery = "breath"
            accent = None
            if delivery != "breath":
                near = [
                    n
                    for n in spec.get("accents", [])
                    if (i, n) not in matched
                    and row["start"] <= n < row["end"]
                    and abs(n - peak) <= round(tolerance * fps)
                ]
                if near:
                    accent = min(near, key=lambda n: abs(n - peak))
                    matched.add((i, accent))
            delta = level - reference.get(role, level)
            target = suggested_aperture(spec, delivery, delta, accent is not None)
            # Non-stressed beats under an explicit accent should have room to recede.
            if (
                accent is None
                and delivery in ("normal", "firm", "heated")
                and any(row["start"] <= n < row["end"] for n in spec.get("accents", []))
            ):
                target = round(target - 0.08, 3)
            actual = float(tracks[role][peak])
            events.append(
                {
                    "frame": peak,
                    "delivery": delivery,
                    "accent": accent,
                    "voice_dbfs": round(level, 2),
                    "relative_db": round(delta, 2),
                    "target": target,
                    "actual": round(actual, 3),
                }
            )
            scored.add(i)
        # Vowels, inflection and a half-smile can all change an individual peak.
        # Check the typical error over a phrase, plus directed accents and breaths.
        ordinary = []
        checks = []
        for event in events:
            error = event["actual"] - event["target"]
            if event["accent"] is not None or event["delivery"] == "breath":
                checks.append(error)
            else:
                ordinary.append(error)
        if ordinary:
            checks.append(float(np.median(ordinary)))
        if any(d < -0.17 for d in checks):
            row["flags"].append("opening_too_small")
            reviewed.add(i)
        if any(d > 0.17 for d in checks):
            row["flags"].append("opening_too_large")
            reviewed.add(i)
        if len(events) >= 3 and np.ptp([e["target"] for e in events]) >= 0.15:
            if np.ptp([e["actual"] for e in events]) < 0.08:
                row["flags"].append("flat_expression")
                reviewed.add(i)
    for i, spec in specs.items():
        for n in spec.get("accents", []):
            if (i, n) not in matched:
                issues.append(
                    {
                        "cue": i,
                        "role": cues[i - 1]["role"],
                        "start": n,
                        "code": "missing_accent",
                    }
                )
                reviewed.add(i)
    return {
        "annotated": len(specs),
        "scored": len(scored),
        "missing": missing,
        "unscored": sorted(set(specs) - scored),
        "review_cues": sorted(reviewed),
        "reference_dbfs": {role: round(db, 2) for role, db in reference.items()},
    }, issues

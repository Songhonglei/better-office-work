"""Source-space camera moves for consecutive crops of one illustration."""

import math

from lib.illustrated_audio import FPS, cue_time

BLEND = 14


def eligible(left, right):
    return (
        left["page"] == right["page"]
        and right.get("dissolve", True)
        and not any(s.get("effect") or s.get("motion_lock") for s in (left, right))
    )


def boundaries(shots, timing):
    starts = (
        [0] + [round(cue_time(timing, s) * FPS) for s in shots[1:]] + [timing["frames"]]
    )
    if any(b <= a for a, b in zip(starts, starts[1:])):
        raise ValueError("Shot starts must increase within each scene")
    return starts


def windows(shots, starts):
    """Reserve a hold in each shot, even between two back-to-back moves."""
    moves = {}
    for i, right in enumerate(shots):
        if not right.get("camera_move"):
            continue
        if not i or not eligible(shots[i - 1], right):
            raise ValueError("Camera move needs adjacent unlocked crops on one page")
        left = shots[i - 1]
        z0 = left.get("zoom", [1, 1.095])[1]
        z1 = right.get("zoom", [1, 1.095])[0]
        f0 = left.get("end_focus", left.get("focus", [0.5, 0.46]))
        f1 = right.get("focus", [0.5, 0.46])
        travel = max(
            abs((z0 - 1) * (x - edge) - (z1 - 1) * (y - edge))
            for x, y in zip(f0, f1)
            for edge in (0, 1)
        )
        duration = right.get("move_seconds", min(3.0, 1.35 + 2.5 * travel))
        cue = starts[i]
        before = min(round(duration * FPS * 0.58), int((cue - starts[i - 1]) * 0.42))
        after = min(round(duration * FPS * 0.42), int((starts[i + 1] - cue) * 0.42))
        # Never collide with a preceding cross-page dissolve.
        if i > 1 and left.get("dissolve", True) and not left.get("camera_move"):
            before = min(before, cue - starts[i - 1] - BLEND)
        if min(before, after) < 1 or before + after < 8:
            raise ValueError(f"Too little time for camera move into shot {i + 1}")
        moves[i] = (cue - before, cue + after)
    return moves


def ease(u):
    return 0.5 - 0.5 * math.cos(math.pi * u)


def transform(shot, end, width, height, panel_w, panel_h):
    scale = (
        max(panel_w / width, panel_h / height) * shot.get("zoom", [1, 1.095])[int(end)]
    )
    focus = shot.get("focus", [0.5, 0.46])
    x, y = shot.get("end_focus", focus) if end else focus
    return scale, (width * scale - panel_w) * x, (height * scale - panel_h) * y


def interpolate(a, b, u):
    # Interpolate scale and translation together. The viewport stays inside
    # the source even when the two crops have different focal points.
    t = ease(u)
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def pose(shots, starts, moves, i, frame, width, height, panel_w, panel_h):
    def endpoint(index, end):
        return transform(shots[index], end, width, height, panel_w, panel_h)

    for k in (i, i + 1):
        if k in moves:
            a, b = moves[k]
            if a <= frame <= b:
                return interpolate(
                    endpoint(k - 1, True), endpoint(k, False), (frame - a) / (b - a)
                )
    first = moves[i][1] if i in moves else starts[i]
    last = moves[i + 1][0] if i + 1 in moves else starts[i + 1] - 1
    u = min(1, max(0, (frame - first) / max(1, last - first)))
    return interpolate(endpoint(i, False), endpoint(i, True), u)

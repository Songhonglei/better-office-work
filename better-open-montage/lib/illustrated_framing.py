"""Protect authored subjects and match neighboring views of the same page."""

from lib import illustrated_camera as camera

DEFAULT_FOCUS = [0.5, 0.46]
DEFAULT_ZOOM = [1, 1.095]


def check_box(box):
    if not (
        isinstance(box, list)
        and len(box) == 4
        and all(type(x) in (float, int) and 0 <= x <= 1 for x in box)
        and box[0] < box[2]
        and box[1] < box[3]
    ):
        raise ValueError(
            "keep_in_frame needs [left, top, right, bottom] within the source image"
        )


def fit(shot, size, panel):
    """Project the two endpoints into the set of crops containing the subject.

    Scale and translation interpolate together, so satisfying both endpoints
    also protects the box throughout the hold. Transit between subjects is free.
    """
    box = shot["keep_in_frame"]
    check_box(box)
    cover = max(p / s for p, s in zip(panel, size))
    span = [s * cover / p for p, s in zip(panel, size)]
    limit = min(1 / ((box[j + 2] - box[j]) * span[j]) for j in (0, 1))
    if limit < 1 - 1e-9:
        return None
    zoom = [min(z, max(limit, 1)) for z in shot.get("zoom", DEFAULT_ZOOM)]
    old = shot.get("focus", DEFAULT_FOCUS)
    focuses = [list(old), list(shot.get("end_focus", old))]
    changed = False
    for k, z in enumerate(zoom):
        for axis, ratio in enumerate(span):
            scaled = ratio * z
            # Crop offsets are fractions of the overscan, not of the page.
            excess = scaled - 1
            if excess <= 1e-9:
                continue
            low = max(0, (box[axis + 2] * scaled - 1) / excess)
            high = min(1, box[axis] * scaled / excess)
            x = focuses[k][axis]
            if x < low - 1e-9 or x > high + 1e-9:
                # A minimal shift can leave a face touching the frame edge.
                center = ((box[axis] + box[axis + 2]) * scaled - 1) / (2 * excess)
                focuses[k][axis] = min(1, max(0, center))
                changed = True
    if not changed and zoom == shot.get("zoom", DEFAULT_ZOOM):
        return shot
    return dict(shot, zoom=zoom, focus=focuses[0], end_focus=focuses[1])


def match(left, right, size, panel, frames):
    """Return a safe incoming pose, or flag a large/ambiguous reframe."""
    prior = camera.transform(left, True, *size, *panel)
    current = camera.transform(right, False, *size, *panel)
    # Measure how far the four edges of the previous viewport would jump.
    ratio = current[0] / prior[0]
    shift = max(
        abs((prior[j + 1] * ratio - current[j + 1]) / panel[j] + edge * (ratio - 1))
        for j in (0, 1)
        for edge in (0, 1)
    )
    if shift * max(panel) < 0.5:
        return right
    if shift > 0.25 or frames < camera.FPS:
        return None
    focus = left.get("end_focus", left.get("focus", DEFAULT_FOCUS))
    zoom = [left.get("zoom", DEFAULT_ZOOM)[1], right.get("zoom", DEFAULT_ZOOM)[1]]
    candidate = dict(
        right,
        zoom=zoom,
        focus=list(focus),
        end_focus=right.get("end_focus", right.get("focus", DEFAULT_FOCUS)),
    )
    if "keep_in_frame" in right and fit(candidate, size, panel) != candidate:
        return None
    return candidate


def review(plan, timeline, pictures, selected, *, apply=False, allowed=None):
    """Evaluate only selected incoming scenes. Never edit the preceding scene."""
    if pictures is not None:
        from lib import illustrated_panels as panels
    sizes = {}
    events = []
    for n in selected:
        scene = plan["scenes"][n - 1]
        shots = scene["shots"]
        starts = camera.boundaries(shots, timeline[n - 1])
        for i, shot in enumerate(shots):
            previous = plan["scenes"][n - 2]["shots"][-1] if n > 1 and i == 0 else None
            continuity = (
                previous is not None
                and previous.get("dissolve", True)
                and camera.eligible(previous, shot)
            )
            if not continuity and "keep_in_frame" not in shot:
                continue
            page = shot["page"]

            def record(kind, fixable):
                events.append(
                    dict(
                        scene=n,
                        shot=i + 1,
                        page=page,
                        kind=kind,
                        local_frame=starts[i],
                        repairable=bool(fixable),
                    )
                )
                return (
                    apply
                    and fixable
                    and (allowed is None or (n, i + 1, kind) in allowed)
                )

            if pictures is None:
                record("framing_unverified", False)
                continue
            if page not in sizes:
                height, width = panels.picture(*pictures[page]).shape[:2]
                sizes[page] = (width, height)
            size = sizes[page]
            panel = (panels.A, panels.B)
            if "keep_in_frame" in shot:
                fitted = fit(shot, size, panel)
                if fitted != shot:
                    safe = fitted is not None and not (
                        shot.get("effect") or shot.get("motion_lock")
                    )
                    if record("subject_crop", safe):
                        shots[i] = shot = fitted
            if continuity:
                candidate = match(previous, shot, size, panel, starts[1])
                if candidate != shot and record("scene_reframe", candidate is not None):
                    shots[i] = candidate
    return events

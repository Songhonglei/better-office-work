"""Speech envelopes, local painted-lip animation and decoded-pixel calibration."""

import copy
import math
import cv2 as cv
import numpy as np

from scripts.dialogue_expression import DELIVERY
from scripts.verify_dialogue_rhythm import RATE, audit, speech_ranges


def _envelope(track, a, b, peaks, targets):
    for pos, peak in enumerate(peaks):
        l = (peaks[pos - 1] + peak) // 2 if pos else a - 1
        r = (peak + peaks[pos + 1]) // 2 if pos + 1 < len(peaks) else b
        for n in range(l + 1, min(b, r + 1)):
            edge = r if n > peak else l
            low = 0 if edge in (a - 1, b) else 0.082
            t = abs((edge - n) / (edge - peak))
            amp = 0.5 - 0.5 * math.cos(math.pi * t)
            value = low + (targets[peak] - low) * amp
            if n in (a, b - 1) and n != peak:
                value = min(value, 0.13)
            elif edge in (a - 1, b):
                value = max(value, 0.227 + 0.02 * amp)
            track[n] = round(value, 4)


def drive(cues, poses, samples, fps, frames):
    """Use actual voice activity, then fit per-role expressive peaks using the review contract."""
    if abs(len(samples) / RATE - frames / fps) > 1 / fps:
        raise ValueError("Mismatched dry stem duration")
    edges = np.minimum(
        len(samples), np.rint(np.arange(frames + 1) * RATE / fps).astype(int)
    )
    integral = np.r_[0.0, np.cumsum(np.square(samples, dtype=float))]
    power = np.sqrt(np.diff(integral[edges]) / np.maximum(1, np.diff(edges)))
    tracks = {r: [0.0] * frames for r in poses}
    data = dict(
        source="drive",
        fps=fps,
        cues=copy.deepcopy(cues),
        tracks=tracks,
        visibility=[dict(start=0, end=frames, roles=list(poses))],
    )
    groups = []
    last = 0
    for c in data["cues"]:
        st, en, r = c["start"], c["end"], c["role"]
        if not all(type(k) == int for k in (st, en)) or not last <= st < en <= frames:
            raise ValueError("Expected ordered nonoverlapping cue frame intervals")
        last = en
        if c["kind"] != "visible":
            continue
        if r not in tracks:
            raise ValueError(f"Missing visible face for {r}")
        spec = c.setdefault("expression", {})
        delivery = spec.setdefault("delivery", "normal")
        spec["mouth_width_px"] = float(np.median(poses[r][st:en, 2]))
        spec["profile"] = bool(poses[r][st, 5])
        if delivery not in DELIVERY:
            raise ValueError(f"Unknown delivery {delivery}")
        for lo, hi in speech_ranges(power[st:en], fps, 0.18):
            a, b = lo + st, hi + st
            count = max(1, round((b - a) * 2.12 / fps))
            peaks = []
            for j in range(count):
                left = min(max(int(a + (b - a) * (j + 0.11) / count), a + 1), b - 1)
                right = min(max(left + 1, int(a + (b - a) * (j + 0.89) / count)), b)
                taper = np.hanning(right - left + 2)[1:-1] ** 0.55
                peaks.append(left + int(np.argmax((power[left:right] + 0.035) * taper)))
            targets = dict.fromkeys(peaks, DELIVERY[delivery][0])
            groups.append((r, a, b, peaks, targets))
            _envelope(tracks[r], a, b, peaks, targets)
    options = dict(require_expression=True)
    draft = audit(data, samples, fps, frames, **options)
    target = {
        (row["role"], e["frame"]): e["target"]
        for row in draft["groups"]
        for e in row.get("expression", [])
    }
    for role, a, b, peaks, values in groups:
        for k in peaks:
            values[k] = target.get((role, k), values[k])
        _envelope(tracks[role], a, b, peaks, values)
    return data, audit(data, samples, fps, frames, **options)


def rounding(cues, role, frames, fps):
    """Optional, editor-marked rounded vowels in output frame coordinates."""
    result = np.full(frames, 0.065)
    for cue in cues:
        if cue["kind"] != "visible" or cue["role"] != role:
            continue
        a, b = cue["start"], cue["end"]
        for n in cue.get("round_frames", []):
            if type(n) != int or not a <= n < b:
                raise ValueError("Rounded vowel outside cue")
            result[a:b] += 0.58 * np.exp(-(((np.arange(a, b) - n) / (0.1 * fps)) ** 2))
    return np.minimum(0.8, result)


# Prepare a high-resolution jaw patch in local lip coordinates. Mouth width is lip-plane projection.
def articulate(patch, x, y, w, s, h, d, op, warm=False, roundness=0.14):
    yy, xx = np.indices(patch.shape[:2], np.float32)
    u = (xx - x) / w
    v = (yy - y) / w
    seam = s * u + 0.019 * (4 * u * u - 1)
    v -= seam
    bite = np.maximum(0, 1 - (2 * u) ** 2) ** 0.76
    gap = min(0.76, h / w * 1.08)
    level = (0.395 if d and w < 48 else 0.342) * op
    delta = level - gap
    target = level * bite
    center = 0.28 * delta
    a = v - center * bite
    blend = np.clip(0.5 + a / (target + 0.034), 0, 1)
    span = np.clip((np.abs(u) - 0.25) / 0.67, 0, 1)
    span = 1 - span * span * (3 - 2 * span)
    above = 0.21 * bite + 0.021 * span
    below = 0.375 * bite + 0.386 * span
    dy = (-above + (above + below) * blend) * delta
    dy *= np.exp(-np.maximum(0, np.abs(a) - target * 0.5) * 1.32) * np.clip(
        1.26 - np.abs(v) * 0.91, 0, 1
    )
    # A wide source jaw can expose teeth below a driven closed seam. In this
    # regime pull the lower lip up across its full width before feathering.
    wide = np.clip((gap - 0.26) / 0.18, 0, 1)
    if wide and delta < 0:
        jaw = np.clip((0.96 - np.abs(u)) / 0.53, 0, 1)
        jaw = jaw * jaw * (3 - 2 * jaw)
        closed_dy = (-0.26 + 1.10 * blend) * delta * jaw
        # Roll off across the chin, keeping the highlight just below the lip
        # from stretching into a bright patch when a very open mouth closes.
        t = np.clip(
            np.maximum(0, np.abs(a) - target * 0.5) / np.where(a > 0, 1.32, 0.72), 0, 1
        )
        closed_dy *= 1 - t * t * (3 - 2 * t)
        dy += wide * (closed_dy - dy)
    dx = (
        roundness * op * (0.18 * u - 0.04 * d) + 0.04 * d * delta * np.clip(5 * v, 0, 1)
    ) * np.exp(-((u / 0.66) ** 4 + (v / 0.48) ** 2))
    if wide and delta < 0 and d:
        dx += (
            d * wide * (-delta) * 0.14 * jaw * blend * np.maximum(0, 1 - np.abs(a)) ** 2
        )
    r = cv.remap(
        patch,
        (xx + w * dx).astype("f"),
        (yy + w * (s * dx - dy)).astype("f"),
        cv.INTER_CUBIC,
        borderMode=cv.BORDER_REPLICATE,
    )
    if op < 0.5 and gap > 0.04:
        cover = np.clip(
            (0.031 + 0.066 * gap - np.abs(v - center * bite + 0.008)) * w + 0.28, 0, 1
        ) * np.clip((0.49 - np.abs(u)) * 9, 0, 1)
        m = cover[..., None] * np.clip((0.48 - op) / 0.43, 0, 0.84) * min(1, gap * 5)
        r = np.uint8(r * (1 - m) + np.array([24, 25, 68] if warm else [16, 17, 33]) * m)
    if op > 0.003:
        z = (u - 0.025 * d) / (0.47 - 0.07 * roundness)
        shape = np.maximum(0, 1 - z * z) ** 0.79 * (1 + 0.10 * d * z)
        top = center * bite - 0.48 * shape * level + 0.02 * d * z * shape
        bot = top + level * shape
        strength = (
            np.clip(np.minimum(v - top, bot - v) * w * 0.71 + 0.45, 0, 1)
            * (shape > 0.01)
            * min(1, op * 5)
        )
        lower = (
            np.clip(((v - top) / np.maximum(0.002, bot - top) - 0.64) * 5, 0, 1) * shape
        )
        ink = np.array([14, 12, 28], "f") + lower[..., None] * np.array(
            [9, 12, 38], "f"
        )
        tooth = (0.064 - roundness * 0.019) * np.maximum(
            0, 1 - ((z - 0.07 * d) / 0.87) ** 2
        )
        teeth = np.clip(
            np.minimum(v - top - 0.014, top + tooth - v) * w * 0.89 + 0.35, 0, 1
        ) * min(0.76, level * 3.5)
        light = np.clip(patch.mean() * 0.72 + 100, 110, 185)
        ink += ((np.array([0.76, 0.92, 1], "f") * light) - ink) * teeth[..., None]
        m = cv.GaussianBlur(strength.astype("f"), (5, 5), 0.79)[..., None] * 0.91
        r = np.uint8(r * (1 - m) + cv.GaussianBlur(ink, (5, 5), 0.75) * m)
    return r


def small(patch):
    return cv.resize(
        cv.cvtColor(patch, cv.COLOR_BGR2GRAY), (36, 24), interpolation=cv.INTER_AREA
    )


calgrid = [0.0, 0.12, 0.24, 0.38, 0.55, 0.72, 0.9, 1.0]


def apply_lips(frame, pose, op, *, actor=True, roundness=0.14, warm=False):
    x, y, w, s, h, d = map(float, pose)
    x0 = max(0, int(x - 1.14 * w))
    x1 = min(frame.shape[1], int(x + 1.14 * w) + 1)
    y0 = max(0, int(y - 1.04 * w))
    y1 = min(frame.shape[0], int(y + 1.57 * w) + 1)
    u = max(0, round(x - 0.62 * w))
    v = max(0, round(y - 0.52 * w))
    a = min(frame.shape[1], round(x + 0.62 * w))
    b = min(frame.shape[0], round(y + 0.59 * w))
    orig = frame[y0:y1, x0:x1].copy()

    def move(p):
        return articulate(
            orig, x - x0, y - y0, w, s, h if actor else 0, d, p, warm, roundness
        )

    def view(z):
        return small(z[v - y0 : b - y0, u - x0 : a - x0])

    # Same-frame appearance references for a pre-set calibration scale. No voice or driven aperture stored.
    cal = (
        np.array([view(move(p)) for p in calgrid])
        if actor
        else np.array([view(orig)] + [view(move(p)) for p in (0.24, 0.55, 1.0)])
    )
    if actor:
        frame[y0:y1, x0:x1] = move(op)
    return (u, v, a, b), cal


def fitted(y, ref, grid):
    # closest point on the intensity curve of a calibrated lip patch, on decoded luminance alone
    ref = ref.astype("f")
    a = ref[:-1]
    dirs = ref[1:] - a
    delta = y.astype("f") - a
    v = np.clip(
        np.sum(dirs * delta, (1, 2)) / (np.sum(dirs * dirs, (1, 2)) + 0.00001), 0, 1
    )
    residual = ((delta - v[:, None, None] * dirs) ** 2).mean((1, 2))
    i = residual.argmin()
    return round(float(grid[i] + (grid[i + 1] - grid[i]) * v[i]), 4), round(
        float(residual[i] ** 0.5), 3
    )


def ink_band(frame, pose):
    """Read a mouth-aligned luminance strip independently of synthetic references."""
    x, y, w, slope, _, _ = pose
    u, v = np.meshgrid(np.linspace(-0.295, 0.295, 19), np.linspace(-0.28, 0.31, 25))
    patch = cv.remap(
        frame,
        (x + w * u).astype("f"),
        (y + w * (v + slope * u)).astype("f"),
        cv.INTER_LINEAR,
    )
    return cv.cvtColor(patch, cv.COLOR_BGR2GRAY).mean(axis=1)


def listener_variation(bands):
    """Heuristic only. Shadows, beard and yaw can trigger a manual inspection."""
    gray = np.asarray(bands)
    floor, hi = np.percentile(gray, [8, 80])
    ink = np.clip((hi - gray[:, 7:20]) / (hi - floor + 1), 0, 1).mean(1)
    curve = np.convolve(ink, [0.25, 0.5, 0.25], "valid") if len(ink) >= 3 else ink
    delta = float(np.ptp(curve))
    return dict(
        variation=round(delta, 4),
        peak=int(curve.argmax()) + int(len(ink) >= 3),
        review=delta > 0.23,
    )


def measure(path, cues, calibration, speakers, fps, frames, poses):
    """Recover lip apertures from the actual encoded output without any drive values."""
    from lib.illustrated_audio import sha

    tracks = {r: [] for r in calibration}
    errors = {r: [] for r in calibration}
    bands = {r: [] for r in calibration if r not in speakers}
    cap = cv.VideoCapture(str(path))
    try:
        for n in range(frames):
            ok, im = cap.read()
            if not ok:
                raise ValueError(f"Missing frame {n}")
            for r, items in calibration.items():
                (u, v, a, b), ref = items[n]
                grid = calgrid if r in speakers else [0, 0.24, 0.55, 1.0]
                val, err = fitted(small(im[v:b, u:a]), ref, grid)
                tracks[r].append(val)
                errors[r].append(err)
                if r in bands:
                    bands[r].append(ink_band(im, poses[r][n]))
        if cap.read()[0]:
            raise ValueError("Unexpected extra frames")
    finally:
        cap.release()
    return (
        dict(
            source="measured",
            video_sha256=sha(path),
            fps=fps,
            cues=cues,
            tracks=tracks,
            visibility=[dict(start=0, end=frames, roles=list(tracks))],
        ),
        errors,
        {r: listener_variation(rows) for r, rows in bands.items()},
    )

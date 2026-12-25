"""Full-resolution detail review for manually located face shots, plus ink-safe blending."""

import math

import cv2
import numpy as np


def blend_ink(base, restored, *, artwork=False):
    """Inputs are co-registered BGR uint8; apply the same crop and colour transform first."""
    if any(
        a.ndim != 3 or a.shape[2] != 3 or a.dtype != np.uint8 for a in (base, restored)
    ):
        raise ValueError("Expected uint8 BGR arrays")
    h, w = base.shape[:2]
    a, b = restored.shape[:2]
    if abs(w * a - h * b) > max(w, h):
        raise ValueError("Crop proportions do not match")
    hi = cv2.resize(
        restored, (w, h), interpolation=cv2.INTER_AREA if b > w else cv2.INTER_LANCZOS4
    )
    gray = cv2.cvtColor(hi, cv2.COLOR_BGR2GRAY)
    contrast = cv2.morphologyEx(gray, cv2.MORPH_GRADIENT, np.ones((9, 9), np.uint8))
    mask = cv2.GaussianBlur(np.minimum(contrast.astype("f") / 54, 1.0), (15, 15), 2.4)
    alpha = (0.025 + mask * 0.39 if artwork else 0.14 + mask * 0.73)[:, :, None]
    return np.uint8(base * (1 - alpha) + hi * alpha + 0.5)


def edge_score(roi):
    """Contrast retention after a small blur. Flat patches are unmeasurable."""
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY).astype(np.float32)

    def energy(im):
        x = cv2.Sobel(im, cv2.CV_32F, 1, 0)
        y = cv2.Sobel(im, cv2.CV_32F, 0, 1)
        return float(np.mean(x * x + y * y))

    raw = energy(gray)
    if raw < 16:
        return None
    return 1 - math.sqrt(energy(cv2.GaussianBlur(gray, (13, 13), 2)) / raw)


def check_crops(path, pts, panel, specs, out):
    """Read native pixels in display order. Bounds are half-open encoded frame numbers."""
    if not specs:
        return []
    px, py, pw, ph = panel
    jobs = []
    for spec in specs:
        start, stop = spec["start_frame"], spec["end_exclusive"]
        x, y, w, h = spec["roi_px"]
        sw, sh = spec["crop_px"]
        if not all(type(n) is int for n in (x, y, w, h, start, stop, sw, sh)) or not (
            0 <= start < stop <= len(pts)
            and 0 <= x < x + w <= pw
            and 0 <= y < y + h <= ph
            and min(w, h) >= 16
            and min(sw, sh) > 0
        ):
            raise ValueError("Invalid face crop interval or geometry")
        jobs.append((spec, (px + x, py + y, w, h), []))
    cap = cv2.VideoCapture(str(path))
    cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 0)
    try:
        for frame in range(max(s["end_exclusive"] for s in specs)):
            if not cap.grab():
                raise ValueError(f"Missing video frame {frame}")
            image = None
            for j, (spec, box, scores) in enumerate(jobs):
                start, stop = spec["start_frame"], spec["end_exclusive"]
                if not start <= frame < stop:
                    continue
                if image is None:
                    ok, image = cap.retrieve()
                    if not ok:
                        raise ValueError(f"Cannot decode frame {frame}")
                x, y, w, h = box
                roi = image[y : y + h, x : x + w]
                if roi.shape[:2] != (h, w):
                    raise ValueError("Crop extends outside decoded frame")
                scores.append(edge_score(roi))
                preview = frame in (start, (start + stop - 1) // 2, stop - 1)
                if preview and not cv2.imwrite(str(out / f"face-{j}-{frame}.png"), roi):
                    raise OSError("Cannot write native face preview")
    finally:
        cap.release()
    result = []
    for j, (s, _, scores) in enumerate(jobs):
        usable = [x for x in scores if x is not None]
        med = float(np.median(usable)) if usable else None
        scale = max(pw / s["crop_px"][0], ph / s["crop_px"][1])
        flags = []
        if scale >= 3:
            flags.append("large_upscale")
        if len(usable) < len(scores):
            flags.append("insufficient_detail")
        if med is not None and med < 0.22:
            flags.append("sustained_softness")
        a, b = s["start_frame"], s["end_exclusive"]
        result.append(
            {
                "name": s["name"],
                "start_frame": a,
                "end_exclusive": b,
                "start": float(pts[a]),
                "crop_px": s["crop_px"],
                "roi_px": s["roi_px"],
                "scale": scale,
                "samples": len(scores),
                "measured": len(usable),
                "median_edge": med,
                "flags": flags,
                "review": "manual",
                "previews": [
                    f"face-{j}-{n}.png" for n in sorted({a, (a + b - 1) // 2, b - 1})
                ],
            }
        )
    return result

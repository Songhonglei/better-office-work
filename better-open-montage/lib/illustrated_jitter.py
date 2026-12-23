"""Same-take discontinuities. Review never alters media. Render on source panels."""

import math

import cv2
import numpy as np


def camera_frame(source, t, keys, size):
    """Sample normalized (time, left, top, width) stops with zero end velocities."""
    path = np.asarray(keys, dtype=float)
    if path.ndim != 2 or path.shape[1] != 4 or len(path) < 2:
        raise ValueError("Need at least two camera stops")
    times, x, y, z = path.T
    if (
        not np.isfinite(path).all()
        or np.any(np.diff(times) <= 0)
        or np.any(z <= 0)
        or np.any(np.minimum(x, y) < 0)
        or np.any(np.maximum(x, y) + z > 1 + 1e-9)
        or not times[0] <= t <= times[-1]
    ):
        raise ValueError("Invalid camera bounds or time")
    w, h = size
    sh, sw = source.shape[:2]
    if min(w, h) <= 0 or w * sh != h * sw:
        raise ValueError("Supply an uncropped source of the same aspect ratio")
    i = max(0, times.searchsorted(t) - 1)
    u = (t - times[i]) / (times[i + 1] - times[i])
    k = 0.5 - 0.5 * math.cos(math.pi * u)
    left, top, width = (1 - k) * path[i, 1:] + k * path[i + 1, 1:]
    s = sw * width / w
    # Pixel-centre mapping. Never round crop coordinates before resampling.
    matrix = np.array([[s, 0, left * sw + (s - 1) / 2], [0, s, top * sh + (s - 1) / 2]])
    return cv2.warpAffine(
        source,
        matrix,
        (w, h),
        borderMode=cv2.BORDER_REPLICATE,
        flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
    )


def lock_background(current, anchor, matte):
    """Blend an aligned clean plate within an explicitly protected source matte."""
    alpha = np.asarray(matte, dtype=np.float32)
    if (
        current.shape != anchor.shape
        or current.ndim != 3
        or current.dtype != np.uint8
        or anchor.dtype != np.uint8
        or alpha.shape != current.shape[:2]
        or not np.isfinite(alpha).all()
        or alpha.min() < 0
        or alpha.max() > 1
    ):
        raise ValueError("Expected aligned uint8 panels and a 2D matte in [0, 1]")
    return (
        np.rint(current + (anchor.astype(np.float32) - current) * alpha[:, :, None])
        .clip(0, 255)
        .astype(np.uint8)
    )


def register(reference, frame, box=None):
    """Estimate camera motion across the panel, excluding any marked static detail."""
    h, w = reference.shape
    outside = None
    if box is not None:
        x, y, a, b = box
        outside = np.full_like(reference, 255)
        outside[max(0, y - 4) : y + b + 4, max(0, x - 4) : x + a + 4] = 0
    p = cv2.goodFeaturesToTrack(reference, 140, 0.006, 7, mask=outside)
    if p is None or len(p) < 12:
        return None
    q, status, err = cv2.calcOpticalFlowPyrLK(
        reference, frame, p, None, winSize=(17, 17), maxLevel=3
    )
    ok = (status.ravel() > 0) & (err.ravel() < 18)
    if ok.sum() < 12:
        return None
    mat, keep = cv2.estimateAffinePartial2D(p[ok], q[ok], ransacReprojThreshold=1.2)
    if mat is None or keep.sum() < max(12, len(p) * 0.45):
        return None
    span = np.ptp(p[ok][keep.ravel() > 0, 0], axis=0)
    if np.any(span < np.array([w, h]) * 0.42):
        return None
    return mat


def background_shift(reference, frame, box):
    """Compare the same fixed feature against the camera, in review pixels."""
    mat = register(reference, frame, box)
    if mat is None:
        return None
    x, y, w, h = box
    mask = np.zeros_like(reference)
    mask[y : y + h, x : x + w] = 255
    p = cv2.goodFeaturesToTrack(reference, 50, 0.002, 3, mask=mask)
    if p is None or len(p) < 4:
        return None
    expected = cv2.transform(p, mat)
    q, status, err = cv2.calcOpticalFlowPyrLK(
        reference,
        frame,
        p,
        expected.copy(),
        winSize=(9, 9),
        maxLevel=1,
        flags=cv2.OPTFLOW_USE_INITIAL_FLOW,
    )
    ok = (status.ravel() > 0) & (err.ravel() < 14)
    if ok.sum() < max(4, len(p) / 2):
        return None
    return float(np.median(np.linalg.norm((q - expected)[ok, 0], axis=1)))


def hard_jumps(matrices, pts, cuts, width, height):
    """Flag isolated camera impulses versus local velocity on the display timeline."""
    corners = np.array([[0, 0], [width, 0], [0, height], [width, height]], float)
    dt = np.diff(pts)
    velocity = np.full((len(dt), 4, 2), np.nan)
    candidates = []
    for j, mat in enumerate(matrices):
        if mat is not None:
            velocity[j] = (corners @ mat[:, :2].T + mat[:, 2] - corners) / dt[j]
    valid = np.isfinite(velocity[:, 0, 0])
    for j in np.flatnonzero(valid):
        if np.linalg.norm(velocity[j], axis=1).max() * dt[j] < 1.25:
            continue
        indices = np.arange(max(0, j - 5), min(len(dt), j + 6))
        neighbors = indices[valid[indices] & (indices != j)]
        if len(neighbors) < 3:
            continue
        typical = np.median(velocity[neighbors], axis=0)
        residual = np.linalg.norm((velocity[j] - typical) * dt[j], axis=1)
        noise = np.median(np.linalg.norm(velocity[neighbors] - typical, axis=2)) * dt[j]
        if np.median(residual) < max(1.25, 5 * noise):
            continue
        mat = matrices[j]
        offset = mat @ [width / 2, height / 2, 1] - [width / 2, height / 2]
        candidates.append(
            {
                "frame": int(j + 1),
                "time": float(pts[j + 1]),
                "declared_cut": j + 1 in cuts,
                "center_px": np.round(offset, 3).tolist(),
                "scale_percent": round((math.hypot(*mat[0, :2]) - 1) * 100, 3),
                "residual_px": round(float(np.median(residual)), 3),
            }
        )
    return {
        "review_width": width,
        "pairs": len(dt),
        "tracked": int(valid.sum()),
        "candidates": candidates,
        "review": "manual" if valid.any() else "unverified",
    }

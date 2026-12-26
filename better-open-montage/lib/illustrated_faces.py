"""Track annotated illustrated faces and restore only their moving crops.

A pose is (mouth center x, y, projected width, dy/dx, resting gap, side).
All internal coordinates are native source pixels. No detector or biometric model.
"""

import subprocess
import sys
from pathlib import Path

import cv2 as cv
import numpy as np

from lib.illustrated_detail import blend_ink


def remap_pose(pose, source, target):
    sx, sy = np.array(target, dtype=float) / source
    x, y, w, slope, gap, side = pose
    return np.array(
        [
            (x + 0.5) * sx - 0.5,
            (y + 0.5) * sy - 0.5,
            w * sx,
            slope * sy / sx,
            gap * sy,
            side,
        ]
    )


def _check(p, size):
    x, y, w, slope, gap, side = p
    if not (
        np.isfinite(p).all()
        and side in (-1, 0, 1)
        and 0 <= gap < w
        and 3 <= w <= size[0]
        and w / 2 <= x < size[0] - w / 2
        and abs(slope) <= 2
        and w * 0.5 <= y < size[1] - w * 0.5
    ):
        raise ValueError(f"Invalid or clipped mouth {p.tolist()} for {size}")


def track(gray, face, reference_size):
    """Propagate a lip-plane grid. Interpolate manual *residuals* between anchors."""
    size = gray[0].shape[::-1]
    if (
        min(reference_size) <= 0
        or size[0] * reference_size[1] != size[1] * reference_size[0]
    ):
        raise ValueError(
            "Anchor aspect ratio differs from source. Reframe and re-annotate."
        )
    start = remap_pose(face["mouth"], reference_size, size)
    _check(start, size)
    frames = [start]
    low = []
    u, v = np.meshgrid(np.linspace(-0.55, 0.55, 5), np.linspace(-0.5, 0.42, 5))
    for i, (a, b) in enumerate(zip(gray, gray[1:]), 1):
        p = frames[-1].copy()
        x, y, w, s, _, _ = p
        cloud = (
            np.stack([x + w * u, y + w * (v + s * u)], axis=-1)
            .reshape(-1, 2)
            .astype("f")
        )
        win = max(15, min(41, 2 * round(0.47 * w) + 1))
        found, valid, _ = cv.calcOpticalFlowPyrLK(
            a, b, cloud, None, winSize=(win, win), maxLevel=3, minEigThreshold=0.00002
        )
        delta = found - cloud
        ok = valid.ravel().astype(bool) & np.isfinite(delta).all(1)
        if ok.any():
            ok &= np.linalg.norm(delta - np.median(delta[ok], axis=0), axis=1) < max(
                1.25, w * 0.09
            )
        if ok.sum() < 9:
            low.append(i)
        else:
            p[:2] += delta[ok].mean(0)
            both = ok.reshape(5, 5)
            ends = both[:, 0] & both[:, -1]
            if ends.sum() >= 2:
                grid = delta.reshape(5, 5, 2)
                dx, dy = np.median(grid[ends, -1] - grid[ends, 0], axis=0) / 1.1
                p[2] = np.clip(w + 0.67 * dx, 0.72 * start[2], 1.28 * start[2])
                p[3] = np.clip(
                    s + 0.72 * (dy - s * dx) / w, start[3] - 0.54, start[3] + 0.54
                )
        frames.append(p)
    poses = np.asarray(frames)
    poses[:, :4] = cv.GaussianBlur(poses[:, :4], (1, 7), 1.1)
    marks = {0: start}
    for index, *values in face.get("keyframes", []):
        if (
            type(index) != int
            or not 0 < index < len(gray)
            or index in marks
            or len(values) != 5
        ):
            raise ValueError(
                "Keyframes need unique native frame numbers after zero and five pose values"
            )
        q = remap_pose([*values, start[-1]], reference_size, size)
        _check(q, size)
        marks[index] = q
    idx = sorted(marks)
    offsets = np.stack([marks[i] - poses[i] for i in idx])
    for k in range(5):
        poses[:, k] += np.interp(np.arange(len(gray)), idx, offsets[:, k])
    # The source may move its jaw independently of the final voice. Correct
    # just the source gap without pinning the centre, scale, or head motion.
    gaps = {i: marks[i][4] for i in idx}
    for index, gap in face.get("gap_keys", []):
        if (
            type(index) is not int
            or index in gaps
            or not 0 < index < len(gray)
            or type(gap) not in (int, float)
        ):
            raise ValueError("Expected a distinct source frame and resting gap")
        gaps[index] = gap * size[1] / reference_size[1]
    indices = sorted(gaps)
    poses[:, 4] = np.interp(np.arange(len(gray)), indices, [gaps[i] for i in indices])
    for q in poses:
        _check(q, size)
    return poses, low


def face_box(pose, size, side):
    x, y, w, s, g, d = pose
    # Offset towards the eyes on profiles, preserving the entire chin when possible.
    l = int(np.clip(round(x - side * (0.5 + 0.098 * d)), 0, size[0] - side))
    t = int(np.clip(round(y - side * 0.68), 0, size[1] - side))
    return l, t, l + side, t + side


class FaceDetail:
    """Run the existing torch worker in isolation. Lifetime is one shot."""

    def __init__(
        self, frames, poses, folder, weights, interpreter=sys.executable, device="cpu"
    ):
        size = frames[0].shape[1::-1]
        side = min(
            min(size), max(48, round(5.3 * np.median(poses[:, 2]) + size[0] * 0.04))
        )
        self.size = size
        self.boxes = [face_box(p, size, side) for p in poses]
        src = Path(folder) / "input.npy"
        out = Path(folder) / "output.npy"
        buf = np.lib.format.open_memmap(
            src, mode="w+", dtype="uint8", shape=(len(frames), side, side, 3)
        )
        for i, (l, t, r, b) in enumerate(self.boxes):
            buf[i] = frames[i][t:b, l:r]
        del buf
        worker = (
            Path(__file__).resolve().parents[1] / "scripts/restore_illustrated_crop.py"
        )
        subprocess.run(
            [
                str(interpreter),
                str(worker),
                "--source",
                str(src),
                "--output",
                str(out),
                "--weights",
                str(weights),
                "--device",
                device,
            ],
            check=True,
        )
        self.data = np.load(out, mmap_mode="r")
        self.mask = {}

    def blend(self, frame, index, strength):
        if not 0 <= strength <= 1:
            raise ValueError("Invalid detail strength")
        h, w = frame.shape[:2]
        # Scale the side once. Rounding both corners independently made a
        # moving square alternate between two aspect ratios on fractional zoom.
        x, y, right, _ = self.boxes[index]
        scale = w / self.size[0]
        side = max(1, round((right - x) * scale))
        l, t = min(w - side, round(x * scale)), min(h - side, round(y * scale))
        r, b = l + side, t + side
        roi = frame[t:b, l:r]
        shape = roi.shape[:2]
        if shape not in self.mask:
            y, x = np.indices(shape, dtype="f")
            self.mask[shape] = np.clip(
                np.minimum(
                    np.minimum(x, r - l - 1 - x) / (r - l),
                    np.minimum(y, b - t - 1 - y) / (b - t),
                )
                / 0.17,
                0,
                1,
            )[..., None]
        m = self.mask[shape] * strength
        improved = blend_ink(roi, self.data[index])
        roi[:] = np.uint8(roi * (1 - m) + improved * m + 0.5)


def retime(frames, gray, output_size, count, details=()):
    """Bidirectional motion interpolation on the unmodified native frames."""
    if len(frames) < 2 or count < 2:
        raise ValueError("Need at least two source and output frames")
    width, height = output_size
    grid = np.indices((height, width), np.float32)[::-1].transpose(1, 2, 0).copy()
    factor = np.array(output_size, "f") / np.array(gray[0].shape[::-1], "f")
    dis = cv.DISOpticalFlow_create(cv.DISOPTICAL_FLOW_PRESET_FAST)
    dis.setFinestScale(1)

    def high(i):
        im = cv.resize(frames[i], output_size, interpolation=cv.INTER_LANCZOS4)
        for detail, strength in details:
            detail.blend(im, i, strength)
        return im

    def flow(i, j):
        return cv.resize(dis.calc(gray[i], gray[j], None), output_size) * factor

    b = None
    last = -2
    for t in np.linspace(0, len(frames) - 1, count):
        i = min(int(t), len(frames) - 2)
        z = t - i
        if i != last:
            a = b if i == last + 1 else high(i)
            b = high(i + 1)
            f = None
            last = i
        if z < 0.015:
            img = a.copy()
        elif z > 0.985:
            img = b.copy()
        else:
            if f is None:
                f, r = flow(i, i + 1), flow(i + 1, i)
            left = cv.remap(
                a,
                grid - f * np.float32(z),
                None,
                cv.INTER_LINEAR,
                borderMode=cv.BORDER_REFLECT,
            )
            right = cv.remap(
                b,
                grid - r * np.float32(1 - z),
                None,
                cv.INTER_LINEAR,
                borderMode=cv.BORDER_REFLECT,
            )
            img = cv.addWeighted(left, 1 - z, right, z, 0)
        yield img, i, z

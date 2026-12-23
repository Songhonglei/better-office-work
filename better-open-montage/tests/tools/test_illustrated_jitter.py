import itertools

import cv2
import numpy as np
import pytest

from lib.illustrated_jitter import (
    background_shift,
    camera_frame,
    hard_jumps,
    lock_background,
    register,
)


def textured():
    img = np.random.default_rng(44).integers(0, 256, (240, 360), dtype=np.uint8)
    return cv2.GaussianBlur(img, (5, 5), 1.2)


def test_vfr_pan_and_snap_back_even_at_declared_cut():
    pts = np.cumsum([0, 0.04, 0.04, 0.05, 0.07, 0.04, 0.04, 0.06, 0.04, 0.05, 0.05])
    steps = np.diff(pts) * 60
    mats = [np.array([[1.0, 0.0, d], [0.0, 1.0, 0.0]]) for d in steps]
    assert not hard_jumps(mats, pts, set(), 360, 240)["candidates"]
    mats[4][0, 2] += 6
    mats[5][0, 2] -= 6
    rows = hard_jumps(mats, pts, {5}, 360, 240)["candidates"]
    assert [r["frame"] for r in rows] == [5, 6]
    assert rows[0]["declared_cut"] and rows[0]["time"] == pts[5]
    assert not rows[1]["declared_cut"]


def test_reframe_then_source_repair():
    img = textured()
    size = (360, 240)
    path = [(0, 0, 0, 1), (26, 0.05, 0, 0.90), (52, 0, 0, 1)]
    frames = [camera_frame(img, i, path, size) for i in range(53)]
    assert np.array_equal(frames[0], img) and np.array_equal(frames[-1], img)

    def detect(frames):
        mats = [register(a, b) for a, b in itertools.pairwise(frames)]
        return hard_jumps(mats, np.arange(len(frames)) / 24, {27}, *size)

    continuous = detect(frames)
    assert continuous["tracked"] == 52 and not continuous["candidates"]
    jump = detect([frames[26]] * 27 + [img] * 26)
    assert jump["candidates"][0]["frame"] == 27
    assert jump["candidates"][0]["scale_percent"] == pytest.approx(-10, abs=0.6)
    with pytest.raises(ValueError):
        camera_frame(img, 1, [(0, 0, 0, 1), (5, 0.2, 0, 0.95)], size)
    with pytest.raises(ValueError):
        camera_frame(img, 53, path, size)


def test_protected_detail():
    img = textured()
    box = (75, 80, 60, 50)
    shifted = img.copy()
    shifted[80:130, 75:135] = img[80:130, 73:133]
    shifted[152:184, 210:250] = 0
    assert background_shift(img, shifted, box) > 1
    matte = np.zeros_like(img, dtype=float)
    matte[80:130, 75:135] = 1
    a, b = [cv2.cvtColor(x, cv2.COLOR_GRAY2BGR) for x in [img, shifted]]
    fixed = lock_background(b, a, matte)
    assert np.array_equal(fixed[matte == 0], b[matte == 0])
    assert background_shift(img, fixed[:, :, 0], box) < 0.2
    with pytest.raises(ValueError):
        lock_background(b, a, matte + 1)


def test_unrelated_or_blank_frames():
    img = textured()
    blank = np.zeros_like(img)
    assert register(img, img[::-1]) is None
    assert register(blank, blank) is None
    assert background_shift(blank, blank, (10, 10, 60, 60)) is None
    assert (
        hard_jumps([None] * 6, np.arange(7), set(), 360, 240)["review"] == "unverified"
    )


def test_large_evidence_set(tmp_path):
    import shutil
    import subprocess

    from scripts.illustrated_review import evidence

    if not shutil.which("ffmpeg"):
        pytest.skip("requires FFmpeg")
    clip = tmp_path / "source.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=96x64:r=24:d=6",
            "-c:v",
            "libx264",
            clip,
        ],
        check=True,
    )
    rows = [{"frames": [j, j + 1, j + 2]} for j in range(0, 144, 3)]
    evidence(clip, tmp_path, rows, [0, 0, 96, 64])
    assert (tmp_path / rows[-1]["images"][-1]).is_file()
    assert len(list(tmp_path.glob("frame-*.jpg"))) == 144

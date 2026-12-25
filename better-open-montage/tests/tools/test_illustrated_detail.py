import cv2
import numpy as np
import pytest

from lib.illustrated_detail import blend_ink, check_crops, edge_score


def test_blurred_throughout(tmp_path):
    p = str(tmp_path / "test.avi")
    writer = cv2.VideoWriter(p, cv2.VideoWriter_fourcc(*"MJPG"), 25, (160, 100))
    if not writer.isOpened():
        pytest.skip("No MJPEG codec")
    canvas = np.zeros((100, 160, 3), np.uint8)
    canvas[:, 83:] = 230
    blurred = cv2.GaussianBlur(canvas, (31, 31), 5)
    assert edge_score(blurred) < edge_score(canvas)
    for _ in range(6):
        writer.write(blurred)
    writer.release()
    spec = {
        "name": "face",
        "start_frame": 1,
        "end_exclusive": 5,
        "crop_px": [40, 25],
        "roi_px": [36, 8, 80, 60],
    }
    (result,) = check_crops(p, np.arange(6) / 25, [10, 10, 140, 80], [spec], tmp_path)
    assert result["samples"] == 4 and result["review"] == "manual"
    assert {"large_upscale", "sustained_softness"} <= set(result["flags"])
    assert len(result["previews"]) == 3
    assert cv2.imread(str(tmp_path / result["previews"][0])).shape == (60, 80, 3)


def test_bad_geometry(tmp_path):
    assert check_crops("absent", [], [], [], tmp_path) == []
    assert edge_score(np.zeros((48, 48, 3), np.uint8)) is None
    s = {
        "name": "bad",
        "start_frame": 0,
        "end_exclusive": 3,
        "crop_px": [10, 10],
        "roi_px": [1, 5, 50, 60],
    }
    for patch in [
        {"crop_px": [0, 10]},
        {"end_exclusive": 4},
        {"start_frame": 3},
        {"roi_px": [9, 5, 95, 60]},
    ]:
        with pytest.raises(ValueError):
            check_crops(
                "absent", [0, 0.1, 0.2], [0, 0, 100, 100], [s | patch], tmp_path
            )


def test_blend_preserves_paper_and_geometry():
    paper = np.full((60, 90, 3), 190, np.uint8)
    ink = np.full((120, 180, 3), 210, np.uint8)
    ink[:, 89:92] = 0
    out = blend_ink(paper, ink)
    assert out.shape == paper.shape
    assert out[20, 10, 0] < 195
    assert out[20, 45, 0] < 120
    assert np.all(paper == 190)
    with pytest.raises(ValueError):
        blend_ink(paper, ink[:, :90])

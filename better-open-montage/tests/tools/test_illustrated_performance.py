"""Offline unit and tiny encoded-shot tests for the illustrated motion path."""

import json
import shutil

import numpy as np
import pytest

cv = pytest.importorskip("cv2")
from lib import illustrated_faces as faces, illustrated_lips as lips
from lib.illustrated_audio import write_wav, sha
from scripts.illustrated_performance import render


def painted():
    img = np.full((96, 144, 3), 182, np.uint8)
    cv.circle(img, (54, 42), 37, (85, 142, 194), -1)
    cv.line(img, (41, 53), (67, 49), (22, 24, 51), 3)
    cv.circle(img, (46, 27), 6, (20, 25, 32), -1)
    return img


def test_motion_and_residual_anchors():
    ref = painted()[:, :, 0].copy()
    seq = [np.roll(ref, n, axis=1) for n in range(12)]
    face = dict(mouth=[54, 51, 26, -0.14, 2, 1])
    p, low = faces.track(seq, face, (144, 96))
    assert not low and abs(p[-1, 0] - 65) < 1.7
    face.update(keyframes=[[10, 66, 49, 26, -0.14, 4]], gap_keys=[[5, 9]])
    p, _ = faces.track(seq, face, (144, 96))
    np.testing.assert_allclose(p[10], [66, 49, 26, -0.14, 4, 1])
    assert p[5, 4] == 9 and p[11, 4] == 4
    for invalid in (
        dict(gap_keys=[[10, 0]]),
        dict(keyframes=[[12, 66, 49, 26, 0, 0]]),
        dict(mouth=[0, 51, 20, 0, 0, 0]),
    ):
        with pytest.raises(ValueError):
            faces.track(seq, {**face, **invalid}, (144, 96))


def test_remapping_and_no_texture():
    blank = np.zeros((192, 288), np.uint8)
    face = dict(mouth=[54, 51, 26, -0.14, 2, 1])
    p, low = faces.track([blank] * 4, face, (144, 96))
    assert low == [1, 2, 3]
    np.testing.assert_allclose(p[1], [108.5, 102.5, 52, -0.14, 4, 1])
    with pytest.raises(ValueError, match="aspect"):
        faces.track([blank] * 4, face, (144, 144))


def test_noninteger_zoom_keeps_square_and_background():
    detail = faces.FaceDetail.__new__(faces.FaceDetail)
    detail.size = (144, 96)
    detail.mask = {}
    detail.boxes = [(17, 12, 78, 73), (18, 13, 79, 74)]
    detail.data = np.ones((2, 244, 244, 3), np.uint8) * 235
    for i in range(2):
        im = cv.resize(painted(), (336, 224))
        original = im.copy()
        detail.blend(im, i, 1)
        assert np.array_equal(im[:20], original[:20]) and not np.array_equal(
            im, original
        )


def test_retime_endpoints():
    x = painted()
    y = np.roll(x, 4, axis=1)
    images = [
        im
        for im, _, _ in faces.retime(
            [x, y], [cv.cvtColor(i, cv.COLOR_BGR2GRAY) for i in [x, y]], (144, 96), 4
        )
    ]
    assert np.array_equal(images[0], x) and np.array_equal(images[-1], y)
    assert not np.array_equal(images[1], x)


def test_listener_not_animated_and_independent_flag():
    pose = [54, 51, 26, -0.14, 2, 1]
    x = painted()
    lips.apply_lips(x, pose, 1, actor=False)
    assert np.array_equal(x, painted())
    stable = lips.ink_band(x, pose)
    y = x.copy()
    cv.rectangle(y, (36, 44), (72, 61), (2, 3, 4), -1)
    assert not lips.listener_variation([stable] * 10)["review"]
    assert lips.listener_variation([stable] * 6 + [lips.ink_band(y, pose)] * 6)[
        "review"
    ]
    lips.apply_lips(x, pose, 0.8)
    assert not np.array_equal(x, painted()) and np.array_equal(x[:18], painted()[:18])


def speech():
    samples = np.zeros(lips.RATE * 2, dtype="f")
    rng = np.random.default_rng(8)
    for a, b in [(5, 21), (34, 50)]:
        section = samples[a * lips.RATE // 30 : b * lips.RATE // 30]
        section[:] = rng.normal(0, 0.12, len(section)) * np.hanning(len(section)) ** 0.2
    return samples


def test_two_voices_plus_invalid_cues():
    cues = [
        dict(
            role=r,
            kind="visible",
            start=a,
            end=b,
            text="好",
            expression=dict(delivery=d),
        )
        for r, a, b, d in [("a", 0, 26, "soft"), ("b", 31, 55, "heated")]
    ]
    poses = {r: np.tile([54, 51, 26, -0.14, 2, 1], (60, 1)) for r in "ab"}
    drive, pre = lips.drive(cues, poses, speech(), 30, 60)
    assert pre["status"] == "plan_only"
    a, b = drive["tracks"].values()
    assert not any(a[26:]) and not any(b[:31])
    assert max(b) > max(a) > 0
    with pytest.raises(ValueError, match="nonoverlapping"):
        lips.drive(cues[::-1], poses, speech(), 30, 60)
    with pytest.raises(ValueError, match="Missing"):
        lips.drive(cues, {"a": poses["a"]}, speech(), 30, 60)
    with pytest.raises(ValueError, match="outside"):
        lips.rounding([dict(cues[0], round_frames=[26])], "a", 60, 30)


@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="requires FFmpeg"
)
def test_export_and_decode_again(tmp_path):
    writer = cv.VideoWriter(
        str(tmp_path / "in.avi"), cv.VideoWriter_fourcc(*"MJPG"), 24, (144, 96)
    )
    assert writer.isOpened()
    for _ in range(48):
        writer.write(painted())
    writer.release()
    write_wav(tmp_path / "voice.wav", np.repeat(speech(), 3))
    plan = tmp_path / "one.json"
    data = dict(
        video="in.avi",
        anchor_size=[144, 96],
        voice="voice.wav",
        source_frames=[1, 47],
        faces=[dict(role="a", mouth=[54, 51, 26, -0.14, 2, 1])],
        cues=[dict(role="a", kind="visible", start=0, end=60, text="好，好")],
    )
    plan.write_text(json.dumps(data))
    track = tmp_path / "track"
    assert render(plan, track, track_only=True)["status"] == "tracking_only"
    assert (track / "tracking.jpg").is_file() and not (track / "shot.mp4").exists()
    with pytest.raises(FileExistsError):
        render(plan, track)
    out = tmp_path / "out"
    info = render(plan, out)
    report = json.loads((out / "dialogue-review.json").read_text())
    measured = json.loads((out / "mouth-tracks.json").read_text())
    assert info["frames"] == 60 and report["delivery"]
    assert measured["source"] == "measured" and measured["video_sha256"] == sha(
        out / "shot.mp4"
    )
    assert measured["tracks"] != json.loads((out / "drive.json").read_text())["tracks"]
    assert len(measured["tracks"]["a"]) == 60 and max(measured["tracks"]["a"]) > 0.25
    assert report["audio"]["status"] == "inconclusive"  # too short for three windows
    assert info["status"] == "review"
    assert report["audio"]["windows"][0]["lag_ms"] == 0


def test_wide_source_teeth_are_not_left_under_the_closed_seam():
    img = np.full((120, 140, 3), (70, 100, 160), np.uint8)
    cv.ellipse(img, (70, 50), (26, 16), 0, 0, 360, (12, 20, 38), -1)
    cv.ellipse(img, (70, 46), (17, 10), 0, 0, 360, (250, 250, 250), -1)
    lips.apply_lips(img, (70, 50, 56, 0, 32, 1), 0)
    assert np.max(img[42:65, 60:80, 0]) < 140

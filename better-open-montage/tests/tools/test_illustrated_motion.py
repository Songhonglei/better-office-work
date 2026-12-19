"""Motion QA uses encoded-frame evidence and only repairs selected same-page blends."""

from copy import deepcopy

import numpy as np
import pytest

from lib import illustrated_motion as motion
from lib import illustrated_camera as camera
from lib.illustrated_audio import save
from scripts import illustrated_film as film


def clock(shots, step=24):
    return dict(
        start=12000,
        frames=step * len(shots),
        cues=[dict(first=i * step) for i in range(len(shots))],
    )


def inspect(shots, *, step=24, **kwargs):
    # Linear crossfade between two crops. Keep frames tiny to avoid codec dependencies.
    a = np.array([20, 210, 60, 100])
    b = a[::-1]
    frames = []
    for i in range(len(shots)):
        for j in range(step):
            u = min(j / 14, 1) if i else 0
            frames.append(np.rint(a * (1 - u) + b * u).astype(np.uint8))
        a, b = b, a
    timing = dict(
        start=12000,
        frames=len(frames),
        cues=[dict(first=i * step) for i in range(len(shots))],
    )
    return motion.inspect_scene(dict(shots=shots), timing, iter(frames), **kwargs)[
        "findings"
    ]


def test_repair_preserves_entry_timing_and_non_visual_content():
    shots = [
        dict(page=6),
        dict(page=7, cue=2, dissolve=False, zoom=[1.15, 1.05], focus=[0.5, 0.2]),
        dict(page=7, cue=3),
        dict(page=7, cue=4, zoom=[1.25, 1.02]),
        dict(page=9, cue=5),
    ]
    findings = inspect(shots)
    assert [f["shot"] for f in findings] == [3, 4]
    assert findings[0]["time"] == "06:41.600"
    assert all(f["repairable"] and f["kind"] == "same_page_ghost" for f in findings)
    plan = dict(
        scenes=[
            dict(shots=shots, lines=[{"role": "C"}], sounds=[dict(cue=4)]),
            dict(shots=shots),
        ]
    )
    original = deepcopy(plan)
    result, changed = motion.repair(
        plan, dict(scenes=[dict(scene=1, findings=findings)]), [clock(shots)] * 2
    )
    assert changed == [1] and plan == original
    expected = deepcopy(original["scenes"][0])
    for index in (2, 3):
        expected["shots"][index]["camera_move"] = True
    assert result["scenes"] == [expected, original["scenes"][1]]


@pytest.mark.parametrize("extra", [dict(dissolve=False), dict(page=3)])
def test_excludes_cuts_and_page_changes(extra):
    assert not inspect([dict(page=1), dict({"page": 1, "cue": 2}, **extra)])


@pytest.mark.parametrize("extra", [dict(motion_lock=True), dict(effect="rain")])
@pytest.mark.parametrize("index", [0, 1])
def test_protection_on_either_side(extra, index):
    shots = [dict(page=1), dict(page=1, cue=2)]
    shots[index].update(extra)
    findings = inspect(shots)
    assert findings and not any(f["repairable"] for f in findings)
    with pytest.raises(ValueError, match="No repairable"):
        motion.repair(
            dict(scenes=[dict(shots=shots)]),
            dict(scenes=[dict(scene=1, findings=findings)]),
            [clock(shots)],
        )


def test_short_dissolve_fade_and_matching_pose_are_review_only():
    shots = [dict(page=1), dict(page=1, cue=2)]
    for findings in [
        inspect(shots, step=8),
        inspect(shots, last=True),
        inspect([shots[0], dict(shots[1], zoom=[1.095, 1.25])]),
    ]:
        assert findings[0]["kind"] == "check_transition"
        assert not findings[0]["repairable"]


def test_jump_versus_still_or_slow_motion():
    timing = dict(start=30, frames=30, cues=[dict(first=0), dict(first=15)])
    shots = [dict(page=1)]

    def run(values):
        return motion.inspect_scene(
            dict(shots=shots), timing, iter(np.array(values, np.uint8).reshape(-1, 1))
        )["findings"]

    assert not run(range(30))
    findings = run([5] * 15 + [90] * 15)
    assert [(x["frame"], x["kind"], x["repairable"]) for x in findings] == [
        (45, "frame_jump", False)
    ]
    shots.append(dict(page=1, cue=2))
    assert not run([5] * 30)


def test_selection_uses_half_open_ranges_and_deduplicates():
    timeline = [dict(start=0, frames=12000), dict(start=12000, frames=545)]
    assert motion.selected_scenes(
        timeline, [], ["06:50", "6:54", "0:06:40", "400.0"]
    ) == [2]
    assert motion.selected_scenes(timeline, [2, 1], None) == [1, 2]
    for bad in ["-1", "6:60", "418.2", "nan"]:
        with pytest.raises(ValueError):
            motion.selected_scenes(timeline, None, [bad])
    with pytest.raises(ValueError):
        motion.selected_scenes(timeline, [0], None)


def test_modified_revision_and_broad_repair_rejected(tmp_path):
    save(
        tmp_path / "quality_report.json",
        dict(schema="illustrated-film/v1", passed=True, video_sha256="old"),
    )
    (tmp_path / "film.mp4").write_bytes(b"changed")
    with pytest.raises(ValueError, match="Changed revision"):
        motion.review_revision(tmp_path)
    from argparse import Namespace

    with pytest.raises(ValueError, match="Select scenes"):
        film.review_motion(
            Namespace(cmd="motion-fix", revision="v1", scene=None, at=None)
        )
    with pytest.raises(ValueError):
        film.revision_dir("../v2")


def test_auto_keeps_closeup_and_return_to_wide():
    shots = [
        dict(page=1, zoom=[1, 1.06]),
        dict(page=1, cue=2, focus=[0.96, 0.17], zoom=[1.78, 1.82]),
        dict(page=1, cue=3, focus=[0.4, 0.3], zoom=[1.2, 1.01]),
    ]
    plan = dict(scenes=[dict(shots=shots)])
    timeline = [clock(shots, 90)]
    result, changed = motion.prepare(plan, timeline)
    fixed = result["scenes"][0]["shots"]
    assert [c["shot"] for c in changed] == [2, 3]
    assert all("camera_move" not in q for q in shots)
    assert motion.prepare(result, timeline) == (result, [])
    starts = camera.boundaries(fixed, timeline[0])
    moves = camera.windows(fixed, starts)
    (a, b), (c, d) = moves.values()
    assert a < 90 < b < c < 180 < d

    def pose(f):
        return camera.pose(fixed, starts, moves, f // 90, f, 1500, 1000, 1500, 1000)

    assert pose(0) == (1, 0, 0)
    assert pose(b) == pytest.approx((1.78, 1500 * 0.78 * 0.96, 1000 * 0.78 * 0.17))
    assert pose(c)[0] == pytest.approx(1.82)
    assert pose(d)[0] == pytest.approx(1.2)
    assert pose(269)[0] == pytest.approx(1.01)
    path = np.array([pose(f) for f in range(270)])
    assert np.min(np.diff(path[a : b + 1, 0])) > 0
    assert np.max(np.diff(path[c : d + 1, 0])) < 0
    # No teleport at the original cut, including when crossing left to right.
    assert np.abs(np.diff(path[:, 1], n=2)).max() < 2.5


@pytest.mark.parametrize(
    "attr",
    [dict(dissolve=False), dict(page=3), dict(motion_lock=True), dict(effect="lamp")],
)
def test_auto_respects_protected_boundaries(attr):
    shots = [dict(page=1), dict(dict(page=1, cue=2), **attr)]
    plan = dict(scenes=[dict(shots=shots)])
    assert motion.prepare(plan, [clock(shots, 60)]) == (plan, [])
    with pytest.raises(ValueError):
        camera.windows([shots[0], dict(shots[1], camera_move=True)], [0, 60, 120])


def test_sparse_timing_and_selected_only():
    shots = [dict(page=1), dict(page=1, cue=2), dict(page=1, cue=3)]
    plan = dict(scenes=[dict(shots=shots)])
    assert motion.prepare(plan, [clock(shots, 5)]) == (plan, [])
    report = dict(
        scenes=[
            dict(
                scene=1,
                findings=[dict(kind="same_page_ghost", shot=3, repairable=True)],
            )
        ]
    )
    selected, changed = motion.repair(plan, report, [clock(shots, 90)])
    assert changed == [1]
    assert [bool(s.get("camera_move")) for s in selected["scenes"][0]["shots"]] == [
        False,
        False,
        True,
    ]


def test_camera_detects_jump_on_old_cut_and_incorrect_crop(monkeypatch):
    shots = [dict(page=1), dict(page=1, cue=2, camera_move=True)]
    timing = clock(shots, 60)
    frames = iter(
        [np.array([0], dtype=np.uint8)] * 60 + [np.array([150], dtype=np.uint8)] * 60
    )
    monkeypatch.setattr(motion, "pose_error", lambda *args: 20)
    row = motion.inspect_scene(dict(shots=shots), timing, frames, pictures={})
    assert [x["kind"] for x in row["findings"]].count("camera_mismatch") == 3
    assert any(x["kind"] == "frame_jump" and x["shot"] == 2 for x in row["findings"])


def test_source_interpolation_keeps_edges_inside_frame():
    shots = [
        dict(page=0, zoom=[1.6, 1.8], focus=[0, 0]),
        dict(
            page=0,
            zoom=[1.6, 1.3],
            focus=[1, 1],
            end_focus=[0.2, 0.3],
            camera_move=True,
        ),
    ]
    starts = [0, 120, 240]
    moves = camera.windows(shots, starts)
    for f in range(240):
        scale, x, y = camera.pose(
            shots, starts, moves, f // 120, f, 1500, 1200, 1200, 800
        )
        assert (
            -1e-7 <= x <= 1500 * scale - 1200 + 1e-7
            and -1e-7 <= y <= 1200 * scale - 800 + 1e-7
        )
    assert (x, y) == pytest.approx(
        ((1500 * scale - 1200) * 0.2, (1200 * scale - 800) * 0.3)
    )


def test_missing_original_never_certifies_a_camera_move():
    shots = [dict(page=0), dict(page=0, cue=2, camera_move=True)]
    row = motion.inspect_scene(
        dict(shots=shots),
        clock(shots, 60),
        iter([np.array([40], dtype=np.uint8)] * 120),
    )
    assert [f["kind"] for f in row["findings"]] == ["camera_unverified"]


def test_single_source_midpoint_rejects_blended_endpoints(tmp_path):
    cv = pytest.importorskip("cv2")
    from lib import illustrated_panels as panels
    from lib.illustrated_audio import sha

    src = np.zeros((panels.B, panels.A, 3), np.uint8)
    src[:, ::40] = 255
    src[:, 300:630] = 200
    path = tmp_path / "test.png"
    assert cv.imwrite(str(path), src)
    shots = [
        dict(page=0, zoom=[1, 1]),
        dict(page=0, zoom=[1.8, 1.8], focus=[0.8, 0.2], camera_move=True),
    ]
    starts = [0, 90, 180]
    moves = camera.windows(shots, starts)
    a, b = moves[1]

    def sample(frame):
        transform = camera.pose(
            shots, starts, moves, 1, frame, panels.A, panels.B, panels.A, panels.B
        )
        pic = panels.paint(src, shots[1], 0, 0, pose=transform)
        return 16 + cv.resize(
            pic, (motion.WIDTH, motion.HEIGHT), interpolation=cv.INTER_AREA
        )[:, :, 0].astype(float) * (219 / 255)

    f = (a + b) // 2
    args = ({0: (path, sha(path))}, shots, starts, moves, 1, f)
    assert motion.pose_error(sample(f), *args) < 1
    assert motion.pose_error((sample(a) + sample(b)) / 2, *args) > 8

"""Geometry, protected transitions and review evidence for illustrated-film."""

from copy import deepcopy

import numpy as np
import pytest

from lib import illustrated_framing as framing, illustrated_motion as motion
from lib import illustrated_camera as camera
from lib.illustrated_audio import sha


@pytest.mark.parametrize(
    "box",
    [
        None,
        [0, 0, 0, 1],
        [0, 1, 0.5, 0.4],
        [-1, 0, 1, 1],
        [0, 0, 1, 1.1],
        [False, 0, 1, 1],
        [0, 0, 0.4],
        [0, 0, float("nan"), 1],
    ],
)
def test_invalid_subject_bounds(box):
    with pytest.raises(ValueError, match="keep_in_frame"):
        framing.check_box(box)


@pytest.mark.parametrize("size", [(1500, 1000), (2000, 1000), (1150, 1200)])
def test_subject_stays_visible_during_pan_and_push(size):
    panel = (1200, 800)
    original = dict(
        page=1,
        keep_in_frame=[0.54, 0.07, 0.9, 0.44],
        zoom=[1.52, 1.68],
        focus=[0, 0.96],
        end_focus=[0.99, 0.9],
    )
    fixed = framing.fit(original, size, panel)
    assert fixed is not None and fixed["zoom"] == original["zoom"]
    assert fixed["focus"] != original["focus"]
    assert framing.fit(fixed, size, panel) == fixed
    for f in range(61):
        scale, x, y = camera.pose([fixed], [0, 61], {}, 0, f, *size, *panel)
        assert 0.54 * size[0] * scale - x >= -1e-6
        assert 0.9 * size[0] * scale - x <= panel[0] + 1e-6
        assert 0.07 * size[1] * scale - y >= -1e-6
        assert 0.44 * size[1] * scale - y <= panel[1] + 1e-6


def test_zoom_only_reduced_if_needed_and_impossible_aspect_is_reviewed():
    original = dict(keep_in_frame=[0.1, 0.15, 0.9, 0.8], zoom=[1.15, 2.2])
    assert framing.fit(original, (1500, 1000), (1200, 800))["zoom"] == pytest.approx(
        [1.15, 1.25]
    )
    assert framing.fit(original, (3000, 1000), (1200, 800)) is None


@pytest.fixture
def book(tmp_path):
    cv = pytest.importorskip("cv2")
    path = tmp_path / "p.png"
    assert cv.imwrite(str(path), np.zeros((100, 150, 3), np.uint8))
    return {1: (path, sha(path))}


def pair(**incoming):
    plan = dict(
        scenes=[
            dict(
                shots=[
                    dict(
                        page=1, zoom=[1, 1.2], focus=[0.1, 0.2], end_focus=[0.38, 0.22]
                    )
                ]
            ),
            dict(
                shots=[
                    dict(dict(page=1, zoom=[1.1, 1.5], focus=[0.6, 0.4]), **incoming)
                ]
            ),
        ]
    )
    return plan, [dict(start=i * 120, frames=120, cues=[]) for i in range(2)]


def test_match_uses_actual_exit_and_preserves_later_target(book):
    p, t = pair()
    old = deepcopy(p)
    result, changes = motion.prepare(p, t, pictures=book)
    assert p == old and result["scenes"][0] == p["scenes"][0]
    q = result["scenes"][1]["shots"][0]
    assert (
        q["focus"] == [0.38, 0.22]
        and q["end_focus"] == [0.6, 0.4]
        and q["zoom"] == [1.2, 1.5]
    )
    assert [x["kind"] for x in changes] == ["scene_reframe"]
    assert motion.prepare(result, t, pictures=book) == (result, [])


@pytest.mark.parametrize(
    "extra",
    [dict(dissolve=False), dict(effect="rain"), dict(motion_lock=True), dict(page=3)],
)
def test_explicit_transitions_are_untouched(extra, book):
    p, t = pair(**extra)
    assert motion.prepare(p, t, pictures=book) == (p, [])


def test_skip_large_move_and_conflict_with_incoming_face(book):
    for attrs in (
        dict(zoom=[2.4, 2.5]),
        dict(keep_in_frame=[0.78, 0.15, 0.96, 0.42], focus=[1, 0.1]),
    ):
        p, t = pair(**attrs)
        issues = framing.review(p, t, book, [2])
        assert issues[-1]["kind"] == "scene_reframe" and not issues[-1]["repairable"]
        assert motion.prepare(p, t, pictures=book) == (p, [])


def test_locked_and_scoped_repair(book):
    p, t = pair(keep_in_frame=[0.77, 0.2, 0.99, 0.45], focus=[0, 0], motion_lock=True)
    issue = framing.review(p, t, book, [2])[0]
    assert issue["kind"] == "subject_crop" and not issue["repairable"]
    assert motion.prepare(p, t, pictures=book) == (p, [])
    p["scenes"][1]["shots"][0]["motion_lock"] = False
    assert motion.prepare(
        p, t, dict(scenes=[dict(scene=1, findings=[])]), pictures=book
    ) == (p, [])
    e = framing.review(p, t, book, [2])
    assert e[0]["repairable"]
    result, changed = motion.repair(
        p, dict(scenes=[dict(scene=2, findings=e)]), t, pictures=book
    )
    assert changed == [2] and result["scenes"][1]["shots"][0]["zoom"] == [1.1, 1.5]
    assert framing.review(result, t, book, [2])[0]["kind"] == "scene_reframe"


def test_rendered_proof_has_arrival_and_end_from_decoded_frames(tmp_path):
    from PIL import Image

    shots = [dict(page=1), dict(page=1, cue=1, camera_move=True)]
    timing = dict(start=600, frames=150, cues=[dict(first=72)])
    proof = []
    row = motion.inspect_scene(
        dict(shots=shots),
        timing,
        (np.full(motion.WIDTH * motion.HEIGHT, i, np.uint8) for i in range(150)),
        proof=motion.proof_writer(tmp_path, 2, proof),
    )
    move = row["camera_moves"][0]
    rec = proof[0]
    assert rec["frames"] == [
        move["first"],
        (move["first"] + move["last"]) // 2,
        move["last"],
        749,
    ]
    with Image.open(tmp_path / rec["path"]) as img:
        assert [img.getpixel((j * motion.WIDTH + 10, 40)) for j in range(4)] == [
            f - 600 for f in rec["frames"]
        ]


def test_proof_export_rejects_revision_and_existing_directories(tmp_path, monkeypatch):
    from lib.illustrated_audio import save

    src = tmp_path / "revision"
    src.mkdir()
    save(src / "plan.json", {"scenes": [{"shots": [{"page": 1}]}]})
    save(src / "timeline.json", dict(fps=30, scenes=[dict(start=0, frames=90)]))
    info = dict(schema="illustrated-film/v1", passed=True)
    for key, name in (
        ("video", "film.mp4"),
        ("plan", "plan.json"),
        ("timeline", "timeline.json"),
        ("subtitles", "film.srt"),
    ):
        (src / name).touch()
        info[key + "_sha256"] = sha(src / name)
    save(src / "quality_report.json", info)
    monkeypatch.setattr(motion, "inspect_video", lambda *a, **kw: kw["proof_dir"])
    link = tmp_path / "alias"
    link.symlink_to(src, target_is_directory=True)
    with pytest.raises(ValueError, match="read-only"):
        motion.review_revision(src, proof_dir=link / "nested")
    assert not (src / "nested").exists()
    new = tmp_path / "proofs"
    assert motion.review_revision(src, proof_dir=new)[1] == new
    with pytest.raises(FileExistsError):
        motion.review_revision(src, proof_dir=new)

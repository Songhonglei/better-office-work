"""Motion QA uses encoded-frame evidence and only repairs selected same-page blends."""

from copy import deepcopy

import numpy as np
import pytest

from lib import illustrated_motion as motion
from lib.illustrated_audio import save
from scripts import illustrated_film as film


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
        plan, dict(scenes=[dict(scene=1, findings=findings)])
    )
    assert changed == [1] and plan == original
    expected = deepcopy(original["scenes"][0])
    expected["shots"] = [shots[0], dict(shots[1], zoom=[1.15, 1.02]), shots[-1]]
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

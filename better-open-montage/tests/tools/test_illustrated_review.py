import shutil
import subprocess as sp

import numpy as np
import pytest

from scripts import illustrated_film as film
from scripts import illustrated_review as review


def test_shot_rules_rebound_on_recut():
    book = {
        "title": "Fixture",
        "pages": [
            {"no": 0, "title": "One", "checks": {"old": "local"}, "sha256": "first"},
            {
                "no": 1,
                "title": "Two",
                "checks": {"old": "local"},
                "review_rules": {"new": "pin"},
                "sha256": "second",
            },
        ],
    }
    plan = film.initial(book)
    a, b = plan["scenes"]
    assert a["shots"][0]["checks"] == {"old": "local"}
    assert b["shots"][0]["checks"] == {"new": "pin"}
    a["shots"][0]["page"] = 1
    tasks = film.attach_checks(
        book, plan, [{"start": 0, "frames": 12}, {"start": 12, "frames": 18}]
    )
    assert tasks[0]["checks"] == {"new": "pin"} and tasks[1]["image_sha256"] == "second"
    assert tasks[1]["end_exclusive"] == 30 and tasks[0]["status"] == "pending"
    book["pages"][1]["review_rules"] = {}
    assert film.attach_checks(book, plan)[0]["status"] == "unverified"
    assert "checks" not in a["shots"][0]


def test_variable_display_time_and_event_order():
    t = np.array([0, 0.04, 0.08, 0.20, 0.23])
    assert review.at(t, 0.27, 0.19) == 2
    assert review.at(t, 0.27, 0.20) == 3
    event = {
        "name": "hit",
        "before": 0.04,
        "contact": 0.2,
        "after": 0.25,
        "sound": 0.23,
    }
    row = review.event_rows([event], t, 0.27)[0]
    assert row["frames"] == [1, 3, 4] and row["sound_offset_ms"] == 30
    with pytest.raises(ValueError):
        review.event_rows([dict(event, after=0.09)], t, 0.27)
    with pytest.raises(ValueError):
        review.at(t, 0.27, 0.27)


def test_coverage_overlaps_and_unknowns():
    spans = [
        {"start": a, "end": b, "kind": k, "source": "take"}
        for a, b, k in [
            (0, 4, "generated"),
            (3, 6, "generated"),
            (5, 7, "camera"),
            (8, 10, "still"),
        ]
    ]
    r = review.duration_audit(spans, 10)
    assert r["generated_lower_bound"] == 0.5
    assert r["generated_upper_bound"] == pytest.approx(0.7)
    assert r["seconds"]["mixed"] == r["seconds"]["unknown"] == 1
    assert review.duration_audit([], 10)["status"] == "unverified"
    with pytest.raises(ValueError):
        review.duration_audit(spans, 4)


def test_detect_recurrence_and_hold():
    a = np.random.default_rng(1).normal(size=(240, 15))
    a[190:200] = a[15:25]
    found = review.repeats(np.arange(len(a)) * 0.25, a, 60)
    assert any(r["first"] == 3.75 and r["second"] == 47.5 for r in found)
    assert not review.repeats(np.arange(10) * 0.25, np.ones((10, 8)), 2.5)
    assert review.runs(
        np.array([1, 0, 1, 1]), np.array([0, 0.1, 0.3, 1.0, 1.5]), 0.8
    ) == [[0.3, 1.5]]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="requires FFmpeg")
def test_review_video(tmp_path):
    src = tmp_path / "check.mp4"
    sp.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=160x120:r=10:d=2",
            "-vf",
            "setpts='if(lt(N,10),N,10+2*(N-10))'",
            "-fps_mode",
            "vfr",
            "-c:v",
            "libx264",
            src,
        ],
        check=True,
    )
    out = tmp_path / "proof"
    cfg = {
        "panel": [0, 0, 144, 102],
        "regions": [
            {"name": "face", "box": [0.1, 0.2, 0.4, 0.3], "start": 0, "end": 1}
        ],
    }
    report = review.review(src, out, cfg, ["1.5"])
    assert (
        report["events"][0]["frames"][1] == 12 and report["visual_review"] == "pending"
    )
    assert report["regions"][0]["samples"] == 10 and (out / "index.html").exists()
    assert (out / report["events"][0]["images"][1]).is_file()
    with pytest.raises(ValueError, match="Stale"):
        review.review(src, tmp_path / "new", {"video_sha256": "bad"})


def test_measured_height_and_contact():
    marks = [
        {
            "name": "door",
            "time": 1,
            "subject": [0.1, 0.9],
            "reference": [0.1, 0.9],
            "ratio_range": [0.65, 0.85],
        }
    ]
    result = review.geometry(marks, np.array([0, 0.5, 1]), 1.5)[0]
    assert result["frame"] == 2 and result["ground_offset"] == 0
    assert result["height_ratio"] == 1 and not result["within_supplied_range"]


def test_end_rounding_is_explicit_and_never_adds_coverage():
    segment = {"start": 0, "end": 3.003, "kind": "generated", "source": "vfr"}
    out = review.duration_audit([segment], 3)
    assert out["generated_lower_bound"] == out["generated_upper_bound"] == 1
    assert out["source_end_adjustment_ms"] == 3
    with pytest.raises(ValueError):
        review.duration_audit([segment], 2.95)
    with pytest.raises(ValueError):
        review.duration_audit([{**segment, "start": 3.001}], 3)


def test_delivery_requires_current_inputs_and_matching_roles(monkeypatch):
    from scripts import verify_dialogue_rhythm as rhythm

    pts = np.arange(90) / 30
    cfg = {
        "dry_sha256": "dry",
        "dialogue_takes": [{"role": "A", "start": 3, "end": 72}],
    }
    with pytest.raises(ValueError, match="--voice"):
        review.dialogue_review(None, cfg, pts, None, None)
    result = {
        "frames": 90,
        "fps": 30,
        "inputs": {"voice": {"sha256": "dry"}},
        "cues": [
            {"start": 3, "end": 35, "role": "A", "kind": "visible"},
            {"start": 35, "end": 72, "role": "A", "kind": "occluded"},
        ],
    }

    def verify(*args, delivery):
        assert delivery
        return result

    monkeypatch.setattr(rhythm, "verify", verify)
    assert review.dialogue_review(None, cfg, pts, "voice", "manifest") == result
    with pytest.raises(ValueError, match="Variable frame"):
        review.dialogue_review(None, cfg, pts + 0.01, "voice", "manifest")
    with pytest.raises(ValueError, match="stem"):
        review.dialogue_review(
            None, dict(cfg, dry_sha256="old"), pts, "voice", "manifest"
        )
    result["cues"][1]["role"] = "B"
    with pytest.raises(ValueError, match="reassigned"):
        review.dialogue_review(None, cfg, pts, "voice", "manifest")


@pytest.mark.parametrize("name", ["N", "旁白"])
def test_narrator_takes_accept_both_standard_and_external_role_ids(monkeypatch, name):
    from scripts import verify_dialogue_rhythm as rhythm

    take = {"role": name, "start": 0, "end": 30}
    result = {
        "frames": 30,
        "fps": 30,
        "inputs": {"voice": {"sha256": "voice"}},
        "cues": [{**take, "kind": "narration"}],
    }
    monkeypatch.setattr(rhythm, "verify", lambda *a, **kw: result)
    cfg = {"dialogue_takes": [take]}
    assert (
        review.dialogue_review(None, cfg, np.arange(30) / 30, "voice", "manifest")
        == result
    )

"""Exercise local blur evidence and the confirmed-repair CLI."""

import json
import shutil
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
import pytest

from lib import documentary_sharpness
from lib.frame_timeline import compile_timeline, shot_picture_input
from scripts import documentary


MEDIA = shutil.which("ffmpeg") and shutil.which("ffprobe")


def _pattern(blur=2.4):
    tile = Image.new("L", (96, 96), 54)
    paint = ImageDraw.Draw(tile)
    for x in range(12, 90, 16):
        paint.line((x, 0, x, 95), fill=208, width=5)
    frame = Image.new("L", (192, 96))
    frame.paste(tile, (0, 0))
    frame.paste(tile.filter(ImageFilter.GaussianBlur(blur)), (96, 0))
    return frame


def test_detail_and_face_track_gap_are_independent_signals():
    frame = np.asarray(_pattern())
    sharp = documentary_sharpness._detail(frame, (.02, .10, .47, .90))
    soft = documentary_sharpness._detail(frame, (.53, .10, .98, .90))
    assert sharp > documentary_sharpness.SOFT_DETAIL > soft > documentary_sharpness.SEVERE_DETAIL
    assert documentary_sharpness._detail(np.zeros_like(frame), (0, 0, 1, 1)) is None
    left, right = (.08, .15, .43, .8), (.55, .15, .9, .8)
    tracks = documentary_sharpness._tracks([[left, right], [left], [right, left]])
    assert [[i for i, _ in track] for track in tracks] == [[0, 1, 2], [0, 2]]


@pytest.mark.skipif(not MEDIA, reason="FFmpeg and FFprobe required")
def test_preview_requires_confirmation_and_exports_only_the_selected_repair(tmp_path, monkeypatch, capsys):
    # The selected ROI is explicit, so this test runs on hosts without Vision.
    monkeypatch.setattr(documentary_sharpness, "_vision_helper", lambda: (None, "test"))
    (tmp_path / "project.json").write_text("{}")
    video = tmp_path / "source.mp4"
    clear, soft = _pattern(0).tobytes(), _pattern().tobytes()
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "rawvideo", "-pixel_format", "gray",
                    "-video_size", "192x96", "-framerate", "12", "-i", "-", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", str(video)], input=clear * 12 + soft * 18 + clear * 6, check=True)
    plan = {"width": 192, "height": 96, "fps": 12, "duration_frames": 48, "title_cues": [],
            "shots": [{"id": "a", "source": "source.mp4", "asset_id": "archive", "at_frame": 0,
                       "source_in_ms": 500, "sharpness_regions": [{"id": "right", "box": [.53, .10, .98, .90]}]},
                      {"id": "b", "source": "source.mp4", "asset_id": "archive", "at_frame": 24}]}
    archive = {"subjects": [], "assets": [{"id": "archive", "path": "source.mp4", "kind": "original",
                                           "credit": "Test", "creation_record": "project.json"}]}
    plan_file, archive_file, report_file = (tmp_path / name for name in ("plan.json", "assets.json", "preflight.json"))
    plan_file.write_text(json.dumps(plan))
    archive_file.write_text(json.dumps(archive))
    base = ["--project", str(tmp_path), "--plan", str(plan_file), "--manifest", str(archive_file)]

    def call(operation, *flags):
        monkeypatch.setattr(sys, "argv", ["documentary.py", operation, *base, *flags])
        status = documentary.main()
        return status, json.loads(capsys.readouterr().out)

    code, result = call("preflight", "--report", str(report_file), "--sharpness-evidence", "evidence")
    assert code == 0 and result["titles"]["status"] == "pass" and result["picture_repeats"]["findings"]
    finding, = [row for row in result["local_sharpness"]["findings"] if row["kind"] == "region"]
    assert finding["shot_id"] == "a" and finding["repairable"]
    assert (finding["first_frame"], finding["end_frame"]) == (6, 24)
    assert (tmp_path / "evidence" / f"{finding['id']}.png").is_file()

    code, preview = call("sharpness-preview", "--from-report", str(report_file), "--finding", finding["id"],
                         "--review-dir", "review")
    assert code == 0 and preview["status"] == "awaiting_confirmation"
    scope = preview["proposal"]["application_scope"]
    assert (scope["first_frame"], scope["end_frame"], scope["shot_end_frame"]) == (6, 24, 24)
    assert json.loads(plan_file.read_text()) == plan and json.loads(archive_file.read_text()) == archive
    assert (tmp_path / "review/comparison.png").is_file()

    def luma(arguments):
        raw = subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", "-filter_complex_threads", "1",
                                       *arguments, "-frames:v", "24", "-f", "rawvideo", "-pix_fmt",
                                       "yuv420p", "-threads", "1", "-"])
        return np.frombuffer(raw, dtype=np.uint8).reshape(24, -1)[:, :192 * 96].reshape(24, 96, 192)

    shot = compile_timeline(tmp_path, plan)["shots"][0]
    picture_input, transform = shot_picture_input(video, shot, 12, (192, 96), tmp_path)
    before = luma([*picture_input, "-filter_complex", transform, "-map", "[base]"])
    after = luma(["-i", str(tmp_path / "review/candidate.mp4")])
    assert np.array_equal(before[:6], after[:6])
    assert np.array_equal(before[:, :, :96], after[:, :, :96])
    assert np.any(before[6:, :, 104:180] != after[6:, :, 104:180])

    apply_args = ["--approval", "review/approval.json", "--revision-dir", "revised", "--output", "final.mp4"]
    with pytest.raises(SystemExit) as exc:
        call("sharpness-apply", *apply_args, "--confirm", "wrong")
    assert exc.value.code == 1 and "confirmation code" in capsys.readouterr().err
    assert not (tmp_path / "revised").exists()

    comparison = tmp_path / "review/comparison.png"
    original = comparison.read_bytes()
    comparison.write_bytes(original + b"changed")
    with pytest.raises(SystemExit) as exc:
        call("sharpness-apply", *apply_args, "--confirm", preview["confirmation_code"])
    assert exc.value.code == 1 and "preview changed" in capsys.readouterr().err
    comparison.write_bytes(original)

    code, result = call("sharpness-apply", *apply_args, "--confirm", preview["confirmation_code"])
    assert code == 0 and result["status"] == "rendered", result.get("error")
    revised_plan = json.loads((tmp_path / "revised/plan.json").read_text())
    assert revised_plan["shots"][1] == plan["shots"][1]
    assert revised_plan["shots"][0]["source_in_ms"] == 0
    revised = result["result"]["timeline"]
    assert [shot["end_frame"] for shot in revised["shots"]] == [24, 48]
    assert (tmp_path / "final.mp4").is_file()


def _video(path, frames):
    first = frames[0]
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "rawvideo", "-pixel_format", "gray",
                    "-video_size", f"{first.width}x{first.height}", "-framerate", "24", "-i", "-",
                    "-c:v", "libx264", "-crf", "0", "-pix_fmt", "yuv420p", str(path)],
                   input=b"".join(image.tobytes() for image in frames), check=True)


@pytest.mark.skipif(not MEDIA, reason="FFmpeg and FFprobe required")
def test_dense_opening_and_turn_use_exact_frames(tmp_path, monkeypatch):
    monkeypatch.setattr(documentary_sharpness, "_vision_helper", lambda: (None, "test"))
    clear, soft = _pattern(0), _pattern()
    frames = [soft] * 5 + [clear] * 14 + [soft] * 4 + [clear] * 25
    _video(tmp_path / "face.mp4", frames)
    plan = {"width": 192, "height": 96, "fps": 24, "duration_frames": len(frames), "shots": [
        {"id": "paris", "source": "face.mp4", "at_frame": 0,
         "sharpness_regions": [{"id": "eye", "box": [.53, .1, .98, .9]}],
         "sharpness_focus": [{"id": "turn", "first_frame": 17, "end_frame": 26}]}]}
    timeline = compile_timeline(tmp_path, plan)
    report = documentary_sharpness.check_sharpness(tmp_path, timeline)
    assert not report["errors"]
    windows = report["dense_coverage"][0]["windows"]
    assert [(row["id"], row["sampled_frames"]) for row in windows] == [
        ("opening", 12), ("ending", 12), ("turn", 9)]
    rows = [row for row in report["findings"] if row["kind"] == "region"]
    assert [(row["first_frame"], row["end_frame"], row["sampling"]) for row in rows] == [
        (0, 5, "dense"), (19, 23, "dense")]
    plan["shots"][0]["sharpness_focus"][0]["end_frame"] = 49
    with pytest.raises(ValueError, match="shot-relative frames"):
        compile_timeline(tmp_path, plan)


@pytest.mark.skipif(not MEDIA, reason="FFmpeg and FFprobe required")
def test_approve_only_previewed_frames_and_reject_changed_action(tmp_path):
    from lib.documentary_assets import preflight
    from lib.sharpness_repair import apply_repair, preview_replacement

    frames = []
    for offset in range(16):
        im = Image.new("L", (192, 96), 30)
        ImageDraw.Draw(im).rectangle((offset * 8, 20, offset * 8 + 28, 70), fill=222)
        frames.append(im)
    _video(tmp_path / "source.mp4", frames)
    _video(tmp_path / "trial.mp4", frames[4:10])
    _video(tmp_path / "wrong.mp4", frames[5:11])
    plan = {"width": 192, "height": 96, "fps": 24, "duration_frames": 16, "shots": [
        {"id": "metro", "source": "source.mp4", "asset_id": "origin", "at_frame": 0,
         "action_locks": [{"id": "bag", "first_frame": 3, "end_frame": 12}]}]}
    manifest = {"subjects": [], "assets": [{"id": "origin", "path": "source.mp4", "kind": "original",
                                           "credit": "Test", "creation_record": "source.mp4"}]}
    timeline = compile_timeline(tmp_path, plan)

    def preview(name, end, folder):
        return preview_replacement(tmp_path, plan, manifest, timeline, "metro",
                                   tmp_path / name, 4, end, tmp_path / folder)

    with pytest.raises(ValueError, match="exactly 7 frames"):
        preview("trial.mp4", 11, "expanded")
    with pytest.raises(ValueError, match="Action lock bag changed"):
        preview("wrong.mp4", 10, "changed")
    assert not (tmp_path / "expanded").exists() and not (tmp_path / "changed").exists()
    receipt = preview("trial.mp4", 10, "approved")
    scope = receipt["proposal"]["application_scope"]
    assert (scope["first_frame"], scope["end_frame"], scope["preview_end_frame"]) == (4, 10, 16)
    assert receipt["proposal"]["action_locks"][0]["checked_frames"] == 9
    receipt_file = tmp_path / "approved/approval.json"
    artifact = json.loads(receipt_file.read_text())
    artifact["proposal"]["application_scope"]["end_frame"] = 11
    receipt_file.write_text(json.dumps(artifact))
    with pytest.raises(ValueError, match="confirmation code"):
        apply_repair(tmp_path, plan, manifest, timeline, receipt_file,
                     receipt["confirmation_code"], tmp_path / "tampered")
    artifact["proposal"]["application_scope"]["end_frame"] = 10
    receipt_file.write_text(json.dumps(artifact))
    result = apply_repair(tmp_path, plan, manifest, timeline, receipt_file,
                          receipt["confirmation_code"], tmp_path / "applied")
    assert json.loads((tmp_path / "applied/approved-repair.json").read_text())["applied_scope"] == scope
    saved_plan = json.loads((tmp_path / "applied/plan.json").read_text())
    saved_assets = json.loads((tmp_path / "applied/assets.json").read_text())
    revised = compile_timeline(tmp_path, saved_plan)
    assert result["status"] == "confirmed"
    assert revised["shots"][0]["end_frame"] == 16
    assert revised["shots"][0]["action_locks"] == timeline["shots"][0]["action_locks"]
    assert preflight(tmp_path, saved_assets, timeline=revised)["status"] == "pass"
    saved_plan["shots"][0]["source_in_ms"] = 42
    moved = compile_timeline(tmp_path, saved_plan)
    blocked = preflight(tmp_path, saved_assets, timeline=moved)
    assert blocked["status"] == "fail" and "application range" in blocked["issues"][0]

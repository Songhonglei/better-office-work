"""Focused regressions for exact edits and documentary release evidence."""
from fractions import Fraction
from pathlib import Path
import shutil
import subprocess
import wave

from PIL import Image
import pytest

from scripts import chapter_narration
from scripts.chapter_narration import prepare_chapters
from scripts.documentary import check_release
from scripts.mach3_batch import Batch
from scripts.narration_revision import atomic_json, digest, read
from tools.base_tool import ToolResult
from tools.video.video_compose import VideoCompose

FONT = next((file for file in (Path("/System/Library/Fonts/Helvetica.ttc"),
                              Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")) if file.is_file()), None)
MEDIA = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def project(path):
    atomic_json(path / "project.json", {})
    return path


def audio(path, seconds):
    with wave.open(str(path), "wb") as track:
        track.setparams((1, 2, 48000, 0, "NONE", ""))
        # Keep the visible end of the waveform unambiguously non-silent.
        track.writeframes((b"\x00\x08\x00\xf8" * 120) * round(seconds * 200))


def compose_args(root, plan, **extra):
    return {"operation": "compose", "output_path": str(root / "master.mp4"),
            "edit_decisions": {"render_runtime": "ffmpeg"}, "options": {"exact_timeline": plan}, **extra}


@pytest.mark.skipif(not MEDIA, reason="FFmpeg is required")
def test_short_title_blocks_export_and_exactly_three_seconds_can_span_a_cut(tmp_path):
    root = project(tmp_path)
    for color in ("red", "blue"):
        Image.new("RGB", (160, 90), color).save(root / f"{color}.png")
    title = {"id": "location", "first_frame": 4, "fade_from_frame": 33, "end_frame": 38}
    plan = {"width": 160, "height": 90, "fps": 10, "duration_frames": 40, "title_cues": [title],
            "shots": [{"id": "a", "source": "red.png", "at_frame": 0},
                      {"id": "b", "source": "blue.png", "at_frame": 20}]}
    tool = VideoCompose()
    inputs = compose_args(root, plan)
    result = tool.execute(inputs)
    assert not result.success and not (root / "master.mp4").exists()
    assert result.data["titles"]["titles"][0]["full_seconds"] == 2.9

    title["fade_from_frame"] = 34
    result = tool.execute(inputs)
    assert result.success, result.error
    assert result.data["documentary_preflight"]["titles"]["status"] == "pass"
    assert read(root / "master.timeline.json")["timeline"]["title_cues"] == [title]


@pytest.mark.skipif(not MEDIA, reason="FFmpeg is required")
def test_preflight_finds_reencoded_overlapping_trim_in_different_file(tmp_path):
    from lib.documentary_preflight import check_edit
    from lib.frame_timeline import compile_timeline

    ffmpeg = ["ffmpeg", "-nostdin", "-v", "error"]
    subprocess.run([*ffmpeg, "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=25:duration=5",
                    "-c:v", "libx264", str(tmp_path / "street.mp4")], check=True)
    subprocess.run([*ffmpeg, "-ss", "1.8", "-i", str(tmp_path / "street.mp4"), "-t", "1.6",
                    "-vf", "drawbox=x=0:y=0:w=70:h=15:color=black:t=fill",
                    "-c:v", "libx264", "-crf", "32", str(tmp_path / "insert.mp4")], check=True)
    Image.new("RGB", (160, 90), "blue").save(tmp_path / "other.png")
    plan = {"width": 160, "height": 90, "fps": 25, "duration_frames": 140,
            "shots": [{"id": "street", "source": "street.mp4", "at_frame": 0, "source_in_ms": 800},
                      {"id": "other", "source": "other.png", "at_frame": 75},
                      {"id": "insert", "source": "insert.mp4", "at_frame": 100}]}
    report = check_edit(tmp_path, compile_timeline(tmp_path, plan))
    assert report["status"] == "pass" and report["titles"]["status"] == "unverified"
    repeats = report["picture_repeats"]
    assert repeats["status"] == "review" and not repeats["errors"]
    finding, = repeats["findings"]
    assert finding["first"]["shot_id"] == "street" and finding["second"]["shot_id"] == "insert"
    assert finding["first"]["start_seconds"] == pytest.approx(1, abs=.2)
    assert finding["second"]["start_timecode"] == "00:04.000"


@pytest.mark.skipif(not MEDIA or FONT is None, reason="FFmpeg and a test font are required")
def test_exact_packets_caption_boundaries_audio_tail_and_cache(tmp_path, monkeypatch):
    from lib import asset_cache

    monkeypatch.setenv("OPENMONTAGE_ASSET_CACHE", "1")
    touched = []
    monkeypatch.setattr(asset_cache, "get_default_asset_cache", lambda: touched.append(True))
    root = project(tmp_path)
    for color in ("red", "blue", "green"):
        Image.new("RGB", (160, 90), color).save(root / f"{color}.png")
    srt, wav = root / "captions.srt", root / "mix.wav"
    srt.write_text("1\n00:00:00,000 --> 00:00:00,166\nFirst\n\n2\n00:00:00,233 --> 00:00:00,400\nSecond\n")
    audio(wav, 1)
    plan = {"width": 160, "height": 90, "fps": 30, "duration_frames": 30, "subtitle_font": str(FONT),
            "shots": [{"id": "a", "source": "red.png", "at_frame": 0},
                      {"id": "b", "source": "blue.png", "at_frame": 4},
                      {"id": "c", "source": "green.png", "at_frame": 17}]}
    inputs = compose_args(root, plan, audio_path=str(wav), subtitle_path=str(srt))
    tool = VideoCompose()
    result = tool.execute(inputs)
    assert result.success, result.error
    assert [row["cache_hit"] for row in result.data["shots"]] == [False, False, False]
    master = root / "master.mp4"
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(master), "-f", "rawvideo", "-pix_fmt", "gray", "-"])
    pixels = 160 * 90
    assert [i for i in range(30) if len(set(raw[i * pixels:(i + 1) * pixels])) > 8] == [0, 1, 2, 3, 4, 7, 8, 9, 10, 11]
    ts = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
                                  "packet=pts_time", "-of", "csv=p=0", str(master)], text=True)
    assert all(abs(float(line) - float(Fraction(index, 30))) < 1e-6 for index, line in enumerate(ts.splitlines()))
    tail = subprocess.check_output(["ffmpeg", "-v", "error", "-ss", "0.97", "-i", str(master),
                                    "-map", "0:a", "-f", "s16le", "-"])
    assert len(tail) >= 2800 and any(tail)
    Image.new("RGB", (160, 90), "yellow").save(root / "blue.png")
    result = tool.execute(inputs)
    assert result.success, result.error
    assert [row["cache_hit"] for row in result.data["shots"]] == [True, False, True]
    old_sha = digest(master)
    audio(wav, .5)
    failed = tool.execute(inputs)
    assert not failed.success and "more than one frame" in failed.error
    assert digest(master) == old_sha
    assert not touched


@pytest.mark.skipif(not MEDIA, reason="FFmpeg is required")
def test_selected_portrait_crop_and_release_inputs(tmp_path):
    root = project(tmp_path)
    for name in ["portrait", "group"]:
        Image.new("RGB", (240, 80), "gray").save(root / f"{name}.png")
    subjects = [{"id": "mentor"}]
    assets = [{"id": name, "kind": name, "path": name + ".png", "credit": "Archive",
               "source": "https://example.org/archive", "rights": {"status": "unverified"},
               "people": [{"subject": "mentor", "face": [.05, .2, .25, .7]}] +
                         ([{"subject": "friend", "face": [.55, .2, .7, .7]}] if name == "group" else [])}
              for name in ("portrait", "group")]
    archive = {"subjects": subjects, "assets": assets}
    plan = {"width": 120, "height": 120, "fps": 10, "duration_frames": 10, "burn_subtitles": False,
            "shots": [{"id": "a", "source": "portrait.png", "asset_id": "portrait", "at_frame": 0},
                      {"id": "b", "source": "group.png", "asset_id": "group", "at_frame": 5,
                       "crop": {"mode": "cover"}}]}
    inputs = compose_args(root, plan)
    inputs["options"]["documentary_manifest"] = archive
    tool = VideoCompose()
    result = tool.execute(inputs)
    assert not result.success and result.data["missing"] == [{"subject": "mentor", "need": "group"}]
    plan["shots"][1]["crop"] = {"mode": "contain"}
    wav, srt = root / "mix.wav", root / "captions.srt"
    audio(wav, 1)
    srt.write_text("1\n00:00:00,000 --> 00:00:00,800\nTest\n")
    inputs.update(audio_path=str(wav), subtitle_path=str(srt))
    result = tool.execute(inputs)
    assert result.success, result.error
    master = root / "master.mp4"
    video_sha = digest(master)
    sync = {"automated_status": "pass", "inputs": {key: {"sha256": digest(value)}
            for key, value in {"video": master, "reference_audio": wav, "subtitles": srt}.items()}}
    approved = {"status": "pass", "video_sha256": video_sha, "notes": "Reviewed fixture"}
    report = check_release(root, archive, master, sync, approved, approved)
    assert not report["publication_ready"] and report["checks"]["rights"] == "pending"
    for asset in assets:
        asset["rights"] = {"status": "cleared", "evidence": "Permission fixture"}
    assert check_release(root, archive, master, sync, approved, approved)["publication_ready"]
    sync["inputs"]["subtitles"]["sha256"] = "other"
    assert not check_release(root, archive, master, sync, approved, approved)["publication_ready"]


@pytest.mark.skipif(not MEDIA, reason="FFmpeg is required")
def test_chapter_no_speedup_and_audition_sample_binding(tmp_path):
    root = project(tmp_path)
    wav = root / "voice.wav"
    audio(wav, 1)
    request = {"model": "qwen-audio-3.0-tts-plus",
               "input": {"voice": "named-mentor", "text": "甲。乙。", "word_timestamp_enabled": True,
                         "instruction": "Reflective, measured delivery"}}
    words = [{"text": char, "begin_time": start, "end_time": end} for char, start, end in
             [("甲", 100, 320), ("乙", 550, 900)]]
    atomic_json(root / "request.json", request)
    atomic_json(root / "tts.json", {"events": [
        {"output": {"type": "sentence-end", "sentence": {"words": [word]}}} for word in words]})
    atomic_json(root / "asr.json", {"output": {"text": "甲。乙。", "sentence": {"words": words}}})
    take = {"audio": "voice.wav", "request": "request.json", "synthesis": "tts.json"}
    plan = {"selection": {"provider": "Token Plan", "model": request["model"], "voice": "named-mentor",
                          "reason": "Warm", "performance_direction": "Measured", "selection_status": "editor_selected"},
            "sample": {**take, "listening": {"status": "pass", "audio_sha256": "wrong", "notes": "Test fixture"}},
            "duration_ms": 1100, "lead_ms": 100, "tail_ms": 100,
            "chapters": [{**take, "id": "opening", "recognition": "asr.json", "budget_ms": 1000}]}
    plan_path = root / "chapters.json"
    atomic_json(plan_path, plan)
    with pytest.raises(ValueError, match="Listen to the named audition"):
        prepare_chapters(root, "first", plan_path)
    plan["sample"]["listening"]["audio_sha256"] = digest(wav)
    atomic_json(plan_path, plan)
    with pytest.raises(ValueError, match="needs 1200 ms"):
        prepare_chapters(root, "first", plan_path)
    assert not (root / "artifacts/narration-active.json").exists()
    plan["duration_ms"] = 1200
    atomic_json(plan_path, plan)
    manifest = read(prepare_chapters(root, "first", plan_path))
    timing = read(Path(manifest["files"]["timing"]["path"]))
    assert [page["startMs"] for page in timing["caption_pages"]] == [200, 650]
    assert timing["decoded_samples"] == 57600


@pytest.mark.skipif(not MEDIA, reason="FFmpeg is required")
def test_token_plan_audition_and_chapter_take_reuse(tmp_path, monkeypatch):
    root = project(tmp_path)
    request = root / "request.json"
    model = "qwen-audio-3.0-tts-plus"
    atomic_json(request, {"model": model, "input": {"voice": "named-mentor", "text": "甲。",
                "format": "wav", "instruction": "Warm", "word_timestamp_enabled": True}})
    calls = []
    words = [{"text": "甲", "begin_time": 100, "end_time": 600}]

    def token_plan(action, wav, result, env, saved=None):
        calls.append((action, env))
        if action == "synthesize":
            audio(wav, 1)
            atomic_json(result, {"events": [{"output": {"type": "sentence-end", "sentence": {"words": words}}}]})
        else:
            atomic_json(result, {"output": {"text": "甲。", "sentence": {"words": words}}})

    monkeypatch.setattr(chapter_narration, "_token_plan", token_plan)
    env = root / "account.env"
    sample = chapter_narration.audition(root, "test", request, env)
    assert chapter_narration.audition(root, "test", request, env)["cached"]
    plan = root / "plan.json"
    atomic_json(plan, {"selection": {"provider": "Token Plan", "model": model, "voice": "named-mentor",
                "reason": "Warm", "performance_direction": "Measured", "selection_status": "editor_selected"},
                "sample": {**sample, "listening": {"status": "pass", "notes": "Fixture",
                                                   "audio_sha256": sample["audio_sha256"]}}})
    first = chapter_narration.generate_take(root, "chapter-1", plan, request, env)
    second = chapter_narration.generate_take(root, "chapter-1", plan, request, env)
    assert second["cached"] and first["audio_sha256"] == second["audio_sha256"]
    assert read(root / first["recognition_input"])["audio_sha256"] == first["audio_sha256"]
    assert calls == [("synthesize", env), ("synthesize", env), ("recognize", env)]


def test_mac_batch_never_resubmits_unknown_or_running_takes(tmp_path):
    root = project(tmp_path)
    calls = []
    states = {"missing": "submission_unknown", "working": "running", "failed": "failed"}

    class Adapter:
        def execute(self, inputs):
            job = Path(inputs["job_path"])
            name = job.parent.parent.name
            action = inputs["job_action"]
            calls.append((name, action))
            if action == "submit":
                atomic_json(job, {"reserved": True})
                if name == "missing":
                    return ToolResult(success=False, error="Disconnected during POST")
                return ToolResult(success=True, data={"state": "submitted", "prompt_id": name})
            return ToolResult(success=True, data={"state": states[name]})

    batch = Batch(root, "test", Adapter())
    batch.initialize({"shots": [{"id": name, "request": {"prompt": "test"}} for name in states]})
    batch.operate("submit")
    batch.operate("status")
    batch.operate("submit")
    for shot in ("working", "missing"):
        with pytest.raises(ValueError, match="confirmed execution failure"):
            batch.operate("retry", shot_id=shot)
    batch.operate("retry", shot_id="failed")
    assert calls.count(("missing", "submit")) == calls.count(("working", "submit")) == 1
    assert calls.count(("failed", "submit")) == 2

import hashlib
import json
from unittest.mock import patch

import pytest

from lib.narration_quality import validate_production_narration
from tools.base_tool import ToolResult
from tools.video.video_compose import VideoCompose


@pytest.fixture
def export(tmp_path):
    project = tmp_path.resolve()

    def write(name, value):
        file = project / name
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_text(json.dumps(value))
        return file

    write("project.json", {"pipeline_type": "cinematic", "narration_required": True})
    request = "artifacts/request.json"
    synthesis = "artifacts/synthesis.json"
    recognition = "artifacts/recognition.json"
    write(request, {"model": "qwen-audio-3.0-tts-plus", "input": {
        "voice": "longanlingxin", "text": "A script.", "instruction": "Reflective narration",
        "word_timestamp_enabled": True,
    }})
    write(synthesis, {"events": [{"output": {"type": "sentence-end", "sentence": {"words": ["timed"]}}}]})
    write(recognition, {"output": {"text": "A script.", "sentence": {"words": ["timed"]}}})
    write("assets/sample.wav", "sample fixture")
    audio = write("assets/mix.wav", "mixed audio fixture")
    subtitles = write("assets/subtitles.srt", "subtitles fixture")
    evidence = {
        "selection": {"provider": "token_plan", "model": "qwen-audio-3.0-tts-plus", "voice": "longanlingxin",
                      "reason": "Warm delivery", "performance_direction": "Quiet opening and warm close",
                      "selection_status": "editor_selected"},
        "sample": {"request": request, "synthesis": synthesis, "audio": "assets/sample.wav"},
        "takes": [{"request": request, "synthesis": synthesis, "recognition": recognition}],
        **{role: {"path": str(path.relative_to(project)), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
           for role, path in (("mix", audio), ("subtitles", subtitles))},
    }
    path = write("artifacts/production-narration.json", evidence)
    inputs = {"operation": "compose", "output_path": str(project / "renders/final.mp4"),
              "audio_path": str(audio), "edit_decisions": {"subtitles": {"source": str(subtitles)}}}
    return project, inputs, path, evidence


def test_production_narration_checks_every_video_entry_point(export):
    _, inputs, path, _ = export
    validate_production_narration(inputs)
    renderer = VideoCompose()
    for operation, handler in [("compose", "_compose"), ("render", "_render"), ("remotion_render", "_remotion_render")]:
        with patch.object(renderer, handler, return_value=ToolResult(success=True)) as call:
            assert renderer.execute({**inputs, "operation": operation}).success
            call.assert_called_once()
    path.unlink()
    with patch.object(renderer, "_compose") as call:
        result = renderer.execute(inputs)
        assert not result.success
        assert "production-narration.json" in result.error
        call.assert_not_called()


@pytest.mark.parametrize("changes", [
    {"provider": "piper_tts"},
    {"voice": "default"},
    {"model": "macOS say"},
    {"selection_status": "pending"},
])
def test_production_narration_rejects_unapproved_and_draft_choices(export, changes):
    _, inputs, path, evidence = export
    evidence["selection"].update(changes)
    path.write_text(json.dumps(evidence))
    with pytest.raises(ValueError):
        validate_production_narration(inputs)


def test_stale_mix_and_missing_asr_fail_but_music_only_can_still_render(export):
    project, inputs, _, _ = export
    mix = project / "assets/mix.wav"
    mix.write_bytes(b"replacement")
    with pytest.raises(ValueError, match="verified narration mix"):
        validate_production_narration(inputs)
    (project / "artifacts/recognition.json").unlink()
    with pytest.raises(ValueError, match="recognition.json"):
        validate_production_narration(inputs)
    (project / "project.json").write_text('{"pipeline_type":"cinematic"}')
    validate_production_narration(inputs)
    with pytest.raises(ValueError, match="recognition.json"):
        validate_production_narration({**inputs, "asset_manifest": {"assets": [{"type": "narration"}]}})


def test_dialogue_checks_each_role_against_its_own_selection(export):
    project, inputs, path, evidence = export
    dialogue = dict(evidence["selection"], voice="longanlufeng")
    evidence["dialogue"] = {"Z": dialogue}
    line = dict(evidence["takes"][0], role="Z")
    evidence["takes"].append(line)
    path.write_text(json.dumps(evidence))
    with pytest.raises(ValueError, match="voice"):
        validate_production_narration(inputs)
    request = json.loads((project / line["request"]).read_text())
    request["input"]["voice"] = dialogue["voice"]
    line["request"] = "artifacts/dialogue.json"
    (project / line["request"]).write_text(json.dumps(request))
    path.write_text(json.dumps(evidence))
    validate_production_narration(inputs)
    line["role"] = "unknown"
    path.write_text(json.dumps(evidence))
    with pytest.raises(ValueError):
        validate_production_narration(inputs)

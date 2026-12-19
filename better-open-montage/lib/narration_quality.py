"""Production narration evidence for OpenMontage video exports."""

import hashlib
import json
from pathlib import Path
import re


def _json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _project_file(project, value):
    if not isinstance(value, str) or not value:
        raise ValueError("Production narration requires a project-local evidence file")
    path = (project / value).resolve()
    if not path.is_relative_to(project) or not path.is_file() or not path.stat().st_size:
        raise ValueError(f"Missing or invalid narration evidence: {value}")
    return path


def _fingerprint(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _chosen_voice(selection):
    fields = ("provider", "model", "voice", "reason", "performance_direction", "selection_status")
    if any(not isinstance(selection.get(key), str) or not selection[key].strip() for key in fields):
        raise ValueError("Choose a named voice and document why it fits and how it should perform")
    if selection["selection_status"] not in {"editor_selected", "user_confirmed"}:
        raise ValueError("Confirm the voice and performance direction when selection is unresolved")
    names = " ".join(selection[key].lower() for key in ("provider", "model", "voice"))
    placeholders = {"default", "auto", "system", "system_default", "system default"}
    draft_engines = {"say", "macos", "system", "piper", "espeak", "pyttsx3", "flite", "festival"}
    if selection["voice"].lower().strip() in placeholders or draft_engines.intersection(
        re.findall(r"[a-z0-9]+", names)
    ):
        raise ValueError("Production narration cannot use system, placeholder, or draft TTS")
    return selection["model"], selection["voice"]


def _check_request(request, selected):
    parameters = request.get("input", {})
    if (request.get("model"), parameters.get("voice")) != selected:
        raise ValueError("Narration request does not match the selected model and named voice")
    if not parameters.get("text") or not parameters.get("instruction"):
        raise ValueError("Narration requests require exact text and performance instructions")
    if parameters.get("word_timestamp_enabled") is not True:
        raise ValueError("Request measured word timestamps for production narration")


def _check_synthesis(project, take, selected):
    _check_request(_json(_project_file(project, take["request"])), selected)
    tts = _json(_project_file(project, take["synthesis"]))
    if not any(
        row.get("output", {}).get("type") == "sentence-end"
        and row["output"].get("sentence", {}).get("words")
        for row in tts.get("events", ())
    ):
        raise ValueError("Production narration is missing completed TTS timestamps")


def narration_project(inputs):
    """Find a project that declares production narration for this export."""
    output = inputs.get("output_path")
    if not output:
        return
    output = Path(output).resolve()
    project = next((parent for parent in output.parents if (parent / "project.json").is_file()), None)
    if project is None:
        return
    marker = _json(project / "project.json")
    assets = (inputs.get("asset_manifest") or {}).get("assets", ())
    declared = any(asset.get("type") == "narration" for asset in assets)
    if not marker.get("narration_required") and not (marker.get("pipeline_type") == "cinematic" and declared):
        return
    return project


def validate_production_narration(inputs):
    """Reject unproven narration in declared cinematic exports, including direct compose."""
    project = narration_project(inputs)
    if project is None:
        return
    evidence = _json(_project_file(project, "artifacts/production-narration.json"))
    if evidence.get("revision"):
        from scripts.narration_revision import active_revision

        _, active = active_revision(project)
        current = active.get("production_narration", {})
        if (evidence["revision"] != active["revision"] or
                any(evidence.get(name) != current.get(name) for name in ("selection", "sample", "takes"))):
            raise ValueError("Production narration evidence does not match the active chapter revision")
    selected = _chosen_voice(evidence["selection"])
    sample = evidence["sample"]
    _project_file(project, sample["audio"])
    _check_synthesis(project, sample, selected)
    if not evidence["takes"]:
        raise ValueError("Production narration requires TTS and independent ASR results")
    dialogue = evidence.get("dialogue", {})
    if dialogue and evidence.get("revision"):
        raise ValueError("Chapter revision voice selection must match the active narration")
    for take in evidence["takes"]:
        role = take.get("role", "N")
        chosen = selected
        if dialogue and role != "N":
            chosen = _chosen_voice(dialogue.get(role, {}))
        _check_synthesis(project, take, chosen)
        asr = _json(_project_file(project, take["recognition"])).get("output", {})
        if not asr.get("text") or not asr.get("sentence", {}).get("words"):
            raise ValueError("Production narration is missing independent ASR timestamps")

    subtitle_source = (inputs.get("edit_decisions") or {}).get("subtitles", {}).get("source")
    for role, actual in (("mix", inputs.get("audio_path")), ("subtitles", subtitle_source)):
        record = evidence[role]
        path = _project_file(project, record["path"])
        if not actual or Path(actual).resolve() != path or _fingerprint(path) != record["sha256"]:
            raise ValueError(f"Render must use the verified narration {role}; rebuild it after any voice change")

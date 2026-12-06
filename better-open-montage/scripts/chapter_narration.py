"""Audition named Token Plan voices and assemble measured chapter revisions."""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

from lib.documentary_assets import project_path
from lib.narration_quality import _check_request, _check_synthesis, _chosen_voice
from scripts.align_narration import PUNCTUATION, RATE, normalize, timestamp
from scripts.narration_revision import activate, atomic_json, digest, project_lock, project_root, read


def _id(value):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", value):
        raise ValueError("Use a short audition/chapter/revision ID")
    return value


def _decode(path):
    result = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:a:0",
                             "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"], check=True,
                            capture_output=True, timeout=120)
    data = result.stdout
    if not data or len(data) % 2 or not any(data):
        raise ValueError(f"No usable decoded narration: {path.name}")
    return data


def _token_plan(operation, audio, response, env_file, saved=None):
    command = [sys.executable, str(Path(__file__).with_name("token_plan_speech.py")), operation,
               "--audio", str(audio), "--result", str(response)]
    if saved:
        command += ["--request", str(saved)]
    if env_file:
        command += ["--env-file", str(env_file)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=360)
    if result.returncode:
        detail = (result.stdout.strip() or result.stderr.strip())[-400:]
        raise ValueError(f"Token Plan {operation} failed; see {response}. {detail}")


def _generate_audio(project, folder, request, selected, env_file, *, recognize=False):
    _check_request(request, selected)
    if not normalize(request["input"]["text"], {}) or request["input"].get("format", "wav") != "wav":
        raise ValueError("Supply representative text and request WAV audio")
    if not selected[0].startswith("qwen-audio-"):
        raise ValueError("Use a Qwen Token Plan voice model")
    saved, response, audio, asr = (folder / name for name in
                                  ("request.json", "synthesis.json", "take.wav", "recognition.json"))
    with project_lock(project):
        if saved.exists() and read(saved) != request:
            raise ValueError("Use a new audition ID for a changed voice, script or performance direction")
        cached = response.exists() or audio.exists()
        if not cached:
            atomic_json(saved, request)
            _token_plan("synthesize", audio, response, env_file, saved)
        if not all(path.is_file() for path in (saved, audio, response)):
            outcome = read(response).get("code") if response.exists() else None
            raise ValueError(f"Saved audition has no complete audio ({outcome or 'pending or unknown'}): {response}")
        files = {"audio": str(audio.relative_to(project)), "request": str(saved.relative_to(project)),
                 "synthesis": str(response.relative_to(project))}
        _check_synthesis(project, files, selected)
        samples = len(_decode(audio)) // 2
        if recognize:
            receipt = folder / "recognition-input.json"
            sha = digest(audio)
            if asr.exists():
                if not receipt.exists() or read(receipt)["audio_sha256"] != sha:
                    raise ValueError("Existing recognition belongs to different audio")
            else:
                atomic_json(receipt, {"audio_sha256": sha, "model": "qwen-audio-3.0-asr-flash"})
                _token_plan("recognize", audio, asr, env_file)
            if not read(asr).get("output", {}).get("sentence", {}).get("words"):
                raise ValueError(f"No usable recognition evidence: {asr}")
            files.update(recognition=str(asr.relative_to(project)),
                         recognition_input=str(receipt.relative_to(project)))
        return {**files, "model": selected[0], "voice": selected[1], "cached": cached,
                "audio_sha256": digest(audio), "decoded_ms": round(samples * 1000 / RATE)}


def audition(project, sample_id, request_path, env_file=None):
    """Generate once or return the verified cached sample for the same request."""
    project = project_root(project)
    request = read(request_path)
    selected = _chosen_voice({"provider": "Alibaba Cloud Token Plan", "model": request.get("model"),
        "voice": request.get("input", {}).get("voice"), "reason": "candidate audition",
        "performance_direction": request.get("input", {}).get("instruction"), "selection_status": "editor_selected"})
    folder = project_path(project, f"assets/audio/auditions/{_id(sample_id)}")
    return {**_generate_audio(project, folder, request, selected, env_file), "listening_status": "pending"}


def _approved_sample(project, plan):
    selected = _chosen_voice(plan["selection"])
    sample = plan["sample"]
    audio = project_path(project, sample["audio"])
    _check_synthesis(project, sample, selected)
    listening = sample.get("listening", {})
    if (listening.get("status") != "pass" or listening.get("audio_sha256") != digest(audio)
            or not listening.get("notes", "").strip()):
        raise ValueError("Listen to the named audition and record approval for its exact audio before generating chapters")
    return selected


def generate_take(project, take_id, plan_path, request_path, env_file=None):
    project = project_root(project)
    plan = read(project_path(project, str(plan_path)))
    selected = _approved_sample(project, plan)
    folder = project_path(project, f"assets/audio/chapter-takes/{_id(take_id)}")
    return _generate_audio(project, folder, read(request_path), selected, env_file, recognize=True)


def _optional_ms(data, key, default=0, *, positive=False):
    value = data.get(key, default)
    if type(value) is not int or value < int(positive):
        raise ValueError(f"{key} must be an integer number of milliseconds")
    return value


def _timed_words(words, replacements):
    begin, end, cursor, previous = {}, {}, 0, 0
    pieces = []
    for word in words:
        value = normalize(word["text"], replacements)
        if not value:
            continue
        first, last = word["begin_time"], word["end_time"]
        if not (0 <= previous <= first < last):
            raise ValueError("Provider timing is not monotonic and non-overlapping")
        begin[cursor] = first
        cursor += len(value)
        end[cursor] = last
        previous = last
        pieces.append(value)
    if not pieces:
        raise ValueError("No spoken words with provider timestamps")
    return "".join(pieces), begin, end


def _provider_take(project, chapter, selected, input_paths):
    label = _id(chapter["id"])
    paths = {key: project_path(project, chapter[key]) for key in ("audio", "request", "synthesis", "recognition")}
    for role, path in paths.items():
        input_paths[f"{label}_{role}"] = path
    _check_synthesis(project, chapter, selected)
    script = read(paths["request"])["input"]["text"]
    native = [word for event in read(paths["synthesis"])["events"]
              if event.get("output", {}).get("type") == "sentence-end"
              for word in event["output"].get("sentence", {}).get("words", [])]
    native_text, starts, ends = _timed_words(native, {})
    script_text = normalize(script, {})
    # Native timing indexes stay in the original text. Only same-length reviewed
    # equivalents can change it. ASR can use length-changing digit equivalents.
    native_equivalents = chapter.get("native_equivalents", {})
    if (native_equivalents or chapter.get("asr_equivalents")) and not chapter.get("equivalence_notes", "").strip():
        raise ValueError(f"{label}: explain reviewed text equivalents")
    if any(len(normalize(k, {})) != len(normalize(v, {})) for k, v in native_equivalents.items()):
        raise ValueError("Native equivalents must preserve the timed character count")
    if normalize(native_text, native_equivalents) != normalize(script_text, native_equivalents):
        raise ValueError(f"{label}: timed TTS text differs from the script")

    response = read(paths["recognition"])["output"]
    if chapter.get("recognition_input"):
        receipt = read(input_paths[f"{label}_recognition_input"])
        if receipt.get("audio_sha256") != digest(paths["audio"]) or receipt.get("model") == selected[0]:
            raise ValueError(f"{label}: recognition evidence does not match this take")
    equivalents = chapter.get("asr_equivalents", {})
    expected = normalize(script, equivalents)
    asr_words = response["sentence"]["words"]
    asr_raw, asr_start, asr_end = _timed_words(asr_words, {})
    if normalize(response["text"], equivalents) != expected or normalize(asr_raw, equivalents) != expected:
        raise ValueError(f"{label}: independent ASR differs from the script; review or resynthesize this chapter")

    cues = chapter.get("captions")
    if cues is None:
        punctuation = re.escape(PUNCTUATION)
        cues = [piece.strip() for piece in re.findall(fr"[^{punctuation}]+[{punctuation}]*", script)]
        # A comma or dot between digits splits the default pieces, so use a
        # deliberate caption list for such scripts to keep the value together.
        cues = [piece for piece in cues if normalize(piece, {})]
    if not isinstance(cues, list) or normalize("".join(cues), {}) != script_text:
        raise ValueError(f"{label}: captions must cover the script exactly")
    measured_text, measured_starts, measured_ends = _timed_words(asr_words, equivalents)
    pages, cursor, canonical_cursor = [], 0, 0
    for cue in cues:
        stop = cursor + len(normalize(cue, {}))
        if cursor not in starts or stop not in ends or stop <= cursor:
            raise ValueError(f"{label}: caption splits a native timing unit: {cue}")
        canonical_stop = canonical_cursor + len(normalize(cue, equivalents))
        comparison = None
        if (measured_text == expected and canonical_cursor in measured_starts and canonical_stop in measured_ends):
            comparison = {"start_ms": round(measured_starts[canonical_cursor] - starts[cursor]),
                          "end_ms": round(measured_ends[canonical_stop] - ends[stop])}
        pages.append({"word": cue, "startMs": round(starts[cursor]), "endMs": round(ends[stop]),
                      "pageBreakAfter": True, "asr_edge_difference": comparison})
        cursor = stop
        canonical_cursor = canonical_stop
    pcm = _decode(paths["audio"])
    decoded_samples = len(pcm) // 2
    decoded_ms = decoded_samples * 1000 / RATE
    if max(pages[-1]["endMs"], max(asr_end.values())) > decoded_ms + 1:
        raise ValueError(f"{label}: timestamps extend beyond decoded audio")
    budget = _optional_ms(chapter, "budget_ms", (decoded_samples * 1000 + RATE - 1) // RATE, positive=True)
    discrepancy = {"start_ms": round(min(asr_start.values()) - pages[0]["startMs"]),
                   "end_ms": round(max(asr_end.values()) - pages[-1]["endMs"])}
    flagged = [i for i, page in enumerate(pages, 1) if page["asr_edge_difference"] is None
               or any(abs(value) > 150 for value in page["asr_edge_difference"].values())]
    return label, pcm, pages, {"id": label, "decoded_ms": round(decoded_ms), "budget_ms": budget,
                              "over_budget_ms": max(0, (decoded_samples * 1000 + RATE - 1) // RATE - budget),
                              "asr_edge_difference": discrepancy,
                              "flagged_caption_indices": flagged,
                              "review_required": bool(flagged) or any(abs(value) > 150 for value in discrepancy.values())}


def prepare_chapters(project, revision, plan_path):
    """Activate a chapter revision only after validating the script, samples and time budget."""
    project = project_root(project)
    plan_path = project_path(project, str(plan_path))
    plan = read(plan_path)
    selected = _approved_sample(project, plan)
    sample = plan["sample"]
    inputs = {"plan": plan_path, **{f"sample_{role}": project_path(project, sample[role])
                                    for role in ("audio", "request", "synthesis")}}
    chapters = plan["chapters"]
    if not chapters or len({c["id"] for c in chapters}) != len(chapters):
        raise ValueError("Supply at least one chapter with a unique ID")
    total = _optional_ms(plan, "duration_ms", None, positive=True) * RATE // 1000
    cursor = _optional_ms(plan, "lead_ms") * RATE // 1000
    gap = _optional_ms(plan, "gap_ms") * RATE // 1000
    tail = _optional_ms(plan, "tail_ms") * RATE // 1000
    # Hash before reading so a concurrent edit cannot pair changed evidence
    # with audio generated from the previous bytes.
    for chapter in chapters:
        for role in ("audio", "request", "synthesis", "recognition"):
            inputs[f"{_id(chapter['id'])}_{role}"] = project_path(project, chapter[role])
        if chapter.get("recognition_input"):
            inputs[f"{_id(chapter['id'])}_recognition_input"] = project_path(project, chapter["recognition_input"])
    files = {name: {"path": str(path), "sha256": digest(path)} for name, path in inputs.items()}
    _decode(inputs["sample_audio"])
    takes = [_provider_take(project, chapter, selected, inputs) for chapter in chapters]
    spoken = sum(len(pcm) // 2 for _, pcm, _, _ in takes)
    needed = cursor + spoken + gap * (len(takes) - 1) + tail
    chapter_reports = [row[-1] for row in takes]
    if needed > total or any(row["over_budget_ms"] for row in chapter_reports):
        details = ", ".join(f"{row['id']} {row['decoded_ms']}ms (budget {row['budget_ms']}ms)" for row in chapter_reports)
        raise ValueError(f"Narration needs {needed * 1000 / RATE:.0f} ms. Edit over-budget chapters before rendering; {details}")

    revision = _id(revision)
    directory = project_path(project, f"revisions/{revision}")
    with project_lock(project):
        directory.parent.mkdir(parents=True, exist_ok=True)
        if directory.exists():
            raise ValueError(f"Revision already exists: {revision}")
        if any(digest(path) != files[name]["sha256"] for name, path in inputs.items()):
            raise ValueError("Narration inputs changed during preparation")
        with tempfile.TemporaryDirectory(dir=directory.parent, prefix=f".{revision}-") as staging:
            result = Path(staging) / "ready"
            outputs = {"narration": "assets/audio/narration.wav", "subtitles": "assets/subtitles.srt",
                       "timing": "artifacts/caption-timing.json", "transcript": "artifacts/narration-transcript.json"}
            for value in outputs.values():
                (result / value).parent.mkdir(parents=True, exist_ok=True)
            all_pages = []
            with wave.open(str(result / outputs["narration"]), "wb") as stream:
                stream.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
                stream.writeframes(b"\0\0" * cursor)
                for i, (label, pcm, pages, report) in enumerate(takes):
                    report.update(start_sample=cursor, end_sample=cursor + len(pcm) // 2)
                    offset = cursor * 1000 / RATE
                    for page in pages:
                        all_pages.append({**page, "chapter": label, "startMs": round(page["startMs"] + offset),
                                          "endMs": round(page["endMs"] + offset)})
                    stream.writeframes(pcm)
                    cursor += len(pcm) // 2
                    if i + 1 < len(takes):
                        stream.writeframes(b"\0\0" * gap)
                        cursor += gap
                stream.writeframes(b"\0\0" * (total - cursor))
            (result / outputs["subtitles"]).write_text("\n\n".join(
                f"{i}\n{timestamp(page['startMs'])} --> {timestamp(page['endMs'])}\n{page['word']}"
                for i, page in enumerate(all_pages, 1)) + "\n", encoding="utf-8")
            atomic_json(result / outputs["timing"], {"caption_pages": all_pages, "sample_rate": RATE,
                        "decoded_samples": total, "timestamp_source": "native-tts"})
            atomic_json(result / outputs["transcript"], {"word_timestamps": [{"word": page["word"],
                        "start": page["startMs"] / 1000, "end": page["endMs"] / 1000} for page in all_pages],
                        "timestamp_source": "native-tts"})
            files.update({key: {"path": str(directory / value), "sha256": digest(result / value)}
                          for key, value in outputs.items()})
            result.replace(directory)
        path = directory / "revision.json"
        manifest = {"version": "1.0", "revision": revision, "files": files, "mix": None, "downstream_review": "unverified",
                    "timing_comparison": {"selected_source": "native-tts", "chapters": chapter_reports,
                                          "review_required": any(row["review_required"] for row in chapter_reports)},
                    "production_narration": {"selection": plan["selection"], "sample": sample,
                                 "takes": [{key: chapter[key] for key in ("audio", "request", "synthesis", "recognition")}
                                           for chapter in chapters]}}
        activate(project, path, manifest)
    return path

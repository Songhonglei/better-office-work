#!/usr/bin/env python3
"""Build sample-exact narration and ASR-aligned captions from the local workflow.

Dependencies: numpy and ffmpeg. Inputs are cached JSON/audio; no cloud requests.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import subprocess
import unicodedata
import wave

import numpy as np

RATE = 48000
PUNCTUATION = "，。！？；、,.!?;\n"


def normalize(text: str, replacements: dict) -> str:
    for before, after in sorted(replacements.items(), key=lambda pair: -len(pair[0])):
        if not before or not isinstance(after, str):
            raise ValueError("Normalization must map nonempty strings to strings")
        text = text.replace(before, after)
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def aligned_phrases(request: dict, synthesis: dict, asr: dict, offset_ms: int,
                    replacements: dict) -> list[dict]:
    completed = [event["output"]["sentence"]["words"] for event in synthesis["events"]
                 if event.get("output", {}).get("type") == "sentence-end"
                 and event.get("output", {}).get("sentence", {}).get("words")]
    if len(completed) != 1:
        raise ValueError("Expected one continuous utterance with final native timestamps")
    words = completed[0]
    approved = normalize(request["input"]["text"], replacements)
    if not approved or normalize("".join(w["text"] for w in words), replacements) != approved:
        raise ValueError("Native timestamp text does not match the narration script")
    output = asr["output"]
    if normalize(output["text"], replacements) != approved:
        raise ValueError("Independent ASR does not match the narration script")
    starts, ends, recognized = {}, {}, ""
    previous_end = 0
    for word in output["sentence"]["words"]:
        text = normalize(word["text"], replacements)
        if not text:
            continue
        start, end = float(word["begin_time"]), float(word["end_time"])
        if not all(map(math.isfinite, (start, end))) or not 0 <= previous_end <= start < end:
            raise ValueError("ASR timestamps must be ordered, finite and non-overlapping")
        starts[len(recognized)] = start
        recognized += text
        ends[len(recognized)] = end
        previous_end = end
    if recognized != approved:
        raise ValueError("ASR word text does not cover the approved script")
    # Use approved punctuation and spelling. Provider tokens only establish timing.
    script = request["input"]["text"]
    phrases = []
    start = 0
    for index, character in enumerate(script):
        numeric_separator = (
            character in ".,"
            and 0 < index < len(script) - 1
            and script[index - 1].isdigit() and script[index + 1].isdigit()
        )
        if character in PUNCTUATION and not numeric_separator:
            phrase = script[start:index + 1].strip()
            if phrases and not normalize(phrase, replacements):
                phrases[-1] += phrase
            else:
                phrases.append(phrase)
            start = index + 1
    phrases.append(script[start:].strip())
    result, cursor = [], 0
    for phrase in phrases:
        text = normalize(phrase, replacements)
        if not text:
            continue
        stop = cursor + len(text)
        if cursor not in starts or stop not in ends:
            raise ValueError("Caption boundary splits an ASR unit; obtain finer alignment, do not estimate character timing")
        result.append({"word": phrase, "startMs": round(starts[cursor] + offset_ms),
                       "endMs": round(ends[stop] + offset_ms), "pageBreakAfter": True})
        cursor = stop
    if cursor != len(approved):
        raise ValueError("Caption phrases do not cover the script")
    return result


def apply_reviewed_timings(pages: list[dict], review: dict, asr_path: Path) -> list[dict]:
    """Apply explicitly reviewed global edges to the ASR-derived cue list."""
    if review["asr_sha256"] != hashlib.sha256(asr_path.read_bytes()).hexdigest():
        raise ValueError("Timing review refers to a different ASR response")
    result = [page.copy() for page in pages]
    seen = set()
    for change in review["changes"]:
        cue = change["cue"]
        if type(cue) is not int or not 1 <= cue <= len(result) or cue in seen:
            raise ValueError("Timing review requires unique, valid one-based cue numbers")
        seen.add(cue)
        page = result[cue - 1]
        if page["word"] != change["text"] or not change["evidence"].strip():
            raise ValueError("Timing review requires the exact approved cue text and evidence")
        if not any(key in change for key in ("startMs", "endMs")):
            raise ValueError("Timing review must specify at least one revised edge")
        for key in ("startMs", "endMs"):
            if key in change:
                if type(change[key]) is not int:
                    raise ValueError("Reviewed edges must be integer milliseconds")
                page[key] = change[key]
    previous_end = 0
    for page in result:
        if not 0 <= previous_end <= page["startMs"] < page["endMs"]:
            raise ValueError("Reviewed cue edges must be ordered and non-overlapping")
        previous_end = page["endMs"]
    return result


def timestamp(ms: int) -> str:
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--audio", type=Path, required=True, help="Clean dry voice, beginning at local zero")
    parser.add_argument("--tts-request", type=Path, required=True)
    parser.add_argument("--tts-response", type=Path, required=True)
    parser.add_argument("--asr-response", type=Path, required=True)
    parser.add_argument("--duration", type=float, default=30)
    parser.add_argument("--offset-ms", type=int, default=600)
    parser.add_argument("--normalization-json", type=Path, help='Explicit verified text equivalents, e.g. {"三十三":"33"}')
    parser.add_argument("--timing-review", type=Path, help="Reviewed cue-edge changes bound to the original ASR hash")
    args = parser.parse_args()
    if not math.isfinite(args.duration) or args.duration <= 0 or args.offset_ms < 0:
        parser.error("Duration must be finite and positive; offset must be nonnegative")
    outputs = [args.project / name for name in ("assets/audio/narration.wav", "assets/subtitles.srt",
               "artifacts/caption-timing.json", "artifacts/narration-transcript.json")]
    if any(path.exists() for path in outputs):
        parser.error("Alignment output exists; use a new project/output workspace")
    load = lambda path: json.loads(path.read_text())
    replacements = load(args.normalization_json) if args.normalization_json else {}
    request, synthesis, asr = map(load, (args.tts_request, args.tts_response, args.asr_response))
    pages = aligned_phrases(request, synthesis, asr, args.offset_ms, replacements)
    if args.timing_review:
        pages = apply_reviewed_timings(pages, load(args.timing_review), args.asr_response)
    try:
        decoded = subprocess.run(["ffmpeg", "-v", "error", "-i", str(args.audio), "-map", "0:a:0",
                                  "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"],
                                 capture_output=True, check=True).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        parser.exit(1, "Cannot decode dry narration; check the audio and FFmpeg installation. No outputs written.\n")
    samples = np.frombuffer(decoded, dtype="<i2").astype(float) / 32768
    offset, total = round(args.offset_ms * RATE / 1000), round(args.duration * RATE)
    if not len(samples) or offset + len(samples) > total:
        parser.error("Decoded speech is empty or exceeds the video timeline; never silently trim words")
    speech_end = (offset + len(samples)) / RATE * 1000
    if any(not 0 <= page["startMs"] < page["endMs"] <= speech_end + 1 for page in pages):
        parser.error("Caption timestamps fall outside the decoded voice")
    timeline = np.zeros(total)
    gain = min(10 ** (-3 / 20) / max(float(np.abs(samples).max()), 1e-6), 2.0)
    timeline[offset:offset + len(samples)] = samples * gain
    for path in outputs:
        path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(outputs[0]), "wb") as stream:
        stream.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        stream.writeframes((np.clip(timeline, -1, 1) * 32767).astype("<i2").tobytes())
    outputs[1].write_text("\n\n".join(f"{i}\n{timestamp(p['startMs'])} --> {timestamp(p['endMs'])}\n{p['word']}"
                                      for i, p in enumerate(pages, 1)) + "\n")
    outputs[2].write_text(json.dumps({"caption_pages": pages, "offset_ms": args.offset_ms,
                                      "decoded_samples": len(samples), "sample_rate": RATE,
                                      "source": "Approved script and measured ASR clause boundaries",
                                      "reviewed_timing": bool(args.timing_review)}, ensure_ascii=False, indent=2))
    outputs[3].write_text(json.dumps({"word_timestamps": [{"word": p["word"], "start": p["startMs"] / 1000,
                                      "end": p["endMs"] / 1000} for p in pages], "text": request["input"]["text"],
                                      "timestamp_source": "asr", "normalization": replacements}, ensure_ascii=False, indent=2))
    print(json.dumps({"timeline_seconds": total / RATE, "decoded_speech_seconds": len(samples) / RATE,
                      "caption_phrases": len(pages), "offset_ms": args.offset_ms}))


if __name__ == "__main__":
    main()

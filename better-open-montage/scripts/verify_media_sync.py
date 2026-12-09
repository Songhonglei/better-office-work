#!/usr/bin/env python3
"""Offline numerical sync checks; visual/semantic review remains an agent task.

Requires ffmpeg, ffprobe and numpy. Run --help for the input contract.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import unicodedata

import numpy as np

RATE = 16000


def decode_audio(path: Path, rate: int = RATE) -> np.ndarray:
    """Count decoded PCM, never a streamed WAV's placeholder header duration."""
    try:
        result = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a:0", "-ac", "1",
             "-ar", str(rate), "-f", "f32le", "-"], capture_output=True, check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f"Cannot decode/probe {path}; inspect media and FFmpeg installation") from exc
    samples = np.frombuffer(result.stdout, dtype="<f4")
    if not len(samples) or not np.isfinite(samples).all():
        raise ValueError(f"Empty or non-finite decoded audio: {path}")
    return samples


def probe_video(path: Path) -> tuple[float, float]:
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=duration,avg_frame_rate:format=duration", "-of", "json", str(path)],
            capture_output=True, check=True, text=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f"Cannot decode/probe {path}; inspect media and FFmpeg installation") from exc
    info = json.loads(result.stdout)
    stream = info["streams"][0]
    a, b = stream["avg_frame_rate"].split("/")
    fps = float(a) / float(b)
    duration = float(stream.get("duration", info["format"]["duration"]))
    if not math.isfinite(duration) or duration <= 0 or not math.isfinite(fps) or fps <= 0:
        raise ValueError("Invalid video duration/frame rate")
    return duration, fps


def normalized_text(text: str) -> str:
    text = re.sub(r"<[^>]*>|\{[^}]*\}", "", text)
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def read_srt(path: Path) -> list[dict]:
    def seconds(value: str) -> float:
        h, m, s, ms = map(int, re.split(r"[:,.]", value))
        if m >= 60 or s >= 60:
            raise ValueError(f"Invalid SRT timestamp: {value}")
        return h * 3600 + m * 60 + s + ms / 1000

    cues = []
    for block in re.split(r"\n\s*\n", path.read_text(encoding="utf-8-sig").strip()):
        lines = block.splitlines()
        if lines and lines[0].strip().isdigit():
            lines = lines[1:]
        if not lines:
            continue
        timing = re.fullmatch(r"(\d+:\d{2}:\d{2}[,.]\d{3})\s*-->\s*(\d+:\d{2}:\d{2}[,.]\d{3})", lines[0].strip())
        if not timing or len(lines) < 2:
            raise ValueError("Malformed SRT cue")
        cues.append({"start": seconds(timing[1]), "end": seconds(timing[2]),
                     "text": " ".join(lines[1:])})
    if not cues:
        raise ValueError("No SRT cues")
    return cues


def check_captions(cues: list[dict], words: list[dict], duration: float,
                   tolerance: float, end_hold: float = 0) -> dict:
    """Compare cue edges only at measured transcript-unit boundaries."""
    starts, ends, text = {}, {}, ""
    previous_end = 0.0
    for word in words:
        start, end = float(word["start"]), float(word["end"])
        if not all(map(math.isfinite, (start, end))) or not 0 <= start < end <= duration or start < previous_end:
            raise ValueError("Transcript must contain ordered, non-overlapping global seconds")
        unit = normalized_text(word["word"])
        if not unit:
            continue
        starts[len(text)] = start
        text += unit
        ends[len(text)] = end
        previous_end = end
    if not text:
        raise ValueError("No timed transcript text")
    failures, unknown, rows = [], [], []
    cursor, previous_end = 0, 0.0
    for index, cue in enumerate(cues, 1):
        start, end = float(cue["start"]), float(cue["end"])
        if not all(map(math.isfinite, (start, end))) or not 0 <= start < end <= duration + 0.001 or start < previous_end:
            failures.append(f"cue {index}: invalid, overlapping or out-of-range time")
        previous_end = end
        unit = normalized_text(cue["text"])
        if not unit or not text.startswith(unit, cursor):
            failures.append(f"cue {index}: text does not match the next spoken text")
            break
        stop = cursor + len(unit)
        if cursor not in starts or stop not in ends:
            unknown.append(f"cue {index}: boundary falls inside a transcript unit; finer alignment required")
        else:
            delta_start = start - starts[cursor]
            delta_end = end - (ends[stop] + end_hold)
            rows.append({"cue": index, "onset_error_ms": round(delta_start * 1000, 3),
                         "end_error_ms": round(delta_end * 1000, 3)})
            if max(abs(delta_start), abs(delta_end)) > tolerance + 1e-9:
                failures.append(f"cue {index}: timing exceeds tolerance")
        cursor = stop
    if cursor != len(text):
        failures.append("Captions do not cover the complete transcript")
    return {"status": "fail" if failures else "inconclusive" if unknown else "pass",
            "issues": failures + unknown, "cues": rows}


def local_match(reference: np.ndarray, rendered: np.ndarray, start: int,
                length: int, radius: int) -> tuple[int, float]:
    ref = reference[start:start + length].astype(np.float64)
    lo, hi = max(0, start - radius), min(len(rendered), start + length + radius)
    data = rendered[lo:hi].astype(np.float64)
    if len(ref) != length or len(data) < length:
        return 0, 0.0
    ref -= ref.mean()
    reference_energy = np.dot(ref, ref)
    if reference_energy < 1e-18:
        return 0, 0.0
    data -= data.mean()
    n = 1 << (len(data) + length - 2).bit_length()
    dot = np.fft.irfft(np.fft.rfft(data, n) * np.fft.rfft(ref[::-1], n), n)
    dot = dot[length - 1:len(data)]
    sums = np.concatenate(([0.0], np.cumsum(data)))
    squares = np.concatenate(([0.0], np.cumsum(data * data)))
    energy = squares[length:] - squares[:-length] - (sums[length:] - sums[:-length]) ** 2 / length
    # Subtracting nearly equal prefix sums can leave a silent window with
    # spurious variance. Ignore energy below the accumulation roundoff floor.
    energy_floor = 4 * np.finfo(np.float64).eps * len(data) * squares[-1]
    usable = energy > energy_floor
    if not usable.any():
        return 0, 0.0
    corr = np.full_like(dot, -np.inf)
    corr[usable] = dot[usable] / np.sqrt(energy[usable] * reference_energy)
    best = int(np.argmax(corr))
    return lo + best - start, float(np.clip(corr[best], -1, 1))


def check_waveform(reference: np.ndarray, rendered: np.ndarray, tolerance: float,
                   min_correlation: float = 0.75, max_lag: float = 2.0) -> dict:
    # Use five windows spread through active dry speech, including its first/last region.
    block = RATE // 2
    energy = np.array([np.mean(reference[i:i + block] ** 2) for i in range(0, len(reference), block)])
    active = np.flatnonzero(energy > max(float(energy.max()) * 0.02, 1e-9))
    if not len(active):
        return {"status": "inconclusive", "issues": ["No active reference speech"], "windows": []}
    length = min(2 * RATE, len(reference))
    positions = sorted({min(max(int(q * block) - length // 2, 0), len(reference) - length)
                        for q in np.quantile(active, np.linspace(0, 1, 5))})
    rows = []
    for start in positions:
        lag, confidence = local_match(reference, rendered, start, length, int(max_lag * RATE))
        rows.append({"reference_start_seconds": start / RATE, "lag_ms": round(lag / RATE * 1000, 3),
                     "correlation": round(confidence, 6), "confident": confidence >= min_correlation})
    failures = ["Confident audio window exceeds lag tolerance"] if any(
        r["confident"] and abs(r["lag_ms"]) > tolerance * 1000 + 1e-6 for r in rows) else []
    unknown = ["Weak audio match; inspect mix, speech edits or search range"] if any(not r["confident"] for r in rows) else []
    if len(positions) < 3:
        unknown.append("Too little reference audio for start/middle/end checks")
    return {"status": "fail" if failures else "inconclusive" if unknown else "pass",
            "issues": failures + unknown, "windows": rows}


def file_receipt(path: Path) -> dict:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return {"path": str(path.resolve()), "sha256": digest.hexdigest()}


def verify(args: argparse.Namespace) -> dict:
    video_duration, fps = probe_video(args.video)
    tolerance = args.audio_tolerance_ms / 1000 if args.audio_tolerance_ms is not None else 1 / fps
    reference, rendered = decode_audio(args.reference_audio), decode_audio(args.video)
    checks = {}
    checks["durations"] = {
        "status": "pass" if max(abs(len(reference) / RATE - video_duration),
                                    abs(len(rendered) / RATE - video_duration)) <= tolerance + 1 / RATE else "fail",
        "video_seconds": video_duration, "reference_decoded_seconds": len(reference) / RATE,
        "rendered_decoded_seconds": len(rendered) / RATE,
    }
    checks["audio_windows"] = check_waveform(reference, rendered, tolerance, args.min_correlation, args.max_lag_seconds)
    transcript = json.loads(args.transcript.read_text())
    checks["captions"] = check_captions(read_srt(args.subtitles), transcript["word_timestamps"],
                                         video_duration, args.caption_tolerance_ms / 1000, args.end_hold_ms / 1000)
    checks["timing_provenance"] = {"status": "inconclusive" if args.timing_source == "approximate" else "pass",
                                   "declared_source": args.timing_source,
                                   "note": "Agent must retain original alignment response and verify transcript/script agreement."}
    inputs = {name: file_receipt(getattr(args, name)) for name in ("video", "reference_audio", "subtitles", "transcript")}
    if args.segments_json:
        inputs["segments_json"] = file_receipt(args.segments_json)
        segments = json.loads(args.segments_json.read_text())["segments"]
        if not segments:
            raise ValueError("Empty segment manifest")
        rows = []
        for segment in segments:
            path = (args.segments_json.parent / segment["path"]).resolve()
            expected = float(segment["expected_duration_seconds"])
            if not math.isfinite(expected) or expected <= 0:
                raise ValueError("Invalid expected segment duration")
            count = len(decode_audio(path, 48000))
            rows.append({"id": segment["id"], **file_receipt(path), "decoded_samples_48000hz": count,
                         "expected_seconds": expected,
                         "status": "pass" if abs(count - round(expected * 48000)) <= 1 else "fail"})
        checks["segments"] = {"status": "pass" if all(r["status"] == "pass" for r in rows) else "fail", "segments": rows}
    statuses = [check["status"] for check in checks.values()]
    return {"automated_status": "fail" if "fail" in statuses else "inconclusive" if "inconclusive" in statuses else "pass",
            "inputs": inputs, "thresholds": {"audio_tolerance_ms": tolerance * 1000,
            "caption_tolerance_ms": args.caption_tolerance_ms, "end_hold_ms": args.end_hold_ms,
            "min_correlation": args.min_correlation, "max_lag_seconds": args.max_lag_seconds},
            "checks": checks, "visual_review_required": True,
            "limits": "Sampled waveform and SRT checks only; burned-caption visibility, semantic shot alignment, lip sync and voice emotion require review."}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--reference-audio", type=Path, required=True,
                        help="Dry narration already placed on the full global video timeline, including all silence")
    parser.add_argument("--subtitles", type=Path, required=True, help="SRT intended for this exact render")
    parser.add_argument("--transcript", type=Path, required=True,
                        help='JSON: {"word_timestamps":[{"word":"...","start":0.2,"end":0.8}]}; GLOBAL SECONDS')
    parser.add_argument("--timing-source", choices=["asr", "native-tts", "forced-alignment", "approximate"], required=True)
    parser.add_argument("--segments-json", type=Path, help='Optional {"segments":[{"id":"s1","path":"audio.wav","expected_duration_seconds":5}]}; paths relative to manifest')
    parser.add_argument("--audio-tolerance-ms", type=float, help="Default: one video frame")
    parser.add_argument("--caption-tolerance-ms", type=float, default=150)
    parser.add_argument("--end-hold-ms", type=float, default=0, help="Explicit intended cue end hold, never hidden renderer linger")
    parser.add_argument("--min-correlation", type=float, default=0.75)
    parser.add_argument("--max-lag-seconds", type=float, default=2.0)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    values = [args.caption_tolerance_ms, args.end_hold_ms, args.max_lag_seconds]
    if args.audio_tolerance_ms is not None:
        values.append(args.audio_tolerance_ms)
    if any(not math.isfinite(v) or v < 0 for v in values) or not 0 < args.min_correlation <= 1 or args.max_lag_seconds <= 0:
        parser.error("Tolerances must be finite and nonnegative; correlation must be in (0, 1]; search range must be positive")
    # A receipt must never overwrite any of the media/evidence it verifies.
    protected = {p.resolve() for p in (args.video, args.reference_audio, args.subtitles, args.transcript, args.segments_json) if p}
    if args.segments_json:
        try:
            manifest = json.loads(args.segments_json.read_text())
            protected.update((args.segments_json.parent / item["path"]).resolve() for item in manifest["segments"])
        except (ValueError, KeyError, TypeError, OSError) as exc:
            parser.error(f"Invalid segment manifest: {exc}")
    if args.output.resolve() in protected:
        parser.error("Output must differ from input paths")
    try:
        report = verify(args)
    except (ValueError, KeyError, TypeError, IndexError, OSError, subprocess.CalledProcessError) as exc:
        report = {"automated_status": "inconclusive", "error": str(exc), "visual_review_required": True}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"automated_status": report["automated_status"], "report": str(args.output.resolve()),
                      "visual_review_required": True}, ensure_ascii=False))
    return 0 if report["automated_status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())

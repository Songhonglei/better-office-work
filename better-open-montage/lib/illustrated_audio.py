"""Measured Mandarin narration, reusable takes and a quiet original music bed."""

import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

from scripts.verify_media_sync import normalized_text

RATE = 48000
FPS = 30
TICK = RATE // FPS
MODEL = "qwen-audio-3.0-tts-plus"
# Shared by the Lugongnv narrator and the Cowherd dialogue.
MALE_DEFAULTS = dict(voice="longanlufeng", rate=0.91, pitch=0.92)
PRESETS = {
    "N": dict(
        **MALE_DEFAULTS,
        instruction="低声、沉静、克制地说一段古典志怪。按语意断句，有轻重和气口。普通话清楚，少气声，不拖腔，不读指令。",
    ),
    "L": dict(
        voice="longanlingxin",
        rate=0.91,
        pitch=0.98,
        instruction="古典志怪里的年轻女子，像在灯下低声说话，清亮平静，不用戏腔。",
    ),
    "Z": dict(
        **MALE_DEFAULTS,
        instruction="低声、沉静、克制。按语意断句，有轻重和气口。用自然清楚的普通话，像面对面说话，温厚，有余韵，少气声，不拖腔，不读指令。",
    ),
}


def read(path):
    return path.read_text(encoding="utf8")


def load(path):
    return json.loads(read(path))


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )


def digest(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as src:
        for chunk in iter(lambda: src.read(1048576), b""):
            h.update(chunk)
    return h.hexdigest()


def request(voices, line):
    spec = voices[line["role"]]
    return {
        "model": MODEL,
        "input": dict(
            text=line["text"].replace("｜", ""),
            voice=spec["voice"],
            format="wav",
            sample_rate=24000,
            rate=spec["rate"],
            pitch=spec["pitch"],
            word_timestamp_enabled=True,
            seed=line.get("seed", 120901),
            language_hints=["zh"],
            instruction=spec["instruction"] + line.get("direction", ""),
        ),
    }


def scene_request(plan, scene, line):
    """Apply an optional scene performance without changing the speaker's voice."""
    name = line.get("performance", scene.get("performance"))
    if name is None:
        return request(plan["voices"], line)
    performances = plan.get("performances", {})
    if (
        not isinstance(performances, dict)
        or not isinstance(name, str)
        or name not in performances
    ):
        raise ValueError(f"Unknown performance {name!r}")
    profile = performances[name]
    if not isinstance(profile, dict):
        raise ValueError(f"Performance {name!r} must be an object")
    directions = profile.get("speakers", {})
    if not isinstance(directions, dict) or any(
        role not in plan["voices"] or not isinstance(text, str)
        for role, text in directions.items()
    ):
        raise ValueError(f"Performance {name!r} speakers must map known roles to text")
    parts = (
        profile.get("instruction", ""),
        directions.get(line["role"], ""),
        line.get("direction", ""),
    )
    if any(not isinstance(part, str) for part in parts):
        raise ValueError(f"Performance {name!r} instructions must be text")
    direction = "\n".join(part.strip() for part in parts if part.strip())
    if not direction:
        return request(plan["voices"], line)
    payload = request(plan["voices"], {**line, "direction": ""})
    payload["input"]["instruction"] += "\n" + direction
    return payload


FILES = {
    "request": "request.json",
    "synthesis": "tts.json",
    "recognition": "asr.json",
    "audio": "voice.wav",
}


def receipt(folder):
    return {file: sha(folder / file) for file in FILES.values()}


def get_take(cache, payload, *, online=False, env=None, imported=None):
    """A missing or unfinished receipt is never a reason to repeat a cloud operation."""
    folder = cache / digest(payload)
    seal = folder / "receipt.json"
    if not folder.exists():
        if not (online or imported):
            raise ValueError(f"Missing take {folder.name}; prepare speech first")
        if imported:
            if load(imported / "request.json") != payload:
                raise ValueError("Imported request differs from voice plan")
            expected = receipt(imported)
            previous = imported / "receipt.json"
            if previous.exists() and load(previous) != expected:
                raise ValueError("Changed source take; restore the verified files")
        elif not os.environ.get("TOKEN_PLAN_API_KEY"):
            from dotenv import dotenv_values

            if not env or not dotenv_values(env, interpolate=False).get(
                "TOKEN_PLAN_API_KEY"
            ):
                raise ValueError("Token Plan Key missing")
        folder.mkdir(parents=True, exist_ok=False)
        if imported:
            for file in FILES.values():
                shutil.copyfile(imported / file, folder / file)
            if receipt(folder) != expected:
                raise ValueError("Source take changed during import")
        else:
            save(folder / "request.json", payload)
            client = [
                sys.executable,
                Path(__file__).resolve().parents[1] / "scripts/token_plan_speech.py",
            ]
            config = ["--env-file", env] if env else []
            subprocess.run(
                [
                    *client,
                    "synthesize",
                    "--request",
                    folder / "request.json",
                    "--audio",
                    folder / "voice.wav",
                    "--result",
                    folder / "tts.json",
                    *config,
                ],
                check=True,
            )
            # Decode streaming WAVs with placeholder length before independent recognition.
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-nostdin",
                    "-i",
                    folder / "voice.wav",
                    "-ar",
                    "24000",
                    "-ac",
                    "1",
                    folder / "clean.wav",
                ],
                check=True,
            )
            subprocess.run(
                [
                    *client,
                    "recognize",
                    "--audio",
                    folder / "clean.wav",
                    "--result",
                    folder / "asr.json",
                    *config,
                ],
                check=True,
            )
        save(seal, receipt(folder))
    if (
        not seal.is_file()
        or receipt(folder) != load(seal)
        or load(folder / "request.json") != payload
    ):
        raise ValueError(
            f"Incomplete or changed speech evidence: {folder}. Inspect before retry."
        )
    return folder


def timings(folder, line):
    completed = {}
    for item in load(folder / "tts.json")["events"]:
        out = item.get("output", {})
        if out.get("type") == "sentence-end":
            s = out["sentence"]
            completed[s["index"]] = s["words"]
    chars = [
        (ch, w["begin_time"], w["end_time"])
        for k in sorted(completed)
        for w in completed[k]
        for ch in normalized_text(w["text"])
    ]
    actual = "".join(w[0] for w in chars)
    wanted = normalized_text(line["text"])
    if actual != wanted and (
        len(actual) != len(wanted) or line.get("checked_tts") != actual
    ):
        raise ValueError(
            f"Check measured text {actual!r} against {wanted!r} in {folder}"
        )
    heard = load(folder / "asr.json")["output"]
    if not heard.get("text") or not heard.get("sentence", {}).get("words"):
        raise ValueError(f"Missing independent recognition: {folder}")
    if (
        normalized_text(heard["text"]) != wanted
        and line.get("checked_asr") != heard["text"]
    ):
        raise ValueError(
            f"Listen and resolve ASR difference in {folder}: {heard['text']}"
        )
    return chars


def pcm(path, filters="anull"):
    data = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            path,
            "-af",
            filters,
            "-ar",
            str(RATE),
            "-ac",
            "1",
            "-f",
            "f32le",
            "-",
        ]
    )
    return np.frombuffer(data, dtype="<f4").copy()


def write_wav(path, samples):
    with wave.open(str(path), "wb") as stream:
        stream.setparams(
            (1 if samples.ndim == 1 else samples.shape[1], 2, RATE, 0, "NONE", "")
        )
        stream.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())


def prepare(folder, line):
    words = timings(folder, line)
    path = folder / "voice.wav"
    source = pcm(path)
    end = words[-1][2] / 1000
    if end > len(source) / RATE + 0.01 or end <= 0:
        raise ValueError("Speech clock outside decoded samples")
    trim = min(len(source), round((end + 0.15) * RATE))
    speed = line.get("tempo", 1.18 if line["role"] == "N" else 1.08)
    speed = min(speed, max(1, 4.98 * end / len(words)))
    audio = pcm(path, f"atrim=end={trim / RATE:.9f},atempo={speed}")
    scale = len(audio) / trim
    rms = np.sqrt(np.mean(audio**2))
    if not np.isfinite(rms) or rms < 0.003 or len(audio) < 480:
        raise ValueError(f"Silent or invalid take: {path}")
    audio = np.tanh(audio * min(2.6, 0.098 / rms))
    ramp = np.linspace(0, 1, 180)
    audio[:180] *= ramp
    audio[-180:] *= ramp[::-1]
    offset = 0
    cues = []
    for text in line["text"].split("｜"):
        a = words[offset][1]
        offset += len(normalized_text(text))
        b = words[offset - 1][2]
        cues.append(
            (text, round(a * 48 * scale), min(len(audio), round(b * 48 * scale)))
        )
    return audio, cues


def srt_time(seconds):
    n = round(seconds * 1000)
    return f"{n // 3600000:02}:{n // 60000 % 60:02}:{n // 1000 % 60:02},{n % 1000:03}"


def timeline(plan, cache, dest, *, dialogue=None):
    chunks, scenes, cues, takes = [], [], [], []
    clock = 0

    def append(samples):
        nonlocal clock
        clock += len(samples)
        chunks.append(samples)

    for idx, scene in enumerate(plan["scenes"]):
        start = clock
        local = []
        append(
            np.zeros(round(scene.get("before", 0.7 if not idx else 0.32) * RATE), "f")
        )
        for line in scene["lines"]:
            folder = get_take(cache, scene_request(plan, scene, line))
            audio, phrases = prepare(folder, line)
            target = dest / "takes" / folder.name
            if not target.exists():
                target.mkdir(parents=True)
                for file in FILES.values():
                    shutil.copyfile(folder / file, target / file)
            takes.append(
                dict(
                    role=line["role"],
                    **{
                        k: str((target / v).relative_to(dest)) for k, v in FILES.items()
                    },
                )
            )
            for text, a, b in phrases:
                a += clock
                b += clock
                if b - a < TICK or (cues and a / RATE < cues[-1]["end"]):
                    raise ValueError(f"Overlapping captions or short cue: {text}")
                cues.append(dict(word=text, start=a / RATE, end=b / RATE))
                local.append(
                    dict(
                        text=text,
                        first=math.ceil((a - start) / TICK),
                        last=math.ceil((b - start) / TICK),
                    )
                )
            if dialogue is not None:
                # Record takes, not caption fragments. Preserve the measured silence
                # within each take and round shared boundaries identically.
                dialogue.append(
                    dict(
                        start=round(clock / TICK),
                        end=round((clock + len(audio)) / TICK),
                        role=line["role"],
                        text=line["text"],
                    )
                )
            append(audio)
            append(np.zeros(round(line.get("pause", 0.26) * RATE), "f"))
        if idx == len(plan["scenes"]) - 1:
            append(np.zeros(round(plan.get("tail", 2.5) * RATE), "f"))
        append(np.zeros((-clock) % TICK, "f"))
        scenes.append(
            dict(start=start // TICK, frames=(clock - start) // TICK, cues=local)
        )
    dry = np.concatenate(chunks)
    write_wav(dest / "dry.wav", dry)
    save(dest / "timeline.json", dict(fps=FPS, scenes=scenes))
    save(
        dest / "transcript.json",
        dict(word_timestamps=cues, timestamp_source="native-tts"),
    )
    (dest / "film.srt").write_text(
        "\n\n".join(
            f"{i}\n{srt_time(c['start'])} --> {srt_time(c['end'])}\n{c['word']}"
            for i, c in enumerate(cues, 1)
        )
        + "\n",
        encoding="utf8",
    )
    return dry, scenes, takes


def mix(dry, scenes, plan, dest):
    bed = np.zeros((len(dry), 2), "f")
    rng = np.random.default_rng(183)

    def put(t, sound, pan=0.5):
        a = round(t * RATE)
        n = min(len(dry) - a, len(sound))
        bed[a : a + n, 0] += sound[:n] * math.sqrt(1 - pan)
        bed[a : a + n, 1] += sound[:n] * math.sqrt(pan)

    def pluck(t, midi, level):
        x = np.arange(3 * RATE) / RATE
        phase = 2 * np.pi * 440 * 2 ** ((midi - 69) / 12) * x
        wavelet = sum(
            g * np.sin(k * phase) * np.exp(-x * d)
            for k, g, d in [(1, 1, 1.3), (2, 0.24, 2.5), (3, 0.12, 3.8)]
        )
        put(
            t,
            level * wavelet * (1 - np.exp(-125 * x)) * np.minimum(1, (3 - x) * 6),
            0.34,
        )

    for i, (sc, settings) in enumerate(zip(scenes, plan["scenes"])):
        start = sc["start"] / FPS
        duration = sc["frames"] / FPS
        if plan.get("score", True):
            for j, t in enumerate(np.arange(0.1, duration - 1, 3.27)):
                pluck(start + t, [50, 57, 62, 60, 57, 52, 55, 50][(i + j) % 8], 0.028)
        for fx in settings.get("sounds", []):
            t = cue_time(sc, fx)
            kind = fx["kind"]
            if kind == "rain":
                x = np.arange(round((duration - t) * RATE)) / RATE
                put(
                    start + t,
                    rng.normal(0, 0.006, len(x))
                    * np.minimum(1, np.minimum(x, duration - t - x) * 2),
                )
            elif kind == "knock":
                if t + 0.62 >= duration:
                    raise ValueError("Leave room for both knocks")
                x = np.arange(round(0.25 * RATE)) / RATE
                for delay in (0, 0.39):
                    sound = (
                        np.sin(137 * 2 * np.pi * x)
                        + 0.38 * np.sin(231 * 2 * np.pi * x)
                        + rng.normal(0, 0.09, len(x))
                    )
                    put(
                        start + t + delay,
                        0.08 * sound * np.exp(-28 * x) * (1 - np.exp(-900 * x)),
                    )
            elif kind == "sword":
                pluck(start + t, 85, 0.046)
    hop = RATE // 10
    rms = np.sqrt(
        np.mean(np.pad(dry, (0, (-len(dry)) % hop)).reshape(-1, hop) ** 2, axis=1)
    )
    gain = 1 - 0.32 * np.minimum(1, rms / 0.055)
    bed *= np.interp(np.arange(len(dry)) / hop, np.arange(len(gain)), gain).astype("f")[
        :, None
    ]
    fade = min(2 * RATE, len(dry))
    bed[-fade:] *= np.linspace(1, 0, fade)[:, None]
    write_wav(dest / "score.wav", bed)
    write_wav(dest / "mix.wav", np.tanh(bed + 0.98 * dry[:, None]))


def cue_time(scene, entry):
    cue = scene["cues"][entry["cue"] - 1]
    t = cue["last" if entry.get("after") else "first"] / FPS + entry.get("offset", 0)
    if not 0 <= t < scene["frames"] / FPS:
        raise ValueError(f"Cue offset outside scene: {entry}")
    return t

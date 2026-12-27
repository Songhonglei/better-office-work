"""Offline recording integrity checks shared by collection, import and verification."""

import hashlib
from pathlib import Path
import subprocess

from film_timing import digest, read, require

AUDIO = {
    ".wav",
    ".wave",
    ".flac",
    ".mp3",
    ".m4a",
    ".aac",
    ".opus",
    ".ogg",
    ".pcm",
    ".caf",
    ".aif",
    ".aiff",
    ".wma",
    ".mka",
    ".alac",
}

INDEX = Path("artifacts/production-narration.json")
LEGACY = Path(INDEX.name)


def narration(root):
    """Resolve a standard or flat legacy index, without silently choosing between conflicts."""
    matches = []
    for rel in (INDEX, LEGACY):
        path = root / rel
        if path.exists():
            require(
                path.resolve(strict=True).is_relative_to(root.resolve()),
                "External narration index",
            )
            matches.append(path)
    if len(matches) == 2:
        require(read(matches[0]) == read(matches[1]), "Conflicting narration indexes")
    return matches[0] if matches else None


def decode(path, timings=None):
    # Qwen streaming WAV uses fixed RIFF/data length sentinels. Decode only that
    # exact 24 kHz mono PCM layout as raw samples, leaving the signed file intact.
    with path.open("rb") as stream:
        header = stream.read(44)
    options = []
    if header == bytes.fromhex(
        "52494646 bfffff7f 57415645 666d7420 10000000 01000100 "
        "c05d0000 80bb0000 02001000 64617461 9bffff7f"
    ):
        size = path.stat().st_size - 44
        require(size > 0 and size % 2 == 0, f"Incomplete streaming WAV: {path}")
        if timings:
            ends = [
                word["end_time"]
                for event in read(timings).get("events", [])
                if event.get("output", {}).get("type") == "sentence-end"
                for word in event["output"]["sentence"]["words"]
            ]
            require(
                not ends or max(ends) <= size / 48 + 10,
                f"Truncated streaming WAV: {path}",
            )
        options = [
            "-f",
            "s16le",
            "-ar",
            "24000",
            "-ac",
            "1",
            "-skip_initial_bytes",
            "44",
        ]

    # Hash FFmpeg's decoded PCM so a long stem never has to fit in process memory.
    try:
        result = subprocess.check_output(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-xerror",
                "-protocol_whitelist",
                "file",
                *options,
                "-i",
                path,
                "-map",
                "0:a:0",
                "-c:a",
                "pcm_s16le",
                "-f",
                "hash",
                "-hash",
                "sha256",
                "-",
            ],
            text=True,
        ).strip()
    except subprocess.CalledProcessError as exc:
        raise ValueError(f"Undecodable audio: {path}") from exc
    require(
        result.startswith("SHA256=") and result[7:] != hashlib.sha256(b"").hexdigest(),
        f"Empty recording: {path}",
    )


def verify_index(files, base, index):
    entries = read(files[index])["takes"]
    require(isinstance(entries, list) and entries, f"Empty take index: {index}")
    plan = base / "plan.json"
    lines = None
    if plan in files:
        lines = [
            line for scene in read(files[plan])["scenes"] for line in scene["lines"]
        ]
        require(
            len(entries) == len(lines), f"Recording count differs from plan: {index}"
        )
    unsealed = 0
    for i, entry in enumerate(entries, 1):
        keys = {}
        for field in ("audio", "request", "synthesis", "recognition"):
            if field not in entry and field in ("synthesis", "recognition"):
                continue
            rel = Path(entry[field])
            key = base / rel
            require(
                rel.parts[:1] == ("takes",) and ".." not in rel.parts and key in files,
                f"Missing or external take {i}: {rel}",
            )
            keys[field] = key
        raw, request = keys["audio"], keys["request"]
        require(
            raw.suffix.casefold() in AUDIO and request.suffix.casefold() == ".json",
            f"Unexpected take format at line {i}",
        )
        require(
            len({k.parent for k in keys.values()}) == 1,
            f"Mixed take folders at line {i}",
        )
        params = read(files[request])["input"]
        require(
            params["voice"] and params["text"] and entry["role"],
            f"Incomplete request {i}",
        )
        meta = raw.with_name("line.json")
        checks = []
        if lines is not None:
            line = lines[i - 1]
            require(
                isinstance(line.get("text"), str) and line["text"].strip(),
                f"Missing plan text at line {i}",
            )
            checks.append(line)
        if meta in files:
            checks.append(read(files[meta]))
        for row in checks:
            require(
                entry["role"] == row["role"], f"Recording role mismatch at line {i}"
            )
            if "text" in row:
                require(
                    row["text"].replace("｜", "") == params["text"].replace("｜", ""),
                    f"Recording text mismatch at line {i}",
                )
        receipt = raw.with_name("receipt.json")
        if receipt in files:
            seal = read(files[receipt])
            require(
                all(k.name in seal for k in keys.values()),
                f"Incomplete take receipt: {raw}",
            )
        else:
            unsealed += 1
    return len(entries), unsealed, lines is not None


def inspect(paths, clips=()):
    """Validate by archive-relative name, even while inputs still live in different folders."""
    files = {Path(k): Path(p) for k, p in paths.items()}
    indexes = {}
    audio = set(map(Path, clips))
    receipts = 0
    issues = []
    for key, path in files.items():
        if key.name == INDEX.name:
            base = key.parent.parent if key.parent.name == "artifacts" else key.parent
            if base in indexes:
                require(
                    read(files[indexes[base]]) == read(path),
                    "Conflicting narration indexes",
                )
            indexes[base] = key
        if key.suffix.casefold() in AUDIO and (
            "takes" in key.parts
            or "原录音" in key.parts
            or key.name in ("dry.wav", "restored-voice.wav", "voice.wav")
        ):
            audio.add(key)
        if key.name == "receipt.json" and (
            "takes" in key.parts
            or "原录音" in key.parts
            or key.with_name("voice.wav") in files
        ):
            seal = read(path)
            require(isinstance(seal, dict) and seal, f"Invalid take receipt: {key}")
            for filename, expected in seal.items():
                require(
                    Path(filename).name == filename and filename not in ("", ".", ".."),
                    "Invalid receipt path",
                )
                asset = key.with_name(filename)
                require(
                    asset in files and digest(files[asset]) == expected,
                    f"Missing or changed receipt asset: {asset}",
                )
            for name in ("voice.wav", "request.json"):
                require(
                    key.with_name(name) not in files or name in seal,
                    f"Incomplete take receipt: {key}",
                )
            receipts += 1
    lines = 0
    for base, index in indexes.items():
        count, unsealed, bound = verify_index(files, base, index)
        lines += count
        if unsealed:
            issues.append(f"{base}: {unsealed} takes without original receipts")
        if not bound:
            issues.append(f"{base}: no plan for role and text comparison")
    for key in files:
        if (
            key.name == "voice.wav"
            and key.with_name("receipt.json") not in files
            and not indexes
        ):
            issues.append(f"{key.parent}: missing original receipt")
        if key.name == "restored-voice.wav":
            issues.append(f"{key}: restored audio, not an original recording")
        if (
            key.name in ("plan.json", "restored-voice.wav")
            and key.parent not in indexes
        ):
            issues.append(
                f"{key.parent}: no full take index, original recordings not established"
            )
    checked = set()
    for key in sorted(audio):
        require(key in files, f"Unlisted recording: {key}")
        path = files[key]
        timing = (
            files.get(key.with_name("tts.json")) if key.name == "voice.wav" else None
        )
        if (path, timing) not in checked:
            decode(path, timing)
            checked.add((path, timing))
    return dict(
        decoded=len(checked),
        receipts=receipts,
        indexed_lines=lines,
        limitations=sorted(set(issues)),
    )


def audit_takes(root, index, entries):
    """Check just the folders referenced by this revision, never unrelated cached takes."""
    sources = {INDEX: index, Path("plan.json"): root / "plan.json"}
    for entry in entries:
        rel = Path(entry["audio"])
        require(
            rel.parts[:1] == ("takes",) and ".." not in rel.parts,
            "Invalid local take path",
        )
        folder = root / rel.parent
        require(
            folder.resolve(strict=True).is_relative_to(root.resolve()),
            "External recording folder",
        )
        for file in folder.iterdir():
            if file.is_file() and not file.is_symlink():
                sources[file.relative_to(root)] = file
            elif file.is_symlink():
                raise ValueError(f"Linked take asset: {file}")
    return inspect(sources)

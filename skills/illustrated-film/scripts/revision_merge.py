"""Verify a picture-only conform against the master and the exact approved cuts."""

import json
import subprocess
from pathlib import Path

import revision_compare as media
from film_layers import fingerprint
from film_timing import digest, read, require


def packet_table(movie):
    result = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_packets",
            "-show_data_hash",
            "sha256",
            "-show_entries",
            "packet=pts,dts,duration,flags,data_hash",
            "-of",
            "json",
            movie,
        ]
    )
    packets = json.loads(result)["packets"]
    require(
        packets and all("pts" in packet and "data_hash" in packet for packet in packets),
        f"Incomplete video packet table: {movie.name}",
    )
    return sorted(packets, key=lambda packet: packet["pts"])


def check_tracks(movie):
    result = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "json", movie]
    )
    types = sorted(row["codec_type"] for row in json.loads(result)["streams"])
    require(
        types in (["video"], ["audio", "video"]),
        "This merge check covers one picture track, optional audio and external SRT",
    )


def audio_hash(movie):
    return subprocess.check_output(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-i",
            movie,
            "-map",
            "0:a:0",
            "-c:a",
            "pcm_f32le",
            "-f",
            "hash",
            "-",
        ],
        text=True,
    ).strip()


def signature(root, item):
    path = (root / item["path"]).resolve(strict=True)
    require(
        path.is_file() and digest(path) == item["sha256"],
        f"Input does not match its pinned SHA-256: {path}",
    )
    return path


def frame_range(values, limit):
    start, stop = values
    require(
        type(start) is int and type(stop) is int and 0 <= start < stop <= limit,
        f"Invalid half-open display-frame range: {values}",
    )
    return start, stop


def verify(args):
    """Consume a frozen selection plan and write a standalone technical report."""
    require(not args.out.exists() and not args.out.is_symlink(), "Choose a new report path")
    root = args.spec.resolve().parent
    spec = read(args.spec)
    master, final = [signature(root, spec[key]) for key in ("master", "final")]
    require(master != final, "Supply separate master and final paths")
    check_tracks(master)
    check_tracks(final)
    meta = media.metadata(master)
    require(meta == media.metadata(final), "Output has a different format or timeline")
    require(args.out.resolve() not in (master, final), "Evidence path must be separate")
    protected = {"audio": "absent", "subtitles": "absent"}
    failures = []
    if meta["audio"]:
        packet_match = fingerprint(master, "a") == fingerprint(final, "a")
        sample_match = audio_hash(master) == audio_hash(final)
        protected["audio"] = {
            "packets_and_timestamps": packet_match,
            "decoded_samples": sample_match,
        }
        if not packet_match or not sample_match:
            failures.append("protected audio differs")
    if spec.get("subtitles"):
        old, new = [signature(root, item) for item in spec["subtitles"]]
        equal = digest(old) == digest(new)
        protected["subtitles"] = {"exact": equal}
        if not equal:
            failures.append("protected subtitles differ")

    before, after = [packet_table(movie) for movie in (master, final)]
    count = meta["frames"]
    require(len(before) == len(after) == count, "Expected one video packet per display frame")
    require(
        [p["pts"] for p in before] == [p["pts"] for p in after],
        "Video presentation timestamps differ",
    )
    if [p.get("duration") for p in before] != [p.get("duration") for p in after]:
        failures.append("video frame durations differ")
    baseline, output = [media.decoded(movie) for movie in (master, final)]
    require(len(baseline) == len(output) == count, "Incomplete picture decode")

    selected = set()
    rows = []
    cached = {}
    require(spec["segments"], "Supply approved replacement ranges")
    for segment in spec["segments"]:
        a, b = frame_range(segment["frames"], count)
        wanted = set(range(a, b))
        require(not selected & wanted, "Approved ranges overlap")
        selected.update(wanted)
        asset_spec = segment["approved"]
        key = (asset_spec["path"], asset_spec["sha256"])
        if key not in cached:
            approved = signature(root, asset_spec)
            require(approved != final, "Use the independently confirmed source")
            info = media.metadata(approved)
            packets = packet_table(approved)
            pictures = media.decoded(approved)
            require(len(packets) == len(pictures) == info["frames"], "Incomplete approved input")
            cached[key] = (info, packets, pictures)
        info, packets, pictures = cached[key]
        for field in ("size", "fps", "pixel_format", "display"):
            require(info[field] == meta[field], f"Approved range differs in {field}")
        c, d = frame_range(segment["approved_frames"], info["frames"])
        require(b - a == d - c, "Approved range and destination have different lengths")
        mode = segment.get("mode", "copy")
        require(mode in ("copy", "decoded"), "Use copy or decoded")
        decoded_equal = output[a:b] == pictures[c:d]
        payload_equal = [q["data_hash"] for q in after[a:b]] == [
            q["data_hash"] for q in packets[c:d]
        ]
        if mode == "copy":
            # K is a necessary marker; full decode and range matching catch
            # broken references as well. A GOP still needs to be independently cuttable.
            independent_edges = all(
                i == len(seq) or "K" in seq[i].get("flags", "")
                for seq, edges in ((after, (a, b)), (packets, (c, d)))
                for i in edges
            )
        else:
            independent_edges = None
        if not decoded_equal or (mode == "copy" and not (payload_equal and independent_edges)):
            failures.append(f"approved range differs at {a}:{b}")
        rows.append(
            {
                "frames": [a, b],
                "approved_frames": [c, d],
                "mode": mode,
                "approval": segment["approval"],
                "approved": asset_spec,
                "decoded_exact": decoded_equal,
                "payload_exact": payload_equal,
                "independent_edges": independent_edges,
            }
        )
        require(
            isinstance(segment["approval"], str) and segment["approval"].strip(),
            "Record who confirmed the range and where",
        )

    differences = [
        index
        for index, (old, new) in enumerate(zip(before, after))
        if index not in selected and (old != new or baseline[index] != output[index])
    ]
    if differences:
        failures.append("protected picture differs")
    for item in (
        spec["master"],
        spec["final"],
        *spec.get("subtitles", []),
        *(s["approved"] for s in spec["segments"]),
    ):
        signature(root, item)
    result = {
        "master": spec["master"],
        "final": spec["final"],
        "metadata": meta,
        "protected_frames": count - len(selected),
        "outside_difference_count": len(differences),
        "first_outside_differences": differences[:30],
        "protected": protected,
        "approved_ranges": rows,
        "status": "fail" if failures else "pass",
        "failures": failures,
    }
    with args.out.open("x", encoding="utf-8") as report:
        json.dump(result, report, ensure_ascii=False, indent=2)
        report.write("\n")
    print(f"{result['status']} {args.out}")
    return int(bool(failures))


def register(sub):
    command = sub.add_parser(
        "verify-merge", help="Verify a picture-only merge against approved cuts"
    )
    command.add_argument("spec", type=Path)
    command.add_argument("out", type=Path)
    command.set_defaults(run=verify)

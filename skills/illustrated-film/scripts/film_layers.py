"""Media evidence and optional, isolated voice-effect preview. No project writes."""

from fractions import Fraction
import hashlib
import json
import math
import subprocess
import tempfile
from pathlib import Path

from film_timing import digest, read, require


def probe(path, selector):
    data = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            selector,
            "-show_streams",
            "-of",
            "json",
            path,
        ]
    )
    streams = json.loads(data)["streams"]
    require(len(streams) == 1, f"Expected one {selector} stream in {path.name}")
    return streams[0]


def pts(path, selector):
    return subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            selector,
            "-show_entries",
            "packet=pts_time,duration_time",
            "-of",
            "csv=p=0",
            path,
        ]
    )


def verify_media(t, path):
    t.verify_file("film.mp4", path)
    v, a = probe(path, "v"), probe(path, "a")
    require(int(a["sample_rate"]) == t.rate, "Wrong audio rate")
    for s in (v, a):
        require(
            abs(float(s["start_time"])) < 0.001
            and abs(float(s["duration"]) - t.frames / t.fps) < 1 / t.fps,
            "Media offset or duration mismatch",
        )
    stamps = sorted(float(x.split(b",")[0]) for x in pts(path, "v").splitlines() if x)
    require(
        len(stamps) == t.frames
        and abs(float(Fraction(v["avg_frame_rate"])) - t.fps) < 1e-5
        and all(abs(x - i / t.fps) <= 0.0001 for i, x in enumerate(stamps)),
        "Video frame count, rate or presentation times differ. Review VFR separately.",
    )


def fingerprint(path, kind):
    stream = probe(path, kind)
    data = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-i",
            path,
            "-map",
            "0:" + kind,
            "-c",
            "copy",
            "-f",
            "hash",
            "-",
        ]
    )
    fields = (
        "codec_name",
        "width",
        "height",
        "sample_rate",
        "channels",
        "pix_fmt",
        "color_range",
        "color_space",
        "sample_aspect_ratio",
        "side_data_list",
    )
    return dict(
        payload=data.decode().strip(),
        pts=hashlib.sha256(pts(path, kind)).hexdigest(),
        stream={k: stream[k] for k in fields if k in stream},
    )


def compare(args):
    require(bool(args.old_srt) == bool(args.new_srt), "Supply both SRT files")
    result = {}
    for layer, kind in (("video", "v"), ("audio", "a")):
        pair = [fingerprint(path, kind) for path in (args.before, args.after)]
        result[layer] = dict(same=pair[0] == pair[1], evidence=pair)
    if args.old_srt:
        pair = [digest(path) for path in (args.old_srt, args.new_srt)]
        result["srt"] = dict(same=pair[0] == pair[1], evidence=pair)
    require(set(args.keep) <= result.keys(), "Missing protected layer evidence")
    changed = [k for k in args.keep if not result[k]["same"]]
    print(
        json.dumps(
            dict(layers=result, changed_protected=changed), ensure_ascii=False, indent=2
        )
    )
    return int(bool(changed))


def audio_info(path, rate):
    info = probe(path, "a")
    require(
        info["codec_name"]
        in ("flac", "pcm_s16le", "pcm_s24le", "pcm_s32le", "pcm_f32le")
        and int(info["sample_rate"]) == rate
        and info["channels"] in (1, 2),
        f"Need mono/stereo lossless WAV or FLAC at {rate} Hz: {path.name}",
    )
    length = int(info["duration_ts"]) * Fraction(info["time_base"]) * rate
    require(length.denominator == 1, "Non-integral audio sample count")
    return info["channels"], int(length)


def events(t, path, windows, dry=None):
    entries = read(path)
    require(isinstance(entries, list), "Expected a voice-effect list")
    t.verify_file("events", path)
    seen = set()
    clips = []
    for event in entries:
        n = event["shot"] if t.native else event["page"]
        actor = event["actor"]
        require(
            type(n) is int
            and n not in seen
            and isinstance(actor, str)
            and actor.strip()
            and actor != "N",
            f"Shot {n}: expected one named performer and one event",
        )
        seen.add(n)
        start, stop = round(event["start"] * t.rate), round(event["end"] * t.rate)
        allowed = [j for i, j, a, b in windows if n == i and a <= start < stop <= b]
        require(
            len(allowed) == 1,
            f"Shot {n}: outside post-take window or unknown speech timing",
        )
        prev = t.takes[allowed[0] - 1].end
        require(
            event.get("earliest", 0) <= start / t.rate
            and stop / t.rate <= event.get("latest", math.inf),
            f"Shot {n}: outside approved bounds",
        )
        if "gap" in event:
            require(
                abs(start / t.rate - prev - event["gap"]) <= 1 / t.rate,
                f"Shot {n}: stale gap",
            )
        clip = (path.parent / event["file"]).resolve()
        require(
            clip.is_relative_to(path.parent.resolve()), "Clip outside event directory"
        )
        channels, samples = audio_info(clip, t.rate)
        require(samples == stop - start, f"Shot {n}: clip length changed")
        t.verify_file(f"clip-{n}", clip)
        if dry:
            import numpy as np

            buf = decode(dry, ["-af", f"atrim=start_sample={start}:end_sample={stop}"])
            data = np.frombuffer(buf, dtype="<f4")
            require(
                data.size >= samples and np.max(np.abs(data)) <= 0.001,
                f"Shot {n}: dry audio above -60 dBFS, listen before placing an effect",
            )
        clips.append((n, actor, start, stop, clip, channels))
    return clips


def decode(path, filters=(), stream=None):
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        "-xerror",
        "-i",
        path,
        "-map",
        "0:a:0",
        *filters,
        "-f",
        "f32le",
        "-",
    ]
    if stream is None:
        return subprocess.check_output(cmd)
    subprocess.run(cmd, stdout=stream, check=True)


def preview(t, clips, bed, curve, out):
    """Only rewrite event ranges. Float scratch file keeps RAM independent of film length."""
    import numpy as np

    channels, samples = audio_info(bed, t.rate)
    require(
        clips and channels == 2 and samples == round(t.frames * t.rate / t.fps),
        "Need approved clips and a full-length stereo bed",
    )
    t.verify_file("bed", bed)
    with tempfile.TemporaryDirectory(dir=out) as temp:
        raw = Path(temp) / "scratch.f32"
        with raw.open("xb") as stream:
            decode(bed, stream=stream)
        require(raw.stat().st_size == samples * 8, "Incomplete bed decode")
        track = np.memmap(raw, dtype="<f4", mode="r+", shape=(samples, 2))
        for n, _, start, stop, source, count in clips:
            cue = np.frombuffer(decode(source), dtype="<f4").reshape(
                stop - start, count
            )
            block = track[start:stop].astype("f8")
            if curve == "tanh":
                require(np.max(np.abs(block)) < 1, "Saturated bed cannot be inverted")
                merged = np.tanh(np.arctanh(block) + cue)
            else:
                merged = block + cue
            require(
                np.max(np.abs(merged)) < 1, f"Shot {n}: clipping, lower source gain"
            )
            track[start:stop] = merged
        track.flush()
        del track
        target = Path(temp) / "preview.wav"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-n",
                "-f",
                "f32le",
                "-ar",
                str(t.rate),
                "-ac",
                "2",
                "-i",
                raw,
                "-c:a",
                "pcm_s24le",
                target,
            ],
            check=True,
        )
        require(audio_info(target, t.rate) == (2, samples), "Incomplete preview")
        target.rename(out / "preview.wav")
        t.hashes["preview.wav"] = digest(out / "preview.wav")


def frames(args):
    frames = list(map(int, args.frames.split(",")))
    if frames != sorted(set(frames)) or frames[0] < 0 or len(frames) > 60:
        raise ValueError("use 1 to 60 ascending distinct frame numbers")
    if args.output.suffix.lower() != ".png" or args.output.exists():
        raise ValueError("supply a new .png path")
    if not (1 <= args.cols <= 10 and 64 <= args.width <= 1280):
        raise ValueError("bad grid size")
    info = probe(args.movie, "v")
    limit = info.get("nb_frames", "")
    if not limit.isdigit():
        limit = (
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-count_frames",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=nb_read_frames",
                    "-of",
                    "csv=p=0",
                    args.movie,
                ]
            )
            .decode()
            .strip()
        )
    require(limit.isdigit() and frames[-1] < int(limit), "frame beyond video bounds")
    filters = ["select='" + "+".join("eq(n,%d)" % n for n in frames) + "'"]
    if args.crop:
        box = list(map(int, args.crop.split(":")))
        if len(box) != 4 or min(box) < 0 or min(box[:2]) == 0:
            raise ValueError("bad crop")
        filters.append("crop=" + ":".join(map(str, box)))
        require(
            box[0] + box[2] <= info["width"] and box[1] + box[3] <= info["height"],
            "Crop outside frame",
        )
    cols = min(args.cols, len(frames))
    filters.extend(
        [
            f"scale={args.width}:-2:flags=lanczos",
            f"tile={cols}x{math.ceil(len(frames) / cols)}:nb_frames={len(frames)}:padding=4:margin=4:color=0x192433",
        ]
    )
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        "-xerror",
        "-n",
        "-i",
        args.movie,
        "-an",
        "-vf",
        ",".join(filters),
        "-frames:v",
        "1",
        "-f",
        "image2pipe",
        "-c:v",
        "png",
        "-",
    ]
    data = subprocess.check_output(cmd)
    if not data.startswith(b"\x89PNG"):
        raise ValueError("no frames read")
    with args.output.open("xb") as f:
        f.write(data)
    print("row-major frames", frames)

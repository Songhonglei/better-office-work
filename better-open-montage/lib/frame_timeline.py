"""Integer-frame documentary edits, with content-addressed shot renders."""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path
import hashlib
import json
import math
import subprocess
import tempfile

from PIL import Image, ImageDraw, ImageFont, ImageOps, __version__ as pillow_version

from lib.documentary_assets import picture_geometry, preview_image, project_path, video_fit_filter
from scripts.narration_revision import atomic_json, digest
from scripts.verify_media_sync import read_srt

STILLS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}


def _integer(value, name, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")
    return value


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def compile_timeline(project, plan, subtitles=None):
    project = Path(project).resolve()
    width = _integer(plan["width"], "width", 2)
    height = _integer(plan["height"], "height", 2)
    fps = _integer(plan["fps"], "fps", 1)
    total = _integer(plan["duration_frames"], "duration_frames", 1)
    if width % 2 or height % 2 or fps > 120:
        raise ValueError("Use even output dimensions and an integer fps <= 120")

    def to_frame(seconds):
        return (round(seconds * 1000) * fps + 999) // 1000

    cues = []
    if subtitles:
        for i, cue in enumerate(read_srt(subtitles), 1):
            start, end = to_frame(cue["start"]), to_frame(cue["end"])
            if not 0 <= start < end <= total or (cues and start < cues[-1]["end_frame"]):
                raise ValueError(f"Subtitle cue {i} is out of bounds, empty or overlaps after frame quantization")
            cues.append({"index": i, "start_frame": start, "end_frame": end, "text": cue["text"]})

    shots, ids = [], set()
    for row in plan["shots"]:
        ident = row["id"]
        if not isinstance(ident, str) or not ident.strip() or ident in ids:
            raise ValueError(f"Missing or duplicate shot ID: {ident}")
        ids.add(ident)
        if ("at_frame" in row) == ("at_cue" in row):
            raise ValueError(f"{ident}: supply exactly one of at_frame or at_cue")
        if "at_cue" in row:
            index = _integer(row["at_cue"], "at_cue", 1)
            if index > len(cues):
                raise ValueError(f"{ident}: cue {index} is absent")
            start = cues[index - 1]["start_frame"]
        else:
            start = _integer(row["at_frame"], "at_frame")
        if not (0 <= start < total) or (not shots and start != 0) or (shots and start <= shots[-1]["at_frame"]):
            raise ValueError(f"{ident}: shots must start at frame zero and increase within the timeline")
        source = project_path(project, row["source"])
        if not source.is_file():
            raise ValueError(f"{ident}: source file is missing: {source}")
        source_in = _integer(row.get("source_in_ms", 0), "source_in_ms")
        still = source.suffix.lower() in STILLS
        if still and source_in:
            raise ValueError(f"{ident}: still images do not have a source-in time")
        crop = row.get("crop", {"mode": "contain"})
        picture_geometry((width, height), (width, height), crop)
        regions = row.get("sharpness_regions", [])
        if not isinstance(regions, list):
            raise ValueError(f"{ident}: sharpness_regions must be a list")
        checked_regions = []
        if regions:
            from lib.documentary_sharpness import checked_box

            region_ids = set()
            for region in regions:
                name = region.get("id") if isinstance(region, dict) else None
                if not isinstance(name, str) or not name.strip() or name in region_ids:
                    raise ValueError(f"{ident}: sharpness regions require unique IDs")
                region_ids.add(name)
                checked_regions.append({"id": name, "box": list(checked_box(region.get("box")))})
        shots.append({"id": ident, "source": str(source.relative_to(project)), "at_frame": start,
                      "source_in_ms": source_in, "asset_id": row.get("asset_id"), "crop": crop,
                      "still": still, "hold_last_frame": row.get("hold_last_frame") is True,
                      **({"sharpness_regions": checked_regions} if checked_regions else {})})
    if not shots:
        raise ValueError("Supply at least one timeline shot")
    for i, shot in enumerate(shots):
        shot["end_frame"] = shots[i + 1]["at_frame"] if i + 1 < len(shots) else total
    for row, shot in zip(plan["shots"], shots, strict=True):
        for field in ("action_locks", "sharpness_focus"):
            windows = row.get(field, [])
            if not isinstance(windows, list):
                raise ValueError(f"{shot['id']}: {field} must be a list")
            if not windows:
                continue
            if shot["still"]:
                raise ValueError(f"{shot['id']}: {field} requires a video")
            from lib.documentary_sharpness import checked_box

            checked = []
            seen = set()
            span = shot["end_frame"] - shot["at_frame"]
            for window in windows:
                name = window.get("id") if isinstance(window, dict) else None
                if not isinstance(name, str) or not name.strip() or name in seen:
                    raise ValueError(f"{shot['id']}: {field} requires unique window IDs")
                seen.add(name)
                first, end = window.get("first_frame"), window.get("end_frame")
                if any(type(v) is not int for v in (first, end)) or not 0 <= first < end <= span:
                    raise ValueError(f"{shot['id']}: {field} must use shot-relative frames inside the shot")
                item = {"id": name, "first_frame": first, "end_frame": end}
                if field == "action_locks" and "box" in window:
                    item["box"] = list(checked_box(window["box"]))
                checked.append(item)
            shot[field] = checked
    title_timing = {"title_cues": plan["title_cues"]} if "title_cues" in plan else {}
    return {"width": width, "height": height, "fps": fps, "duration_frames": total, "shots": shots, "cues": cues,
            **title_timing}


def _run(args):
    result = subprocess.run(args, capture_output=True, text=True)
    if result.returncode:
        raise ValueError(f"{Path(args[0]).name} failed: {result.stderr.strip()[-2000:]}")
    return result.stdout


def probe(path):
    return json.loads(_run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)]))


def _stream(info, kind):
    return next((stream for stream in info["streams"] if stream["codec_type"] == kind), {})


def _duration(stream, info):
    if stream.get("duration_ts") not in (None, "N/A") and stream.get("time_base"):
        return float(Fraction(stream["time_base"]) * int(stream["duration_ts"]))
    return float(stream.get("duration", info["format"].get("duration", 0)))


def _count_matches(path, frames, width, height, fps):
    stream = _stream(probe(path), "video")
    return (stream.get("nb_frames") == str(frames) and stream.get("width") == width
            and stream.get("height") == height and Fraction(stream.get("avg_frame_rate", "0")) == fps)


def _cache_valid(path, frames, width, height, fps):
    if not path.is_file():
        return False
    try:
        return _count_matches(path, frames, width, height, fps)
    except ValueError:
        return False


def _caption_image(path, text, font_path, size):
    width, height = size
    canvas = Image.new("RGBA", size)
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.truetype(str(font_path), max(12, round(height * .048)))
    lines, current = [], ""
    for char in text:
        if current and font.getlength(current + char) > width * .84:
            lines.append(current.strip())
            current = ""
        current += char
    lines.append(current.strip())
    caption = "\n".join(lines)
    spacing, stroke = max(2, height // 140), max(1, height // 440)
    box = draw.multiline_textbbox((0, 0), caption, font=font, spacing=spacing, stroke_width=stroke, align="center")
    tw, th = box[2] - box[0], box[3] - box[1]
    if th > height / 3:
        raise ValueError("Caption exceeds the lower third; split this cue before rendering")
    x, y = (width - tw) // 2, height - round(height * .07) - th
    draw.rounded_rectangle((x - spacing, y - spacing, x + tw + spacing, y + th + spacing),
                           radius=spacing, fill=(0, 0, 0, 200))
    draw.multiline_text((x - box[0], y - box[1]), caption, font=font, spacing=spacing,
                        fill="white", stroke_width=stroke, stroke_fill="black", align="center")
    canvas.save(path)


def shot_picture_input(source, shot, fps, size, work):
    """Normalize the selected picture before subtitle or repair filters."""
    width, height = size
    picture_input = []
    if shot["still"]:
        still = work / "still.png"
        with Image.open(source) as image:
            preview_image(ImageOps.exif_transpose(image).convert("RGB"), size, shot["crop"]).save(still)
        picture_input += ["-loop", "1", "-framerate", str(fps), "-i", str(still)]
        fit = ""
    else:
        if shot["source_in_ms"]:
            picture_input += ["-ss", str(shot["source_in_ms"] / 1000)]
        picture_input += ["-i", str(source)]
        fit = video_fit_filter(width, height, shot["crop"])
    frames = shot["end_frame"] - shot["at_frame"]
    hold = f",tpad=stop_mode=clone:stop_duration={frames / fps:.9f}" if shot["hold_last_frame"] else ""
    matrix = "scale=in_color_matrix=auto:out_color_matrix=bt709,"
    return picture_input, f"[0:v]setpts=PTS-STARTPTS,{fit}{matrix}setsar=1,fps={fps},format=yuv420p{hold}[base]"


def _render_shot(source, shot, fps, size, captions, font, output, work):
    frames = shot["end_frame"] - shot["at_frame"]
    picture_input, picture_filter = shot_picture_input(source, shot, fps, size, work)
    command = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-filter_complex_threads", "1", *picture_input]
    filters = [picture_filter]
    label = "base"
    for index, (start, end, caption) in enumerate(captions, 1):
        overlay = work / f"caption-{index}.png"
        _caption_image(overlay, caption, font, size)
        command += ["-i", str(overlay)]
        filters.append(f"[{label}][{index}:v]overlay=eof_action=repeat:enable='gte(n,{start})*lt(n,{end})'[caption{index}]")
        label = f"caption{index}"
    command += ["-filter_complex", ";".join(filters), "-map", f"[{label}]", "-an", "-frames:v", str(frames),
                "-c:v", "libx264", "-preset", "fast", "-crf", "19", "-pix_fmt", "yuv420p", "-bf", "0",
                "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv",
                "-video_track_timescale", str(fps * 1000), str(output)]
    _run(command)
    if not _count_matches(output, frames, *size, fps):
        raise ValueError(f"{shot['id']}: source is too short or cannot produce {frames} whole frames")


def render_timeline(project, plan, output, audio=None, subtitles=None, *, before_publish=None):
    project = Path(project).resolve()
    output = project_path(project, str(output))
    if output.suffix.lower() != ".mp4":
        raise ValueError("Exact timeline output must be MP4")
    track_sha = digest(audio) if audio else None
    caption_sha = digest(subtitles) if subtitles else None
    timeline = compile_timeline(project, plan, subtitles)
    width, height, fps, total = (timeline[key] for key in ("width", "height", "fps", "duration_frames"))
    burn = plan.get("burn_subtitles", True)
    if type(burn) is not bool:
        raise ValueError("burn_subtitles must be a boolean")
    font = None
    if burn and timeline["cues"]:
        if not plan.get("subtitle_font"):
            raise ValueError("Set subtitle_font to a font that supports the language or explicitly disable burning")
        font = (project / plan["subtitle_font"]).resolve()
    font_sha = digest(font) if font else None
    if audio:
        info = probe(audio)
        stream = _stream(info, "audio")
        if not stream or not math.isfinite(length := _duration(stream, info)) or abs(length - total / fps) > 1 / fps:
            raise ValueError("Audio mix differs from the timeline by more than one frame; rebuild the mix")
    sources = {shot["source"]: project_path(project, shot["source"]) for shot in timeline["shots"]}
    if output in {*sources.values(), audio, subtitles, font}:
        raise ValueError("Output must be separate from the timeline inputs")
    fingerprints = {name: digest(path) for name, path in sources.items()}
    cache = project_path(project, ".cache/exact-timeline")
    cache.mkdir(parents=True, exist_ok=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    profile = {"fps": fps, "width": width, "height": height, "pipeline": digest(Path(__file__)),
               "crop_version": digest(Path(__file__).with_name("documentary_assets.py")),
               "pillow": pillow_version, "ffmpeg": _run(["ffmpeg", "-version"]).splitlines()[0]}
    rows, concat = [], []
    with tempfile.TemporaryDirectory(dir=cache, prefix=".render-") as temp:
        work = Path(temp)
        for shot in timeline["shots"]:
            start, end = shot["at_frame"], shot["end_frame"]
            captions = [(max(cue["start_frame"], start) - start, min(cue["end_frame"], end) - start, cue["text"])
                        for cue in timeline["cues"] if burn and cue["start_frame"] < end and start < cue["end_frame"]]
            key = _hash([profile, fingerprints[shot["source"]], end - start, shot["source_in_ms"],
                         shot["crop"], shot["still"], shot["hold_last_frame"], captions, font_sha if captions else None])
            clip = cache / f"{key}.mp4"
            hit = _cache_valid(clip, end - start, width, height, fps)
            if not hit:
                staged = work / "shot.mp4"
                _render_shot(sources[shot["source"]], shot, fps, (width, height), captions, font, staged, work)
                if digest(sources[shot["source"]]) != fingerprints[shot["source"]] or (
                        captions and digest(font) != font_sha):
                    raise ValueError(f"{shot['id']}: source or font changed while rendering the shot")
                staged.replace(clip)
            rows.append({"id": shot["id"], "cache_key": key, "cache_hit": hit, "frames": end - start})
            # Paths are generated from a hash. The integer-derived duration
            # avoids accumulating the MP4 container's millisecond rounding.
            concat.append(f"file ../{key}.mp4\nduration {(end - start) / fps:.9f}\n")
        listing = work / "shots.ffconcat"
        listing.write_text("ffconcat version 1.0\n" + "".join(concat), encoding="ascii")
        with tempfile.TemporaryDirectory(dir=output.parent, prefix=".export-") as export_dir:
            staged = Path(export_dir) / "master.mp4"
            command = ["ffmpeg", "-nostdin", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(listing)]
            if audio:
                samples = round(Fraction(total * 48000, fps))
                command += ["-i", str(audio), "-map", "0:v:0", "-map", "1:a:0",
                            "-af", f"aresample=48000,apad,atrim=end_sample={samples}",
                            "-c:a", "aac", "-b:a", "192k"]
            else:
                command += ["-map", "0:v:0", "-an"]
            # Segments have no B-frames. Restamp video packets on the original
            # frame grid instead of accumulating concat's microsecond rounding.
            _run(command + ["-c:v", "copy", "-bsf:v", "setts=pts=N*1000:dts=N*1000:duration=1000",
                            "-video_track_timescale", str(fps * 1000), "-movflags", "+faststart", str(staged)])
            if not _count_matches(staged, total, width, height, fps):
                raise ValueError("Exported video does not match the exact frame plan")
            if audio:
                info = probe(staged)
                encoded = _stream(info, "audio")
                if not encoded or abs(_duration(encoded, info) - total / fps) > 1 / fps:
                    raise ValueError("Exported audio does not reach the end of the video")
            if (any(digest(path) != fingerprints[name] for name, path in sources.items())
                    or (audio and digest(audio) != track_sha) or (subtitles and digest(subtitles) != caption_sha)
                    or (font and digest(font) != font_sha)):
                raise ValueError("A render input changed during rendering; rebuild before export")
            if before_publish:
                before_publish()
            receipt = {"video_sha256": digest(staged), "video": str(output), "plan_sha256": _hash(plan),
                       "source_sha256": fingerprints, "audio_sha256": track_sha, "subtitle_sha256": caption_sha,
                       "burned_subtitles": bool(burn and timeline["cues"]), "timeline": timeline, "shots": rows}
            staged.replace(output)
            atomic_json(output.with_suffix(".timeline.json"), receipt)
    return receipt

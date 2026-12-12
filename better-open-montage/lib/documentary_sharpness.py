"""Screen the visible shot regions for sustained loss of detail."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

from lib.documentary_assets import preview_image, project_path, video_fit_filter


SAMPLE_FPS = 4
MAX_SAMPLES = 160
SOFT_DETAIL = .26
SEVERE_DETAIL = .14
MIN_REGION_PIXELS = 24


def checked_box(box):
    """Validate a normalized left, top, right, bottom rectangle."""
    if (not isinstance(box, (list, tuple)) or len(box) != 4
            or not all(type(v) in (int, float) and math.isfinite(v) and 0 <= v <= 1 for v in box)
            or box[0] >= box[2] or box[1] >= box[3]):
        raise ValueError("Use a normalized [left, top, right, bottom] with positive area")
    return tuple(box)


def timeline_key(timeline):
    return hashlib.sha256(json.dumps(timeline, sort_keys=True).encode()).hexdigest()


def file_sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _vision_helper():
    if sys.platform != "darwin" or not shutil.which("swiftc"):
        return None, "Apple Vision and the Swift toolchain are required for automatic face detection"
    source = Path(__file__).resolve().parents[1] / "scripts/vision_faces.swift"
    cache = Path.home() / "Library/Caches/OpenMontage/sharpness"
    path = cache / f"vision-{file_sha(source)[:16]}-{platform.machine()}"
    if path.is_file():
        return path, None
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as temp:
        candidate = Path(temp) / "vision-faces"
        result = subprocess.run(["swiftc", "-O", str(source), "-o", str(candidate)],
                                capture_output=True, text=True, check=False, timeout=120)
        if result.returncode:
            return None, result.stderr.strip()[-350:] or "Could not compile the Vision helper"
        candidate.replace(path)
    return path, None


def _face_boxes(binary, frames):
    h, w = frames.shape[1:]
    result = subprocess.run([str(binary), str(w), str(h)], input=frames.tobytes(),
                            capture_output=True, check=True, timeout=90)
    boxes = json.loads(result.stdout)
    if len(boxes) != len(frames):
        raise ValueError("Vision did not return a row for each frame")
    return [[checked_box([min(1., max(0., v)) for v in box]) for box in row] for row in boxes]


def _focus_windows(shot, fps):
    if shot["still"]:
        return []
    span = shot["end_frame"] - shot["at_frame"]
    edge = min(span, max(1, math.ceil(fps / 2)))
    return [("opening", 0, edge), ("ending", span - edge, span),
            *((row["id"], row["first_frame"], row["end_frame"])
              for row in shot.get("sharpness_focus", []))]


def _sample(project, shot, timeline, focus=()):
    source = project_path(project, shot["source"])
    fps = timeline["fps"]
    width, height = timeline["width"], timeline["height"]
    ratio = min(1, 640 / max(width, height))
    width, height = (max(2, round(edge * ratio / 2) * 2) for edge in (width, height))
    span = shot["end_frame"] - shot["at_frame"]
    step = max(1, round(fps / SAMPLE_FPS), math.ceil(span / MAX_SAMPLES))
    offsets = set(range(0, span, step))
    for _, first, end in focus:
        offsets.update(range(first, end))
    frames = [shot["at_frame"] + offset for offset in sorted(offsets)]
    if shot["still"]:
        with Image.open(source) as image:
            image = preview_image(ImageOps.exif_transpose(image).convert("RGB"), (width, height), shot["crop"])
        return [shot["at_frame"]], np.asarray(image.convert("L"))[None, :, :], span
    hold = f",tpad=stop_mode=clone:stop_duration={span / fps:.9f}" if shot["hold_last_frame"] else ""
    fit = video_fit_filter(width, height, shot["crop"])
    select = "+".join([f"not(mod(n,{step}))", *(f"between(n,{first},{end - 1})" for _, first, end in focus)])
    filters = f"setpts=PTS-STARTPTS,{fit}fps={fps}{hold},trim=end_frame={span},select='{select}',format=gray"
    result = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-threads", "2", "-filter_threads", "1",
                             "-ss", str(shot["source_in_ms"] / 1000), "-i", str(source), "-map", "0:v:0",
                             "-vf", filters, "-frames:v", str(len(frames)), "-fps_mode", "passthrough",
                             "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                            capture_output=True, check=True, timeout=120)
    samples = np.frombuffer(result.stdout, dtype=np.uint8).reshape(-1, height, width)
    if len(samples) != len(frames):
        raise ValueError(f"Decoded {len(samples)} of {len(frames)} samples")
    return frames, samples, step


def pixel_box(box, size):
    return tuple(round(n * size[i % 2]) for i, n in enumerate(box))


def _detail(frame, box):
    left, top, right, bottom = pixel_box(box, (frame.shape[1], frame.shape[0]))
    if min(right - left, bottom - top) < MIN_REGION_PIXELS:
        return None
    crop = frame[top:bottom, left:right]
    if crop.std() < 6 or not 12 < crop.mean() < 242:
        return None
    image = Image.fromarray(crop).filter(ImageFilter.GaussianBlur(.55))
    fine = np.asarray(image, dtype=np.float32)
    coarse = np.asarray(image.filter(ImageFilter.GaussianBlur(1.6)), dtype=np.float32)

    def edge_energy(pixels):
        dx = pixels[1:-1, 2:] - pixels[1:-1, :-2]
        dy = pixels[2:, 1:-1] - pixels[:-2, 1:-1]
        return float(np.sqrt(np.mean(dx * dx + dy * dy)))

    edges = edge_energy(fine)
    return max(0., 1 - edge_energy(coarse) / edges) if edges >= 2 else None


def _tile_matches(samples, box, candidates, clear):
    left, top, right, bottom = pixel_box(box, (samples.shape[2], samples.shape[1]))

    def layout(i):
        crop = Image.fromarray(samples[i, top:bottom, left:right])
        features = np.asarray(crop.resize((12, 12), Image.Resampling.BOX), dtype=np.float32).ravel()
        features -= features.mean()
        return features / max(1., np.linalg.norm(features))

    reference = np.stack([layout(i) for i in clear])
    return [i for i in candidates if np.max(reference @ layout(i)) >= .90]


def _overlap(a, b):
    intersection = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    if not intersection:
        return 0.
    return intersection / ((a[2]-a[0])*(a[3]-a[1]) + (b[2]-b[0])*(b[3]-b[1]) - intersection)


def _tracks(rows):
    tracks = []
    for index, boxes in enumerate(rows):
        options = []
        for track, observations in enumerate(tracks):
            last, previous = observations[-1]
            if index - last <= 3:
                options.extend((_overlap(previous, b), track, i) for i, b in enumerate(boxes))
        assigned, used = set(), set()
        for intersection, track, i in sorted(options, reverse=True):
            if intersection >= .28 and track not in assigned and i not in used:
                tracks[track].append((index, boxes[i]))
                assigned.add(track)
                used.add(i)
        tracks.extend([(index, b)] for i, b in enumerate(boxes) if i not in used)
    return tracks


def _inside_face(box):
    left, top, right, bottom = box
    dx, dy = (right - left) * .10, (bottom - top) * .13
    return left + dx, top + dy, right - dx, bottom - dy


def _runs(indices):
    run = []
    for index in indices:
        if run and index != run[-1] + 1:
            yield run
            run = []
        run.append(index)
    if run:
        yield run


def _focus_findings(indices, samples, windows, regions, faces, start, emit):
    if not windows:
        return
    focused = {frame for _, first, end in windows for frame in range(start + first, start + end)}
    face_tracks = [(f"face-{n}", {i: _inside_face(box) for i, box in track})
                   for n, track in enumerate(_tracks(faces), 1)]
    areas = [("region", row["id"], dict.fromkeys(range(len(indices)), row["box"])) for row in regions]
    areas.extend(("face", name, boxes) for name, boxes in face_tracks)
    for kind, label, boxes in areas:
        scores = {indices[i]: (i, value) for i, box in boxes.items()
                  if (value := _detail(samples[i], box)) is not None}
        if not scores:
            continue
        # Use the same subject's sharper frames as a reference. Whole-face
        # values can stay above the ordinary threshold even with soft eyes.
        baseline = float(np.quantile([value for _, value in scores.values()], .85))
        limit = max(SOFT_DETAIL, baseline * .84)
        weak = sorted(frame for frame in focused if frame in scores and scores[frame][1] < limit)
        for frames in _runs(weak):
            if len(frames) < 2 and scores[frames[0]][1] >= SEVERE_DETAIL:
                continue
            positions = [scores[frame][0] for frame in frames]
            score = float(np.median([scores[frame][1] for frame in frames]))
            names = list(dict.fromkeys(name for name, first, end in windows
                                       if start + first <= frames[-1] and frames[0] < start + end))
            emit(kind, label, positions, boxes, round(score, 3), dense_windows=names)


def _timecode(seconds):
    mins, millis = divmod(round(seconds * 1000), 60000)
    return f"{mins:02d}:{millis / 1000:06.3f}"


def _write_evidence(directory, ident, frame, box):
    inset = frame.crop(pixel_box(box, frame.size))
    preview = frame.copy()
    preview.thumbnail((640, 480))
    rect = pixel_box(box, preview.size)
    draw = ImageDraw.Draw(preview)
    draw.rectangle(rect, outline="#ffbe4a", width=2)
    sheet = Image.new("RGB", (preview.width + max(200, inset.width), max(preview.height, inset.height)), "#141414")
    sheet.paste(preview, (0, 0))
    sheet.paste(inset, (preview.width + (sheet.width - preview.width - inset.width) // 2, 0))
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{ident}.png"
    sheet.save(path)
    return str(path)


def _capture_evidence(project, shot, timeline, findings, directory):
    from lib.frame_timeline import shot_picture_input
    from scripts.review_caption_frames import _select_frames

    directory.mkdir(parents=True, exist_ok=True)
    positions = sorted({f["sample_frame"] - shot["at_frame"] for f in findings})
    filenames = {}
    with TemporaryDirectory(dir=directory) as temp:
        work = Path(temp)
        size = timeline["width"], timeline["height"]
        source = project_path(project, shot["source"])
        inputs, graph = shot_picture_input(source, shot, timeline["fps"], size, work)
        filters = f"{graph};[base]select='{_select_frames(positions)}'[samples]"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-filter_complex_threads", "1", *inputs,
                        "-filter_complex", filters, "-map", "[samples]", "-fps_mode", "passthrough",
                        "-frames:v", str(len(positions)), "-threads", "1", str(work / "frame-%04d.png")],
                       capture_output=True, check=True, timeout=120)
        for offset, frame in enumerate(positions, 1):
            with Image.open(work / f"frame-{offset:04d}.png") as image:
                for finding in findings:
                    if finding["sample_frame"] - shot["at_frame"] == frame:
                        filenames[finding["id"]] = _write_evidence(directory, finding["id"], image.convert("RGB"),
                                                                 finding["region_box"])
    return filenames


def _inspect_shot(project, timeline, shot, detector, evidence):
    source = project_path(project, shot["source"])

    def source_state():
        info = source.stat()
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns

    before = source_state()
    fps = timeline["fps"]
    focus = _focus_windows(shot, fps)
    full_indices, full_samples, step = _sample(project, shot, timeline, focus)
    regular = [i for i, n in enumerate(full_indices) if (n - shot["at_frame"]) % step == 0]
    indices, samples = [full_indices[i] for i in regular], full_samples[regular]
    findings = []
    minimum = 1 if shot["still"] else 3
    counts = {"faces": 0, "small_or_flat": 0}
    detector_error = None

    def finding(kind, label, run, boxes, score, *, eligible=False, dense_windows=None):
        positions, interval = (full_indices, 1) if dense_windows else (indices, step)
        first = positions[run[0]]
        end = min(shot["end_frame"], positions[run[-1]] + interval)
        mid = run[len(run)//2]
        rect = boxes[mid]
        suffix = "\0dense" if dense_windows else ""
        ident = hashlib.sha256(f"{shot['id']}\0{kind}\0{label}\0{first}{suffix}".encode()).hexdigest()[:16]
        row = {"id": ident, "shot_id": shot["id"], "source": shot["source"], "kind": kind, "region": label,
               "first_frame": first, "end_frame": end, "sample_frame": positions[mid],
               "start_timecode": _timecode(first / fps), "end_timecode": _timecode(end / fps),
               "region_box": list(rect), "detail_score": score, "repairable": eligible}
        if dense_windows:
            row.update(sampling="dense", focus_windows=dense_windows)
            # Keep a more precise boundary when the dense run extends past
            # coarse evidence, while avoiding a second alert for the same run.
            if any(prior["kind"] == kind and prior["first_frame"] <= first and prior["end_frame"] >= end
                   and _overlap(prior["region_box"], rect) >= .55 for prior in findings):
                return
        findings.append(row)

    def measure(kind, label, boxes, *, relative_only=False):
        scores = {i: _detail(samples[i], box) for i, box in boxes.items()}
        counts["small_or_flat"] += sum(value is None for value in scores.values())
        usable = {i: value for i, value in scores.items() if value is not None}
        if not usable:
            return
        baseline = float(np.quantile(list(usable.values()), .85))
        limit = min(SOFT_DETAIL, baseline * .65) if relative_only else SOFT_DETAIL
        soft = [i for i, value in usable.items() if value < limit]
        if relative_only and soft:
            clear = [i for i, value in usable.items() if value >= baseline and value > SOFT_DETAIL]
            soft = _tile_matches(samples, next(iter(boxes.values())), soft, clear) if clear else []
        for run in _runs(soft):
            if len(run) < minimum:
                continue
            score = float(np.median([usable[i] for i in run]))
            # A static, feathered patch can follow small changes in position.
            # Moving subjects and very soft detail need a visual edit decision.
            middle = boxes[run[len(run)//2]]
            eligible = score >= SEVERE_DETAIL and all(_overlap(middle, boxes[i]) >= .70 for i in run)
            finding(kind, label, run, boxes, round(score, 3), eligible=eligible)

    for region in shot.get("sharpness_regions", []):
        measure("region", region["id"], dict.fromkeys(range(len(samples)), region["box"]))
    # Grid tiles look for detail that was present elsewhere in the same shot.
    # Constant background defocus cannot trigger this comparison.
    for col in range(4):
        for row in range(3):
            box = ((col + .12) / 4, (row + .12) / 3, (col + .88) / 4, (row + .88) / 3)
            measure("tile", f"{row + 1}-{col + 1}", dict.fromkeys(range(len(samples)), box), relative_only=True)
    observations = []
    if detector:
        try:
            observations = _face_boxes(detector, full_samples)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            observations = []
            detector_error = _error(exc)
        coarse_faces = [observations[i] for i in regular] if observations else []
        for number, sequence in enumerate(_tracks(coarse_faces), 1):
            counts["faces"] += 1
            boxes = {i: _inside_face(box) for i, box in sequence}
            label = f"face-{number}"
            measure("face", label, boxes)
            for (a, prior), (b, after) in zip(sequence, sequence[1:]):
                if b - a > 1 and _overlap(prior, after) >= .60:
                    run = list(range(a + 1, b))
                    finding("face_tracking_gap", label, run, dict.fromkeys(run, prior), None)
    _focus_findings(full_indices, full_samples, focus, shot.get("sharpness_regions", []),
                    observations, shot["at_frame"], finding)
    if findings:
        identity = file_sha(source)
        for row in findings:
            row["source_sha256"] = identity
    evidence_error = None
    if findings and evidence is not None:
        try:
            paths = _capture_evidence(project, shot, timeline, findings, evidence)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            evidence_error = _error(exc)
        else:
            for row in findings:
                row["evidence"] = paths[row["id"]]
    if source_state() != before:
        raise ValueError("The source changed during sharpness analysis; run preflight again")
    visible = {frame for frame, boxes in zip(full_indices, observations) if boxes}
    origin = shot["at_frame"]
    dense_coverage = [{"id": name, "first_frame": origin + first,
                       "end_frame": origin + end, "sampled_frames": end - first,
                       "face_detected_frames": (sum(n in visible for n in range(origin + first, origin + end))
                                                if observations else None)}
                      for name, first, end in focus]
    return findings, counts, detector_error, evidence_error, dense_coverage


def _error(exc):
    if isinstance(exc, subprocess.CalledProcessError) and exc.stderr:
        return exc.stderr.decode(errors="replace").strip()[-350:]
    return str(exc)


def check_sharpness(project, timeline, evidence=None):
    try:
        helper, reason = _vision_helper()
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        helper, reason = None, _error(exc)

    def inspect(shot):
        try:
            return _inspect_shot(project, timeline, shot, helper, evidence), None
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            return None, {"shot_id": shot["id"], "error": _error(exc)}

    findings, errors, face_errors, evidence_errors, dense_coverage = [], [], [], [], []
    counts = {"faces": 0, "small_or_flat": 0}
    with ThreadPoolExecutor(max_workers=2) as pool:
        for shot, (result, error) in zip(timeline["shots"], pool.map(inspect, timeline["shots"])):
            if error:
                errors.append(error)
                continue
            rows, current, detector_error, evidence_error, coverage = result
            findings.extend(rows)
            if coverage:
                dense_coverage.append({"shot_id": shot["id"], "windows": coverage})
            for key in counts:
                counts[key] += current[key]
            if detector_error:
                face_errors.append({"shot_id": shot["id"], "error": detector_error})
            if evidence_error:
                evidence_errors.append({"shot_id": shot["id"], "error": evidence_error})
    status = "incomplete" if errors or face_errors or not helper else "review" if findings else "pass"
    return {"status": status, "timeline_sha256": timeline_key(timeline), "target_sample_fps": SAMPLE_FPS,
            "dense_coverage": dense_coverage,
            "sampled_shots": len(timeline["shots"]) - len(errors), "findings": findings, "errors": errors,
            "evidence_errors": evidence_errors,
            "face_detection": {"status": "incomplete" if face_errors else "available" if helper else "unavailable",
                               "reason": reason, "errors": face_errors, "tracks_detected": counts["faces"]},
            "small_or_low_detail_samples": counts["small_or_flat"]}

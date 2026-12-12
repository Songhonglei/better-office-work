"""Preview and apply one explicitly approved regional sharpness repair."""
from __future__ import annotations

from copy import deepcopy
from io import BytesIO
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from lib.documentary_assets import picture_geometry, project_path
from lib.documentary_sharpness import checked_box, file_sha, pixel_box, timeline_key
from lib.frame_timeline import _count_matches, shot_picture_input
from lib.shot_revision import application_scope, stage_replacement, verify_action_locks
from scripts.narration_revision import atomic_json, read


FFMPEG = ["ffmpeg", "-nostdin", "-v", "error", "-filter_complex_threads", "1"]
METHOD = "feathered-local-luma-sharpen"
REPLACEMENT = "scoped-video-replacement"


def _ffmpeg(command):
    try:
        result = subprocess.run([*FFMPEG, *command], capture_output=True, check=False, timeout=300)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("FFmpeg timed out preparing the repair preview") from exc
    if result.returncode:
        raise ValueError(f"Sharpness preview failed: {result.stderr.decode(errors='replace').strip()[-800:]}")
    return result.stdout


def _selected(project, timeline, manifest, binding):
    shot = next((row for row in timeline["shots"] if row["id"] == binding["shot_id"]), None)
    if shot is None or shot["source"] != binding["source"]:
        raise ValueError("The selected shot changed; rerun preflight")
    source = project_path(project, shot["source"])
    if file_sha(source) != binding["source_sha256"]:
        raise ValueError("The selected source bytes changed; rerun preflight")
    asset = next((row for row in manifest["assets"] if row["id"] == shot["asset_id"]), None)
    if asset is None or project_path(project, asset["path"]) != source:
        raise ValueError("The selected shot must match the asset manifest")
    first, end, sample = (binding[k] for k in ("first_frame", "end_frame", "sample_frame"))
    if (any(type(v) is not int for v in (first, end, sample))
            or not shot["at_frame"] <= first <= sample < end <= shot["end_frame"]):
        raise ValueError("The repair range must be entirely inside the selected shot")
    return shot, source, asset


def _patch(path, shot, timeline, binding, work):
    fps = timeline["fps"]
    size = timeline["width"], timeline["height"]
    rect = pixel_box(checked_box(binding["region_box"]), size)
    left, top, right, bottom = (n // 2 * 2 for n in rect)
    width, height = right - left, bottom - top
    if min(width, height) < 12:
        raise ValueError("The selected patch is too small to repair")

    source_input, base = shot_picture_input(path, shot, fps, size, work)
    mask_path = work / "feather.png"
    border = max(2, min(14, min(width, height) // 8))
    mask = Image.new("L", (width, height))
    ImageDraw.Draw(mask).rectangle((border, border, width - border - 1, height - border - 1), fill=255)
    mask.filter(ImageFilter.GaussianBlur(border / 2)).save(mask_path)
    first = binding["first_frame"] - shot["at_frame"]
    end = binding["end_frame"] - shot["at_frame"]
    sample = binding["sample_frame"] - shot["at_frame"]
    frames = shot["end_frame"] - shot["at_frame"]
    graph = (f"{base};[base]split[clean][region];"
             f"[region]crop={width}:{height}:{left}:{top},unsharp=5:5:0.55:5:5:0[detail];"
             "[1:v]format=gray[mask];[detail][mask]alphamerge=shortest=1[patch];"
             f"[clean][patch]overlay={left}:{top}:shortest=1:enable='gte(n,{first})*lt(n,{end})'[out]")
    candidate = work / ("candidate.png" if shot["still"] else "candidate.mp4")
    if shot["still"]:
        encoding = ["-frames:v", "1", "-c:v", "png", "-pix_fmt", "rgb24"]
    else:
        encoding = ["-frames:v", str(frames), "-c:v", "libx264", "-preset", "fast", "-crf", "0",
                    "-pix_fmt", "yuv420p", "-color_primaries", "bt709", "-color_trc", "bt709",
                    "-colorspace", "bt709", "-color_range", "tv"]
    _ffmpeg([*source_input, "-loop", "1", "-framerate", str(fps), "-i", str(mask_path),
             "-filter_complex", graph, "-map", "[out]", "-an", *encoding, str(candidate)])
    if not shot["still"] and not _count_matches(candidate, frames, *size, fps):
        raise ValueError("Repair candidate changed the frame count or picture profile")

    def frame(inputs, transform):
        image = _ffmpeg([*inputs, "-filter_complex", transform, "-map", "[sample]",
                         "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"])
        return Image.open(BytesIO(image)).convert("RGB")

    pick = f"select='eq(n,{sample})'[sample]"
    before = frame(source_input, f"{base};[base]{pick}")
    after = frame(["-i", str(candidate)], f"[0:v]{pick}")
    before_crop, after_crop = (image.crop((left, top, right, bottom)) for image in (before, after))
    if before_crop.tobytes() == after_crop.tobytes():
        raise ValueError("The local sharpening did not change the selected pixels")
    comparison = work / "comparison.png"
    sheet = Image.new("RGB", (width * 2, height + 26), "#181818")
    sheet.paste(before_crop, (0, 26))
    sheet.paste(after_crop, (width, 26))
    draw = ImageDraw.Draw(sheet)
    draw.text((3, 5), "Before", fill="white")
    draw.text((width + 3, 5), "Candidate", fill="white")
    sheet.save(comparison)
    return candidate, comparison


def _save_preview(project, plan, manifest, timeline, directory, binding, scope, candidate, comparison,
                  method, locks, *, trial=None):
    reviewed_candidate = directory / candidate.name
    reviewed_comparison = directory / comparison.name
    payload = {"method": method, "finding": binding, "application_scope": scope, "action_locks": locks,
               "plan_sha256": timeline_key(plan), "manifest_sha256": timeline_key(manifest),
               "timeline_sha256": timeline_key(timeline),
               "candidate": str(reviewed_candidate.relative_to(project)), "candidate_sha256": file_sha(candidate),
               "comparison": str(reviewed_comparison.relative_to(project)), "comparison_sha256": file_sha(comparison)}
    if trial:
        payload["trial"] = trial
    directory.mkdir(exist_ok=False)
    candidate.replace(reviewed_candidate)
    comparison.replace(reviewed_comparison)
    receipt = {"confirmation_code": timeline_key(payload)[:16], "proposal": payload}
    receipt_path = directory / "approval.json"
    atomic_json(receipt_path, receipt)
    return {"status": "awaiting_confirmation", **receipt, "receipt": str(receipt_path)}


def preview_repair(project, plan, manifest, timeline, report, finding_id, directory):
    sharpness = report["local_sharpness"]
    if sharpness["timeline_sha256"] != timeline_key(timeline):
        raise ValueError("The preflight report refers to a different timeline")
    finding = next((row for row in sharpness["findings"] if row["id"] == finding_id), None)
    if finding is None or finding["repairable"] is not True or finding["kind"] not in {"region", "face", "tile"}:
        raise ValueError("Select a repairable soft-detail finding from preflight")
    binding = {key: finding[key] for key in ("id", "shot_id", "source", "source_sha256",
                                             "first_frame", "end_frame", "sample_frame", "region_box")}
    shot, source, _ = _selected(project, timeline, manifest, binding)
    directory.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory.parent) as temp:
        work = Path(temp)
        candidate, comparison = _patch(source, shot, timeline, binding, work)
        locks = verify_action_locks(source, shot, timeline, candidate, work, _ffmpeg)
        if file_sha(source) != binding["source_sha256"]:
            raise ValueError("The source changed while preparing the preview")
        scope = application_scope(shot, timeline, binding["first_frame"], binding["end_frame"])
        return _save_preview(project, plan, manifest, timeline, directory, binding, scope, candidate, comparison,
                             METHOD, locks)


def preview_replacement(project, plan, manifest, timeline, shot_id, incoming, first, end, directory):
    shot = next((row for row in timeline["shots"] if row["id"] == shot_id), None)
    if shot is None or shot["still"]:
        raise ValueError("Select an existing video shot")
    scope = application_scope(shot, timeline, first, end, context=6)
    source = project_path(project, shot["source"])
    binding = {"shot_id": shot_id, "source": shot["source"], "source_sha256": file_sha(source),
               "first_frame": first, "end_frame": end, "sample_frame": first}
    shot, source, _ = _selected(project, timeline, manifest, binding)
    trial = {"path": str(incoming.relative_to(project)), "sha256": file_sha(incoming)}
    directory.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory.parent) as temp:
        work = Path(temp)
        candidate, comparison = stage_replacement(source, shot, timeline, incoming, scope, work, _ffmpeg)
        locks = verify_action_locks(source, shot, timeline, candidate, work, _ffmpeg)
        if file_sha(source) != binding["source_sha256"] or file_sha(incoming) != trial["sha256"]:
            raise ValueError("The source or trial changed while preparing the preview")
        return _save_preview(project, plan, manifest, timeline, directory, binding, scope, candidate, comparison,
                             REPLACEMENT, locks, trial=trial)


def apply_repair(project, plan, manifest, timeline, approval_file, confirm, directory):
    receipt = read(approval_file)
    proposed = receipt["proposal"]
    if (not confirm or confirm != receipt["confirmation_code"] or confirm != timeline_key(proposed)[:16]
            or proposed["method"] not in {METHOD, REPLACEMENT}):
        raise ValueError("The confirmation code must match the reviewed proposal")
    for name, data in (("plan", plan), ("manifest", manifest), ("timeline", timeline)):
        if proposed[f"{name}_sha256"] != timeline_key(data):
            raise ValueError(f"The {name} changed after preview; rerun preflight")
    binding = proposed["finding"]
    shot, source, asset = _selected(project, timeline, manifest, binding)
    replacement = proposed["method"] == REPLACEMENT
    scope = application_scope(shot, timeline, binding["first_frame"], binding["end_frame"],
                              context=6 if replacement else 0)
    # Older local-sharpen receipts already bind the range in their finding.
    if (replacement or "application_scope" in proposed) and proposed.get("application_scope") != scope:
        raise ValueError("The approved application range changed; prepare a new preview")
    candidate = project_path(project, proposed["candidate"])
    comparison = project_path(project, proposed["comparison"])
    if file_sha(candidate) != proposed["candidate_sha256"] or file_sha(comparison) != proposed["comparison_sha256"]:
        raise ValueError("The reviewed preview changed; generate a new proposal")
    if replacement:
        trial = proposed["trial"]
        if file_sha(project_path(project, trial["path"])) != trial["sha256"]:
            raise ValueError("The trial changed after preview; prepare a new preview")
    with TemporaryDirectory() as temp:
        locks = verify_action_locks(source, shot, timeline, candidate, Path(temp), _ffmpeg)
    if locks != proposed.get("action_locks", []):
        raise ValueError("The action lock evidence changed; prepare a new preview")
    if file_sha(source) != binding["source_sha256"]:
        raise ValueError("The selected source changed while checking the repair")

    staged = directory / candidate.name
    approved = directory / "approved-repair.json"
    revised_plan, revised_manifest = deepcopy(plan), deepcopy(manifest)
    selected = next(row for row in revised_plan["shots"] if row["id"] == shot["id"])
    new_id = f"{asset['id']}-sharpness-{confirm}"
    new_source = str(staged.relative_to(project))
    selected.update(source=new_source, source_in_ms=0, crop={"mode": "contain"},
                    hold_last_frame=False, asset_id=new_id)
    asset_copy = {**asset, "id": new_id, "path": new_source, "crop": {"mode": "contain"},
                  "repair_record": str(approved.relative_to(project))}
    if "application_scope" in proposed:
        asset_copy["scoped_repair"] = True
    # Archive face boxes describe the original source image. Reproject them
    # onto the corrected, already fitted picture used by the revised plan.
    if shot["still"] and any(person.get("face") for person in asset.get("people", [])):
        asset_copy["people"] = _fit_faces(project, shot, timeline, asset["people"])
    revised_manifest["assets"].append(asset_copy)
    new_plan = directory / "plan.json"
    new_manifest = directory / "assets.json"

    directory.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(candidate, staged)
    if file_sha(staged) != proposed["candidate_sha256"]:
        raise ValueError("The candidate changed while copying")
    atomic_json(approved, {**receipt, "applied_scope": scope, "status": "confirmed"})
    atomic_json(new_plan, revised_plan)
    atomic_json(new_manifest, revised_manifest)
    return {"status": "confirmed", "plan": str(new_plan), "manifest": str(new_manifest), "approval": str(approved)}


def _fit_faces(project, shot, timeline, people):
    with Image.open(project_path(project, shot["source"])) as original:
        width, height = ImageOps.exif_transpose(original).size
    target = timeline["width"], timeline["height"]
    result = deepcopy(people)
    for person in result:
        if not person.get("face"):
            continue
        x0, y0, x1, y1 = checked_box(person["face"])
        if shot["crop"].get("mode", "contain") == "cover":
            left, top, right, bottom = picture_geometry((width, height), target, shot["crop"])
            projected = [(x0 * width - left) / (right - left), (y0 * height - top) / (bottom - top),
                         (x1 * width - left) / (right - left), (y1 * height - top) / (bottom - top)]
        else:
            fitted = ImageOps.contain(Image.new("L", (width, height)), target).size
            left, top = (target[0] - fitted[0]) // 2, (target[1] - fitted[1]) // 2
            projected = [(x * fitted[0] + left) / target[0] if i % 2 == 0 else
                         (x * fitted[1] + top) / target[1] for i, x in enumerate((x0, y0, x1, y1))]
        if any(value < -.5 / target[i % 2] or value > 1 + .5 / target[i % 2]
               for i, value in enumerate(projected)):
            raise ValueError("A sharpness repair cannot change the coverage of an existing cropped face")
        person["face"] = list(checked_box([min(1., max(0., value)) for value in projected]))
    return result

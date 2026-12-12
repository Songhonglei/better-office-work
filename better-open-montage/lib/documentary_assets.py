"""Coverage, crop and rights checks for documentary archive material."""
from __future__ import annotations

from math import isfinite
from pathlib import Path
from io import BytesIO
import subprocess
from urllib.parse import urlsplit

from PIL import Image, ImageDraw, ImageOps


def project_path(project: Path, value: str) -> Path:
    path = (project / value).resolve()
    if not path.is_relative_to(project.resolve()):
        raise ValueError(f"Path must stay inside the project: {value}")
    return path


def picture_geometry(size, target, crop):
    """Return the source area visible in the render, in original pixels."""
    width, height = size
    dst_w, dst_h = target
    mode = crop.get("mode", "contain")
    if mode == "contain":
        return 0., 0., float(width), float(height)
    if mode != "cover":
        raise ValueError(f"Unknown image fitting mode: {mode}")
    x, y = crop.get("anchor", [.5, .5])
    if not (0 <= x <= 1 and 0 <= y <= 1):
        raise ValueError("Crop anchor must be between zero and one")
    scale = max(dst_w / width, dst_h / height)
    visible_w, visible_h = min(width, dst_w / scale), min(height, dst_h / scale)
    left, top = (width - visible_w) * x, (height - visible_h) * y
    return left, top, left + visible_w, top + visible_h


def preview_image(image, size, crop):
    if crop.get("mode", "contain") == "cover":
        box = picture_geometry(image.size, size, crop)
        return image.resize(size, Image.Resampling.LANCZOS, box=box)
    fitted = ImageOps.contain(image, size, Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", size, "#181818")
    canvas.paste(fitted, ((size[0] - fitted.width) // 2, (size[1] - fitted.height) // 2))
    return canvas


def video_fit_filter(width, height, crop):
    if crop.get("mode") == "cover":
        x, y = crop.get("anchor", [.5, .5])
        return (f"scale={width}:{height}:force_original_aspect_ratio=increase:force_divisible_by=2:reset_sar=1,"
                f"crop={width}:{height}:(iw-ow)*{x}:(ih-oh)*{y},")
    return (f"scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2:reset_sar=1,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=0x181818,")


def _faces(people, image, target, crop, report):
    visible = picture_geometry(image.size, target, crop)
    w, h = image.size
    for person in people:
        box = person.get("face")
        if box is None:
            if crop.get("mode") == "cover":
                report["crop_review_required"].append(person["subject"])
            continue
        if len(box) != 4 or not all(isfinite(v) and 0 <= v <= 1 for v in box):
            raise ValueError(f"Face box must be four normalized coordinates: {person['subject']}")
        x0, y0, x1, y1 = box
        if x0 >= x1 or y0 >= y1:
            raise ValueError(f"Face box coordinates are out of order: {person['subject']}")
        left, top, right, bottom = visible
        # Allow only a subpixel tolerance for resampling.
        if left - .5 > x0 * w or top - .5 > y0 * h or right + .5 < x1 * w or bottom + .5 < y1 * h:
            report["cropped_faces"].append(person["subject"])


def preflight(project: Path, manifest: dict, *, shots=None, target=(1920,1080), contact_sheet=None,
              timeline=None, sharpness_evidence=None):
    """Check actual uses when a cut list is provided, otherwise check the inventory."""
    project = project.resolve()
    if timeline is not None:
        shots = timeline["shots"]
        target = timeline["width"], timeline["height"]
    subjects = manifest["subjects"]
    assets = manifest["assets"]
    if len({s["id"] for s in subjects}) != len(subjects) or len({a["id"] for a in assets}) != len(assets):
        raise ValueError("Documentary subject and asset IDs must be unique")
    subject_ids = {s["id"] for s in subjects}
    by_id = {a["id"]: a for a in assets}
    uses = shots if shots is not None else [{"asset_id": key, "id": key} for key in by_id]
    coverage = {key: {"portrait": set(), "group": set()} for key in subject_ids}
    issues, reports, previews = [], [], []
    preview_scale = min(320 / target[0], 180 / target[1])
    preview_size = tuple(max(1, round(edge * preview_scale)) for edge in target)
    for shot in uses:
        if not shot.get("asset_id"):
            issues.append(f"{shot['id']}: selected shot has no declared asset_id")
            continue
        asset_id = shot["asset_id"]
        if asset_id not in by_id:
            issues.append(f"{shot['id']}: missing asset {asset_id}")
            continue
        asset = by_id[asset_id]
        path = project_path(project, asset["path"])
        if shot.get("source") and project_path(project, shot["source"]) != path:
            issues.append(f"{shot['id']}: selected file differs from the declared asset")
            continue
        source = urlsplit(asset.get("source", ""))
        rights = asset.get("rights", {})
        status = rights.get("status", "unverified")
        people = asset.get("people", [])
        names = {item["subject"] for item in people}
        kind = asset.get("kind", "reference")
        crop = shot.get("crop", asset.get("crop", {}))
        entry = {"shot_id": shot["id"], "asset_id": asset_id, "kind": kind,
                 "people": sorted(names), "source": asset.get("source"), "credit": asset.get("credit"),
                 "creation_record": asset.get("creation_record"), "rights": status,
                 "rights_evidence": rights.get("evidence"), "cropped_faces": [], "crop_review_required": []}
        reports.append(entry)
        if status not in {"cleared", "unverified", "restricted"}:
            issues.append(f"{asset_id}: unknown rights status {status}")
        credit = asset.get("credit")
        local_origin = asset.get("creation_record")
        documented_original = (kind in {"original", "synthetic"} and local_origin
                               and project_path(project, local_origin).is_file())
        if not isinstance(credit, str) or not credit.strip() or (
                not documented_original and (source.scheme not in {"https", "http"} or not source.netloc)):
            issues.append(f"{asset_id}: supply a source URL and credit")
        if kind in {"portrait", "group"} and (len(names) < (2 if kind == "group" else 1) or asset.get("synthetic", False)):
            issues.append(f"{asset_id}: archive portrait/group must name the depicted people and use an archive image")
            continue
        try:
            if timeline is not None and asset.get("scoped_repair"):
                from lib.shot_revision import validate_applied_scope

                validate_applied_scope(project, timeline, shot, asset, path)
            is_video = shot.get("still") is False or path.suffix.lower() in {".mp4", ".mov", ".webm", ".mkv"}
            entry["media_type"] = "video" if is_video else "still"
            if is_video and kind in {"portrait", "group"}:
                raise ValueError("Archive photo coverage requires a still with visible named people")
            if not is_video:
                with Image.open(path) as source_image:
                    image = ImageOps.exif_transpose(source_image).convert("RGB")
                _faces(people, image, target, crop, entry)
            else:
                if not path.is_file():
                    raise ValueError("Footage is missing")
                entry["crop_review_required"].extend(sorted(names))
                image = None
                if contact_sheet:
                    frame = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss",
                                            str(shot.get("source_in_ms", 0) / 1000), "-i", str(path),
                                            "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"],
                                           capture_output=True, check=True, timeout=30).stdout
                    with Image.open(BytesIO(frame)) as source_image:
                        image = source_image.convert("RGB")
            if contact_sheet and image:
                previews.append((shot["id"], asset_id, preview_image(image, preview_size, crop)))
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
            issues.append(f"{asset_id}: cannot inspect image or crop ({exc})")
            continue
        if entry["cropped_faces"]:
            issues.append(f"{shot['id']}: annotated face cropped: {', '.join(entry['cropped_faces'])}")
        if kind in {"portrait", "group"} and not entry["cropped_faces"]:
            for name in names & subject_ids:
                coverage[name][kind].add(shot["id"])
    missing = [{"subject": s["id"], "need": kind} for s in subjects
               for kind in s.get("required", ["portrait", "group"])
               if not coverage[s["id"]].get(kind)]
    if contact_sheet and previews:
        # Keep input order stable. Text labels use IDs so they remain legible on any host.
        sheet = Image.new("RGB", (1020, 208 * ((len(previews) + 2) // 3)), "#181818")
        draw = ImageDraw.Draw(sheet)
        for i, (shot, asset, image) in enumerate(previews):
            x, y = (i % 3) * 340 + 10, (i // 3) * 208
            sheet.paste(image, (x, y))
            draw.text((x, y + 184), f"{shot} / {asset}"[:48], fill="white")
        contact_sheet.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(contact_sheet)
    pending = sorted({a["asset_id"] for a in reports
                      if a["rights"] != "cleared" or not isinstance(a["rights_evidence"], str)
                      or not a["rights_evidence"].strip()})
    restricted = sorted({a["asset_id"] for a in reports if a["rights"] == "restricted"})
    media_counts = {kind: len({row["asset_id"] for row in reports if row.get("media_type") == kind})
                    for kind in ("still", "video")}
    unreviewed = any(row["crop_review_required"] for row in reports)
    edit = {}
    if timeline is not None:
        from lib.documentary_preflight import check_edit

        edit = check_edit(project, timeline, sharpness_evidence=sharpness_evidence)
        issues.extend(edit["titles"]["issues"])
    return {**edit, "status": "fail" if issues or missing else "pass", "scope": "timeline" if shots is not None else "inventory",
            "issues": issues, "missing": missing, "coverage": {key: {kind: sorted(used) for kind,used in kinds.items()}
                    for key,kinds in coverage.items()}, "uses": reports,
            "crop_review": "pending" if unreviewed else "no_unannotated_cover", "distinct_media": media_counts,
            "publication_rights": {"status": "blocked" if restricted else "pending" if pending else "cleared",
                                   "pending_assets": pending, "restricted_assets": restricted},
            "contact_sheet": str(contact_sheet) if contact_sheet and previews else None}


def release_review(preflight_report, sync_report, listening_review, visual_review, master_sha):
    """Evaluate release readiness for the exact delivered bytes, with independent states."""
    technical = (sync_report.get("automated_status", "pending")
                 if sync_report.get("inputs", {}).get("video", {}).get("sha256") == master_sha else "pending")

    def review_status(review):
        if review.get("video_sha256") != master_sha or not review.get("notes", "").strip():
            return "pending"
        return review["status"] if review.get("status") in {"pass", "fail"} else "pending"

    checks = {"technical": technical,
              "listening": review_status(listening_review), "visual": review_status(visual_review),
              "rights": preflight_report["publication_rights"]["status"]}
    ready = (preflight_report["status"] == "pass" and preflight_report["scope"] == "timeline"
             and all(checks[key] == "pass" for key in ("technical", "listening", "visual"))
             and checks["rights"] == "cleared")
    return {"publication_ready": ready, "checks": checks, "video_sha256": master_sha}

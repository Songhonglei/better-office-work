#!/usr/bin/env python3
"""Preflight a documentary edit, export an exact frame master and check release readiness."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.documentary_assets import preflight, project_path, release_review
from lib.frame_timeline import compile_timeline
from scripts.narration_revision import atomic_json, digest, project_root, read
from tools.video.video_compose import VideoCompose


def check_release(project, manifest, video, sync, listening, visual):
    receipt = read(video.with_suffix(".timeline.json"))
    master_sha = digest(video)
    if receipt["video_sha256"] != master_sha:
        raise ValueError("Timeline receipt does not match this master")
    timeline = receipt["timeline"]
    shots = timeline["shots"]
    source_sha = receipt["source_sha256"]
    if not shots or set(source_sha) != {shot["source"] for shot in shots}:
        raise ValueError("Receipt does not cover all timeline sources")
    if any(digest(project_path(project, name)) != sha for name, sha in source_sha.items()):
        raise ValueError("A timeline source changed after rendering")
    for part, key in (("reference_audio", "audio_sha256"), ("subtitles", "subtitle_sha256")):
        expected = receipt[key]
        if not expected or sync.get("inputs", {}).get(part, {}).get("sha256") != expected:
            sync = {}
    archive = preflight(project, manifest, timeline=timeline)
    report = release_review(archive, sync, listening, visual, master_sha)
    return {**report, "documentary_preflight": archive}


def render_documentary(project, plan, manifest, subtitles, mix, output):
    edit = {"render_runtime": "ffmpeg", "metadata": {"narration_revision": plan.get("narration_revision")},
            "subtitles": {"source": str(subtitles.resolve()) if subtitles else ""}}
    options = {"exact_timeline": plan}
    if manifest is not None:
        options["documentary_manifest"] = manifest
    inputs = {"operation": "compose", "output_path": str(project_path(project, str(output))),
              "edit_decisions": edit, "options": options}
    if mix:
        inputs["audio_path"] = str(mix.resolve())
    return VideoCompose().execute(inputs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation", required=True)
    compile_parser = sub.add_parser("compile")
    preflight_parser = sub.add_parser("preflight")
    render_parser = sub.add_parser("render")
    release_parser = sub.add_parser("release-check")
    preview_parser = sub.add_parser("sharpness-preview", help="Create a local repair candidate for confirmation")
    replacement_parser = sub.add_parser("picture-preview", help="Review a video trial on a fixed timeline frame range")
    apply_parser = sub.add_parser("sharpness-apply", help="Render a new master from a confirmed candidate")
    for command in (compile_parser, preflight_parser, render_parser, release_parser, preview_parser,
                    replacement_parser, apply_parser):
        command.add_argument("--project", type=Path, required=True)
    for command in (compile_parser, preflight_parser, render_parser, preview_parser, replacement_parser, apply_parser):
        command.add_argument("--plan", type=Path, required=command is not preflight_parser)
        command.add_argument("--subtitles", type=Path)
    for command in (preflight_parser, render_parser, release_parser, preview_parser, replacement_parser, apply_parser):
        command.add_argument("--manifest", type=Path, required=command is not render_parser)
    preflight_parser.add_argument("--contact-sheet", type=Path)
    preflight_parser.add_argument("--sharpness-evidence", type=Path,
                                  help="Write marked frames and region crops inside the project")
    for command in (render_parser, apply_parser):
        command.add_argument("--output", type=Path, required=True)
        command.add_argument("--mix", type=Path)
    preview_parser.add_argument("--from-report", type=Path, required=True)
    preview_parser.add_argument("--finding", required=True)
    for command in (preview_parser, replacement_parser):
        command.add_argument("--review-dir", type=Path, required=True)
    replacement_parser.add_argument("--shot", required=True)
    replacement_parser.add_argument("--candidate", type=Path, required=True)
    replacement_parser.add_argument("--first-frame", type=int, required=True, help="Inclusive timeline frame")
    replacement_parser.add_argument("--end-frame", type=int, required=True, help="Exclusive timeline frame")
    apply_parser.add_argument("--approval", type=Path, required=True)
    apply_parser.add_argument("--confirm", required=True)
    apply_parser.add_argument("--revision-dir", type=Path, required=True)
    for option in ("video", "sync", "listening", "visual"):
        release_parser.add_argument("--" + option, type=Path, required=True)
    for command in (compile_parser, preflight_parser, release_parser):
        command.add_argument("--report", type=Path)
    args = parser.parse_args()
    try:
        project = project_root(args.project)
        status = 0
        if args.operation in {"compile", "preflight"}:
            compiled = compile_timeline(project, read(args.plan), args.subtitles) if args.plan else None
            if args.operation == "compile":
                report = compiled
            else:
                if args.sharpness_evidence and compiled is None:
                    raise ValueError("Sharpness evidence requires a timeline plan")
                evidence = project_path(project, str(args.sharpness_evidence)) if args.sharpness_evidence else None
                report = preflight(project, read(args.manifest), contact_sheet=args.contact_sheet, timeline=compiled,
                                   sharpness_evidence=evidence)
                status = int(report["status"] != "pass")
        elif args.operation == "render":
            plan = read(args.plan)
            manifest = read(args.manifest) if args.manifest else None
            result = render_documentary(project, plan, manifest, args.subtitles, args.mix, args.output)
            report = result.data if result.success else {"error": result.error, "details": result.data}
            status = int(not result.success)
        elif args.operation in {"sharpness-preview", "picture-preview", "sharpness-apply"}:
            from lib.sharpness_repair import apply_repair, preview_repair, preview_replacement

            plan, manifest = read(args.plan), read(args.manifest)
            timeline = compile_timeline(project, plan, args.subtitles)
            if args.operation == "sharpness-preview":
                directory = project_path(project, str(args.review_dir))
                report = preview_repair(project, plan, manifest, timeline, read(args.from_report), args.finding, directory)
            elif args.operation == "picture-preview":
                directory = project_path(project, str(args.review_dir))
                trial = project_path(project, str(args.candidate))
                report = preview_replacement(project, plan, manifest, timeline, args.shot, trial,
                                             args.first_frame, args.end_frame, directory)
            else:
                output = project_path(project, str(args.output))
                if output.suffix.lower() != ".mp4" or output.exists() or output.with_suffix(".timeline.json").exists():
                    raise ValueError("Choose a new MP4 output for the approved repair")
                directory = project_path(project, str(args.revision_dir))
                approval = project_path(project, str(args.approval))
                revision = apply_repair(project, plan, manifest, timeline, approval, args.confirm, directory)
                result = render_documentary(project, read(Path(revision["plan"])), read(Path(revision["manifest"])),
                                            args.subtitles, args.mix, output)
                status = int(not result.success)
                report = {**revision, "status": "rendered" if result.success else "render_failed",
                          "result": result.data, "error": result.error}
                atomic_json(directory / "render.json", report)
        else:
            video = project_path(project, str(args.video))
            report = check_release(project, read(args.manifest), video, read(args.sync), read(args.listening), read(args.visual))
            status = int(not report["publication_ready"])
        if getattr(args, "report", None):
            atomic_json(args.report, report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return status
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.exit(1, f"Documentary: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())

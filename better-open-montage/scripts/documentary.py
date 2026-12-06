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
    archive = preflight(project, manifest, shots=shots, target=(timeline["width"], timeline["height"]))
    report = release_review(archive, sync, listening, visual, master_sha)
    return {**report, "documentary_preflight": archive}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation", required=True)
    compile_parser = sub.add_parser("compile")
    preflight_parser = sub.add_parser("preflight")
    render_parser = sub.add_parser("render")
    release_parser = sub.add_parser("release-check")
    for command in (compile_parser, preflight_parser, render_parser, release_parser):
        command.add_argument("--project", type=Path, required=True)
    for command in (compile_parser, preflight_parser, render_parser):
        command.add_argument("--plan", type=Path, required=command is not preflight_parser)
        command.add_argument("--subtitles", type=Path)
    for command in (preflight_parser, render_parser, release_parser):
        command.add_argument("--manifest", type=Path, required=command is not render_parser)
    preflight_parser.add_argument("--contact-sheet", type=Path)
    render_parser.add_argument("--output", type=Path, required=True)
    render_parser.add_argument("--mix", type=Path)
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
                kwargs = {"shots": compiled["shots"], "target": (compiled["width"], compiled["height"])} if compiled else {}
                report = preflight(project, read(args.manifest), contact_sheet=args.contact_sheet, **kwargs)
                status = int(report["status"] != "pass")
        elif args.operation == "render":
            plan = read(args.plan)
            edit = {"render_runtime": "ffmpeg", "metadata": {"narration_revision": plan.get("narration_revision")},
                    "subtitles": {"source": str(args.subtitles.resolve()) if args.subtitles else ""}}
            options = {"exact_timeline": plan}
            if args.manifest:
                options["documentary_manifest"] = read(args.manifest)
            inputs = {"operation": "compose", "output_path": str(project_path(project, str(args.output))),
                      "edit_decisions": edit, "options": options}
            if args.mix:
                inputs["audio_path"] = str(args.mix.resolve())
            result = VideoCompose().execute(inputs)
            report = result.data if result.success else {"error": result.error, "details": result.data}
            status = int(not result.success)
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

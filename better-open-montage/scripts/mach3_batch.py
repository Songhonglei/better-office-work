#!/usr/bin/env python3
"""Submit, inspect, collect and review a recoverable local MacH3 shot batch."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
from pathlib import Path
import re
import sys
import tempfile
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.documentary_assets import project_path
from scripts.narration_revision import atomic_json, digest, project_root, read
from scripts.verify_media_sync import probe_video
from tools.video.mach3_metal_video import MacH3MetalVideo

FIELDS = {"reference_image_path", "operation", "steps", "prompt", "duration", "resolution", "aspect_ratio", "width", "height", "mode", "seed"}
SAFE_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}\Z")


class Batch:
    def __init__(self, project, batch_id, adapter=None):
        self.project = project_root(project)
        self.batch_id = self._id(batch_id)
        self.directory = project_path(self.project, f"artifacts/mach3-batches/{batch_id}")
        self.state = self.directory / "batch.json"
        self.adapter = adapter if adapter is not None else MacH3MetalVideo()

    @staticmethod
    def _id(value):
        if not isinstance(value, str) or not SAFE_ID.fullmatch(value):
            raise ValueError(f"Invalid batch or shot ID: {value}")
        return value

    @contextmanager
    def _locked(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        with (self.directory / ".lock").open("a") as stream:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("Another command is updating this batch") from exc
            yield

    def _request(self, values):
        if set(values) - FIELDS:
            raise ValueError(f"Unsupported MacH3 request fields: {sorted(set(values) - FIELDS)}")
        if not isinstance(values.get("prompt"), str) or not values["prompt"].strip():
            raise ValueError("Each shot needs a text prompt")
        request = {"duration": 5, "seed": 42, **values}
        if type(request["seed"]) is not int or not 0 <= request["seed"] < 2**63:
            raise ValueError("MacH3 seed must be a nonnegative integer below 2**63")
        if request.get("reference_image_path"):
            path = project_path(self.project, request["reference_image_path"])
            request.update(reference_image_path=str(path), reference_sha256=digest(path))
            request.setdefault("operation", "image_to_video")
        MacH3MetalVideo.build_workflow(request)
        return request

    def validate_plan(self, plan):
        """Validate and fingerprint without reserving files or contacting ComfyUI."""
        shots = {}
        for entry in plan["shots"]:
            shot_id = self._id(entry["id"])
            if shot_id in shots:
                raise ValueError(f"Duplicate shot ID: {shot_id}")
            shots[shot_id] = {"request": self._request(entry["request"]), "attempts": []}
        if not shots:
            raise ValueError("Add at least one shot to the batch")
        return shots

    def initialize(self, plan):
        with self._locked():
            if self.state.exists():
                raise ValueError("Batch already exists. Use status to continue it.")
            shots = self.validate_plan(plan)
            model = {"version": 1, "batch_id": self.batch_id, "shots": shots}
            atomic_json(self.state, model)
            return self._summary(model)

    def _paths(self, shot_id, index):
        job = project_path(self.project, str(self.directory / shot_id / f"attempt-{index:02}" / "job.json"))
        video = project_path(self.project, f"assets/video/mach3-batches/{self.batch_id}/{shot_id}-take-{index:02}.mp4")
        return job, video

    def _call(self, action, shot_id, attempt, **extra):
        job, video = self._paths(shot_id, attempt["number"])
        return self.adapter.execute({**attempt["request"], "job_action": action, "job_path": str(job),
                                     "output_path": str(video), **extra})

    def _submit(self, model, shot_id, shot, request, queue):
        number = len(shot["attempts"]) + 1
        job, video = self._paths(shot_id, number)
        if job.exists() or video.exists():
            raise ValueError(f"{shot_id}: attempt already has files; inspect its recorded job")
        attempt = {"number": number, "request": request, "state": "submitting", "submitted_epoch": time.time()}
        shot["attempts"].append(attempt)
        atomic_json(self.state, model)
        result = self._call("submit", shot_id, attempt, queue_when_busy=queue)
        if result.success:
            attempt.update(**result.data)
        else:
            # The adapter reserves its job file before POST. An HTTP timeout or
            # a missing prompt ID after reservation cannot authorize retry.
            attempt.update(state="submission_unknown" if job.exists() else "not_submitted", error=result.error)
            if result.data and result.data.get("prompt_id"):
                attempt["prompt_id"] = result.data["prompt_id"]
        atomic_json(self.state, model)

    def _refresh(self, shot_id, attempt):
        if attempt["state"] in {"not_submitted", "failed", "collected"}:
            return
        job, _ = self._paths(shot_id, attempt["number"])
        if not job.exists():
            attempt["state"] = "submission_unknown"
            return
        result = self._call("status", shot_id, attempt)
        if not result.success:
            attempt["status_error"] = result.error
            return
        attempt.pop("status_error", None)
        attempt.pop("queue_position", None)
        attempt.update(result.data)
        started = attempt.get("started_epoch")
        if started is not None and attempt.get("submitted_epoch") is not None:
            elapsed = started - attempt["submitted_epoch"]
            if elapsed >= 0:
                attempt["queue_seconds"] = round(elapsed, 3)

    def _collect(self, shot_id, attempt):
        if attempt["state"] != "completed":
            return
        _, video = self._paths(shot_id, attempt["number"])
        if not video.is_file():
            video.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=video.parent, prefix=".collect-") as work:
                candidate = Path(work) / video.name
                result = self._call("resume", shot_id, attempt, timeout_seconds=20, output_path=str(candidate))
                if not result.success:
                    attempt["collection_error"] = result.error
                    return
                try:
                    probe_video(candidate)
                except (OSError, ValueError, KeyError) as exc:
                    attempt["collection_error"] = str(exc)
                    return
                candidate.replace(video)
        try:
            length, fps = probe_video(video)
        except (OSError, ValueError, KeyError) as exc:
            attempt["collection_error"] = str(exc)
            return
        attempt.pop("collection_error", None)
        attempt.update(state="collected", actual_seconds=length, fps=fps, video_sha256=digest(video),
                       video=str(video.relative_to(self.project)))

    def adopt(self, shot_id, origin):
        """Attach an already submitted adapter record without issuing another POST."""
        with self._locked():
            model = read(self.state)
            shot = model["shots"][shot_id]
            if shot["attempts"]:
                raise ValueError("A shot with a recorded attempt cannot adopt a second job")
            existing = self.adapter._client.read_job(origin)
            if not existing.get("prompt_id"):
                raise ValueError("The adopted job record must have a saved prompt ID")
            workflow = MacH3MetalVideo.build_workflow(shot["request"])
            if set(existing["workflow"]) != set(workflow):
                raise ValueError("Adopted graph differs from the planned shot")
            for node in workflow:
                expected = workflow[node]
                actual = existing["workflow"][node]
                if (expected["class_type"] != actual["class_type"] or
                    {k:v for k,v in expected["inputs"].items() if k != "filename_prefix"} !=
                    {k:v for k,v in actual["inputs"].items() if k != "filename_prefix"}):
                    raise ValueError("Adopted job differs from the planned shot request")
            if any(attempt.get("prompt_id") == existing["prompt_id"] for other in model["shots"].values()
                   for attempt in other["attempts"]):
                raise ValueError("The prompt ID is already attached to this batch")
            job, _ = self._paths(shot_id, 1)
            if job.exists():
                saved = read(job)
                if saved.get("prompt_id") != existing["prompt_id"] or saved.get("workflow_sha256") != existing["workflow_sha256"]:
                    raise ValueError("The destination already contains a different job record")
            else:
                atomic_json(job, existing)
            shot["attempts"].append({"state": "submitted", "number": 1, "request": shot["request"],
                                     "prompt_id": existing["prompt_id"], "adopted": True})
            atomic_json(self.state, model)
            return self._summary(model)

    def operate(self, operation, *, shot_id=None, queue=False, verdict=None, note=None, adjustments=None):
        with self._locked():
            model = read(self.state)
            shots = model["shots"]
            if shot_id is not None and shot_id not in shots:
                raise ValueError(f"Unknown batch shot: {shot_id}")
            if operation in {"review", "retry"} and shot_id is None:
                raise ValueError(f"{operation} requires one explicit --shot")
            for name in [shot_id] if shot_id else shots:
                shot = shots[name]
                attempts = shot["attempts"]
                current = attempts[-1] if attempts else None
                if operation == "submit":
                    if not current or current["state"] == "not_submitted":
                        self._submit(model, name, shot, current["request"] if current else shot["request"], queue)
                elif operation in {"status", "collect"} and current:
                    self._refresh(name, current)
                    if operation == "collect":
                        self._collect(name, current)
                    atomic_json(self.state, model)
                elif operation == "review":
                    if not current or current["state"] != "collected":
                        raise ValueError("Collect the video before reviewing it")
                    if verdict not in {"approved", "rejected"} or not note or not note.strip():
                        raise ValueError("Use approved or rejected and provide a review note")
                    video = project_path(self.project, current["video"])
                    if digest(video) != current["video_sha256"]:
                        raise ValueError("Collected video changed; its review cannot be attached")
                    current["review"] = {"status": verdict, "note": note.strip(), "video_sha256": current["video_sha256"]}
                    atomic_json(self.state, model)
                elif operation == "retry":
                    if not current or not (current["state"] == "failed" or (
                            current["state"] == "collected" and current.get("review", {}).get("status") == "rejected")):
                        raise ValueError("Retry requires a confirmed execution failure or an explicitly rejected collected take")
                    request = {**current["request"], "seed": (current["request"]["seed"] + 1) % 2**63,
                               **(adjustments or {})}
                    pinned = request.pop("reference_sha256", None)
                    request = self._request(request)
                    if (pinned and "reference_image_path" not in (adjustments or {})
                            and request.get("reference_sha256") != pinned):
                        raise ValueError("First frame changed. Explicitly select its replacement before retry")
                    self._submit(model, name, shot, request, queue)
            return self._summary(model)

    def _summary(self, model):
        rows = []
        for shot_id, shot in model["shots"].items():
            attempts = shot["attempts"]
            current = attempts[-1] if attempts else {}
            collected = current.get("state") == "collected"
            verified = collected and digest_if_present(project_path(self.project, current["video"])) == current["video_sha256"]
            rows.append({"id": shot_id, "attempts": len(attempts), "state": current.get("state", "planned"),
                         "requested_seconds": current.get("request", shot["request"])["duration"],
                         "queue_seconds": current.get("queue_seconds"), "queue_position": current.get("queue_position"),
                         "generation_seconds": current.get("execution_seconds"), "actual_seconds": current.get("actual_seconds"),
                         "review": (current.get("review", {}).get("status", "pending") if verified
                                    else "stale" if collected else "pending"),
                         "video": current.get("video"), "prompt_id": current.get("prompt_id"),
                         "error": current.get("status_error") or current.get("collection_error") or current.get("error")})
        return {"batch": model["batch_id"], "updated": datetime.now(timezone.utc).isoformat(), "shots": rows,
                "state_file": str(self.state)}


def digest_if_present(path):
    return digest(path) if path.is_file() else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["init", "adopt", "submit", "status", "collect", "review", "retry"])
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--batch", required=True)
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--job", type=Path, help="Existing adapter job record for adopt")
    parser.add_argument("--shot")
    parser.add_argument("--queue-when-busy", action="store_true")
    parser.add_argument("--verdict", choices=["approved", "rejected"])
    parser.add_argument("--note")
    parser.add_argument("--adjustments", type=Path, help="JSON patch to the request for a failed or rejected shot")
    args = parser.parse_args()
    try:
        batch = Batch(args.project, args.batch)
        if args.operation == "init":
            if not args.plan:
                parser.error("init requires --plan")
            result = batch.initialize(read(args.plan))
        elif args.operation == "adopt":
            if not args.shot or not args.job:
                parser.error("adopt requires --shot and --job")
            result = batch.adopt(args.shot, args.job)
        else:
            result = batch.operate(args.operation, shot_id=args.shot, queue=args.queue_when_busy,
                                   verdict=args.verdict, note=args.note,
                                   adjustments=read(args.adjustments) if args.adjustments else None)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"MacH3 batch: {exc}\n")


if __name__ == "__main__":
    main()

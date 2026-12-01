"""Project-scoped client for the cinematic assets stage's Token Plan API.

Reference: https://help.aliyun.com/zh/model-studio/token-plan-video-generation
Run explicitly from this interactive Codex production. Persist task IDs and
query an existing task instead of repeating generation submissions.
"""

from datetime import datetime, timezone
import tempfile
import argparse
import json
import os
from pathlib import Path

from dotenv import dotenv_values
import requests


ROOT = Path(__file__).resolve().parents[1]
BASE_URL = "https://token-plan.cn-beijing.maas.aliyuncs.com"


def write_json(path, data):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        json.dump(data, stream, ensure_ascii=False, indent=2)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def record_status(job: dict, state: str) -> tuple[bool, int]:
    """Retain status transitions; advise bounded read-only polling (never resubmit)."""
    changed = state != job.get("state")
    unchanged = 0 if changed else min(job.get("unchanged_queries", 0) + 1, 3)
    interval = 0 if state in {"SUCCEEDED", "FAILED", "CANCELED", "rejected"} else min(15 * 2 ** unchanged, 60)
    history = job.setdefault("history", [])
    if changed or not history:
        history.append({"state": state, "observed_at": datetime.now(timezone.utc).isoformat()})
    job.update(state=state, unchanged_queries=unchanged, poll_after_seconds=interval)
    return changed, interval



def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["submit", "status", "download"])
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--request", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    args = parser.parse_args()
    args.job.parent.mkdir(parents=True, exist_ok=True)
    if args.operation == "download" and args.output and args.output.exists():
        raise SystemExit("Video output exists; choose a new output path.")
    key = os.environ.get("TOKEN_PLAN_API_KEY") or dotenv_values(args.env_file, interpolate=False).get("TOKEN_PLAN_API_KEY")
    if not key:
        raise SystemExit("Token Plan Key is missing from the project .env")
    headers = {"Authorization": "Bearer " + key}
    job = json.loads(args.job.read_text()) if args.job.exists() else {}

    if args.operation == "submit":
        if args.job.exists():
            raise SystemExit("Job record already exists. Check its status before submitting again.")
        if not args.request:
            parser.error("submit requires --request")
        payload = json.loads(args.request.read_text())
        job = {"state": "submitting", "model": payload["model"], "request_file": str(args.request)}
        try:
            with args.job.open("x") as stream:
                json.dump(job, stream)
        except FileExistsError:
            raise SystemExit("Job was reserved by another submitter; inspect it before retrying.")
        try:
            response = requests.post(
                BASE_URL + "/api/v1/services/aigc/video-generation/video-synthesis",
                headers={**headers, "X-DashScope-Async": "enable"},
                json=payload, timeout=(20, 90),
            )
        except requests.RequestException:
            job["state"] = "submission_unknown"
            write_json(args.job, job)
            raise SystemExit("Submission response unavailable. Investigate before resubmitting.")
    else:
        task_id = job.get("task_id")
        if not task_id:
            raise SystemExit("No task_id in the job record")
        try:
            response = requests.get(
                BASE_URL + "/api/v1/tasks/" + task_id,
                headers=headers, timeout=(20, 60),
            )
        except requests.RequestException:
            raise SystemExit("Status unavailable; retain this task_id and query again later. Do not resubmit.")

    try:
        safe_response = json.loads(response.text.replace(key, "[REDACTED]"))
    except ValueError:
        raise SystemExit("Received a non-JSON response, HTTP " + str(response.status_code))
    job.update({"http_status": response.status_code, "response": safe_response})
    output = safe_response.get("output", {})
    if args.operation != "submit" and (not response.ok or not output.get("task_status")):
        # A failed query says nothing about the generation state; retain its ID/state.
        job["poll_after_seconds"] = 60
        job["last_query_error"] = {"http_status": response.status_code, "code": safe_response.get("code")}
        write_json(args.job, job)
        print(json.dumps({"http_status": response.status_code, "task_id": job.get("task_id"),
                          "state": job.get("state"), "query_failed": True, "poll_after_seconds": 60}))
        raise SystemExit("Query failed; keep the original task and retry status later, not submit.")
    job["task_id"] = output.get("task_id", job.get("task_id"))
    changed, interval = record_status(job, output.get("task_status", "rejected" if not response.ok else "unknown"))
    write_json(args.job, job)
    summary = {k: job.get(k) for k in ["http_status", "task_id", "state"]}
    summary.update(state_changed=changed, poll_after_seconds=interval)
    for field in ["code", "message"]:
        if field in safe_response:
            summary[field] = safe_response[field]
    print(json.dumps(summary, ensure_ascii=False))
    if not response.ok:
        raise SystemExit(1)

    if args.operation == "download":
        if job["state"] != "SUCCEEDED" or not args.output:
            raise SystemExit("Download requires SUCCEEDED state and --output")
        video_url = output.get("video_url")
        if not video_url:
            raise SystemExit("Successful response did not contain video_url")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        partial = args.output.with_suffix(".part")
        try:
            with requests.get(video_url, stream=True, timeout=(20, 120)) as download:
                download.raise_for_status()
                with partial.open("wb") as video:
                    for chunk in download.iter_content(1024 * 1024):
                        video.write(chunk)
        except requests.RequestException:
            raise SystemExit("Video download unavailable; keep the successful task and retry download, not submit.")
        os.replace(partial, args.output)
        job["local_video"] = str(args.output)
        write_json(args.job, job)
        print("Saved " + str(args.output))


if __name__ == "__main__":
    main()

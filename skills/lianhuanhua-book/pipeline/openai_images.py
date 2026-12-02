#!/usr/bin/env python3
"""Generate one book page through the official OpenAI Images API."""
import argparse
import base64
import getpass
import http.client
import json
import os
import re
import sys
import uuid
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from urllib import error, request

from common import atomic_bytes, get_page, load_story, sha
from paid_image import dimensions, finish, job_dir, prepare_inputs, reserve, set_job, verify_output
from progress import OPENAI_ROUTE, PAID_LOCK, locked, manifest, now

API_ROOT = "https://api.openai.com/v1/images"
MODEL = "gpt-image-2"
QUALITIES = ("low", "medium", "high")
# Published standard image-output estimates, before prompt or reference tokens.
OUTPUT_USD = {
    "1024x1024": ("0.006", "0.053", "0.211"),
    "1024x1536": ("0.005", "0.041", "0.165"),
    "1536x1024": ("0.005", "0.041", "0.165"),
}
RATES = {"text_input_tokens": Decimal("0.000005"), "image_input_tokens": Decimal("0.000008"),
         "image_output_tokens": Decimal("0.000030")}
REFERENCE_ALLOWANCE = Decimal("0.02")
MIME_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp"}
REQUEST_ID = re.compile(r"req[-_][a-zA-Z0-9_-]{8,128}")
MAX_RESPONSE = 24 * 1024 * 1024


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class SubmissionError(RuntimeError):
    def __init__(self, status=None, request_id=None):
        self.status = status
        self.request_id = request_id


def estimate(payload, count):
    output = Decimal(OUTPUT_USD[payload["size"]][QUALITIES.index(payload["quality"])])
    # UTF-8 bytes plus a margin reserve more text tokens than normal book prompts use.
    text = (len(payload["prompt"].encode()) + 64) * RATES["text_input_tokens"]
    refs = REFERENCE_ALLOWANCE * count
    total = output + text + refs + Decimal("0.0005")  # official output table rounds to mills
    reserve_usd = total.quantize(Decimal("0.01"), rounding=ROUND_CEILING)
    return dict(currency="USD", approximate=True, provider_hard_cap=False, published_output_usd=str(output),
                text_allowance_usd=str(text), reference_allowance_usd=str(refs),
                suggested_reservation_usd=str(reserve_usd))


def encode_request(payload, refs):
    if not refs:
        return "/generations", json.dumps(payload).encode(), "application/json"
    boundary = uuid.uuid4().hex
    chunks = []
    for name, value in payload.items():
        chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    for i, (info, raw) in enumerate(refs, 1):
        ext = info["suffix"]
        chunks.extend((f'--{boundary}\r\nContent-Disposition: form-data; name="image[]"; '
                       f'filename="reference_{i}{ext}"\r\nContent-Type: {MIME_TYPES[ext]}\r\n\r\n'.encode(),
                       raw, b"\r\n"))
    chunks.append(f"--{boundary}--\r\n".encode())
    return "/edits", b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def safe_request_id(headers, key):
    value = headers.get("x-request-id", "")
    return value if REQUEST_ID.fullmatch(value) and key not in value else None


def post_image(path, body, content_type, key, client_id, timeout):
    req = request.Request(API_ROOT + path, data=body, method="POST", headers={
        "Authorization": "Bearer " + key, "Content-Type": content_type, "X-Client-Request-Id": client_id})
    opener = request.build_opener(NoRedirect())
    response_id = None
    try:
        with opener.open(req, timeout=timeout) as response:
            response_id = safe_request_id(response.headers, key)
            content = response.read(MAX_RESPONSE + 1)
            if len(content) > MAX_RESPONSE:
                raise SubmissionError(request_id=response_id)
            result = json.loads(content)
            images = result["data"]
            if not isinstance(images, list) or len(images) != 1:
                raise SubmissionError(request_id=response_id)
            raw = base64.b64decode(images[0]["b64_json"], validate=True)
            return raw, result.get("usage"), response_id
    except error.HTTPError as exc:
        response_id = safe_request_id(exc.headers, key)
        exc.close()
        raise SubmissionError(exc.code, response_id) from None
    except (OSError, http.client.HTTPException, ValueError, KeyError, IndexError, TypeError):
        raise SubmissionError(request_id=response_id) from None


def response_usage(data, has_refs):
    if not isinstance(data, dict):
        return {}
    details = data.get("input_tokens_details")
    details = details if isinstance(details, dict) else {}
    usage = {
        "text_input_tokens": details.get("text_tokens", data.get("input_tokens") if not has_refs else None),
        "image_input_tokens": details.get("image_tokens", 0 if not has_refs else None),
        "image_output_tokens": data.get("output_tokens"),
    }
    return {key: value for key, value in usage.items() if type(value) is int and value >= 0}


def archive(story, number, job):
    output = job_dir(story, job) / "output.image"
    if not output.is_file():
        raise ValueError(f"No local output for request {job['prompt_id']}. "
                         "Check OpenAI Usage or support before reconciling this job.")
    raw = output.read_bytes()
    digest = sha(raw)
    if job.get("output_sha256", digest) != digest:
        raise ValueError("Saved OpenAI output was modified")
    verify_output(raw, job["requested_size"], required_format="PNG")
    if "output_sha256" not in job:
        set_job(story, number, job, status="downloaded", output_sha256=digest)
    finish(story, number, job, raw, "openai-images")


def resume(story, number):
    row = manifest(story)["pages"].get(str(number), {})
    job = row.get("job")
    if job and job.get("provider_route") == OPENAI_ROUTE:
        archive(story, number, job)
        return
    if not job:
        existing = next((v for v in reversed(row.get("versions", []))
                         if v["metadata"].get("provider_route") == OPENAI_ROUTE), None)
        if existing:
            print(f"Page {number:02d}: already archived as {existing['id']}")
            return
    raise ValueError("No matching OpenAI Images job")


def api_key(prompt_key):
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key and prompt_key:
        if not (sys.stdin.isatty() and sys.stderr.isatty()):
            raise ValueError("--prompt-key requires an interactive terminal")
        key = getpass.getpass("OpenAI project API key (hidden): ").strip()
    if not key or not re.fullmatch(r"sk-[a-zA-Z0-9_-]+", key):
        raise ValueError("Supply an OpenAI project API key through OPENAI_API_KEY or --prompt-key")
    return key


def run_paid(story, args, payload, refs, fingerprint, quote):
    key = api_key(args.prompt_key)
    path, body, content_type = encode_request(payload, refs)
    settings = dict(endpoint=API_ROOT + path, payload=payload, references=[ref for ref, _ in refs])
    prompt_id = str(uuid.uuid4())
    job = dict(prompt_id=prompt_id, provider_route=OPENAI_ROUTE, provider="openai", model=MODEL,
               quality=payload["quality"], requested_size=list(map(int, payload["size"].split("x"))),
               endpoint=API_ROOT + path, rendered_prompt=payload["prompt"], context_sha256=fingerprint,
               reference_slots=settings["references"], created=now(), candidate=args.candidate, mode="generation",
               status="submitting", reserved_usd=str(args.budget_usd), estimate=quote, billing_status="unknown")
    with locked(story, PAID_LOCK, nonblocking=True):
        reserve(story, args.page, job, "request.json", settings, refs)
        print(f"Page {args.page:02d}: submitting one OpenAI request {prompt_id}", flush=True)
        try:
            raw, usage, response_id = post_image(path, body, content_type, key, prompt_id, args.timeout)
        except SubmissionError as exc:
            set_job(story, args.page, job, status="uncertain", http_status=exc.status, request_id=exc.request_id)
            prefix = f"OpenAI HTTP {exc.status}" if exc.status else "OpenAI request or result could not be confirmed"
            raise RuntimeError(f"{prefix}. Keep request {prompt_id} for reconciliation before another submission.") from None
        tokens = response_usage(usage, bool(refs))
        receipt = dict(request_id=response_id, usage=tokens)
        if tokens.keys() == RATES.keys():
            receipt["usage_cost_estimate_usd"] = str(sum(RATES[name] * count for name, count in tokens.items()))
        try:
            verify_output(raw, job["requested_size"], key=key, required_format="PNG")
        except (ValueError, OSError):
            set_job(story, args.page, job, status="invalid_output", **receipt)
            raise ValueError(f"OpenAI returned an invalid image for request {prompt_id}; reconcile before retrying") from None
        atomic_bytes(job_dir(story, job) / "output.image", raw)
        set_job(story, args.page, job, status="downloaded", output_sha256=sha(raw), **receipt)
        archive(story, args.page, job)


def usd(value):
    try:
        amount = Decimal(value)
    except InvalidOperation:
        raise argparse.ArgumentTypeError("Use a positive USD amount") from None
    if not amount.is_finite() or amount <= 0:
        raise argparse.ArgumentTypeError("Use a positive USD amount")
    return amount


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slug", required=True)
    parser.add_argument("--page", required=True, type=int)
    parser.add_argument("--model", choices=(MODEL,), default=MODEL)
    parser.add_argument("--quality", choices=QUALITIES)
    parser.add_argument("--size", help="Fixed output size with the book's aspect ratio")
    parser.add_argument("--candidate", action="store_true", help="Archive a replacement without selecting it")
    parser.add_argument("--revision-note", help="Instructions for a new candidate")
    parser.add_argument("--timeout", type=int, default=300, help="HTTP read timeout in seconds")
    parser.add_argument("--allow-paid", action="store_true", help="Authorize exactly one API request")
    parser.add_argument("--budget-usd", type=usd, help="Require the estimate to fit this local USD reservation")
    parser.add_argument("--prompt-key", action="store_true", help="Read the project key privately in a terminal if needed")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Preview the prepared request without network access")
    mode.add_argument("--estimate", action="store_true", help="Show the estimated USD cost without network access")
    mode.add_argument("--resume", action="store_true", help="Archive the local result without network access")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    if args.revision_note is not None and (not args.candidate or not 1 <= len(args.revision_note.strip()) <= 2000):
        parser.error("--revision-note requires --candidate and 1–2000 characters")
    preview = args.dry_run or args.estimate
    if (preview or args.resume) and (args.allow_paid or args.budget_usd is not None or args.prompt_key):
        parser.error("Preview and local resume do not accept payment or credential options")
    if not (preview or args.resume) and (not args.allow_paid or args.budget_usd is None):
        parser.error("One paid submission requires --allow-paid and --budget-usd")
    story = load_story(args.slug, complete=False)
    page = get_page(story, args.page)
    if args.resume:
        if any((args.size, args.quality, args.candidate, args.revision_note)):
            parser.error("Local resume uses the saved request settings")
        with locked(story, PAID_LOCK, nonblocking=True):
            resume(story, args.page)
        return
    if not args.quality:
        parser.error("Choose an explicit --quality")
    prompt, fingerprint, refs = prepare_inputs(story, page, args.revision_note)
    if not 1 <= len(prompt) <= 32000 or any(len(raw) >= 50_000_000 for _, raw in refs):
        raise ValueError("OpenAI Images requires at most 32000 prompt characters and reference images under 50 MB")
    payload = dict(model=args.model, prompt=prompt, quality=args.quality, n=1,
                   size=dimensions(story, args.size, OUTPUT_USD), output_format="png", background="opaque")
    quote = estimate(payload, len(refs))
    if args.dry_run or args.estimate:
        report = dict(page=args.page, model=args.model, size=payload["size"], quality=args.quality,
                      references=len(refs), **quote)
        if args.dry_run:
            report.update(request=payload, reference_slots=[ref for ref, _ in refs])
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    if args.budget_usd < Decimal(quote["suggested_reservation_usd"]):
        raise ValueError(f"Estimate requires a local reservation of USD {quote['suggested_reservation_usd']}")
    run_paid(story, args, payload, refs, fingerprint, quote)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError) as exc:
        raise SystemExit(str(exc))

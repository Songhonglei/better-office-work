"""Experimental GPT Image generation over the local ComfyUI Partner Node."""
import io
import json
import os
import re
import uuid
from decimal import Decimal, ROUND_CEILING
from urllib.parse import quote

from PIL import Image

from common import atomic_bytes, atomic_json, get_page, load_story, output_settings, sha
from progress import _ingest, book_dir, context, entry, locked, manifest, now, page_reference_images, save, state

NODE = "OpenAIGPTImageNodeV2"
MODEL = "gpt-image-2"
ROUTE = "comfy_partner"
OUTPUT_NODE = "8"
KEY_ENV = "COMFY_ACCOUNT_API_KEY"
BADGE_SHA = "611391fe04c043dedb3791f67f1bafc52042e7138b648fb01b324780735439e1"
# ComfyUI v0.42.0 GPT Image 2 badge and Comfy's published token rates.
SIZES = {
    "1024x1024": ("0.0071", "0.0632", "0.2529"),
    "1024x1536": ("0.0057", "0.0494", "0.1976"),
    "1536x1024": ("0.0057", "0.0494", "0.1976"),
    "2048x2048": ("0.0143", "0.1284", "0.5138"),
    "2048x1152": ("0.0057", "0.0509", "0.2034"),
    "1152x2048": ("0.0057", "0.0509", "0.2034"),
    "3840x2160": ("0.0134", "0.1201", "0.4803"),
    "2160x3840": ("0.0134", "0.1201", "0.4803"),
}
QUALITIES = ("low", "medium", "high")
CREDIT_RATE = Decimal("253.2")
TEXT_RATE_PER_TOKEN = Decimal("0.0020256")
IMAGE_EXTENSIONS = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}
SECRET = re.compile(rb"(?i)api_key_comfy_org|auth_token_comfy_org|comfyui-[a-z0-9]{24,}")


def dimensions(story, requested):
    output = output_settings(story)
    if requested is None:
        exact = f"{output['width']}x{output['height']}"
        requested = exact if exact in SIZES else next(
            (size for size in SIZES if same_aspect(size, output)), "")
    if requested not in SIZES or not same_aspect(requested, output):
        raise ValueError("Choose a supported --size preset with the book's aspect ratio")
    return requested


def same_aspect(size, output):
    width, height = map(int, size.split("x"))
    return width * output["height"] == height * output["width"]


def references(story, page):
    inputs = page_reference_images(story, page, require_contained=True)
    ctx, fingerprint = context(story, page, page_inputs=inputs)
    if len(ctx["references"]) + len(inputs) > 3:
        raise ValueError("GPT Image supports at most three declared character and cross-page references")
    cast = ctx["references"]
    names = page.get("who", list(cast))
    refs = []
    cast_dir = book_dir(story).resolve() / "cast"
    for name in names:
        ref = cast.get(name)
        if ref:
            if not ref["sha256"]:
                raise ValueError(f"Declared character reference is missing: {name}")
            file = (cast_dir / ref["file"]).resolve(strict=True)
            if not file.is_relative_to(cast_dir):
                raise ValueError(f"Copy the reference for {name} into this book's cast directory")
            refs.append((dict(kind="character", character=name, **ref), file.read_bytes()))
    for info, raw in inputs:
        if raw is None:
            raise ValueError(f"Page {info['page']} reference needs an intact, approved archive")
        refs.append((dict(kind="page", **info), raw))
    for ref, raw in refs:
        if sha(raw) != ref["sha256"]:
            raise ValueError("A declared reference changed during preparation")
        with Image.open(io.BytesIO(raw)) as image:
            if image.format not in IMAGE_EXTENSIONS or getattr(image, "n_frames", 1) != 1:
                raise ValueError("GPT Image references must be single-frame PNG, JPEG or WebP")
            image.load()
            ref["suffix"] = IMAGE_EXTENSIONS[image.format]
    return ctx["prompt"], fingerprint, refs


def prepare(story, page, args):
    size = dimensions(story, args.size)
    prompt, fingerprint, refs = references(story, page)
    for i, (ref, _) in enumerate(refs, 1):
        if ref["kind"] == "character":
            prompt += f"\n\n参考图 {i} 对应人物「{ref['character']}」。沿用脸部特征和本阶段服饰。"
        else:
            prompt += (f"\n\n参考图 {i} 来自已审第 {ref['page']} 页。"
                       f"沿用：{ref['preserve']} 本页变化：{ref['change']}")
    if args.revision_note:
        prompt += f"\n\n本轮返工要求：{args.revision_note}"
    width, height = map(int, size.split("x"))
    # This node revision requires the custom dimension widgets even with a fixed size.
    fields = {"model": MODEL, "model.size": size, "model.quality": args.quality,
              "model.custom_width": width, "model.custom_height": height,
              "model.background": "opaque", "n": 1, "seed": 0, "prompt": prompt}
    graph = {"1": {"class_type": NODE, "inputs": fields},
             OUTPUT_NODE: {"class_type": "SaveImage", "inputs": {
                 "images": ["1", 0], "filename_prefix": f"lianhuanhua/{story['slug']}/{page['no']:03d}"}}}
    for i, (ref, _) in enumerate(refs, 1):
        node_id = str(i + 1)
        fields[f"model.images.image_{i}"] = [node_id, 0]
        graph[node_id] = {"class_type": "LoadImage", "inputs": {"image": f"reference_{i}{ref['suffix']}"}}
    return graph, fingerprint, refs


def probe(client, graph):
    schemas = client.probe(graph)
    node = schemas[NODE]
    try:
        required = node["input"]["required"]
        kind, spec = required["model"]
        option = next(item for item in spec["options"] if item["key"] == MODEL)
        model = option["inputs"]["required"]
        images_kind, images = model["images"]
        template = images["template"]
        group = [key.rsplit(".", 1)[-1] for key in graph["1"]["inputs"] if key.startswith("model.images.")]
        for key, (field, settings) in model.items():
            if key == "images":
                continue
            value = graph["1"]["inputs"][f"model.{key}"]
            if field == "COMBO" and value in settings["options"]:
                continue
            if field == "INT" and type(value) is int and settings["min"] <= value <= settings["max"]:
                if (value - settings["min"]) % settings.get("step", 1) == 0:
                    continue
            raise ValueError(f"ComfyUI does not support the requested GPT Image {key}")
        if (not node.get("api_node") or kind != "COMFY_DYNAMICCOMBO_V3"
                or images_kind != "COMFY_AUTOGROW_V3"
                or template["input"]["required"]["image"][0] != "IMAGE"
                or not set(group).issubset(template["names"])
                or len(group) < template["min"]):
            raise ValueError("ComfyUI has an incompatible GPT Image reference input")
        if node["output"] != ["IMAGE"] or not schemas["SaveImage"]["output_node"]:
            raise ValueError("ComfyUI has an incompatible GPT Image output")
    except (KeyError, StopIteration, TypeError, IndexError):
        raise ValueError("ComfyUI GPT Image node schema differs from the experimental preset") from None
    return sha(node.get("price_badge", {}).get("expr", "").strip().encode())


def price(graph, ref_count):
    values = graph["1"]["inputs"]
    output = Decimal(SIZES[values["model.size"]][QUALITIES.index(values["model.quality"])]) * CREDIT_RATE
    text_allowance = len(values["prompt"].encode()) * TEXT_RATE_PER_TOKEN
    low = output + Decimal("0.0098") * CREDIT_RATE * ref_count
    high = output + Decimal("0.0147") * CREDIT_RATE * ref_count + text_allowance
    return (str(low.quantize(Decimal("0.01"))),
            str(high.quantize(Decimal("0.01"), rounding=ROUND_CEILING)), int(high.to_integral_value(rounding=ROUND_CEILING)))


def print_json(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def folder(story, job):
    return book_dir(story) / "partner-jobs" / str(uuid.UUID(job["prompt_id"]))


def set_job(story, number, job, **updates):
    with locked(story):
        data = manifest(story)
        row = entry(data, number)
        if row.get("job", {}).get("prompt_id") != job["prompt_id"]:
            raise ValueError("Saved Partner Node job changed during the operation")
        job.update(updates)
        row["job"] = job
        save(story, data)


def reserve(story, number, job, graph, refs, fingerprint):
    with locked(story):
        current = load_story(story["slug"], complete=False)
        if context(current, get_page(current, number))[1] != fingerprint:
            raise ValueError("Story or reference changed before the paid job could be reserved")
        data = manifest(current)
        row = entry(data, number)
        if row.get("job") or any(item.get("job", {}).get("provider_route") == ROUTE
                                  for item in data["pages"].values()):
            raise ValueError("Resolve the active Partner Node or page job before submitting")
        if row.get("selected") and not job["candidate"]:
            raise ValueError("Use --candidate for a page with an existing selection")
        base = folder(story, job)
        for i, (ref, raw) in enumerate(refs, 1):
            atomic_bytes(base / "references" / f"{i:02d}{ref['suffix']}", raw)
        atomic_json(base / "prepared.api.json", graph)
        row["job"] = job
        save(current, data)


def submit(client, story, number, job, graph, refs, key):
    uploads = []
    for i, (ref, raw) in enumerate(refs, 2):
        try:
            name = client.upload_bytes(raw, ref["suffix"])
        except (RuntimeError, ValueError, KeyError, TypeError):
            raise RuntimeError("Reference upload failed before the paid request; no generation submitted") from None
        if not re.fullmatch(r"[0-9a-f]{20}(?: \([0-9]+\))?\.(?:png|jpg|webp)", name):
            raise RuntimeError("Unexpected ComfyUI reference filename; no generation submitted")
        uploads.append(name)
        graph[str(i)]["inputs"]["image"] = name
    path = folder(story, job) / "submitted.api.json"
    atomic_json(path, graph)
    set_job(story, number, job, status="submitting", workflow_sha256=sha(path.read_bytes()), uploads=uploads)
    try:
        accepted = str(uuid.UUID(client.submit(graph, job["prompt_id"], account_key=key)))
    except (RuntimeError, ValueError, TypeError, AttributeError):
        set_job(story, number, job, status="uncertain")
        raise RuntimeError("Partner Node submission was not confirmed; resume by the saved ID") from None
    set_job(story, number, job, status="submitted", queue_id=accepted)
    print(f"Page {number:02d} queued: {accepted}", flush=True)


def verify_output(raw, requested):
    # ComfyUI normally keeps the Account Key out of history and PNG metadata.
    # Check both the original bytes and decompressed metadata before retaining them.
    if SECRET.search(raw):
        raise ValueError("Possible credential in Partner Node output; image discarded")
    with Image.open(io.BytesIO(raw)) as image:
        info = repr(image.info).encode(errors="replace")
        if SECRET.search(info):
            raise ValueError("Possible credential in Partner Node metadata; image discarded")
        image.load()
        if image.size != tuple(requested) or getattr(image, "n_frames", 1) != 1:
            raise ValueError("Partner Node returned an unexpected size or frame count")


def archive(client, story, number, job, receive_image, timeout):
    path = folder(story, job) / "output.image"
    if path.is_file():
        raw = path.read_bytes()
        digest = sha(raw)
        if job.get("output_sha256", digest) != digest:
            raise ValueError("Saved Partner Node output was modified")
        if "output_sha256" not in job:
            verify_output(raw, job["requested_size"])
            set_job(story, number, job, status="downloaded", output_sha256=digest)
    else:
        queue_id = job.get("queue_id", job["prompt_id"])
        try:
            raw, response = receive_image(client, dict(job, prompt_id=queue_id), timeout)
        except (RuntimeError, TimeoutError, ValueError, KeyError, TypeError):
            set_job(story, number, job, status="uncertain")
            raise RuntimeError("Partner Node result unavailable; resume the saved job or reconcile billing") from None
        try:
            verify_output(raw, job["requested_size"])
        except (ValueError, OSError):
            set_job(story, number, job, status="invalid_output", rejected_output_sha256=sha(raw))
            raise ValueError("Partner Node output failed size, metadata or decoding checks") from None
        atomic_bytes(path, raw)
        timing = {k: v for k, v in response.get("timing", {}).items() if type(v) in (int, float)}
        set_job(story, number, job, status="downloaded", output_sha256=sha(raw), timing=timing)
    verify_output(raw, job["requested_size"])
    with locked(story):
        current = load_story(story["slug"], complete=False)
        page = get_page(current, number)
        if context(current, page)[1] != job["context_sha256"]:
            raise ValueError("Story or references changed; the downloaded image is kept in partner-jobs")
        data = manifest(current)
        row = entry(data, number)
        if row.get("job", {}).get("prompt_id") != job["prompt_id"]:
            raise ValueError("Saved Partner Node job changed before archiving")
        metadata = dict(job, status="archived", actual_size=job["requested_size"])
        existing = row.get("selected")
        select_version = not job["candidate"] and not existing
        version = _ingest(current, number, raw, "comfyui-gpt-image", metadata, select_version)
        data = manifest(current)
        entry(data, number).pop("job")
        save(current, data)
    print(f"Page {number:02d}: saved {version['id']} (pending visual review)")


def resume(args, story, number, client, receive_image):
    data = manifest(story)
    row = entry(data, number)
    job = row.get("job")
    if not job:
        recent = next((v for v in reversed(row["versions"]) if v["metadata"].get("provider_route") == ROUTE
                       and (not args.task_id or v["metadata"].get("task_id") == args.task_id)), None)
        if recent:
            print(f"Page {number:02d}: already archived as {recent['id']}")
            return
    if not job or job.get("provider_route") != ROUTE or (args.task_id and job.get("task_id") != args.task_id):
        raise ValueError("No matching Partner Node job")
    if job["status"] == "reserved":
        # A completed submit records 'submitting' before any POST.
        raise ValueError("This reservation never reached submission; reconcile as not-charged")
    if job["status"] == "invalid_output":
        raise ValueError("Saved job returned an invalid image; reconcile billing before a new authorization")
    if args.server and args.server != job["server"]:
        raise ValueError("Resume using the original ComfyUI instance")
    client = client(job["server"], sensitive=True)
    if not (folder(story, job) / "output.image").is_file():
        jid = job.get("queue_id", job["prompt_id"])
        queue = client.call("/queue")
        active = queue.get("queue_running", []) + queue.get("queue_pending", [])
        if not any(len(item) > 1 and item[1] == jid for item in active):
            if jid not in client.call("/history/" + quote(jid, safe="")):
                set_job(story, number, job, status="uncertain")
                raise ValueError("Original job not found in queue or history; reconcile billing before resubmitting")
    archive(client, story, number, job, receive_image, args.timeout)


def run(args, story, numbers, client_class, receive_image):
    if args.output_node != OUTPUT_NODE:
        raise ValueError("GPT Image preset uses output node 8")
    preview = args.dry_run or args.probe or args.estimate
    payment = args.allow_paid or args.budget_credits is not None or args.max_jobs is not None
    if args.resume:
        if preview or payment or any(x is not None for x in (args.model, args.quality, args.size)):
            raise ValueError("Resume uses saved request settings and accepts no payment or preview options")
        with locked(story, ".partner.lock", nonblocking=True):
            resume(args, story, numbers[0], client_class, receive_image)
        return 0
    if args.model != MODEL or args.quality not in QUALITIES:
        raise ValueError("Choose --model gpt-image-2 and an explicit --quality")
    if preview and payment:
        raise ValueError("Preview commands do not accept payment options")
    if not preview and (not args.allow_paid or not args.budget_credits or args.budget_credits < 1
                        or args.max_jobs != 1 or args.page is None):
        raise ValueError("Approximate pricing permits only individually authorized --page submissions "
                         "with --allow-paid, --budget-credits and --max-jobs 1")
    server = args.server or "http://127.0.0.1:8188"
    client = client_class(server, sensitive=True)
    estimate_pages = []
    for number in numbers:
        page = get_page(story, number)
        if args.page is None and state(story, page)[0] != "missing":
            if not args.dry_run and not args.estimate:
                print(f"Skip page {number:02d}: existing or queued")
            continue
        graph, fingerprint, refs = prepare(story, page, args)
        low, high, reserve_credits = price(graph, len(refs))
        if args.dry_run:
            print_json(graph)
            continue
        if args.estimate:
            estimate_pages.append(dict(page=number, references=len(refs), model=MODEL, quality=args.quality,
                                       size=graph["1"]["inputs"]["model.size"], credits_range=[low, high],
                                       suggested_reservation=reserve_credits))
            continue
        if not args.probe and args.budget_credits < reserve_credits:
            raise ValueError(f"Budget is below the estimated reservation of {reserve_credits} credits")
        badge = probe(client, graph)
        if badge != BADGE_SHA:
            raise ValueError(f"Page {number:02d}: node schema matches, but the local price badge changed. "
                             "Verify current pricing before paid submission")
        if args.probe:
            print(f"Page {number:02d}: {NODE} matches local schema; price badge verified; no generation")
            continue
        key = os.environ.get(KEY_ENV, "").strip()
        if not key:
            raise ValueError(f"Set {KEY_ENV} in the runtime environment before submitting")
        version = client.call("/system_stats").get("system", {}).get("comfyui_version", "")
        if not isinstance(version, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+){2}(?:[-+][a-zA-Z0-9.-]+)?", version):
            version = None
        width, height = map(int, graph["1"]["inputs"]["model.size"].split("x"))
        jid = str(uuid.uuid4())
        graph[OUTPUT_NODE]["inputs"]["filename_prefix"] += f"/{jid}"
        job = dict(prompt_id=jid, provider_route=ROUTE, provider="openai", model=MODEL,
                   quality=args.quality, requested_size=[width, height], output_node=OUTPUT_NODE, server=server,
                   comfy_version=version, comfy_node=NODE,
                   context_sha256=fingerprint, reference_slots=[ref for ref, _ in refs],
                   rendered_prompt=graph["1"]["inputs"]["prompt"], created=now(),
                   candidate=bool(args.candidate), mode="generation", status="reserved",
                   pricing_badge_sha256=badge, estimated_credits_range=[low, high],
                   reserved_credits=args.budget_credits, actual_credits=None, billing_status="unknown")
        if args.task_id:
            job["task_id"] = args.task_id
        with locked(story, ".partner.lock", nonblocking=True):
            reserve(story, number, job, graph, refs, fingerprint)
            submit(client, story, number, job, graph, refs, key)
            archive(client, story, number, job, receive_image, args.timeout)
    if args.estimate:
        print_json(dict(currency="comfy_credits", approximate=True, provider_hard_cap=False,
                        source="ComfyUI GPT Image 2 v0.42.0 price badge and Partner Node token pricing",
                        pages=estimate_pages, total_suggested_reservation=sum(x["suggested_reservation"] for x in estimate_pages)))
    return 0

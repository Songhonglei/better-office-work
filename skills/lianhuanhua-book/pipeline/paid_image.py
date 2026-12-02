"""Shared provenance and storage for paid GPT Image generation."""
import io
import re
import uuid

from PIL import Image

from common import atomic_bytes, atomic_json, get_page, load_story, output_settings, sha
from progress import OPENAI_ROUTE, PAID_ROUTES, _ingest, book_dir, context, entry, locked, manifest, page_reference_images, save

DIRECT_JOBS = "openai-jobs"
IMAGE_EXTENSIONS = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}
SECRET = re.compile(rb"(?i)api_key_comfy_org|auth_token_comfy_org|comfyui-[a-z0-9]{24,}|sk-[a-z0-9_-]{24,}")


def dimensions(story, requested, sizes):
    output = output_settings(story)
    if requested is None:
        exact = f"{output['width']}x{output['height']}"
        requested = exact if exact in sizes else next(
            (size for size in sizes if same_aspect(size, output)), "")
    if requested not in sizes or not same_aspect(requested, output):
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


def prepare_inputs(story, page, revision_note=None):
    prompt, fingerprint, refs = references(story, page)
    for i, (ref, _) in enumerate(refs, 1):
        if ref["kind"] == "character":
            prompt += f"\n\n参考图 {i} 对应人物「{ref['character']}」。沿用脸部特征和本阶段服饰。"
        else:
            prompt += (f"\n\n参考图 {i} 来自已审第 {ref['page']} 页。"
                       f"沿用：{ref['preserve']} 本页变化：{ref['change']}")
    if revision_note:
        prompt += f"\n\n本轮返工要求：{revision_note}"
    return prompt, fingerprint, refs


def job_dir(story, job):
    directory = DIRECT_JOBS if job["provider_route"] == OPENAI_ROUTE else "partner-jobs"
    return book_dir(story) / directory / str(uuid.UUID(job["prompt_id"]))


def set_job(story, number, job, **updates):
    with locked(story):
        data = manifest(story)
        row = entry(data, number)
        if row.get("job", {}).get("prompt_id") != job["prompt_id"]:
            raise ValueError("Saved paid image job changed during the operation")
        job.update(updates)
        row["job"] = job
        save(story, data)


def reserve(story, number, job, snapshot_name, snapshot, refs):
    with locked(story):
        current = load_story(story["slug"], complete=False)
        if context(current, get_page(current, number))[1] != job["context_sha256"]:
            raise ValueError("Story or reference changed before the paid job could be reserved")
        data = manifest(current)
        row = entry(data, number)
        if row.get("job") or any(item.get("job", {}).get("provider_route") in PAID_ROUTES
                                  for item in data["pages"].values()):
            raise ValueError("Resolve the active paid image or page job before submitting")
        if row.get("selected") and not job["candidate"]:
            raise ValueError("Use --candidate for a page with an existing selection")
        base = job_dir(story, job)
        for i, (ref, raw) in enumerate(refs, 1):
            atomic_bytes(base / "references" / f"{i:02d}{ref['suffix']}", raw)
        atomic_json(base / snapshot_name, snapshot)
        row["job"] = job
        save(current, data)


def verify_output(raw, requested, *, key=None, required_format=None):
    secret = key.encode() if key else None
    if SECRET.search(raw) or (secret and secret in raw):
        raise ValueError("Possible credential in generated output; image discarded")
    with Image.open(io.BytesIO(raw)) as image:
        info = repr(image.info).encode(errors="replace")
        if SECRET.search(info) or (secret and secret in info):
            raise ValueError("Possible credential in generated metadata; image discarded")
        if required_format and image.format != required_format:
            raise ValueError("Unexpected generated image format")
        image.load()
        if image.size != tuple(requested) or getattr(image, "n_frames", 1) != 1:
            raise ValueError("Generated image has an unexpected size or frame count")


def finish(story, number, job, raw, backend):
    with locked(story):
        current = load_story(story["slug"], complete=False)
        page = get_page(current, number)
        if context(current, page)[1] != job["context_sha256"]:
            raise ValueError(f"Story or references changed; the downloaded image is kept in {job_dir(story, job).parent.name}")
        data = manifest(current)
        row = entry(data, number)
        if row.get("job", {}).get("prompt_id") != job["prompt_id"]:
            raise ValueError("Saved paid image job changed before archiving")
        metadata = dict(job, status="archived", actual_size=job["requested_size"])
        existing = row.get("selected")
        select_version = not job["candidate"] and not existing
        version = _ingest(current, number, raw, backend, metadata, select_version)
        data = manifest(current)
        entry(data, number).pop("job")
        save(current, data)
    print(f"Page {number:02d}: saved {version['id']} (pending visual review)")

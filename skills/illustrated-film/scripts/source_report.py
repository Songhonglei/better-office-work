"""Read generation evidence offline. Never submit a job or infer a model from a plan."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

from film_timing import digest, read, require


def signature(obj):
    data = json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def local(root, name):
    require(isinstance(name, str) and name.strip(), "Missing local file")
    path = (root / name).resolve(strict=True)
    require(path.is_file(), f"Not a file: {path.name}")
    return path


def asset(path):
    return {"name": path.name, "sha256": digest(path)}


def one(graph, kinds):
    hits = [v["inputs"] for v in graph.values() if v.get("class_type") in kinds]
    require(len(hits) == 1, f"Expected one node from {sorted(kinds)}")
    return hits[0]


def mach3(path, shot, number):
    batch = read(path)
    history = batch["shots"][shot]["attempts"]
    require(type(number) is int and number > 0, "Invalid take")
    chosen = [a for a in history if a["number"] == number]
    require(len(chosen) == 1, "Take not found")
    a = chosen[0]
    require(a["state"] == "collected", "MacH3 take was not collected")
    job = read(path.parent / shot / f"attempt-{number:02}" / "job.json")
    graph = job["workflow"]
    require(
        job["prompt_id"] == a["prompt_id"]
        and a["prompt_id"]
        and signature(graph) == job["workflow_sha256"] == a["workflow_sha256"],
        "MacH3 task/workflow mismatch",
    )
    node = one(graph, {"H3cGenerate"})
    request = a["request"]
    require(node["seed"] == request["seed"], "Seed changed")
    output = local(path.parents[3], a["video"])
    require(digest(output) == a["video_sha256"], "Collected video changed")
    refs = []
    if node.get("first_frame") or request.get("reference_sha256"):
        ref = asset(local(path.parents[3], request["reference_image_path"]))
        load = graph[node["first_frame"][0]]
        require(
            load["class_type"] == "LoadImage"
            and ref["sha256"] == request["reference_sha256"]
            and load["inputs"]["image"] == a["first_frame"]
            and ref["sha256"] in a["first_frame"],
            "First frame changed",
        )
        refs.append(ref)
    review = a.get("review", {})
    if review:
        require(review["video_sha256"] == a["video_sha256"], "Stale take verdict")
    attempts = [
        {
            "number": t["number"],
            "state": t["state"],
            "job": t.get("prompt_id"),
            "review": t.get("review", {}).get("status"),
        }
        for t in history
    ]
    return {
        "provider": "mach3",
        "kind": "video",
        "model": "MiniMax-H3-Metal",
        "variant": one(graph, {"H3cLoader"}).get("lora"),
        "job": a["prompt_id"],
        "seed": node["seed"],
        "workflow": signature(graph),
        "output": asset(output),
        "references": refs,
        "attempts": attempts,
        "first_frame": refs[0]["sha256"] if refs else None,
        "failures": sum(t["state"] == "failed" for t in attempts),
        "verdict": review.get("status", "pending"),
        "batch": batch["batch_id"],
        "shot": shot,
        "take": number,
    }, output


def comfy(path, root, spec):
    """Bind the exact local ComfyUI task to its saved file. No raw prompts in reports."""
    job = spec["job"]
    h = read(path)[job]
    require(
        job
        and h["prompt"][1] == job
        and h["status"]["status_str"] == "success"
        and h["status"]["completed"] is True,
        "ComfyUI task not successful",
    )
    graph = h["prompt"][2]
    output = local(root, spec["output"])
    node = str(spec["node"])
    records = h["outputs"][node]
    files = [f for k in ("images", "videos", "gifs") for f in records.get(k, [])]

    def matches(item):
        sub = Path(item.get("subfolder", "")).parts
        return (
            item.get("type") == "output"
            and item["filename"] == output.name
            and (not sub or output.parent.parts[-len(sub) :] == sub)
        )

    require(any(matches(f) for f in files), "File not among the saved outputs")
    # Ignore unused model branches elsewhere in a multi-output graph.
    ancestors = {}

    def visit(key):
        if key in ancestors:
            return
        ancestors[key] = graph[key]
        for val in graph[key]["inputs"].values():
            if (
                isinstance(val, list)
                and len(val) == 2
                and isinstance(val[0], str)
                and val[0] in graph
            ):
                visit(val[0])

    visit(node)
    if graph[node]["class_type"] == "SaveVideo":
        kind, model = "video", "MiniMax-H3-Metal"
        gen = one(ancestors, {"H3cGenerate"})
        one(ancestors, {"H3cLoader"})
    else:
        require(graph[node]["class_type"] == "SaveImage", "Unsupported output node")
        kind = "image"
        loader = one(ancestors, {"UnetLoaderGGUF", "UNETLoader", "CheckpointLoaderSimple"})
        model = loader.get("unet_name") or loader["ckpt_name"]
        gen = one(ancestors, {"KSampler", "KSamplerAdvanced"})
    seed = gen.get("seed", gen.get("noise_seed"))
    require(type(seed) is int and model, "Missing measured seed or model")
    refs = []
    for entry in ancestors.values():
        if entry["class_type"] == "LoadImage":
            name = entry["inputs"]["image"]
            ref = local(root, spec.get("inputs", {}).get(name, name))
            require(ref.name == Path(name).name, "Use the actual uploaded reference")
            refs.append(asset(ref))
    first_frame = None
    if kind == "video" and gen.get("first_frame"):
        first = graph[gen["first_frame"][0]]
        require(first["class_type"] == "LoadImage", "Unsupported first frame chain")
        name = first["inputs"]["image"]
        first_frame = digest(local(root, spec.get("inputs", {}).get(name, name)))
    return {
        "provider": "comfy",
        "kind": kind,
        "job": job,
        "model": model,
        "seed": seed,
        "first_frame": first_frame,
        "references": refs,
        "output": asset(output),
        "workflow": signature(graph),
        "verdict": "collected",
        "failures": None,
    }, output


def collect(root, spec):
    path = local(root, spec["receipt"])
    if spec["provider"] == "mach3":
        result, output = mach3(path, spec["shot"], spec["take"])
    elif spec["provider"] == "comfy":
        result, output = comfy(path, root, spec)
    else:
        raise ValueError("Unsupported provider. Keep original until evidence is available")
    result["receipt"] = asset(path)
    return result, output


def inspect_sources(root, shot, before):
    methods = set(shot["methods"])
    errors, results, paths = [], [], []
    for take in shot.get("takes", []):
        row, file = collect(root, take)
        require(
            take["reference_sha256"] == [r["sha256"] for r in row["references"]]
            and take["output_sha256"] == row["output"]["sha256"]
            and take["receipt_sha256"] == row["receipt"]["sha256"],
            "Receipt or output changed",
        )
        expected = "approved" if row["provider"] == "mach3" else "collected"
        if row["verdict"] != expected:
            errors.append("take_" + row["verdict"])
        if row["output"]["sha256"] == before:
            errors.append("original_as_generation")
        row["used_frames"] = take.get("used_frames")
        paths.append(file)
        results.append(row)
    for method, kind in (("repaint", "image"), ("generate", "video")):
        matched = [item for item in results if item["kind"] == kind]
        target = shot.get("models", {}).get(kind)
        if method in methods or target:
            if len(matched) != 1:
                errors.append("missing_or_ambiguous_" + kind)
            elif not target or target != matched[0]["model"]:
                errors.append("model_mismatch_" + kind)
        if matched and method not in methods:
            errors.append("undeclared_" + kind)
    if "repaint" in methods and any(not r["references"] for r in results if r["kind"] == "image"):
        errors.append("missing_repaint_reference")
    if len(results) == 2 and {r["kind"] for r in results} == {"video", "image"}:
        image = next(r for r in results if r["kind"] == "image")
        video = next(r for r in results if r["kind"] == "video")
        if image["output"]["sha256"] != video["first_frame"]:
            errors.append("repaint_not_first_frame")
    scripts = [asset(local(root, name)) for name in shot.get("scripts", [])]
    return (
        {
            "original": before,
            "original_model": "unknown",
            "methods": sorted(methods),
            "scripts": scripts,
            "takes": results,
        },
        paths,
        errors,
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "spec", type=Path, help="Single source descriptor, paths relative to this JSON"
    )
    args = cli.parse_args()
    try:
        info, _ = collect(args.spec.resolve().parent, read(args.spec))
        info["pins"] = {
            "output_sha256": info["output"]["sha256"],
            "receipt_sha256": info["receipt"]["sha256"],
            "reference_sha256": [v["sha256"] for v in info["references"]],
        }
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
        print(f"source: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

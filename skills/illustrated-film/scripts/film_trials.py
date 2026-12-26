"""Offline MacH3 shot and batch variants for illustrated-film."""

import argparse
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "better-open-montage"))
from lib import illustrated_audio as audio


def dimensions(size):
    w, h = map(int, size.lower().split("x"))
    if any(x % 32 or not 64 <= x <= 2048 for x in (w, h)):
        raise ValueError(f"{size}: MacH3 requires multiples of 32 within 64..2048")
    return w, h


def shots(args):
    job = audio.load(args.job)
    graph = job.get("workflow", job)
    nodes = [key for key, node in graph.items()
             if isinstance(node, dict) and node.get("class_type") == "H3cGenerate"]
    if len(nodes) != 1:
        raise ValueError("Expected one H3cGenerate in a ComfyUI API workflow")
    node = nodes[0]
    g = graph[node]["inputs"]
    ref = g.get("first_frame")
    if (g.get("mode") != "I2V · first frame" or g.get("continue_from", "off") != "off"
            or "settings" in g or not isinstance(ref, list) or len(ref) != 2
            or ref[1] != 0 or graph[ref[0]]["class_type"] != "LoadImage"):
        raise ValueError("Use direct first-frame I2V with LoadImage, no settings or continuation")
    source = graph[ref[0]]["inputs"]["image"]
    if not source or not isinstance(g.get("seed"), int):
        raise ValueError("Expected a named first frame and fixed seed")
    w, h = dimensions(f"{g['width']}x{g['height']}")
    sizes = list(dict.fromkeys([(w, h), *map(dimensions, args.size)]))
    if len(sizes) < 2 or any(x * h != y * w for x, y in sizes):
        raise ValueError("Add at least one different size with the original aspect ratio")
    if not any(n["class_type"] == "SaveVideo" for n in graph.values()):
        raise ValueError("Missing SaveVideo")
    args.out.mkdir(parents=True, exist_ok=False)
    for x, y in sizes:
        variant = copy.deepcopy(graph)
        variant[node]["inputs"].update(width=x, height=y)
        label = f"{x}x{y}"
        for key, n in variant.items():
            if key == node or n["class_type"] == "SaveVideo":
                n["inputs"]["filename_prefix"] = f"film-trials/{audio.digest(graph)[:12]}-{label}-{key}"
        audio.save(args.out / f"{label}.json", variant)
        print(f"{label}  pixels ×{x*y/(w*h):.2f}  seed={g['seed']}  first_frame={source}")
    print("Drafts only. No submission, no timing or quality claim.")


def batch(args):
    """Expand a MacH3 first-frame plan into comparable, independently resumable shots."""
    from scripts.mach3_batch import Batch

    builder = Batch(args.project, "draft")
    rows = []
    sizes = list(dict.fromkeys(map(dimensions, args.size)))
    if len(sizes) < 2:
        raise ValueError("Choose at least two different sizes")
    base = builder.validate_plan(audio.load(args.plan))
    for w, h in sizes:
        for name, shot in base.items():
            values = shot["request"]
            if not values.get("reference_image_path"):
                raise ValueError("Each shot needs a local first frame")
            if (w * values["height"] != h * values["width"]
                    or (values["width"], values["height"]) not in sizes):
                raise ValueError("Include the baseline and keep its aspect ratio")
            request = dict(values, width=w, height=h)
            request.pop("reference_sha256")
            request["reference_image_path"] = str(Path(request["reference_image_path"]).relative_to(builder.project))
            rows.append(dict(id=f"{name}_{w}x{h}", request=request))
    builder.validate_plan({"shots": rows})
    args.out.mkdir(parents=True, exist_ok=False)
    audio.save(args.out / "plan.json", dict(shots=rows))
    print(f"{len(rows)} validated requests. No jobs submitted.")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(required=True)
    v = sub.add_parser("shots", help="write alternate workflows without contacting ComfyUI")
    v.add_argument("--job", type=Path, required=True)
    v.add_argument("--size", action="append", required=True, metavar="WxH")
    v.add_argument("--out", type=Path, required=True)
    v.set_defaults(run=shots)
    b = sub.add_parser("batch", help="expand a first-frame plan for mach3_batch.py without submitting")
    b.add_argument("--project", type=Path, required=True)
    b.add_argument("--plan", type=Path, required=True)
    b.add_argument("--size", action="append", required=True, metavar="WxH")
    b.add_argument("--out", type=Path, required=True)
    b.set_defaults(run=batch)
    args = cli.parse_args()
    try:
        return args.run(args)
    except (OSError, KeyError, ValueError, TypeError, AttributeError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())

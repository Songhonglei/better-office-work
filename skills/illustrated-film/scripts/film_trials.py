"""Offline shot variants, dialogue auditions and request checks for illustrated-film."""

import argparse
import copy
import subprocess
import sys
from pathlib import Path

import film_recordings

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


def lines(plan):
    for i, scene in enumerate(plan["scenes"], 1):
        for j, line in enumerate(scene["lines"], 1):
            yield f"{i}.{j}", scene, line


def listen(args):
    plan = audio.load(args.work / "plan.json")
    items = {k: (scene, line) for k, scene, line in lines(plan)}
    if len(set(args.line)) != len(args.line):
        raise ValueError("Repeated scene.line")
    samples, notes = [], []
    for key in args.line:
        if key not in items:
            raise ValueError(f"Unknown scene.line {key} (both start at 1)")
        scene, line = items[key]
        request = audio.scene_request(plan, scene, line)
        folder = audio.get_take(args.work / "speech", request, online=False)
        original = audio.pcm(folder / "voice.wav")
        edited, _ = audio.prepare(folder, line)
        samples.append((key, original, edited))
        notes.append(dict(line=key, role=line["role"], request=folder.name,
                          input=request["input"], original_s=len(original) / audio.RATE,
                          prepared_s=len(edited) / audio.RATE, listening="pending"))
    args.out.mkdir(parents=True, exist_ok=False)
    for key, original, edited in samples:
        audio.write_wav(args.out / f"{key}-source.wav", original)
        audio.write_wav(args.out / f"{key}-prepared.wav", edited)
    audio.save(args.out / "listening.json", notes)
    print(f"{len(samples)} pairs, standard preprocessing only. Listening pending.")


def audit(args):
    root = args.revision.resolve()
    plan = audio.load(root / "plan.json")
    index = film_recordings.narration(root)
    if not index:
        raise ValueError("No standard or legacy production-narration.json")
    takes = audio.load(index)["takes"]
    planned = list(lines(plan))
    if not planned or len(planned) != len(takes):
        raise ValueError(f"Plan lines={len(planned)}, recorded takes={len(takes)}. Check order first.")
    errors = 0
    for (key, scene, line), take in zip(planned, takes):
        path = (root / take["request"]).resolve()
        if not path.is_relative_to(root) or path.name != "request.json":
            raise ValueError(f"Invalid local request path at {key}")
        expected = audio.scene_request(plan, scene, line)
        actual = audio.load(path)
        if expected == actual and line["role"] == take["role"]:
            continue
        errors += 1
        left, right = expected["input"], actual["input"]
        fields = sorted(k for k in left.keys() | right.keys()
                        if k not in left or k not in right or left[k] != right[k])
        if expected.get("model") != actual.get("model"):
            fields.append("model")
        if line["role"] != take["role"]:
            fields.append("role")
        print(key, line["role"], ",".join(fields) or "request",
              audio.digest(expected), "->", audio.digest(actual))
    if not errors and any("audio" in take for take in takes):
        print("Recording integrity:", film_recordings.audit_takes(root,index,takes))
    else:
        print("Request comparison only. Audio not checked.")
    print(f"{len(takes)} requests, {errors} differences. No listening verdict.")
    return 1 if errors else 0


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
    a = sub.add_parser("listen", help="compare selected cached takes with standard processing")
    a.add_argument("--work", type=Path, required=True)
    a.add_argument("--line", action="append", required=True, metavar="SCENE.LINE")
    a.add_argument("--out", type=Path, required=True)
    a.set_defaults(run=listen)
    c = sub.add_parser("audit", help="compare revision plan and recorded speech requests in order")
    c.add_argument("--revision", type=Path, required=True)
    c.set_defaults(run=audit)
    args = cli.parse_args()
    try:
        return args.run(args)
    except (OSError, KeyError, ValueError, TypeError, AttributeError, subprocess.CalledProcessError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())

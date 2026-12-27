"""Read-only revision gate. Check evidence, scope, performance and an explicit A/B verdict."""

import argparse
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import revision_compare as ab
from film_timing import digest, read, require, subtitles
from source_report import inspect_sources, local, signature

# Primary remedy cannot be replaced by a crop, a palette match or a moving cutout.
ROUTES = {
    "identity": "repaint",
    "structure": "repaint",
    "costume": "repaint",
    "prop": "repaint",
    "action": "generate",
    "contact": "generate",
    "loop": "generate",
    "lip": "lip",
    "color": "grade",
    "jitter": "stabilize",
    "framing": "reframe",
    "timing": "timing",
    "sound": "audio",
    "subtitle": "subtitle",
}
METHODS = set(ROUTES.values()) | {"cut", "composite", "still", "reuse", "pan"}
PROTECT = (
    "identity",
    "expression",
    "eye_contact",
    "body_motion",
    "composition",
    "camera_scale",
    "speaker_visibility",
)
AXES = ("technical", "continuity", "performance", "dialogue_mix", "overall")
RISK = {"repaint", "generate", "lip", "composite", "cut", "reframe", "reuse", "pan", "still"}


def save(path, value):
    with path.open("x", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, allow_nan=False, indent=2)
        f.write("\n")


def text(value):
    return isinstance(value, str) and bool(value.strip())


def plan(args):
    before = args.before.resolve(strict=True)
    meta = ab.metadata(before)
    shots = []
    for name, first, stop, issue in args.shot:
        require(issue in ROUTES, f"Choose issue from {list(ROUTES)}")
        method = ROUTES[issue]
        shots.append(
            {
                "id": name,
                "frames": [int(first), int(stop)],
                "issue": issue,
                "goal": "",
                "methods": [method],
                "models": {},
                "takes": [],
                "scripts": [],
                "failures": [],
                "native_crop": meta["size"],
                "has_face": None,
                "dialogue": None,
                "exceptions": {},
                "pilot": not any(s["issue"] == issue for s in shots),
            }
        )
    spec = {
        "before": os.path.relpath(before, args.spec.resolve().parent),
        "before_sha256": digest(before),
        "panel": [0, 0, *meta["size"]],
        "shots": shots,
    }
    validate(spec, meta, draft=True)
    save(args.spec, spec)
    print("Draft only. Complete goals, speaker/face evidence and actual sources before checking.")


def validate(spec, meta, draft=False):
    shots = spec["shots"]
    require(shots and len({s["id"] for s in shots}) == len(shots), "Use distinct shot IDs")
    ab.box(spec["panel"], meta["size"])
    end = 0
    for s in shots:
        a, b = s["frames"]
        require(
            text(s["id"])
            and type(a) is int
            and type(b) is int
            and end <= a
            and a + 2 <= b <= meta["frames"],
            "Use ordered, disjoint [first,stop) shots",
        )
        end = b
        require(s["issue"] in ROUTES and type(s["pilot"]) is bool, "Bad issue or pilot flag")
        require(
            isinstance(s["methods"], list) and s["methods"] and set(s["methods"]) <= METHODS,
            "Unknown method",
        )
        require(
            isinstance(s.get("failures"), list) and isinstance(s.get("takes"), list), "Log attempts"
        )
        require(
            set(s["models"]) <= {"video", "image"} and all(text(v) for v in s["models"].values()),
            "Use exact image/video model identifiers",
        )
        require(
            set(s["exceptions"]) <= set(PROTECT) and all(text(v) for v in s["exceptions"].values()),
            "Explain every protection exception",
        )
        if not draft:
            require(text(s["goal"]), "State the visible or audible fix for each shot")


def scope_key(spec):
    """Bind approval to the inspected region without freezing later production receipts."""
    common = ("id", "frames", "goal", "issue", "models", "pilot", "exceptions", "methods")
    measured = ("native_crop", "has_face", "faces", "dialogue", "speakers")
    rows = []
    for shot in spec["shots"]:
        row = {k: shot[k] for k in common}
        if shot["pilot"]:
            row.update({k: shot.get(k) for k in measured})
        rows.append(row)
    return signature({"panel": spec["panel"], "shots": rows})


def approval(path, scope, before):
    prev = read(path)
    base = {k: v for k, v in prev.items() if k not in ("status", "binding", "decisions")}
    verdict = prev.get("decisions", {})
    require(
        prev["phase"] == "pilot"
        and prev["status"] == "pilot_approved"
        and prev["scope"] == scope
        and prev["before"] == before
        and verdict.get("binding") == prev["binding"] == signature(base)
        and not prev["missing"]
        and not prev["blocked"]
        and text(verdict["reviewer"])
        and all(verdict["axes"].get(k) == "pass" for k in AXES),
        "Incomplete or stale pilot",
    )
    for row in prev["shots"]:
        d = verdict["shots"][row["id"]]
        require(
            not row["blocked"]
            and not row["missing"]
            and text(d["note"])
            and all(d[k] == "pass" for k in ("goal", "preserved", "sources"))
            and all(text(d["alerts"].get(k)) for k in row["alerts"]),
            "Pilot review is incomplete",
        )
    return prev


def wrong_route(s):
    methods = set(s["methods"])
    errors = []
    if ROUTES[s["issue"]] not in methods:
        errors.append("wrong_remedy")
    if s["issue"] in {
        "action",
        "contact",
        "loop",
        "structure",
        "identity",
        "costume",
        "prop",
        "lip",
    } and methods & {"still", "pan", "reuse"}:
        errors.append("substituted_performance")
    for method, kind in (("repaint", "image"), ("generate", "video")):
        if (method in methods) != bool(s["models"].get(kind)):
            errors.append("method_model_conflict_" + kind)
    if s.get("result", "candidate") != "candidate":
        errors.append("keep_original")
    return errors


def needs_trial(shots):
    trial = len(shots) > 1 or any(set(s["methods"]) & RISK for s in shots)
    if trial:
        groups = {signature([s["issue"], s["methods"], s["models"]]) for s in shots}
        require(
            {signature([s["issue"], s["methods"], s["models"]]) for s in shots if s["pilot"]}
            == groups,
            "Choose one representative pilot per issue, method and model",
        )
    return trial


def preflight(args):
    spec = read(args.spec)
    base = local(args.spec.resolve().parent, spec["before"])
    require(digest(base) == spec["before_sha256"], "Original changed")
    validate(spec, ab.metadata(base))
    shots = spec["shots"]
    trial = needs_trial(shots)
    errors = {s["id"]: wrong_route(s) for s in shots if wrong_route(s)}
    if errors:
        print("blocked", json.dumps(errors, ensure_ascii=False))
        return 1
    if args.pilot_report:
        approval(args.pilot_report, scope_key(spec), spec["before_sha256"])
    if trial and not args.pilot_report:
        print("pilot_only", [s["id"] for s in shots if s["pilot"]])
        return 3
    print("ready_to_prepare_candidates")
    return 0


def intervals(ranges, bounds):
    last = bounds[0]
    total = 0
    for a, b in ranges:
        require(
            type(a) is int and type(b) is int and last <= a < b <= bounds[1], "Bad visible range"
        )
        last = b
        total += b - a
    return total


def shot_check(root, s, files, meta, panel, hashes):
    a, b = s["frames"]
    fps = meta["fps"]
    methods = set(s["methods"])
    source, paths, blocked = inspect_sources(root, s, hashes[0])
    alerts, missing = [], []
    blocked.extend(wrong_route(s))
    if methods & {"reuse", "pan", "still"}:
        alerts.append("static_or_borrowed")
    if "reuse" in methods:
        require(text(s.get("from_shot")), "Identify reused shot")
        source.update(from_shot=s["from_shot"], seconds=round((b - a) / fps, 3))
    if methods - {"repaint", "generate"} and not source["scripts"] and not text(s.get("editor")):
        missing.append("edit_source")
    source["editor"] = s.get("editor")
    source["candidate_frames"] = [a, b]
    source["candidate_sha256"] = hashes[1]
    source["original_asset"] = s.get("original_asset", "unknown")
    if s.get("original_take"):
        original = {
            "methods": s["original_take"]["methods"],
            "takes": s["original_take"]["takes"],
            "models": s["original_take"]["models"],
        }
        lineage, _, problems = inspect_sources(root, original, hashes[0])
        require(lineage["takes"] and not problems, "Unverified original source")
        source["original_model"] = [t["model"] for t in lineage["takes"]]
        source["original_evidence"] = lineage["takes"]
    source["failures"] = s.get("failures", [])
    for failure in source["failures"]:
        require(
            all(text(failure.get(k)) for k in ("job", "model", "reason")), "Invalid failure record"
        )
        if not any(
            t["model"] == failure["model"] and t["job"] != failure["job"] for t in source["takes"]
        ):
            blocked.append("failed_without_replacement")
    source["reported_failure_count"] = len(source["failures"])
    if s["exceptions"]:
        alerts.append("protection_exception")
    if "composite" in methods:
        alerts.append("check_contact_and_matte")
    region = ab.box(panel, meta["size"])
    w, h = s["native_crop"]
    require(type(w) is int and type(h) is int and min(w, h) > 0, "Actual crop dimensions required")
    scale = max(panel[2] / w, panel[3] / h)
    if scale > 1.5:
        alerts.append("enlargement_over_2x" if scale > 2 else "enlargement_over_1.5x")
    if s.get("has_face") is not True and s.get("has_face") is not False:
        missing.append("face_presence")
    if s.get("dialogue") is not True and s.get("dialogue") is not False:
        missing.append("dialogue_presence")
    if s["issue"] == "lip" and (not s.get("has_face") or not s.get("dialogue")):
        blocked.append("lip_without_speaker")
    rects = s.get("faces", [None, None])
    require(len(rects) == 2, "Expected before/after face rectangles")
    if s.get("has_face") and not all(rects):
        missing.append("face_boxes")
    speakers = {}
    if s.get("dialogue") and not s.get("speakers"):
        missing.append("speaker_visibility")
    for role, pair in s.get("speakers", {}).items():
        require(text(role) and len(pair) == 2, "Expected speaker and two visible range lists")
        x, y = [intervals(v, s["frames"]) for v in pair]
        speakers[role] = [round(x / fps, 3), round(y / fps, 3)]
        if x and not y:
            blocked.append("speaker_removed")
        elif y < x * 0.8:
            alerts.append("speaker_visibility_loss")
    if s["issue"] == "lip" and not any(y for x, y in speakers.values()):
        blocked.append("no_visible_lip_track")
    measurements = []
    for path, rect in zip(files, rects):
        face = ab.box(rect, meta["size"]) if rect else None
        metrics, samples = ab.measure(path, (a, b), fps, region, face)
        measurements.append(metrics)
    old, new = measurements
    if old["detail"] and new["detail"] is not None and new["detail"] < old["detail"] * 0.7:
        alerts.append("face_detail_loss")
    if min(old["camera_coverage"], new["camera_coverage"]) < 0.5:
        alerts.append("camera_estimate_uncertain")
    if new["static_seconds"] >= 1.5:
        alerts.append("low_motion_1.5s")
    if old["motion"] > 1.2 and new["motion"] < old["motion"] * 0.7:
        alerts.append("motion_loss_30pct")
        if new["static_seconds"] >= 0.85 * (b - a - 1) / fps:
            blocked.append("dynamic_to_static")
    if "generate" in methods and new["static_seconds"] >= 0.85 * (b - a - 1) / fps:
        blocked.append("missing_motion")
    for item, path in zip(source["takes"], paths):
        if item["kind"] == "video" or "generate" not in methods:
            diff = ab.source_difference(path, item, samples)
            item["sample_mae"] = diff
            if sum(v > 14 for v in diff) > len(diff) * 0.25:
                if "composite" in methods and source["scripts"]:
                    alerts.append("manual_composite_source_check")
                else:
                    blocked.append("source_not_matched")
    return {
        "id": s["id"],
        "frames": s["frames"],
        "goal": s["goal"],
        "issue": s["issue"],
        "protected": list(PROTECT),
        "exceptions": s["exceptions"],
        "source": source,
        "scale": round(scale, 3),
        "speaker_seconds": speakers,
        "before": old,
        "after": new,
        "alerts": sorted(set(alerts)),
        "blocked": sorted(set(blocked)),
        "missing": missing,
    }


def pilot_assets(row):
    # Extending an approved pilot changes the full file hash, never the selected assets.
    return {key: value for key, value in row["source"].items() if key != "candidate_sha256"}


def strict_review(root, spec, after, active):
    if not spec.get("delivery_review"):
        return None
    path = local(root, spec["delivery_review"])
    r = read(path)
    require(r["video_sha256"] == after, "Review belongs to another candidate")
    evidence = {"review": digest(path), "status": r["dialogue_status"]}
    if evidence["status"] in ("clear", "not_applicable"):
        diag = path.with_name("dialogue-review.json")
        d = read(diag)
        require(
            d["inputs"]["video"]["sha256"] == after
            and d["status"] == evidence["status"]
            and d["delivery"] is True
            and d["audio"]["status"] == "pass"
            and d["source"] == "measured",
            "No matching strict dialogue review",
        )
        for name in ("voice", "manifest"):
            ref = d["inputs"][name]
            file = local(path.parent, ref["path"])
            require(digest(file) == ref["sha256"], "Stale delivery input: " + name)
            if name == "manifest":
                tracks = read(file)
        require(
            tracks["video_sha256"] == after
            and tracks["source"] == "measured"
            and tracks["cues"] == d["cues"],
            "Wrong measured mouth evidence",
        )
        for shot in active:
            a, b = shot["frames"]
            actual = {}
            for cue in d["cues"]:
                if cue["kind"] == "visible":
                    left, right = max(a, cue["start"]), min(b, cue["end"])
                    if left < right:
                        actual.setdefault(cue["role"], set()).update(range(left, right))
            for pair in shot.get("speakers", {}).values():
                intervals(pair[1], shot["frames"])
            declared = {
                role: {i for first, stop in pair[1] for i in range(first, stop)}
                for role, pair in shot.get("speakers", {}).items()
                if pair[1]
            }
            require(
                actual == declared and (not actual or shot.get("dialogue") is True),
                "Visible speakers do not match delivery evidence for " + shot["id"],
            )
        evidence["dialogue"] = digest(diag)
    return evidence


def checks(args):
    root = args.spec.resolve().parent
    spec = read(args.spec)
    files = [local(root, spec["before"]), args.after.resolve(strict=True)]
    hashes = [digest(f) for f in files]
    require(hashes[0] == spec["before_sha256"], "Original changed")
    meta = ab.metadata(files[0])
    require(
        meta == ab.metadata(files[1]), "Format or timeline changed. Review a separate conform first"
    )
    validate(spec, meta)
    shots = spec["shots"]
    trial = needs_trial(shots)
    active = [s for s in shots if not args.pilot or s["pilot"]]
    require(active, "No pilot shots selected")
    scope = scope_key(spec)
    # Validate even an optional pilot before expensive frame comparison.
    pilot = None
    if args.pilot_report:
        pilot = digest(args.pilot_report)
        prev = approval(args.pilot_report, scope, hashes[0])
    errors, pending = [], []
    evidence = strict_review(root, spec, hashes[1], active)
    if any(s.get("dialogue") for s in active) and not meta["audio"]:
        errors.append("dialogue_without_audio")
    if meta["audio"] or any(s.get("dialogue") for s in active):
        if not evidence or evidence["status"] not in ("clear", "not_applicable"):
            pending.append("strict_delivery_review")
        if evidence and evidence["status"] == "review":
            errors.append("dialogue_review_failed")
    srt = None
    subtitles_by_shot = {}
    if spec.get("srt"):
        old, new = [local(root, p) for p in spec["srt"]]
        srt = [digest(old), digest(new)]
        tracks = [list(subtitles(t)) for t in (old, new)]
        for shot in active:
            a, b = [round(n * 1000 / meta["fps"]) for n in shot["frames"]]
            subtitles_by_shot[shot["id"]] = [
                signature([cue for cue in cues if cue[0] < b and cue[1] > a]) for cues in tracks
            ]
        sub_windows = [s["frames"] for s in active if "subtitle" in s["methods"]]
        if srt[0] != srt[1]:

            def protected_lines(path):
                return [
                    cue
                    for cue in subtitles(path)
                    if not any(
                        round(a * 1000 / meta["fps"])
                        <= cue[0]
                        < cue[1]
                        <= round(b * 1000 / meta["fps"])
                        for a, b in sub_windows
                    )
                ]

            if not sub_windows or protected_lines(old) != protected_lines(new):
                errors.append("protected_srt_changed")
    if any("subtitle" in s["methods"] for s in active) and not srt:
        pending.append("missing_srt")
    pcm_ranges = [s["frames"] for s in active if "audio" in s["methods"]]
    sound_by_shot = {}
    if not ab.protected_audio(*files, meta, pcm_ranges, active, sound_by_shot):
        errors.append("protected_audio_changed")
    x, y = map(ab.decoded, files)
    require(len(x) == len(y) == meta["frames"], "Incomplete decode")
    allowed = set()
    rows = []
    for s in active:
        a, b = s["frames"]
        if set(s["methods"]) - {"audio", "subtitle"}:
            allowed.update(range(a, b))
        row = shot_check(root, s, files, meta, spec["panel"], hashes)
        if s["issue"] not in {"sound", "subtitle"} and x[a:b] == y[a:b]:
            row["blocked"].append("unchanged_picture")
        row["picture_sha256"] = signature([v.decode() for v in y[a:b]])
        row["audio_sha256"] = sound_by_shot.get(s["id"])
        row["srt_sha256"] = subtitles_by_shot.get(s["id"])
        for issue, key in (("sound", "audio_sha256"), ("subtitle", "srt_sha256")):
            if s["issue"] == issue and (not row[key] or row[key][0] == row[key][1]):
                row["blocked"].append("unchanged_" + issue)
        rows.append(row)
    outside = [i for i, (p, q) in enumerate(zip(x, y)) if p != q and i not in allowed]
    if outside:
        errors.append("protected_picture_changed")
    if not any(p != q for p, q in zip(x, y)) and not pcm_ranges and (not srt or srt[0] == srt[1]):
        errors.append("no_decoded_change")
    if hashes[0] == hashes[1] and (not srt or srt[0] == srt[1]):
        errors.append("no_change")
    if trial and not args.pilot and not args.pilot_report:
        pending.append("approved_pilot")
    if args.pilot_report:
        require(pilot == digest(args.pilot_report), "Pilot changed during review")
        for s, row in zip(active, rows):
            if s["pilot"]:
                old = next((p for p in prev["shots"] if p["id"] == s["id"]), None)
                if (
                    not old
                    or any(
                        old[k] != row[k]
                        for k in ("picture_sha256", "audio_sha256", "srt_sha256")
                    )
                    or pilot_assets(old) != pilot_assets(row)
                ):
                    errors.append("pilot_changed:" + s["id"])
    require([digest(p) for p in files] == hashes, "Media changed during review")
    report = {
        "phase": "pilot" if args.pilot else "full",
        "scope": scope,
        "spec": digest(args.spec),
        "before": hashes[0],
        "after": hashes[1],
        "metadata": meta,
        "srt": srt,
        "delivery": evidence,
        "pilot_report": pilot,
        "blocked": errors,
        "missing": pending,
        "shots": rows,
        "changed_outside": len(outside),
        "first_outside": outside[:12],
    }
    token = signature(report)
    template = {
        "binding": token,
        "reviewer": "",
        "axes": dict.fromkeys(AXES, "pending"),
        "shots": {
            r["id"]: {
                "goal": "pending",
                "preserved": "pending",
                "sources": "pending",
                "note": "",
                "alerts": dict.fromkeys(r["alerts"], ""),
            }
            for r in rows
        },
    }
    verdict = "pending"
    if args.decisions:
        d = read(args.decisions)
        require(d["binding"] == token and text(d["reviewer"]), "Stale review or missing reviewer")
        require(
            set(d["axes"]) == set(AXES) and set(d["shots"]) == set(template["shots"]),
            "Review every dimension and shot",
        )
        values = list(d["axes"].values())
        complete = True
        for name, entry in d["shots"].items():
            values.extend(entry[k] for k in ("goal", "preserved", "sources"))
            complete &= text(entry["note"]) and all(
                text(entry["alerts"].get(k)) for k in template["shots"][name]["alerts"]
            )
        require(set(values) <= {"pass", "reject", "pending"}, "Unknown verdict")
        if "reject" in values:
            errors.append("review_rejected")
        elif complete and set(values) == {"pass"}:
            verdict = "pilot_approved" if args.pilot else "eligible"
        report["decisions"] = d
    if errors or any(r["blocked"] for r in rows):
        verdict = "blocked"
    elif pending or any(r["missing"] for r in rows):
        verdict = "pending"
    report.update(status=verdict, binding=token)
    args.out.mkdir(parents=True, exist_ok=False)
    save(args.out / "revision.json", report)
    save(args.out / "decisions.template.json", template)
    save(args.out / "sources.json", {r["id"]: r["source"] for r in rows})
    ab.player(
        args.out, files, rows, meta["fps"], meta["frames"], args.context, verdict, errors + pending
    )
    print(verdict, args.out / "revision.json")
    return {"blocked": 1, "pending": 3}.get(verdict, 0)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True)
    init = sub.add_parser("plan")
    init.add_argument("before", type=Path)
    init.add_argument("spec", type=Path)
    init.add_argument(
        "--shot", action="append", nargs=4, required=True, metavar=("ID", "FIRST", "STOP", "ISSUE")
    )
    init.set_defaults(run=plan)
    pre = sub.add_parser("preflight")
    pre.add_argument("spec", type=Path)
    pre.add_argument("--pilot-report", type=Path)
    pre.set_defaults(run=preflight)
    check = sub.add_parser("check")
    for k in ("spec", "after", "out"):
        check.add_argument(k, type=Path)
    check.add_argument("--pilot", action="store_true")
    check.add_argument("--pilot-report", type=Path)
    check.add_argument("--decisions", type=Path)
    check.add_argument("--context", type=float, default=1.5)
    check.set_defaults(run=checks)
    from revision_merge import register

    register(sub)
    args = parser.parse_args(argv)
    try:
        if args.run is checks:
            require(math.isfinite(args.context) and args.context > 0, "Add context on both sides")
            require(not args.out.exists(), "Choose a new evidence directory")
            require(not (args.pilot and args.pilot_report), "Do not chain pilots")
        return args.run(args) or 0
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        ArithmeticError,
        subprocess.CalledProcessError,
    ) as e:
        print(f"revision: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

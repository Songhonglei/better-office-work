"""Cinematic custom script for a reviewed illustrated-book edition. Offline by default."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
from concurrent.futures import ThreadPoolExecutor

# ruff: noqa: E402
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lib import illustrated_audio as audio
from lib import illustrated_camera as camera
from lib import illustrated_framing as framing
from lib.illustrated_audio import FPS, load, save, sha
from lib.narration_quality import validate_production_narration
from scripts.verify_media_sync import normalized_text


def images(book):
    if book["schema"] != "illustrated-book/v1" or not book["pages"]:
        raise ValueError("Use export_film.py on a reviewed book")
    result = {}
    for i, page in enumerate(book["pages"]):
        path = Path("book/pages") / f"{i:03d}.jpg"
        if (
            page["no"] != i
            or page["image"] != f"pages/{i:03d}.jpg"
            or sha(path) != page["sha256"]
        ):
            raise ValueError(f"Invalid or changed page {i}")
        result[i] = (path, page["sha256"])
    return result


def split_cues(text):
    """Preserve the spoken text and existing marks. Flag unbreakable lines in validate."""
    result = []
    for part in text.split("｜"):
        while len(part) > 25:
            cuts = [
                m.end()
                for m in re.finditer("[，。？！、：；]", part[:25])
                if normalized_text(part[: m.end()]) and normalized_text(part[m.end() :])
            ]
            if not cuts:
                break
            stop = min(cuts, key=lambda i: abs(i - min(20, len(part) / 2)))
            result.append(part[:stop])
            part = part[stop:]
        result.append(part)
    return "｜".join(result)


def attach_checks(book, plan, timeline=None):
    """Rebuild derived fields after reordering, splitting, or replacing shots."""
    pages = {p["no"]: p for p in book["pages"]}
    tasks = []
    for index, scene in enumerate(plan["scenes"]):
        if timeline is not None:
            timing = timeline[index]
            starts = camera.boundaries(scene["shots"], timing)
        for j, shot in enumerate(scene["shots"]):
            p = pages[shot["page"]]
            rules = p.get("review_rules", p.get("checks")) or {}
            if not isinstance(rules, dict):
                raise ValueError(f"Invalid review rules for page {p['no']}")
            shot.pop("checks", None)
            if rules:
                shot["checks"] = dict(rules)
            item = dict(scene=index + 1, shot=j + 1, page=p["no"],
                        version=p.get("version"), image_sha256=p.get("sha256"),
                        coverage="resolved" if "review_rules" in p else "legacy_local_only",
                        checks=rules, status="pending" if rules else "unverified")
            if timeline is not None:
                item.update(start_frame=timing["start"] + starts[j],
                            end_exclusive=timing["start"] + starts[j + 1])
            tasks.append(item)
    return tasks


def initial(book, narration=None, *, multi_voice=False):
    voices = {role: spec.copy() for role, spec in audio.PRESETS.items()}
    if multi_voice:
        voices["Z"].update(
            voice="qwen-audio-3.0-tts-plus-longbaixingyu",
            rate=0.97,
            pitch=1.03,
            instruction="青年男子，语气自然，像面对面说话，普通话清晰，只说台词。",
        )
    scenes = []
    for p in book["pages"]:
        no = p["no"]
        kind = "正文" if no else "片头"
        scenes.append(
            dict(
                chapter=kind,
                heading=book["title"],
                caption=p["title"] if no else "连环画改编",
                credit="" if no else book.get("author", ""),
                shots=[dict(page=no)],
                lines=[dict(role="N", text=split_cues(p.get("caption") or ""))],
            )
        )
    if narration:
        groups = {}
        for row in narration.read_text(encoding="utf-8-sig").splitlines():
            if not row.strip():
                continue
            tag, role, text = row.split(maxsplit=2)
            match = re.fullmatch(r"([0-9]+)[A-Z]?", tag)
            if not match or (not multi_voice and role not in voices):
                allowed = "speaker ID" if multi_voice else "role N/L/Z"
                raise ValueError(f"Expected page, {allowed} and spoken text: {row}")
            if role not in voices:
                # Let the editor cast named speakers before any speech request.
                voices[role] = dict(voice="", rate=1.0, pitch=1.0, instruction="")
            page = int(match[1])
            if groups and page < max(groups):
                raise ValueError(f"Out-of-order narration: {row}")
            groups.setdefault(page, []).append(dict(role=role, text=split_cues(text)))
        if len(scenes) in groups:
            scenes.append(
                dict(
                    chapter="片尾",
                    heading=book["title"],
                    caption="尾声",
                    shots=[dict(page=len(scenes) - 1)],
                )
            )
        if set(groups) != set(range(len(scenes))):
            raise ValueError(
                "Supply every page in order and optionally one closing scene"
            )
        for i, scene in enumerate(scenes):
            scene["lines"] = groups[i]
    plan = dict(
        title=book["title"],
        font="/System/Library/Fonts/Supplemental/Songti.ttc",
        voices=voices,
        score=True,
        tail=2.5,
        scenes=scenes,
    )
    if multi_voice:
        plan["multi_voice"] = True
    attach_checks(book, plan)
    return plan


def number(value, low, high):
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f"Expected number in [{low},{high}]: {value!r}")


def check_cast(plan):
    """Check all speaking roles, even before a single-scene audition."""
    enabled = plan.get("multi_voice", False)
    if type(enabled) is not bool:
        raise ValueError("multi_voice must be true or false")
    if not enabled:
        return {}
    first_scene = {}
    for i, scene in enumerate(plan["scenes"], 1):
        for line in scene["lines"]:
            first_scene.setdefault(line["role"], i)
    if not first_scene.keys() - {"N"}:
        raise ValueError("Multi-voice needs character dialogue in addition to N")
    assigned = {}
    for role, scene_no in first_scene.items():
        spec = plan["voices"].get(role, {})
        voice = spec.get("voice", "").strip()
        key = voice.removeprefix(audio.MODEL + "-").strip()
        if not key or not spec.get("instruction", "").strip():
            raise ValueError(
                f"Scene {scene_no}: set voice and instruction for role {role!r}"
            )
        if key in assigned:
            raise ValueError(
                f"Roles {assigned[key]!r} and {role!r} share voice {key!r}. "
                "Choose distinct voice IDs for multi_voice."
            )
        assigned[key] = role
    return first_scene


def validate(plan, pictures):
    first_scene = check_cast(plan)
    from lib.illustrated_panels import plate, caption

    if type(plan.get("score", True)) is not bool:
        raise ValueError("score must be true or false")
    if not plan["scenes"] or not plan["title"].strip():
        raise ValueError("Missing scenes or film title")
    number(plan.get("tail", 2.5), 0, 60)
    roles = set()
    for scene_no, scene in enumerate(plan["scenes"], 1):
        if (
            not scene["lines"]
            or not scene["shots"]
            or not scene["heading"]
            or not scene["chapter"]
            or not isinstance(scene["caption"], str)
            or any(c in scene["chapter"] for c in "\n\r\\;#=")
        ):
            raise ValueError("Each scene needs a chapter, heading, shots and lines")
        number(scene.get("before", 0.32), 0, 60)
        plate(plan, scene)
        total = 0
        for line_no, line in enumerate(scene["lines"], 1):
            spec = audio.scene_request(plan, scene, line)["input"]
            roles.add(line["role"])
            if not spec["instruction"].strip() or not spec["voice"].strip():
                raise ValueError("Choose a voice and performance direction")
            number(line.get("pause", 0.26), 0, 60)
            number(line.get("tempo", 1.18), 0.75, 1.5)
            number(spec["rate"], 0.5, 2)
            number(spec["pitch"], 0.5, 2)
            for phrase in line["text"].split("｜"):
                if not normalized_text(phrase) or "\n" in phrase or len(phrase) > 25:
                    raise ValueError(
                        f"Scene {scene_no}, line {line_no}: write short nonempty cues separated by ｜: {phrase!r}"
                    )
                caption(phrase, plan["font"])
                total += 1
        for i, shot in enumerate(scene["shots"]):
            if (
                type(shot["page"]) is not int
                or type(shot.get("motion_lock", False)) is not bool
                or type(shot.get("camera_move", False)) is not bool
                or type(shot.get("dissolve", True)) is not bool
                or shot["page"] not in pictures
                or shot.get("effect")
                not in (
                    None,
                    "lamp",
                    "sword",
                    "rain",
                )
            ):
                raise ValueError(f"Invalid shot: {shot}")
            if i == 0 and set(shot) & {"cue", "offset", "after"}:
                raise ValueError("First shot starts at scene boundary")
            if shot.get("camera_move") and (
                not i or not camera.eligible(scene["shots"][i - 1], shot)
            ):
                raise ValueError("Invalid same-page camera move")
            if "keep_in_frame" in shot:
                framing.check_box(shot["keep_in_frame"])
            if "move_seconds" in shot:
                number(shot["move_seconds"], 0.4, 6)
            pairs = [key for key in ("focus", "end_focus") if key in shot]
            if shot.get("effect") in ("lamp", "sword"):
                pairs.append("point")
            if shot.get("effect") == "sword":
                pairs.append("to")
            for key in pairs:
                x, y = shot[key]
                number(x, 0, 1)
                number(y, 0, 1)
            a, b = shot.get("zoom", [1, 1.095])
            number(a, 1, 4)
            number(b, 1, 4)
        for sound in scene.get("sounds", []):
            if sound["kind"] not in ("rain", "sword", "knock"):
                raise ValueError("Unknown sound")
        for item in scene["shots"][1:] + scene.get("sounds", []):
            if type(item["cue"]) is not int or not 1 <= item["cue"] <= total:
                raise ValueError("Local cue index out of range")
            number(item.get("offset", 0), -60, 60)
    if "N" not in roles:
        raise ValueError("Include a narrator line (role N)")
    return first_scene


def speech(plan, args):
    env = args.env_file
    if args.online and env is None:
        from dotenv import dotenv_values

        env = Path(
            os.environ.get("TOKEN_PLAN_ENV_FILE")
            or dotenv_values(ROOT / ".env", interpolate=False).get(
                "TOKEN_PLAN_ENV_FILE"
            )
            or ROOT / ".env"
        ).expanduser()
    if args.import_dir and not args.import_dir.is_dir():
        raise ValueError("Missing import directory")
    missing = set()
    differences = 0
    for i, scene in enumerate(plan["scenes"], 1):
        if args.scene and i not in args.scene:
            continue
        for j, line in enumerate(scene["lines"], 1):
            payload = audio.scene_request(plan, scene, line)
            key = audio.digest(payload)
            cache = Path("speech")
            folder = cache / key
            print(f"{i}.{j} {key}", flush=True)
            imported = args.import_dir / key if args.import_dir else None
            if (
                not folder.exists()
                and not args.online
                and not (imported and imported.exists())
            ):
                missing.add(key)
                continue
            audio.get_take(
                cache, payload, online=args.online, env=env, imported=imported
            )
            try:
                audio.timings(folder, line)
            except ValueError as error:
                print(error, file=sys.stderr)
                differences += 1
    print(f"Missing requests: {len(missing)}. Review differences: {differences}.")
    if differences:
        raise ValueError("Resolve measured speech differences before render")


def evidence(plan, takes, dest):
    def selection(role):
        voice = plan["voices"][role]
        return dict(
            provider="token_plan",
            model=audio.MODEL,
            voice=voice["voice"],
            reason=voice.get("reason", "连环画角色 " + role),
            performance_direction=voice["instruction"],
            selection_status="editor_selected",
        )

    def record(name):
        return dict(path=name, sha256=sha(dest / name))

    sample = next(t for t in takes if t["role"] == "N")
    cast = {t["role"]: selection(t["role"]) for t in takes if t["role"] != "N"}
    save(
        dest / "artifacts/production-narration.json",
        dict(
            selection=selection("N"),
            sample=sample,
            dialogue=cast,
            takes=takes,
            mix=record("mix.wav"),
            subtitles=record("film.srt"),
        ),
    )
    validate_production_narration(
        dict(
            output_path=str(dest / "film.mp4"),
            audio_path=str(dest / "mix.wav"),
            edit_decisions={"subtitles": {"source": str(dest / "film.srt")}},
        )
    )


def join(plan, timeline, clips, dest):
    lines = []
    chapters = []
    for i, (timing, path) in enumerate(zip(timeline, clips)):
        start = timing["start"]
        n = timing["frames"]
        lines.append(f"file '../../panels/{path.name}'\nduration {n / FPS:.9f}\n")
        label = plan["scenes"][i]["chapter"]
        if not chapters or chapters[-1][0] != label:
            chapters.append([label, start, start + n])
        chapters[-1][2] = start + n
    (dest / "shots.txt").write_text("".join(lines), encoding="utf8")
    meta = ";FFMETADATA1\n"
    for name, a, b in chapters:
        meta += f"[CHAPTER]\nTIMEBASE=1/{FPS}\nSTART={a}\nEND={b}\ntitle={name}\n"
    (dest / "chapters.ffmeta").write_text(meta, encoding="utf8")
    sp.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            dest / "shots.txt",
            "-i",
            dest / "mix.wav",
            "-i",
            dest / "chapters.ffmeta",
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-map_chapters",
            "2",
            "-c:v",
            "copy",
            "-video_track_timescale",
            "30000",
            "-c:a",
            "aac",
            "-b:a",
            "224k",
            "-movflags",
            "+faststart",
            dest / "film.mp4",
        ],
        check=True,
    )


def revision_dir(name):
    if not re.fullmatch("[A-Za-z0-9_-]+", name):
        raise ValueError("Use an alphanumeric revision ID")
    return Path("renders") / name


def render(book, plan, pictures, args, *, repair=None):
    from lib import illustrated_motion as motion
    from lib import illustrated_panels as panels

    dest = revision_dir(args.new_revision if repair else args.revision)
    if dest.exists():
        raise ValueError(f"Preserve existing {dest}; choose a new revision")
    for scene in plan["scenes"]:
        for line in scene["lines"]:
            payload = audio.scene_request(plan, scene, line)
            audio.timings(audio.get_take(Path("speech"), payload), line)
    dest.mkdir(parents=True)
    save(
        dest / "project.json",
        dict(title=plan["title"], pipeline_type="cinematic", narration_required=True),
    )
    save(dest / "book.json", book)
    dialogue = []
    dry, timeline, takes = audio.timeline(plan, Path("speech"), dest, dialogue=dialogue)
    automatic = not repair and getattr(args, "motion_mode", "auto") == "auto"
    changes = []
    if automatic:
        original = plan
        plan, changes = motion.prepare(plan, timeline, pictures=pictures)
        if changes:
            save(dest / "plan_before_motion.json", original)
            print(f"Applied {len(changes)} camera and framing adjustments")
    checklist = attach_checks(book, plan, timeline)
    save(dest / "plan.json", plan)
    audio.mix(dry, timeline, plan, dest)
    if repair:
        source, before, changed = repair
        for name in ("film.srt", "timeline.json", "mix.wav", "dry.wav"):
            if sha(source / name) != sha(dest / name):
                raise ValueError(f"Motion-only repair changed {name}")
        save(dest / "motion_before.json", before)
    evidence(plan, takes, dest)
    cache = Path("panels")
    cache.mkdir(exist_ok=True)
    panels.cv.setNumThreads(1)

    def run(i):
        return panels.encode(
            plan,
            plan["scenes"][i],
            timeline[i],
            pictures,
            cache,
            i == 0,
            i == len(timeline) - 1,
        )

    with ThreadPoolExecutor(max_workers=3) as pool:
        clips = list(pool.map(run, range(len(timeline))))
    join(plan, timeline, clips, dest)
    sp.run(
        [
            sys.executable,
            ROOT / "scripts/verify_media_sync.py",
            "--video",
            dest / "film.mp4",
            "--reference-audio",
            dest / "dry.wav",
            "--subtitles",
            dest / "film.srt",
            "--transcript",
            dest / "transcript.json",
            "--timing-source",
            "native-tts",
            "--output",
            dest / "sync.json",
        ],
        check=True,
    )
    sync = load(dest / "sync.json")
    if sync["automated_status"] != "pass":
        raise ValueError("Inspect sync.json")
    check = panels.verify_captions(dest / "film.mp4", timeline, plan["font"])
    report = motion.inspect_video(
        dest,
        plan,
        timeline,
        range(1, len(timeline) + 1),
        sync["inputs"]["video"]["sha256"],
        pictures=pictures,
        proof_dir=dest,
    )
    report["mode"] = "selected" if repair else ("auto" if automatic else "check")
    report["automatic_changes"] = changes
    if changes:
        report["original_plan_sha256"] = sha(dest / "plan_before_motion.json")
    if repair:
        selected = [row["scene"] for row in before["scenes"]]
        remaining = sum(
            len(row["findings"]) for row in report["scenes"] if row["scene"] in selected
        )
        report["repair"] = dict(
            source=source.name,
            selected_scenes=selected,
            changed_scenes=changed,
            selected_before=before["finding_count"],
            selected_after=remaining,
            selected_status="review" if remaining else "clear",
            audio_and_timing_unchanged=True,
            before_sha256=sha(dest / "motion_before.json"),
        )
        print(
            f"Selected scenes {selected}: {before['finding_count']} -> {remaining} findings"
        )
    save(dest / "motion.json", report)
    save(
        dest / "dialogue-template.json",
        dict(
            fps=FPS,
            video_sha256=sync["inputs"]["video"]["sha256"],
            source="pending",
            tracks={},
            visibility=[],
            cues=[
                dict(row, kind="narration" if row["role"] == "N" else "pending")
                for row in dialogue
            ],
        ),
    )
    save(dest / "visual_review.json", dict(
        dialogue_required=True, dialogue_takes=dialogue, dry_sha256=sha(dest / "dry.wav"),
        schema="illustrated-review/v1", fps=FPS, status="pending",
        panel=[panels.X, panels.Y, panels.A, panels.B],
        video_sha256=sync["inputs"]["video"]["sha256"],
        plan_sha256=sha(dest / "plan.json"), shots=checklist,
    ))
    print(
        f"Full film: {report['status']} ({report['finding_count']} findings). See {dest}/motion.json"
    )
    save(
        dest / "quality_report.json",
        dict(
            schema="illustrated-film/v1",
            passed=True,
            video_sha256=sync["inputs"]["video"]["sha256"],
            timeline_sha256=sha(dest / "timeline.json"),
            subtitles_sha256=sha(dest / "film.srt"),
            plan_sha256=sha(dest / "plan.json"),
            captions=check,
            motion=dict(
                status=report["status"],
                findings=report["finding_count"],
                sha256=sha(dest / "motion.json"),
            ),
            dialogue_review_required=True,
            dialogue_template_sha256=sha(dest / "dialogue-template.json"),
            visual_review_required=True,
            visual_review_sha256=sha(dest / "visual_review.json"),
        ),
    )
    print(
        "Dialogue pending: complete dialogue-template.json and run illustrated_review.py --delivery"
    )
    print((dest / "film.mp4").resolve())


def review_motion(args):
    from lib import illustrated_motion as motion

    source = revision_dir(args.revision)
    if args.cmd == "motion-fix" and not (args.scene or args.at):
        raise ValueError("Select scenes to repair with --at or --scene")
    # A detached edition may have no local book. Only compare pixels to
    # the original source when the working images match the snapshot.
    reference = None
    manifest = Path("book/book.json")
    if (
        manifest.exists()
        and (source / "book.json").exists()
        and load(manifest) == load(source / "book.json")
    ):
        reference = images(load(manifest))
    plan, report = motion.review_revision(
        source,
        args.scene,
        args.at,
        pictures=reference,
        proof_dir=getattr(args, "proof_dir", None),
    )
    if args.cmd == "motion-check":
        if args.proof_dir is not None:
            save(args.proof_dir / "motion.json", report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    book = load(source / "book.json")
    if book != load(Path("book/book.json")):
        raise ValueError("Working book differs from the source revision")
    pictures = images(book)
    fixed, changed = motion.repair(
        plan, report, load(source / "timeline.json")["scenes"], pictures=pictures
    )
    validate(fixed, pictures)
    render(book, fixed, pictures, args, repair=(source, report, changed))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", type=Path, required=True)
    sub = ap.add_subparsers(dest="cmd", required=True)
    init = sub.add_parser("init")
    init.add_argument("--book", type=Path, required=True)
    init.add_argument(
        "--multi-voice",
        action="store_true",
        help="Require distinct narrator and character voices. Allows named speakers in the draft.",
    )
    init.add_argument("--narration", type=Path, help="UTF-8 rows: 00A N phrase｜phrase")
    voice = sub.add_parser("speech")
    choice = voice.add_mutually_exclusive_group()
    choice.add_argument(
        "--online",
        action="store_true",
        help="Make real Token Plan TTS and ASR requests",
    )
    choice.add_argument("--import-dir", type=Path)
    voice.add_argument("--env-file", type=Path)
    voice.add_argument("--scene", type=int, action="append")
    export = sub.add_parser("render")
    export.add_argument("--revision", required=True)
    export.add_argument(
        "--motion-mode",
        choices=("auto", "check"),
        default="auto",
        help="Auto protects marked subjects and smooths same-page transitions. Check retains authored framing.",
    )
    for name, help_text in (
        (
            "motion-check",
            "Inspect an encoded revision for picture jumps and same-page ghosting",
        ),
        (
            "motion-fix",
            "Repair eligible camera and framing issues in selected scenes, offline",
        ),
    ):
        motion = sub.add_parser(name, help=help_text)
        motion.add_argument(
            "--revision", required=True, help="Existing source revision"
        )
        motion.add_argument(
            "--scene", type=int, action="append", help="1-based scene, repeatable"
        )
        motion.add_argument(
            "--at", action="append", help="Select scene by MM:SS or seconds, repeatable"
        )
        if name == "motion-check":
            motion.add_argument(
                "--proof-dir",
                type=Path,
                help="Write frame strips and report to a new directory outside the source revision",
            )
        if name == "motion-fix":
            motion.add_argument("--new-revision", required=True)
    args = ap.parse_args()
    for k, v in vars(args).items():
        if isinstance(v, Path):
            setattr(args, k, v.resolve())
    if args.cmd == "init":
        if args.work.is_relative_to(args.book):
            raise ValueError("Choose a work directory outside the book bundle")
        plan = initial(
            load(args.book / "book.json"), args.narration, multi_voice=args.multi_voice
        )
        args.work.mkdir(parents=True)
        shutil.copytree(args.book, args.work / "book")
    os.chdir(args.work)
    if args.cmd in ("motion-check", "motion-fix"):
        review_motion(args)
        return
    book = load(Path("book/book.json"))
    pictures = images(book)
    if args.cmd == "init":
        save(Path("plan.json"), plan)
        print("Adapt plan.json before speech; no network requests made.")
        return
    plan = load(Path("plan.json"))
    cast = validate(plan, pictures)
    if args.cmd == "speech":
        if not args.online:
            for role, scene_no in cast.items():
                voice_id = plan["voices"][role]["voice"]
                print(f"Cast {role}: {voice_id} (first scene: {scene_no})")
        if args.scene and not all(1 <= i <= len(plan["scenes"]) for i in args.scene):
            raise ValueError("Invalid scene selection")
        speech(plan, args)
    else:
        render(book, plan, pictures, args)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, sp.CalledProcessError) as error:
        raise SystemExit(str(error)) from error

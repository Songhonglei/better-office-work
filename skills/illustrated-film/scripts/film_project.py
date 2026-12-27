"""Offline project directory, non-destructive imports, local viewer and verification."""

import argparse
import hashlib
import html
import json
import math
import os
import re
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.parse import quote

import film_recordings
from film_recordings import AUDIO

INDEX = "剧集目录.html"
CATALOG = ".续作/项目清单.json"
SHARED = ("人物声线", "书稿", "口型", "审片记录")
TEMPLATE = Path(__file__).resolve().parents[1] / "assets/project.html"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1048576), b""):
            h.update(block)
    return h.hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def safe(root, key):
    require(
        isinstance(key, str)
        and key
        and not set(key).intersection("\\:\n\r\0")
        and all(x not in ("", ".", "..") for x in key.split("/")),
        f"Invalid path {key!r}",
    )
    p = root
    for part in key.split("/"):
        p = p / part
        require(not p.is_symlink(), f"Linked destination: {p}")
    return p


# Cleanup is opt-in. Unknown files (including custom or extensionless recordings)
# never become disposable just because they live in a cache or an old render.
VOICE_DIRS = {"takes", "speech", "录音", "原声", "干声", "人物声线", "配音", "试听"}


def cleanup_kind(path):
    if path.suffix.casefold() in AUDIO:
        return "audio"
    if VOICE_DIRS.intersection(part.casefold() for part in path.parts):
        return "recording"
    if path.name == ".DS_Store" or (
        path.parent.name == "__pycache__" and path.suffix == ".pyc"
    ):
        return "cache"
    if path.parent.name == "panels" and re.fullmatch(r"[0-9a-f]{64}\.mp4", path.name):
        return "panel"
    return "keep"


def silent_panel(path):
    stamp = path.with_suffix(".json")
    if (
        stamp.is_symlink()
        or not stamp.is_file()
        or read(stamp) != {"sha256": sha(path)}
    ):
        return False
    streams = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type",
            "-of",
            "csv=p=0",
            path,
        ],
        text=True,
    )
    return streams.strip() == "video"


def fingerprint(path):
    st = path.stat(follow_symlinks=False)
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, sha(path))


def cleanup(root, targets, *, force=(), apply=None):
    """Preview exact candidates. Applying requires the digest of the same preview."""
    require(
        root.is_dir() and not root.is_symlink(), "Expected a real project directory"
    )
    root = root.resolve()
    require(root not in (Path(root.anchor), Path.home()), "Specify a project directory")
    require(targets, "Specify relative files or directories")
    forced = set(force)
    require(forced <= set(targets), "Force requires individually targeted files")
    files = set()
    for key in targets:
        p = safe(root, key)
        if p.is_dir():
            require(key not in forced, "Cannot force a directory")
            files.update(q for q in p.rglob("*") if q.is_symlink() or q.is_file())
        else:
            require(p.is_file(), f"Missing file: {key}")
            files.add(p)

    candidates = {}
    kept = {}
    for p in sorted(files):
        key = p.relative_to(root).as_posix()
        kind = cleanup_kind(p)
        if p.is_symlink():
            kept[key] = "link"
            continue
        safe(root, key)
        if key in forced:
            require(kind == "audio", "Force only accepts named audio files")
            require(
                p.stem.casefold()
                not in {"mix", "environment", "score", "restored-voice"},
                f"Not an original dry track: {key}",
            )
            kind = "forced-dry"
        elif kind == "panel" and not silent_panel(p):
            kind = "unverified-panel"
        if kind not in {"cache", "panel", "forced-dry"}:
            kept[key] = kind
            continue
        # Never invalidate a delivery catalog, even if invoked from inside it.
        require(
            not any((a / CATALOG).exists() for a in p.parents),
            f"Managed delivery, use the production project: {key}",
        )
        candidates[key] = (kind, fingerprint(p))
    signature = hashlib.sha256(
        json.dumps(
            [str(root), sorted(targets), sorted(forced), candidates], sort_keys=True
        ).encode()
    ).hexdigest()
    for key, reason in kept.items():
        print(f"KEEP [{reason}] {key}")
    for key, (kind, info) in candidates.items():
        print(f"REMOVE [{kind}] {info[2]} bytes {key}")
    print(
        f"Protected {len(kept)}, candidates {len(candidates)}, "
        f"{sum(item[1][2] for item in candidates.values())} bytes"
    )
    if apply is None:
        print(f"Preview only. SHA256 {signature}")
    else:
        require(apply == signature, "Preview changed. Nothing removed. Preview again.")
        for key, (_, info) in candidates.items():
            path = safe(root, key)
            require(fingerprint(path) == info, f"File changed: {key}")
            path.unlink()
        print(f"Removed {len(candidates)} files")
    return signature, candidates, kept


def episode(num, name):
    require(
        type(num) is int
        and 1 <= num <= 99
        and isinstance(name, str)
        and name.strip()
        and "/" not in name,
        "Use 1..99 and a single episode name",
    )
    return f"{num:02}·{name}"


def folders(episodes):
    result = {".续作", *("00·共用资源/" + k for k in SHARED)}
    seen = set()
    for e in episodes:
        prefix = episode(e["number"], e["name"])
        require(e["number"] not in seen, "Duplicate episode number")
        seen.add(e["number"])
        result.update(prefix + "/" + x for x in ("原画", "连环画"))
    return sorted(result)


def probe(path):
    raw = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-of",
            "json",
            "-show_entries",
            "stream=codec_type:format=duration:chapter=start_time:chapter_tags=title",
            path,
        ]
    )
    meta = json.loads(raw)
    require(
        {"video", "audio"} <= {s["codec_type"] for s in meta["streams"]},
        f"Missing picture or audio: {path}",
    )
    return float(meta["format"]["duration"]), [
        dict(name=c.get("tags", {}).get("title", "章节"), time=float(c["start_time"]))
        for c in meta.get("chapters", [])
    ]


def page_data(doc, sources):
    def link(key):
        require(key in sources, f"Unlisted asset: {key}")
        return quote(key, safe="/")

    result = []
    for e in doc["episodes"]:
        link(e["video"])
        dur, chapters = probe(sources[e["video"]])

        def timed(row):
            t = row["time"]
            require(
                type(t) in (int, float) and math.isfinite(t) and 0 <= t < dur,
                f"Outside timeline: {t}",
            )
            return dict(name=row["name"], time=t)

        pages = [
            dict(
                **timed(p),
                image=link(p["image"]),
                raw=link(p["raw"]) if p.get("raw") else "",
                caption=p.get("caption", ""),
            )
            for p in e.get("pages", [])
        ]
        require(
            all(a["time"] < b["time"] for a, b in zip(pages, pages[1:])),
            "Check page order",
        )
        voices = [
            dict(
                name=r["name"],
                clip=link(r["clip"]),
                text=r.get("text", ""),
                config=link(r["config"]) if r.get("config") else "",
            )
            for r in e.get("voices", [])
        ]
        srt = e.get("subtitles")
        if srt:
            link(srt)
        result.append(
            dict(
                name=episode(e["number"], e["name"]),
                label=e.get("label", ""),
                video=link(e["video"]),
                duration=dur,
                chapters=[timed(c) for c in e.get("chapters", chapters)],
                pages=pages,
                voices=voices,
                jumps=[timed(p) for p in e.get("jumps", [])],
                links={label: link(k) for label, k in e.get("links", {}).items()},
                srt=sources[srt].read_text(encoding="utf-8-sig") if srt else "",
                subtitleName=Path(srt).name if srt else "",
            )
        )
    return result


def render(doc, src):
    data = json.dumps(page_data(doc, src), ensure_ascii=False).replace("<", r"\u003c")
    values = {"__TITLE__": html.escape(doc["title"]), "__EPISODES__": data}
    return re.sub(
        r"__TITLE__|__EPISODES__",
        lambda m: values[m.group()],
        TEMPLATE.read_text(encoding="utf-8"),
    ).encode("utf-8")


def write_new(dest, source, expected):
    if dest.exists():
        require(dest.is_file() and sha(dest) == expected, f"Conflict: {dest}")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        stage = Path(temp) / "new"
        if isinstance(source, bytes):
            stage.write_bytes(source)
        else:
            shutil.copyfile(source, stage)
        require(sha(stage) == expected, f"Source changed: {dest}")
        os.link(stage, dest)


def check_recordings(doc, paths):
    clips = [v["clip"] for e in doc["episodes"] for v in e.get("voices", [])]
    summary = film_recordings.inspect(paths, clips)
    print("Recordings:", json.dumps(summary, ensure_ascii=False))
    return summary


def organize(root, spec, apply=False, adopt=None):
    doc = read(spec)
    require(doc["title"].strip() and doc["episodes"], "Missing title or episodes")
    dirs = folders(doc["episodes"])
    catalog = safe(root, CATALOG)
    old = read(catalog) if catalog.exists() else {}
    if old:
        require(old["schema"] == "illustrated-project/1", "Unexpected catalog schema")
        require(
            {e["number"] for e in old["episodes"]}
            <= {e["number"] for e in doc["episodes"]},
            "Keep previously indexed episodes in manifest",
        )
    index = safe(root, INDEX)
    allowed = old.get("index_sha256") or adopt
    paths = {
        k: (spec.parent / src).resolve(strict=True) for k, src in doc["files"].items()
    }
    keys = set()
    hashes = {}
    conflicts = []
    for k, src in paths.items():
        dst = safe(root, k)
        require(
            k.split("/")[0] in {p.split("/")[0] for p in dirs}
            and "/" in k
            and k.casefold() != CATALOG.casefold(),
            f"Reserved path: {k}",
        )
        require(
            src.is_file() and k.casefold() not in keys, f"Invalid or duplicate: {k}"
        )
        keys.add(k.casefold())
        hashes[k] = sha(src)
        if old.get("files", {}).get(k, hashes[k]) != hashes[k]:
            conflicts.append(k)
        if dst.exists() and (not dst.is_file() or sha(dst) != hashes[k]):
            conflicts.append(k)
    require(
        set(old.get("files", {})) <= set(paths),
        "Keep previously indexed files in manifest",
    )
    for k in dirs:
        p = safe(root, k)
        require(not p.exists() or p.is_dir(), f"Expected directory: {k}")
    for key, expected in doc.get("recording_sha256", {}).items():
        require(
            hashes.get(key) == expected, f"Recording changed since collection: {key}"
        )
    data = render(doc, paths)
    check_recordings(doc, paths)
    newsha = hashlib.sha256(data).hexdigest()
    current = sha(index) if index.exists() else None
    if current and current not in (allowed, newsha):
        conflicts.append(f"{INDEX} sha256={current}")
    require(not conflicts, f"Conflicts: {conflicts}")
    record = dict(
        schema="illustrated-project/1",
        title=doc["title"],
        episodes=doc["episodes"],
        index_sha256=newsha,
        files=hashes,
    )
    print(
        f"{len(paths)} files, {len(doc['episodes'])} episodes, "
        f"{sum(not (root / k).exists() for k in paths)} new files, index change={current != newsha}"
    )
    if not apply:
        print("Preview only. No files written.")
        return
    for k in dirs:
        safe(root, k).mkdir(parents=True, exist_ok=True)
    for k, src in paths.items():
        write_new(safe(root, k), src, hashes[k])
    if current and current != newsha:
        write_new(safe(root, f".续作/目录备份/{current}.html"), index, current)
    if old and old != record:
        prev = sha(catalog)
        write_new(safe(root, f".续作/目录备份/{prev}.json"), catalog, prev)
    with tempfile.TemporaryDirectory(dir=root / ".续作") as tmp:
        ip = Path(tmp) / "index"
        cp = Path(tmp) / "catalog"
        ip.write_bytes(data)
        cp.write_text(
            json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        require(
            (sha(index) if index.exists() else None) == current
            and (read(catalog) if catalog.exists() else {}) == old,
            "Catalog changed during import",
        )
        if current != newsha:
            ip.replace(index)
        if old != record:
            cp.replace(catalog)
    verify(root)


def verify(root):
    doc = read(safe(root, CATALOG))
    require(doc["schema"] == "illustrated-project/1", "Unexpected schema")
    require(doc["title"].strip() and doc["episodes"], "Missing title or episodes")
    folders(doc["episodes"])
    require(
        INDEX not in doc["files"] and CATALOG not in doc["files"],
        "Reserved catalog entry",
    )
    bad = []
    for k, h in {**doc["files"], INDEX: doc["index_sha256"]}.items():
        p = safe(root, k)
        if not p.is_file() or sha(p) != h:
            bad.append(k)
    require(not bad, f"Missing or changed: {bad}")
    paths = {k: safe(root, k) for k in doc["files"]}
    expected = page_data(doc, paths)
    # Validate the player payload independently of the installed template version.
    page = safe(root, INDEX).read_text(encoding="utf-8")
    marker = "\nconst episodes="
    require(
        marker in page and f"<h1>{html.escape(doc['title'])}</h1>" in page,
        "Player title or episode data missing",
    )
    actual, _ = json.JSONDecoder().raw_decode(page.split(marker, 1)[1])
    require(actual == expected, "Player and episode catalog differ")
    check_recordings(doc, paths)
    print(f"Verified {len(doc['files'])} assets and {INDEX}")


def initialize(root, num, name):
    prefix = episode(num, name)
    dirs = folders([dict(number=num, name=name)])
    for path in [safe(root, k) for k in dirs]:
        path.mkdir(parents=True, exist_ok=True)
    starter = {
        f".续作/{prefix}/整理草稿.json": json.dumps(
            dict(
                title=root.name,
                episodes=[
                    dict(
                        number=num, name=name, video=f"{prefix}/{root.name}·{name}.mp4"
                    )
                ],
                files={f"{prefix}/{root.name}·{name}.mp4": "film.mp4"},
            ),
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        "00·共用资源/续作指南.md": f"# {root.name} · 续作指南\n\n## 定稿与版本\n\n## 人物、声线与口型\n\n## 原画、台本与画风\n\n## 分轨、审片和未决事项\n",
        "00·共用资源/人物声线/说明.md": "# 角色与录音\n\n按角色保存参数、原始录音和试听，标明采用句号、时间与来源。清理时保留全部原始干声、逐句录音、请求、回执和分轨，只有用户明确要求强制删除指定干声时才可例外。成片截音须注明混音与变速。\n",
    }
    for key, text in starter.items():
        dest = safe(root, key)
        if not dest.exists():
            data = text.encode()
            write_new(dest, data, hashlib.sha256(data).hexdigest())
    print(root)


def collect(revision, out, title, num, name, originals=None):
    """Build a portable draft from an existing illustrated-film render. No edits to the source."""
    prefix = episode(num, name)
    movie = revision / "film.mp4"
    duration, _ = probe(movie)
    tl = read(revision / "timeline.json")
    fps = tl["fps"]
    require(tl["scenes"], "Missing scenes")
    total = 0
    for n, scene in enumerate(tl["scenes"], 1):
        start = scene["start"]
        stop = scene["end"] if "end" in scene else start + scene["frames"]
        require(
            type(start) is int
            and type(stop) is int
            and start == total < stop
            and scene.get("frames", stop - start) == stop - start,
            f"Scene {n}: discontinuous or inconsistent frame range",
        )
        total = stop
    require(total == tl.get("frames", total), "Inconsistent frame count")
    shots = []
    if (revision / "visual_review.json").exists():
        review = read(revision / "visual_review.json")
        if review.get("video_sha256"):
            require(
                review["video_sha256"] == sha(movie), "Review is for a different render"
            )
        if review.get("dry_sha256"):
            stems = [
                revision / name
                for name in ("dry.wav", "restored-voice.wav")
                if (revision / name).is_file()
            ]
            if stems:
                require(
                    any(sha(path) == review["dry_sha256"] for path in stems),
                    "Review is for a different voice track",
                )
        shots = review.get("shots", [])
    require(
        fps > 0 and tl["scenes"] and abs(total / fps - duration) < 1.1 / fps,
        "Check render and timeline duration",
    )
    require(
        not out.exists() and not out.is_relative_to(revision),
        "Use a new directory outside the render",
    )
    row = dict(number=num, name=name, video=f"{prefix}/{title}·{name}.mp4", pages=[])
    files = {row["video"]: str(movie)}
    if (revision / "film.srt").is_file():
        row["subtitles"] = row["video"][:-4] + ".srt"
        files[row["subtitles"]] = str(revision / "film.srt")
    for asset in (
        "plan.json",
        "book.json",
        "timeline.json",
        "transcript.json",
        "sync.json",
        "visual_review.json",
        "review/review.json",
        "review/dialogue-review.json",
        "quality_report.json",
        "cutlist.json",
        "choices.json",
        "mouth-tracks.json",
        "drive.json",
        "dry.wav",
        "mix.wav",
        "score.wav",
        "environment.wav",
        "restored-voice.wav",
    ):
        if (revision / asset).is_file():
            group = (
                "00·共用资源/口型"
                if asset in ("drive.json", "mouth-tracks.json")
                else "00·共用资源/审片记录"
                if "review" in asset or asset in ("sync.json", "quality_report.json")
                else ".续作"
            )
            files[f"{group}/{prefix}/{revision.name}/{Path(asset).name}"] = str(
                revision / asset
            )
    if (revision / "takes").is_dir():
        for take in (revision / "takes").rglob("*"):
            if take.is_file() and (
                take.suffix.casefold() in AUDIO
                or take.name
                in (
                    "request.json",
                    "line.json",
                    "receipt.json",
                    "tts.json",
                    "asr.json",
                )
            ):
                safe(revision, take.relative_to(revision).as_posix())
                files[
                    f".续作/{prefix}/{revision.name}/{take.relative_to(revision)}"
                ] = str(take)
    narration = film_recordings.narration(revision)
    if narration:
        files[f".续作/{prefix}/{revision.name}/{film_recordings.INDEX}"] = str(
            narration
        )
        seen = set()
        row["voices"] = []
        for entry in read(narration)["takes"]:
            role = entry["role"]
            raw, config = entry["audio"], entry["request"]
            require(
                raw.startswith("takes/") and config.startswith("takes/"),
                "External take",
            )
            require(
                Path(raw).suffix.casefold() in AUDIO and Path(config).suffix == ".json",
                "Unexpected take format",
            )
            for key in (raw, config):
                require(safe(revision, key).is_file(), f"Missing take: {key}")
                files[f".续作/{prefix}/{revision.name}/{key}"] = str(revision / key)
            params = read(revision / config)["input"]
            identity = (role, params["voice"])
            if identity in seen:
                continue
            seen.add(identity)
            label = "旁白" if role == "N" else role
            rel = (
                f"00·共用资源/人物声线/{prefix}/{revision.name}/{len(seen):02}·{label}"
            )
            require("/" not in label, "Invalid speaker name")
            clip = rel + "/原声" + Path(raw).suffix
            conf = rel + "/参数.json"
            safe(out, clip)
            files[clip] = str(revision / raw)
            files[conf] = str(revision / config)
            row["voices"].append(
                dict(name=label, clip=clip, config=conf, text=params["text"])
            )
    sources = {k: Path(p) for k, p in files.items()}
    pins = {
        k: sha(p)
        for k, p in sources.items()
        if Path(k).suffix.casefold() in AUDIO
        or "takes" in Path(k).parts
        or Path(k).name in ("production-narration.json", "plan.json")
    }
    recording_review = check_recordings({"episodes": [row]}, sources)
    book = (
        read(revision / "book.json").get("pages", [])
        if (revision / "book.json").exists()
        else []
    )
    names = {x.get("no", i): x for i, x in enumerate(book)}
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp)
        for i, s in enumerate(tl["scenes"]):
            a = s["start"]
            b = s["end"] if "end" in s else a + s["frames"]
            require(0 <= a < b <= total, "Invalid page boundary")
            frame = (a + b - 1) // 2
            targets = [
                r["page"]
                for r in shots
                if "page" in r
                and r.get("start_frame", total) <= frame < r.get("end_exclusive", 0)
            ]
            require(len(targets) <= 1, "Ambiguous shot at scene midpoint")
            page = targets[0] if targets else s.get("page", i)
            p = names.get(page, {})
            label = p.get("title") or f"第{i + 1}场"
            if "/" in label or ":" in label or len(label) > 48:
                label = f"第{i + 1}场"
            stem = f"{i:02}·{label}"
            dst = f"{prefix}/连环画/{stem}.png"
            file = safe(stage, dst)
            file.parent.mkdir(exist_ok=True, parents=True)
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-nostdin",
                    "-ss",
                    f"{frame / fps:.8f}",
                    "-i",
                    movie,
                    "-frames:v",
                    "1",
                    "-threads",
                    "1",
                    file,
                ],
                check=True,
            )
            require(file.is_file(), f"No frame for {i}")
            files[dst] = dst
            item = dict(
                name=label,
                time=a / fps,
                image=dst,
                frame=frame,
                caption=p.get("caption", ""),
            )
            if originals:
                require(type(page) is int and page >= 0, "Expected numeric page ID")
                matches = [
                    q
                    for q in originals.glob(f"{page:03}.*")
                    if q.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")
                ]
                require(
                    len(matches) == 1, f"Supply one approved original for page {page}"
                )
                orig = matches[0]
                item["raw"] = f"{prefix}/原画/{stem}{orig.suffix}"
                files[item["raw"]] = str(orig)
            row["pages"].append(item)
        (stage / "整理草稿.json").write_text(
            json.dumps(
                dict(
                    title=title,
                    episodes=[row],
                    files=files,
                    recording_sha256=pins,
                    recording_review=recording_review,
                ),
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        stage.rename(out)
    print(out / "整理草稿.json")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    for name in ("init", "organize", "verify", "collect"):
        s = sub.add_parser(name)
        s.add_argument("root", type=Path)
        if name == "collect":
            s.add_argument("--revision", type=Path, required=True)
            s.add_argument("--title", required=True)
            s.add_argument("--originals", type=Path)
        if name in ("init", "collect"):
            s.add_argument("--number", type=int, default=1)
            s.add_argument("--name", required=True)
        if name == "organize":
            s.add_argument("--manifest", type=Path, required=True)
            s.add_argument("--apply", action="store_true")
            s.add_argument("--adopt-index-sha256")
    clean = sub.add_parser(
        "cleanup", allow_abbrev=False, help="保护原始干声，预览可清理的缓存"
    )
    clean.add_argument("root", type=Path)
    clean.add_argument("targets", nargs="+", help="工程内相对路径")
    clean.add_argument(
        "--force-dry-audio",
        action="append",
        default=[],
        metavar="FILE",
        help="仅限用户明确强制清理、且在目标中逐一列出的干声文件",
    )
    clean.add_argument(
        "--apply", metavar="PREVIEW_SHA256", help="执行与预览摘要一致的清理"
    )
    retire = sub.add_parser(
        "retire-previews",
        allow_abbrev=False,
        help="Preview or trash explicitly pinned expired renders",
    )
    retire.add_argument("root", type=Path)
    retire.add_argument("--manifest", type=Path, required=True)
    retire.add_argument("--apply", metavar="PREVIEW_SHA256")
    args = cli.parse_args()
    try:
        root = args.root.expanduser().resolve()
        if args.command == "cleanup":
            cleanup(
                args.root.expanduser(),
                args.targets,
                force=args.force_dry_audio,
                apply=args.apply,
            )
        elif args.command == "retire-previews":
            from film_retire import retire as retire_previews

            retire_previews(args.root.expanduser(), args.manifest.resolve(), args.apply)
        elif args.command == "init":
            initialize(root, args.number, args.name)
        elif args.command == "collect":
            collect(
                args.revision.resolve(),
                root,
                args.title,
                args.number,
                args.name,
                args.originals.resolve() if args.originals else None,
            )
        elif args.command == "organize":
            organize(root, args.manifest.resolve(), args.apply, args.adopt_index_sha256)
        else:
            verify(root)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        IndexError,
        ArithmeticError,
        subprocess.CalledProcessError,
    ) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()

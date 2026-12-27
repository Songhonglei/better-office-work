"""Continuity sheets, timing audit, frame inspection and protected-layer checks."""

import argparse
import csv
import json
import math
from pathlib import Path
import subprocess
import sys

import film_layers as layers
from film_timing import Timing, read, require


def sheet(out, name, header, rows):
    fields = header.split()
    with (out / (name + ".csv")).open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(fields)
        for row in rows:
            safe = [
                "'" + v
                if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@"))
                else v
                for v in row
            ]
            writer.writerow(safe + [""] * (len(fields) - len(safe)))


def templates(out, roles, shots):
    sheet(
        out,
        "character",
        "角色 正面 侧面 低头 头肩比与体型 脸型与发际线 发梢参照 胡须边界 衣物层次 允许变化 禁止变化 采用声线 样音及请求摘要 确认人及日期",
        [[role] for role in dict.fromkeys(roles) if role != "N"],
    )
    sheet(
        out,
        "handoff",
        "全片镜序 场 原画页 起帧 止帧不含 建议抽帧 前镜末状态 本镜首状态 动作原因 重心与支点 关节及遮挡 衣物道具 视线与光向 末帧目标 下镜依据 实看结论 采用文件",
        shots,
    )
    sheet(
        out,
        "revision",
        "镜序 层 原版本及摘要 修改原因 新版及摘要 决定 保留层 回退目标 需重测项 证据 确认人及日期",
        [],
    )


def prepare(args):
    plan = read(args.plan)
    rows, roles = [], []
    for i, scene in enumerate(plan["scenes"], 1):
        roles.extend(line["role"] for line in scene["lines"])
        for shot in scene["shots"]:
            rows.append([len(rows) + 1, i, shot["page"]])
    require(rows, "No shots")
    args.out.mkdir(parents=True, exist_ok=False)
    templates(args.out, roles, rows)
    print(
        f"{len(rows)} planned shots. Add silent characters and reference files manually."
    )


def samples(shot, total):
    first, last = shot.first, shot.stop - 1
    numbers = [first - 1, last + 1] + [
        round(first + (last - first) * i / 5) for i in range(6)
    ]
    return ",".join(str(i) for i in sorted(set(numbers)) if 0 <= i < total)


def review_sheets(t, out, windows, clips):
    templates(
        out,
        (r.role for r in t.takes),
        (
            [i, s.scene, s.page, s.first, s.stop, samples(s, t.frames)]
            for i, s in enumerate(t.shots, 1)
        ),
    )
    rows = []
    for j, v in enumerate(t.takes, 1):
        for i, s in enumerate(t.shots, 1):
            if v.scene != s.scene:
                continue
            a = max(s.first, math.floor(v.start * t.fps + 1e-7))
            b = min(s.stop, math.ceil(v.end * t.fps - 1e-7))
            if a < b:
                task = (
                    "核对字卡与余音"
                    if v.source == "card-only"
                    else ("查误跟读" if v.role == "N" else "核对发声人和听者")
                )
                rows.append([i, j, a, b, v.role, v.text, v.source, task])
    sheet(
        out,
        "lip",
        "镜序 录音序 起帧 止帧不含 角色 整句 范围来源 任务 可见区间与遮挡 轨迹及证据 闭圆唇与收口 听者反应 原速 半速 结论",
        rows,
    )
    sheet(
        out,
        "voice",
        "录音序 场 角色 整句 开始秒 结束秒 来源 原音 处理后 情绪语速与尾音 字幕 试听结论",
        (
            [i, v.scene, v.role, v.text, round(v.start, 7), round(v.end, 7), v.source]
            for i, v in enumerate(t.takes, 1)
        ),
    )
    occupied = {n: actor for n, actor, *_ in clips}
    sheet(
        out,
        "windows",
        "镜序 前句序 最早采样 最晚结束采样不含 开始秒 结束秒 本镜已排角色 试听结论",
        (
            [
                n,
                j,
                a,
                b,
                round(a / t.rate, 7),
                round(b / t.rate, 7),
                occupied.get(n, ""),
            ]
            for n, j, a, b in windows
        ),
    )
    return len(rows)


def check(args):
    require(not args.out.exists(), "Choose a new output directory")
    require(
        bool(args.bed) == bool(args.curve) and (not args.bed or args.events),
        "Preview needs --events, --bed and an explicit --curve together",
    )
    t = Timing(args.root, args.rate, args.manifest, args.base)
    voice = dict(file=None, source="missing", sha256=None)
    for name, path in (
        ("film.mp4", args.media),
        ("film.srt", args.srt),
        ("dry.wav", args.dry),
    ):
        if path is None and (args.root / name).is_file():
            path = args.root / name
        if path is None:
            t.pending.append("Missing " + name)
        elif name == "film.mp4":
            layers.verify_media(t, path)
        else:
            t.verify_file(name, path)
            if name == "dry.wav":
                _, count = layers.audio_info(path, t.rate)
                require(
                    count == round(t.frames * t.rate / t.fps), "Dry length mismatch"
                )
                actual = path.resolve(strict=True).name
                restored = "restored-voice.wav" in {path.name.casefold(), actual.casefold()}
                source = args.dry_source or ("restored" if restored else "unknown")
                require(not restored or source == "restored", "Restored voice cannot be relabelled")
                voice = dict(file=actual, source=source, sha256=t.hashes[name],
                             basis="declared" if args.dry_source else "filename" if restored else "unspecified")
                if source == "restored":
                    t.pending.append("Recovered voice for timing only. Original recording unavailable for this track.")
                elif source == "unknown":
                    t.pending.append("Voice provenance unverified. Do not treat this as an original recording.")
                args.dry = path
    require(not args.dry_source or args.dry, "--dry-source requires an available audio track")
    if not t.expected.get("film.mp4") and not args.manifest:
        t.pending.append("No original video hash binding. Verify source manually.")
    windows = list(t.windows(args.guard))
    clips = layers.events(t, args.events, windows, args.dry) if args.events else []
    args.out.mkdir(parents=True, exist_ok=False)
    if args.bed:
        layers.preview(t, clips, args.bed, args.curve, args.out)
    lip_rows = review_sheets(t, args.out, windows, clips)
    info = dict(
        format="revision" if t.native else "archive",
        fps=t.fps,
        frames=t.frames,
        shots=len(t.shots),
        takes=sum(x.source != "card-only" for x in t.takes),
        cues=len(t.cues),
        lip_rows=lip_rows,
        windows=len(windows),
        rate=t.rate,
        guard_s=args.guard,
        events=len(clips) if args.events else None,
        curve=args.curve,
        voice=voice,
        timing="checked",
        human_review="pending",
        limitations=t.pending,
    )
    (args.out / "audit.json").write_text(
        json.dumps(dict(info, sha256=t.hashes), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(info, ensure_ascii=False))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "revision":
        import revision_quality
        return revision_quality.main(argv[1:])
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(required=True)
    p = sub.add_parser(
        "prepare", help="Seed character, shot and revision sheets before production"
    )
    p.add_argument("plan", type=Path)
    p.add_argument("out", type=Path)
    p.set_defaults(run=prepare)
    p = sub.add_parser(
        "check", help="Validate a render or archive and write review sheets"
    )
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    for k in ("media", "srt", "dry", "events", "bed", "manifest", "base"):
        p.add_argument("--" + k, type=Path)
    p.add_argument("--dry-source", choices=("original", "processed", "restored", "unknown"),
                   help="Origin of the supplied track. Unspecified tracks are unverified.")
    p.add_argument("--guard", type=float, default=0.1, help="Speech margin in seconds")
    p.add_argument("--rate", type=int, default=48000, help="Editing sample rate")
    p.add_argument(
        "--curve", choices=("linear", "tanh"), help="Known mixing curve of the bed"
    )
    p.set_defaults(run=check)
    p = sub.add_parser("frames", help="Contact sheet in zero-based display order")
    p.add_argument("movie", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument(
        "--frames", required=True, help="Comma-separated increasing frame numbers"
    )
    p.add_argument("--crop", help="width:height:x:y")
    p.add_argument("--width", type=int, default=380, help="Tile width 64..1280 px (default 380)")
    p.add_argument("--cols", type=int, default=3, help="Columns 1..10 (default 3)")
    p.set_defaults(run=layers.frames)
    p = sub.add_parser(
        "compare", help="Check protected compressed streams, packet timing and SRT"
    )
    p.add_argument("before", type=Path)
    p.add_argument("after", type=Path)
    p.add_argument("--old-srt", type=Path)
    p.add_argument("--new-srt", type=Path)
    p.add_argument(
        "--keep", nargs="+", choices=("video", "audio", "srt"), required=True
    )
    p.set_defaults(run=layers.compare)
    sub.add_parser("revision", help="Plan or check A/B revisions and generation sources")
    args = cli.parse_args(argv)
    try:
        return args.run(args) or 0
    except (
        OSError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        ArithmeticError,
        subprocess.CalledProcessError,
    ) as e:
        print(f"continuity: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

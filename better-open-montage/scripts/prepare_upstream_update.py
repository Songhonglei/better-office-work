#!/usr/bin/env python3
"""Prepare an offline, media-filtered upstream patch; never apply or push it.

Dependencies: Python 3.10+ standard library and Git. Fetch the official upstream
checkout separately; metadata paths resolve from this script, not the shell cwd.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess


def git(checkout: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(checkout), *args], stderr=subprocess.PIPE)


def prepare(checkout: Path, metadata: dict, target_ref: str) -> tuple[bytes, dict]:
    origin = git(checkout, "remote", "get-url", "origin").decode().strip()
    if origin.rstrip("/").removesuffix(".git") not in {
        "https://github.com/OpenMontageInc/OpenMontage",
        "git@github.com:OpenMontageInc/OpenMontage",
    }:
        raise ValueError("Source checkout must identify the official OpenMontage origin")
    base = git(checkout, "rev-parse", "--verify", "--end-of-options",
               metadata["imported_commit"] + "^{commit}").decode().strip()
    target = git(checkout, "rev-parse", "--verify", "--end-of-options",
                 target_ref + "^{commit}").decode().strip()
    extensions = metadata["excluded_video_extensions"]
    if not extensions or any(not ext.startswith(".") or not ext[1:].isalnum() for ext in extensions):
        raise ValueError("Invalid video extension filter")
    paths = [".", *(f":(exclude,icase,glob)**/*{ext}" for ext in extensions)]
    patch = git(checkout, "diff", "--binary", "--full-index", "--no-ext-diff",
                "--no-renames", base, target, "--", *paths)
    changed = git(checkout, "diff", "--name-only", "-z", base, target, "--", *paths)
    included = [p.decode() for p in changed.split(b"\0") if p]
    excluded = []
    for item in git(checkout, "ls-tree", "-r", "-l", "-z", target).split(b"\0"):
        if not item:
            continue
        fields, name = item.split(b"\t", 1)
        path = name.decode()
        if Path(path).suffix.lower() in extensions:
            mode, kind, sha, size = fields.decode().split()
            excluded.append({"path": path, "upstream_blob": sha, "bytes": int(size)})
    return patch, {"upstream_repository": metadata["upstream_repository"],
                   "base_commit": base, "target_commit": target,
                   "included_changed_paths": included, "excluded_videos": excluded,
                   "patch_bytes": len(patch), "applied": False,
                   "note": "Apply with git apply --3way --directory=better-open-montage, resolve conflicts, verify, then record target_commit in UPSTREAM.json."}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream-checkout", type=Path, required=True)
    parser.add_argument("--target-ref", default="origin/main")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    metadata_path = Path(__file__).resolve().parents[1] / "UPSTREAM.json"
    receipt = args.output.with_suffix(args.output.suffix + ".json")
    if args.output.exists() or receipt.exists():
        parser.error("Output already exists; inspect it or choose a new output path")
    try:
        root = Path(git(args.upstream_checkout, "rev-parse", "--show-toplevel").decode().strip())
        if args.output.resolve().is_relative_to(root) or receipt.resolve().is_relative_to(root):
            raise ValueError("Write patches outside the upstream checkout")
        patch, result = prepare(root, json.loads(metadata_path.read_text()), args.target_ref)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(patch)
        receipt.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Unable to prepare update: {exc}\n")
    print(json.dumps({"patch": str(args.output.resolve()), "receipt": str(receipt.resolve()),
                      "included_changed_paths": len(result["included_changed_paths"]),
                      "excluded_videos": len(result["excluded_videos"]), "applied": False}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

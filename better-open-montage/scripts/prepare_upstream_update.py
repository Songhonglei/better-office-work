#!/usr/bin/env python3
"""Prepare an offline, media-filtered upstream patch; never apply or push it.

Dependencies: Python 3.10+ standard library and Git. Fetch the official upstream
checkout separately; metadata paths resolve from this script, not the shell cwd.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
from pathlib import Path
import subprocess


def git(checkout: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(checkout), *args], stderr=subprocess.PIPE)


def excluded_resource(path: str, metadata: dict) -> bool:
    return (".cache" in Path(path.lower()).parts
            or Path(path).suffix.lower() in metadata["excluded_video_extensions"]
            or any(fnmatch.fnmatchcase(path.lower(), pattern.lower())
                   for pattern in metadata.get("excluded_path_globs", [])))


def reference_redirect_content(alias: str, canonical: str) -> bytes:
    """Small compatible entry; the full guide lives only at the canonical path."""
    for value in (alias, canonical):
        path = Path(value)
        if (path.is_absolute() or ".." in path.parts or path.suffix != ".md"
                or not value.startswith(".agents/skills/")):
            raise ValueError("Reference redirects must stay inside the shared Markdown skill tree")
    if alias == canonical:
        raise ValueError("Reference redirect cannot target itself")
    target = Path(os.path.relpath(canonical, Path(alias).parent)).as_posix()
    return ("# 共享参考文档\n\n"
            f"本指南统一维护在[公共版本]({target})。\n"
            "使用该能力时请读取公共版本；此文件仅保留原引用入口，不保存第二份正文。\n").encode("utf-8")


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
    paths.append(":(exclude,icase,glob)**/.cache/**")
    paths.extend(f":(exclude,icase,glob){pattern}" for pattern in metadata.get("excluded_path_globs", []))
    paths.extend(f":(exclude,literal){path}" for path in metadata.get("local_owned_paths", []))
    for alias in metadata.get("skill_links", {}):
        paths.extend((f":(exclude,literal){alias}", f":(exclude,glob){alias}/**"))
    paths.extend(f":(exclude,literal){alias}" for alias in metadata.get("reference_redirects", {}))
    patch = git(checkout, "diff", "--binary", "--full-index", "--no-ext-diff",
                "--no-renames", base, target, "--", *paths)
    changed = git(checkout, "diff", "--name-only", "-z", base, target, "--", *paths)
    included = [p.decode() for p in changed.split(b"\0") if p]
    excluded, excluded_resources = [], []
    for item in git(checkout, "ls-tree", "-r", "-l", "-z", target).split(b"\0"):
        if not item:
            continue
        fields, name = item.split(b"\t", 1)
        path = name.decode()
        if excluded_resource(path, metadata):
            mode, kind, sha, size = fields.decode().split()
            entry = {"path": path, "upstream_blob": sha, "bytes": int(size)}
            excluded_resources.append(entry)
            if Path(path).suffix.lower() in extensions:
                excluded.append(entry)
    return patch, {"upstream_repository": metadata["upstream_repository"],
                   "base_commit": base, "target_commit": target,
                   "included_changed_paths": included, "excluded_videos": excluded,
                   "excluded_resources": excluded_resources,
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
                      "excluded_videos": len(result["excluded_videos"]),
                      "excluded_resources": len(result["excluded_resources"]), "applied": False}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

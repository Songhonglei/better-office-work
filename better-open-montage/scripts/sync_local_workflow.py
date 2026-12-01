#!/usr/bin/env python3
"""Export the corrected local workflow to this directory, excluding runtime data.

Python 3.10+ standard library and Git only. Preview by default; --apply copies
source and removes stale tracked files. Never commits, pushes or changes source.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess

try:
    from .prepare_upstream_update import excluded_resource
except ImportError:
    from prepare_upstream_update import excluded_resource


def export(source: Path, destination: Path, apply: bool = False) -> dict:
    source, destination = source.resolve(), destination.resolve()
    if source == destination or source.is_relative_to(destination) or destination.is_relative_to(source):
        raise ValueError("Source and destination must be separate checkouts")
    metadata = json.loads((source / "UPSTREAM.json").read_text())
    if metadata.get("workflow_role") != "local-corrected-workflow":
        raise ValueError("Source must be the corrected local workflow, not an unmodified upstream clone")
    git = lambda root, *args: subprocess.check_output(["git", "-C", str(root), *args], stderr=subprocess.PIPE)
    if Path(git(source, "rev-parse", "--show-toplevel").decode().strip()).resolve() != source:
        raise ValueError("Source must be a Git checkout root")
    public = git(source, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
    selected = set()
    for raw in public.split(b"\0"):
        if not raw:
            continue
        name = raw.decode()
        path = Path(name)
        if (excluded_resource(name, metadata) or path.name.startswith(".env") and path.name != ".env.example"
                or any(part in {".git", ".venv", ".runtime", "node_modules", "projects", "__pycache__"} for part in path.parts)):
            continue
        candidate = source / path
        if candidate.is_symlink():
            raise ValueError(f"Inspect symlink before exporting: {name}")
        if candidate.is_file():
            selected.add(name)
    repo = Path(git(destination, "rev-parse", "--show-toplevel").decode().strip()).resolve()
    prefix = destination.relative_to(repo)
    if str(prefix) != metadata["prefix"]:
        raise ValueError("Destination must be the configured workflow subdirectory, never the repository root")
    tracked = git(repo, "ls-files", "-z", "--", str(prefix))
    existing = {str(Path(p.decode()).relative_to(prefix)) for p in tracked.split(b"\0") if p}
    copies = [p for p in sorted(selected) if not (destination / p).is_file()
              or (source / p).read_bytes() != (destination / p).read_bytes()]
    removals = sorted(existing - selected)
    if apply:
        # Protect unrelated edits made directly in the destination checkout.
        dirty = git(repo, "diff", "HEAD", "--name-only", "--", str(prefix)).strip()
        if dirty:
            raise ValueError("Destination has tracked changes; preserve them before applying local sync")
        for name in copies:
            target = destination / name
            if target.is_symlink():
                raise ValueError(f"Inspect destination symlink before exporting: {name}")
            if target.exists() and name not in existing:
                raise ValueError(f"Untracked destination file would be overwritten: {name}")
        for name in copies:
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / name, target)
        for name in removals:
            target = destination / name
            if target.is_file():
                target.unlink()
    return {"apply": apply, "selected_files": len(selected),
            "selected_bytes": sum((source / p).stat().st_size for p in selected),
            "copy": copies, "remove": removals, "committed": False, "pushed": False}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--destination", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        result = export(args.source, args.destination, args.apply)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Cannot sync local workflow: {exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

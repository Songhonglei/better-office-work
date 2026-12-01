#!/usr/bin/env python3
"""Export the corrected local workflow to this directory, excluding runtime data.

Python 3.10+ standard library and Git only. Preview by default; --apply copies
source and removes stale tracked files. Never commits, pushes or changes source.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess

try:
    from .prepare_upstream_update import excluded_resource, reference_redirect_content
except ImportError:
    from prepare_upstream_update import excluded_resource, reference_redirect_content


def export(source: Path, destination: Path, apply: bool = False) -> dict:
    source, destination = source.resolve(), destination.resolve()
    if source == destination or source.is_relative_to(destination) or destination.is_relative_to(source):
        raise ValueError("Source and destination must be separate checkouts")
    metadata = json.loads((source / "UPSTREAM.json").read_text())
    if metadata.get("workflow_role") != "local-corrected-workflow":
        raise ValueError("Source must be the corrected local workflow, not an unmodified upstream clone")
    links = metadata.get("skill_links", {})
    redirects = metadata.get("reference_redirects", {})
    redirect_contents = {name: reference_redirect_content(name, target) for name, target in redirects.items()}
    for name, target in links.items():
        # Compatibility aliases are restricted to the shared, in-repo skill tree.
        if name != ".claude/skills" or target != "../.agents/skills":
            raise ValueError("Unsupported skill alias; only the shared in-repo skill directory is allowed")
        if not (source / ".agents/skills").is_dir() or (source / ".agents/skills").is_symlink():
            raise ValueError("Canonical skills must be a real directory in the source checkout")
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
        if any(name == link or name.startswith(link + "/") for link in links):
            continue  # Materialize the declared alias, never expand old copies.
        if name in redirects:
            continue  # Generate reference entries instead of copying old bodies.
        if (excluded_resource(name, metadata) or path.name.startswith(".env") and path.name != ".env.example"
                or any(part in {".git", ".venv", ".runtime", "node_modules", "projects", "__pycache__"} for part in path.parts)):
            continue
        candidate = source / path
        if candidate.is_symlink():
            raise ValueError(f"Inspect symlink before exporting: {name}")
        if candidate.is_file():
            selected.add(name)
    if any(target not in selected for target in redirects.values()):
        raise ValueError("Every reference redirect must target a retained canonical document")
    repo = Path(git(destination, "rev-parse", "--show-toplevel").decode().strip()).resolve()
    prefix = destination.relative_to(repo)
    if str(prefix) != metadata["prefix"]:
        raise ValueError("Destination must be the configured workflow subdirectory, never the repository root")
    tracked = git(repo, "ls-files", "-z", "--", str(prefix))
    existing = {str(Path(p.decode()).relative_to(prefix)) for p in tracked.split(b"\0") if p}
    copies = [p for p in sorted(selected) if not (destination / p).is_file()
              or (source / p).read_bytes() != (destination / p).read_bytes()]
    removals = sorted(existing - selected - set(links) - set(redirects))
    link_changes = [name for name, target in links.items()
                    if not (destination / name).is_symlink() or os.readlink(destination / name) != target]
    redirect_changes = [name for name, content in redirect_contents.items()
                        if not (destination / name).is_file() or (destination / name).read_bytes() != content]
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
        for name in redirect_changes:
            target = destination / name
            if target.is_symlink() or target.exists() and name not in existing:
                raise ValueError(f"Untracked or linked reference entry would be overwritten: {name}")
        for name in link_changes:
            target = destination / name
            if target.is_symlink():
                if name not in existing:
                    raise ValueError(f"Untracked destination link would be overwritten: {name}")
            elif target.is_dir():
                for item in target.rglob("*"):
                    if item.is_symlink() or item.is_file():
                        relative = item.relative_to(destination).as_posix()
                        if relative not in existing:
                            raise ValueError(f"Untracked skill content would be removed: {relative}")
            elif target.exists():
                raise ValueError(f"Expected a skill directory or declared alias: {name}")
        for name in copies:
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / name, target)
        for name in redirect_changes:
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(redirect_contents[name])
        for name in removals:
            target = destination / name
            if target.is_file() or target.is_symlink():
                target.unlink()
        for name in link_changes:
            target = destination / name
            if target.is_symlink():
                target.unlink()
            elif target.is_dir():
                for directory in sorted(target.rglob("*"), key=lambda p: len(p.parts), reverse=True):
                    if directory.is_dir() and not directory.is_symlink():
                        directory.rmdir()
                target.rmdir()  # Nonempty/racing directories fail instead of being recursively deleted.
            target.parent.mkdir(parents=True, exist_ok=True)
            target.symlink_to(links[name], target_is_directory=True)
        for name in links:
            if not (destination / name).is_dir():
                raise ValueError(f"Skill alias has no canonical target in exported source: {name}")
    return {"apply": apply, "selected_files": len(selected) + len(links) + len(redirects),
            "selected_bytes": sum((source / p).stat().st_size for p in selected) + sum(len(t.encode()) for t in links.values()) + sum(map(len, redirect_contents.values())),
            "copy": copies, "remove": removals, "skill_links": link_changes,
            "reference_redirects": redirect_changes,
            "committed": False, "pushed": False}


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

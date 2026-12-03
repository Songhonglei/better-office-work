#!/usr/bin/env python3
"""Copy the reusable runtime into a new empty project folder."""
import argparse
import json
import pathlib
import re
import shutil
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def project_slug(name):
    """Derive a filesystem-safe story slug from the project folder name."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug if re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", slug) else "book"


def scaffold_story(dest):
    """Create a ready-to-edit story whose slug already matches its filename."""
    slug = project_slug(dest.name)
    path = dest / "stories" / f"{slug}.json"
    if path.exists():
        return slug
    story = json.loads((ROOT / "stories" / "_template.json").read_text(encoding="utf-8"))
    story.update(slug=slug, title=dest.name)
    path.write_text(json.dumps(story, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return slug


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=pathlib.Path)
    args = p.parse_args()
    dest = args.directory.resolve()
    if dest.is_relative_to(ROOT):
        p.error("Choose a project directory outside the source directory")
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        p.error("Choose a new or empty project directory")
    dest.mkdir(parents=True, exist_ok=True)
    for folder in ("pipeline", "templates", "styles", "references", "workflows"):
        shutil.copytree(ROOT / folder, dest / folder, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (dest / "stories").mkdir()
    for template in (ROOT / "stories").glob("_*.json"):
        shutil.copy2(template, dest / "stories" / template.name)
    for name in ("serve.sh", "requirements.txt", ".gitignore"):
        shutil.copy2(ROOT / name, dest / name)
    (dest / "assets" / "images").mkdir(parents=True)
    slug = scaffold_story(dest)
    print(f"起始分镜：stories/{slug}.json（slug 已对齐文件名）", file=sys.stderr)
    print(dest)


if __name__ == "__main__":
    main()

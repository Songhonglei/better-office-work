"""Retire explicitly listed rendered trials using the macOS Trash."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

from film_project import CATALOG, fingerprint, read, require, safe

# Deliberately limited to project-local preview or scratch areas. Raw generation,
# originals, recorded voices and delivered versions are not retirement targets.
AREAS = {"preview", "previews", "scratch", "trials", "试片"}
PROTECTED = {
    "archive",
    "delivery",
    "assets",
    "artifacts",
    "originals",
    "refs",
    "takes",
    "speech",
    "audio",
    "recordings",
    "voices",
    "dry",
    "evidence",
    "原画",
    "原声",
    "干声",
    "录音",
    "配音",
    "试听",
    ".续作",
}


def media_types(path):
    result = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type:stream_disposition=attached_pic",
            "-of",
            "json",
            path,
        ]
    )
    data = json.loads(result)["streams"]
    require(
        not any(s.get("disposition", {}).get("attached_pic") for s in data),
        f"Attached cover is not a video take: {path}",
    )
    return sorted(row["codec_type"] for row in data)


def idle(path):
    # Open readers, including the playback window, are allowed. An active writer
    # or an updater still owns the file and the current plan is no longer usable.
    result = subprocess.run(
        ["lsof", "-nP", "-F", "a", str(path)], capture_output=True, text=True, check=False
    )
    require(
        result.returncode in (0, 1) and not result.stderr.strip(),
        f"Unable to check open writers: {path}",
    )
    require(
        not {"aw", "au"}.intersection(result.stdout.splitlines()),
        f"File is open for writing: {path}",
    )


def pinned(root, item):
    path = safe(root, item["path"])
    require(path.is_file(), f"Expected an existing regular file: {path}")
    snapshot = fingerprint(path)
    require(snapshot[-1] == item["sha256"], f"SHA-256 changed: {item['path']}")
    return path, snapshot


def retire(root, manifest, apply=None):
    require(root.is_dir() and not root.is_symlink(), "Expected a real production project")
    root = root.resolve()
    require(root not in (Path.home(), Path(root.anchor)), "Specify a production project")
    spec = read(manifest)
    receipt, receipt_snap = pinned(root, spec["merge_report"])
    merge = read(receipt)
    require(merge["status"] == "pass", "A passing picture-only merge report is required")
    protected = {}
    for item in (spec["original"], spec["final"], *spec.get("keep", [])):
        path, snapshot = pinned(root, item)
        protected[path] = snapshot
    original, final = [safe(root, spec[k]["path"]) for k in ("original", "final")]
    require(original != final, "Record the original and kept revision separately")
    for k, path in (("master", original), ("final", final)):
        require(
            merge[k]["sha256"] == protected[path][-1],
            f"Wrong {k} digest for the passing merge report",
        )
    protected_hashes = {s[-1] for s in protected.values()}
    protected_hashes.update(row["approved"]["sha256"] for row in merge["approved_ranges"])
    candidates = {}
    for item in spec["retire"]:
        path, snapshot = pinned(root, item)
        folders = {p.casefold() for p in path.relative_to(root).parts[:-1]}
        require(
            path.suffix.casefold() in (".mp4", ".mov")
            and folders & AREAS
            and not folders & PROTECTED,
            f"Outside a preview/staging area: {path}",
        )
        require(
            path not in protected and snapshot[-1] not in protected_hashes,
            f"File matches a retained asset: {path}",
        )
        require(path not in candidates, f"Duplicate candidate: {path}")
        require(
            not any((parent / CATALOG).is_file() for parent in path.parents),
            f"Managed delivery: {path}",
        )
        reason = item.get("reason")
        require(isinstance(reason, str) and reason.strip(), f"Record why this copy expired: {path}")
        types = media_types(path)
        require(types in (["video"], ["audio", "video"]), f"Unexpected streams: {path}")
        candidates[path] = (snapshot, reason, types)
    require(candidates, "List the expired renders separately")

    def named(items):
        return {str(path.relative_to(root)): value for path, value in items.items()}

    ledger = {
        "project": str(root),
        "merge_report": receipt_snap,
        "retained": named(protected),
        "retire": named(candidates),
    }
    token = hashlib.sha256(
        json.dumps(ledger, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()
    for path in protected:
        print(f"KEEP {path.relative_to(root)}")
    for path, (snap, reason, _) in candidates.items():
        print(f"TRASH {snap[2]} bytes {path.relative_to(root)}  {reason}")
    if apply is None:
        print(f"Preview only. SHA256 {token}")
        return
    require(apply == token, "Preview changed. Nothing moved")
    require(
        sys.platform == "darwin" and Path("/usr/bin/trash").is_file(),
        "macOS Trash unavailable. Nothing moved",
    )
    for path in candidates:
        idle(path)
    require(
        all(fingerprint(path) == snap for path, snap in protected.items())
        and fingerprint(receipt) == receipt_snap,
        "Retained evidence changed. Nothing moved",
    )
    for path, (snap, _, _) in candidates.items():
        require(
            fingerprint(safe(root, str(path.relative_to(root)))) == snap, f"File changed: {path}"
        )
        idle(path)
        subprocess.run(["/usr/bin/trash", "--stopOnError", str(path)], check=True)
        require(not path.exists(), f"Still present after Trash: {path}")
        print(f"MOVED {path.relative_to(root)}", flush=True)
    require(
        all(fingerprint(path) == snap for path, snap in protected.items())
        and fingerprint(receipt) == receipt_snap,
        "Retained evidence changed during retirement",
    )
    print(f"Moved {len(candidates)} files to the Trash")

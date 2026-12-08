"""Track downstream checkpoints that still belong to a superseded review."""
import hashlib
import json
from pathlib import Path


def checkpoint_digest(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def stale_checkpoints(project: Path) -> dict[str, str]:
    path = project / 'studio-review/stale.json'
    try:
        return json.loads(path.read_bytes())['checkpoints']
    except FileNotFoundError:
        return {}


def active_stale_stages(project: Path) -> set[str]:
    return {
        stage for stage, previous in stale_checkpoints(project).items()
        if checkpoint_digest(project / f'checkpoint_{stage}.json') == previous
    }

"""Run destructive operations only on disposable project fixtures."""

import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import film_project as fp


class CleanupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "film"
        self.raw = "old/edit/speech/001/voice.wav"
        self.cache = "old/__pycache__/render.pyc"
        self.protected = [
            self.raw,
            "old/edit/speech/001/request.json",
            "old/edit/speech/001/clean.wav",
            "old/v1/takes/A/voice.wav",
            "old/v1/takes/A/receipt.json",
            "old/v1/takes/A/__pycache__/line.pyc",
            "old/v1/dry.wav",
            "old/v1/timeline.json",
            "old/v1/artifacts/production-narration.json",
            "old/v1/score.wav",
            "old/v1/environment.wav",
            "old/v1/mix.wav",
            "old/试听/001.mp3",
            "old/cache/片尾.FLAC",
            "old/temp/01",
            "old/work/direct.npy",
            "old/film.mp4",
        ]
        for key in [self.cache, *self.protected]:
            p = self.root / key
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"original")
        output = contextlib.redirect_stdout(io.StringIO())
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)

    def test_protect_nested_recordings_and_unknowns(self):
        token, candidates, kept = fp.cleanup(self.root, ["old"])
        self.assertEqual(set(kept), set(self.protected))
        self.assertEqual(list(candidates), [self.cache])
        self.assertTrue((self.root / self.cache).exists())
        fp.cleanup(self.root, ["old"], apply=token)
        self.assertFalse((self.root / self.cache).exists())
        for key in self.protected:
            self.assertEqual((self.root / key).read_bytes(), b"original")

    def test_force_exact_file_and_separate_preview(self):
        paths = [self.raw, "old/v1/dry.wav"]
        token, _, _ = fp.cleanup(self.root, paths)
        forced, items, _ = fp.cleanup(self.root, paths, force=[self.raw])
        self.assertEqual(list(items), [self.raw])
        with self.assertRaises(ValueError):
            fp.cleanup(self.root, paths, force=[self.raw], apply=token)
        self.assertTrue((self.root / self.raw).exists())
        fp.cleanup(self.root, paths, force=[self.raw], apply=forced)
        self.assertFalse((self.root / self.raw).exists())
        self.assertTrue((self.root / paths[1]).exists())

    def test_no_directory_force_or_scope_expansion(self):
        for paths, forced in [
            (["old"], self.raw),
            (["old"], "old"),
            (["old/film.mp4"], "old/film.mp4"),
            (["old/v1/score.wav"], "old/v1/score.wav"),
        ]:
            with self.assertRaises(ValueError):
                fp.cleanup(self.root, paths, force=[forced])

    def test_drift_blocks_whole_batch(self):
        targets = ["old", self.raw]
        token, _, _ = fp.cleanup(self.root, targets, force=[self.raw])
        (self.root / self.raw).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Preview changed"):
            fp.cleanup(self.root, targets, force=[self.raw], apply=token)
        self.assertTrue((self.root / self.cache).exists())
        self.assertEqual((self.root / self.raw).read_bytes(), b"changed")

    def test_no_escape_or_symlinks(self):
        (self.root / "old/link").symlink_to(
            self.root / "old/edit", target_is_directory=True
        )
        for key in [
            "../outside",
            "/tmp/unrelated",
            "old/link",
            "old/link/speech/001/voice.wav",
        ]:
            with self.assertRaises(ValueError):
                fp.cleanup(self.root, [key])
        token, _, kept = fp.cleanup(self.root, ["old"])
        self.assertEqual(kept["old/link"], "link")
        fp.cleanup(self.root, ["old"], apply=token)
        self.assertTrue((self.root / self.raw).exists())

    def test_catalog_stays_verifiable(self):
        catalog = self.root / fp.CATALOG
        catalog.parent.mkdir()
        catalog.write_text("{}")
        with self.assertRaisesRegex(ValueError, "Managed delivery"):
            fp.cleanup(self.root / "old", ["v1/dry.wav"], force=["v1/dry.wav"])

    def test_only_sealed_silent_panel(self):
        panels = self.root / "panels"
        panels.mkdir()
        for n in range(3):
            file = panels / (str(n) * 64 + ".mp4")
            command = [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=s=96x64:r=30",
            ]
            if n == 1:
                command.extend(["-f", "lavfi", "-i", "anullsrc=r=48000"])
            subprocess.run(command + ["-t", "0.2", file], check=True)
            file.with_suffix(".json").write_text(
                json.dumps({"sha256": fp.sha(file) if n != 2 else "stale"})
            )
        token, items, _ = fp.cleanup(self.root, ["panels"])
        self.assertEqual(list(items), ["panels/" + "0" * 64 + ".mp4"])
        fp.cleanup(self.root, ["panels"], apply=token)
        self.assertEqual(len(list(panels.glob("*.mp4"))), 2)

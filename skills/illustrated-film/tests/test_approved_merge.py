"""Synthetic media exercise the approved-range check and reversible retirement gates."""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from film_continuity import main
from film_retire import retire
from film_timing import digest


class ConfirmedMerge(unittest.TestCase):
    def make(self, name, colors):
        f = self.root / name
        f.parent.mkdir(exist_ok=True)
        raw = b"".join(bytes([value, 128, 128]) * (64 * 48) for value in colors)
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "yuv444p",
                "-s",
                "64x48",
                "-r",
                "12",
                "-i",
                "-",
                "-c:v",
                "libx264",
                "-g",
                "1",
                "-threads",
                "1",
                "-crf",
                "0",
                "-pix_fmt",
                "yuv444p",
                f,
            ],
            input=raw,
            check=True,
        )
        return f

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.old = self.make("master.mp4", list(range(40, 52)))
        self.new = self.make("final.mp4", [40, 41, 42, 43, 70, 71, 46, 47, 48, 49, 50, 51])
        self.take = self.root / "selected.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                self.new,
                "-ss",
                "0.333333333",
                "-t",
                "0.166666667",
                "-map",
                "0:v",
                "-c",
                "copy",
                self.take,
            ],
            check=True,
        )
        self.old_srt = self.root / "master.srt"
        self.new_srt = self.root / "final.srt"
        for path in (self.old_srt, self.new_srt):
            path.write_text("1\n00:00:00,000 --> 00:00:00,100\nHello\n")
        self.spec = {
            "master": self.pin(self.old),
            "final": self.pin(self.new),
            "subtitles": [self.pin(self.old_srt), self.pin(self.new_srt)],
            "segments": [
                {
                    "frames": [4, 6],
                    "approved": self.pin(self.take),
                    "approved_frames": [0, 2],
                    "approval": "fixture reviewed",
                }
            ],
        }
        self.evidence = self.root / "merge.json"

    def pin(self, f):
        return {"path": str(f.relative_to(self.root)), "sha256": digest(f)}

    def run_merge(self, status=0):
        config = self.root / "spec.json"
        config.write_text(json.dumps(self.spec))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            result = main(["revision", "verify-merge", str(config), str(self.evidence)])
        self.assertEqual(status, result, buf.getvalue())
        return json.loads(self.evidence.read_text())

    def test_copy_protection(self):
        result = self.run_merge()
        self.assertEqual(10, result["protected_frames"])
        self.assertTrue(result["approved_ranges"][0]["payload_exact"])

    def test_extra_changed_frame_fails(self):
        file = self.make("spill.mp4", [30, 41, 42, 43, 70, 71, 46, 47, 48, 49, 50, 51])
        self.spec["final"] = self.pin(file)
        result = self.run_merge(1)
        self.assertEqual([0], result["first_outside_differences"])

    def test_wrong_approved_cut_and_subtitle_fail(self):
        self.spec["segments"][0]["frames"] = [5, 7]
        self.new_srt.write_text("1\n00:00:00,000 --> 00:00:00,100\nChanged\n")
        self.spec["subtitles"][1] = self.pin(self.new_srt)
        result = self.run_merge(1)
        self.assertIn("protected subtitles differ", result["failures"])
        self.assertFalse(result["approved_ranges"][0]["decoded_exact"])

    def test_audio_samples_and_packets_match(self):
        old, new = [self.root / n for n in ("master-audio.mp4", "final-audio.mp4")]
        for i, o in ((self.old, old), (self.new, new)):
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    i,
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:sample_rate=48000:duration=1",
                    "-map",
                    "0:v",
                    "-map",
                    "1:a",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    o,
                ],
                check=True,
            )
        self.spec.update(master=self.pin(old), final=self.pin(new))
        r = self.run_merge()
        self.assertTrue(r["protected"]["audio"]["packets_and_timestamps"])
        self.assertTrue(r["protected"]["audio"]["decoded_samples"])

    def test_decoded_equality_does_not_claim_packet_copy(self):
        recoded = self.make("recoded.mp4", [70, 71])
        self.spec["segments"][0]["approved"] = self.pin(recoded)
        r = self.run_merge(1)
        self.assertTrue(r["approved_ranges"][0]["decoded_exact"])
        self.assertFalse(r["approved_ranges"][0]["payload_exact"])

    def retirement_plan(self, preview):
        old = self.pin(self.old)
        new = self.pin(self.new)
        manifest = self.root / "retire.json"
        manifest.write_text(
            json.dumps(
                {
                    "original": old,
                    "final": new,
                    "merge_report": self.pin(self.evidence),
                    "keep": [self.pin(self.take), self.pin(self.new_srt)],
                    "retire": [dict(self.pin(preview), reason="obsolete assembly")],
                }
            )
        )
        return manifest

    def test_retirement_preview_and_stale_token(self):
        self.run_merge()
        file = self.make("scratch/old.mp4", [25, 26])
        manifest = self.retirement_plan(file)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            retire(self.root, manifest)
            with self.assertRaisesRegex(ValueError, "Preview changed"):
                retire(self.root, manifest, "expired")
        self.assertIn("TRASH", buf.getvalue())
        self.assertTrue(file.exists())

    def test_approved_digest_and_raw_directories_are_protected(self):
        self.run_merge()
        file = self.root / "scratch/exact-copy.mp4"
        file.parent.mkdir()
        file.write_bytes(self.take.read_bytes())
        with self.assertRaisesRegex(ValueError, "retained"):
            retire(self.root, self.retirement_plan(file))
        raw = self.root / "scratch/speech/original.mov"
        raw.parent.mkdir()
        raw.write_bytes(self.old.read_bytes())
        with self.assertRaisesRegex(ValueError, "Outside"):
            retire(self.root, self.retirement_plan(raw))

    def test_trash_rechecks_preview_and_keeps_media(self):
        if sys.platform != "darwin":
            self.skipTest("macOS Trash")
        from film_retire import subprocess as retire_sp

        self.run_merge()
        file = self.make("scratch/old.mp4", [25, 26])
        manifest = self.retirement_plan(file)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            retire(self.root, manifest)
        token = buf.getvalue().split("SHA256 ")[-1].strip()
        before = (digest(self.old), digest(self.new), digest(self.take))
        actual_run = subprocess.run

        def isolated_run(command, *args, **kwargs):
            if command[0] == "/usr/bin/trash":
                file.rename(self.root / "reversible-copy.mp4")
                return SimpleNamespace(returncode=0)
            return actual_run(command, *args, **kwargs)

        with (
            patch.object(retire_sp, "run", side_effect=isolated_run),
            contextlib.redirect_stdout(buf),
        ):
            retire(self.root, manifest, token)
        self.assertFalse(file.exists())
        self.assertTrue((self.root / "reversible-copy.mp4").exists())
        self.assertEqual(before, (digest(self.old), digest(self.new), digest(self.take)))

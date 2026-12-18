"""No browser, network or online accounts required."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import illustrated_release as release
from production_common import file_hash, write_json
from release_receipt import validate


class IllustratedRelease(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.video = self.root / "film.mp4"
        self.report = self.root / "quality_report.json"
        self.sync = self.root / "sync.json"
        data = dict(schema="illustrated-film/v1", passed=True)
        self.inputs = {}
        for key, name in [
            ("video", "film.mp4"),
            ("subtitles", "film.srt"),
            ("timeline", "timeline.json"),
            ("plan", "plan.json"),
            ("book", "book.json"),
        ]:
            item = self.root / name
            item.write_bytes(name.encode())
            data[key + "_sha256"] = file_hash(item)
            self.inputs[key] = dict(path=str(item), sha256=file_hash(item))
        write_json(self.report, data)
        write_json(self.sync, dict(automated_status="pass", inputs=self.inputs))

    def test_film_receipt_and_sync_are_both_required(self):
        self.assertEqual(
            release.verified_inputs(self.root, None), (self.video, self.report)
        )
        with self.assertRaises(ValueError):
            release.verified_inputs(None, self.sync)
        write_json(self.sync, dict(automated_status="failed", inputs=self.inputs))
        with self.assertRaises(ValueError):
            validate(self.video)
        self.report.unlink()
        with self.assertRaises(ValueError):
            validate(self.video)

    def test_subtitles_plan_timeline_and_master_are_bound(self):
        for name in ["film.srt", "timeline.json", "plan.json", "film.mp4"]:
            item = self.root / name
            item.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                release.verified_inputs(self.root, None)
            item.write_bytes(name.encode())

    def test_legacy_sync_tracks_subtitles(self):
        self.report.unlink()
        (self.root / "plan.json").unlink()
        self.assertEqual(release.verified_inputs(None, self.sync), (self.video, None))
        (self.root / "film.srt").write_bytes(b"replacement")
        with self.assertRaises(ValueError):
            release.verified_inputs(None, self.sync)

    def test_platform_copy(self):
        data = dict(title="连环画", desc="改编", topics=["志怪"])
        form = release.check_copy("xhs", data)
        self.assertNotIn("MODE", form)
        for bad in [
            dict(title="长" * 21),
            dict(topics="假"),
            dict(desc="请移步公众号"),
        ]:
            with self.assertRaises(ValueError):
                release.check_copy("xhs", data | bad)

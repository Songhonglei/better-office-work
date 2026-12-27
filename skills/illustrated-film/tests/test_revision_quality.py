"""Offline behavioural tests. The fixtures are synthetic, not production takes."""

import contextlib
import io
import json
import subprocess as sp
import sys
import tempfile
import unittest
from pathlib import Path

import cv2 as cv
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import revision_compare as ab
import revision_quality as gate
import source_report as source
from film_timing import digest, read


def movie(path, style="original", sound=False):
    rng = np.random.default_rng(124)
    background = rng.integers(25, 140, (90, 160, 3), dtype=np.uint8)
    frames = []
    for n in range(36):
        im = background.copy()
        changed = 6 <= n < 30
        x = 15 + int(90 * abs(np.sin(n * 0.22)))
        if changed and style == "freeze":
            x = 50
        color = (40, 145, 240) if not changed or style == "original" else (180, 210, 45)
        cv.rectangle(im, (x, 10), (x + 32, 75), color, -1)
        if n == 32 and style == "spill":
            im[:] = 110
        frames.append(im)
    args = [
        "ffmpeg",
        "-v",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        "160x90",
        "-r",
        "12",
        "-i",
        "-",
    ]
    if sound:
        args += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "3", "-c:a", "aac"]
    sp.run(
        args
        + [
            "-threads",
            "1",
            "-c:v",
            "libx264",
            "-g",
            "1",
            "-crf",
            "0",
            "-pix_fmt",
            "yuv444p",
            str(path),
        ],
        input=np.stack(frames).tobytes(),
        check=True,
    )


def put(p, data):
    p.write_text(json.dumps(data, ensure_ascii=False))


def decisions(out):
    d = read(out / "decisions.template.json")
    d["reviewer"] = "fixture"
    d["axes"] = dict.fromkeys(d["axes"], "pass")
    for s in d["shots"].values():
        s.update(
            goal="pass",
            preserved="pass",
            sources="pass",
            note="synthetic A/B",
            alerts=dict.fromkeys(s["alerts"], "checked in fixture"),
        )
    return d


class Revision(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        for name in ("original", "color", "freeze", "spill"):
            movie(cls.root / (name + ".mp4"), name)
        movie(cls.root / "voice.mp4", "color", True)
        movie(cls.root / "voice0.mp4", "original", True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.spec = self.work / "spec.json"
        self.cli(0, "plan", self.root / "original.mp4", self.spec, "--shot", "T", 6, 30, "color")
        self.data = read(self.spec)
        self.s = self.data["shots"][0]
        self.s.update(has_face=False, dialogue=False, editor="test", goal="color match")

    def cli(self, expect, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = gate.main(list(map(str, args)))
        self.assertEqual(code, expect, buf.getvalue())

    def check(self, code=3, name="draft", file="color", extra=()):
        put(self.spec, self.data)
        out = self.work / name
        self.cli(code, "check", self.spec, self.root / (file + ".mp4"), out, *extra)
        if code != 2:
            return read(out / "revision.json")

    def test_pending_then_signed_then_stale(self):
        info = self.check()
        self.assertEqual(info["status"], "pending")
        self.assertTrue((self.work / "draft/compare.html").is_file())
        d = decisions(self.work / "draft")
        path = self.work / "review.json"
        put(path, d)
        self.assertEqual(self.check(0, "adopt", extra=["--decisions", path])["status"], "eligible")
        d["axes"]["overall"] = "reject"
        put(path, d)
        self.check(1, "reject", extra=["--decisions", path])
        self.s["goal"] = "new goal"
        self.check(2, "stale", extra=["--decisions", path])

    def test_protect_other_frames(self):
        report = self.check(1, file="spill")
        self.assertEqual(report["first_outside"], [32])

    def test_motion_loss(self):
        row = self.check(1, file="freeze")["shots"][0]
        self.assertIn("dynamic_to_static", row["blocked"])
        self.assertIn("low_motion_1.5s", row["alerts"])

    def test_crop_and_speaker(self):
        self.s.update(
            native_crop=[50, 30],
            has_face=True,
            faces=[[8, 8, 40, 45]] * 2,
            dialogue=True,
            speakers={"A": [[[8, 18]], []]},
        )
        row = self.check(1)["shots"][0]
        self.assertIn("speaker_removed", row["blocked"])
        self.assertIn("enlargement_over_2x", row["alerts"])

    def test_no_script_fallback(self):
        self.s.update(
            issue="contact",
            methods=["composite", "pan"],
            failures=[{"job": "failed", "model": "x", "reason": "OOM"}],
        )
        row = self.check(1)["shots"][0]
        self.assertTrue(
            {"wrong_remedy", "substituted_performance", "failed_without_replacement"}
            <= set(row["blocked"])
        )
        self.s.update(issue="identity", methods=["repaint"], models={"image": "Qwen"})
        self.assertIn("missing_or_ambiguous_image", self.check(1, "missing")["shots"][0]["blocked"])

    def test_audio_requires_delivery_and_is_protected(self):
        f = self.root / "voice0.mp4"
        self.data.update(before=str(f), before_sha256=digest(f))
        self.assertIn("strict_delivery_review", self.check(file="voice")["missing"])
        changed = self.work / "noise.mp4"
        sp.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                f,
                "-f",
                "lavfi",
                "-i",
                "anoisesrc=r=48000:d=3",
                "-map",
                "0:v",
                "-map",
                "1:a",
                "-ac",
                "2",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                changed,
            ],
            check=True,
        )
        self.assertFalse(ab.protected_audio(f, changed, ab.metadata(f), [(6, 30)]))

    def test_restricted_subtitle(self):
        for name, start in [("a", "A"), ("b", "B")]:
            (self.work / name).write_text("1\n00:00:00,000 --> 00:00:00,300\n" + start)
        self.s["methods"].append("subtitle")
        self.data["srt"] = ["a", "b"]
        self.assertIn("protected_srt_changed", self.check(1)["blocked"])

    def test_pilot(self):
        self.s.update(issue="framing", methods=["reframe"])
        self.assertIn("approved_pilot", self.check()["missing"])
        self.check(3, "pilot", extra=["--pilot"])
        path = self.work / "notes.json"
        put(path, decisions(self.work / "pilot"))
        done = self.check(0, "approved", extra=["--pilot", "--decisions", path])
        self.assertEqual(done["status"], "pilot_approved")
        args = ["--pilot-report", self.work / "approved/revision.json"]
        self.check(3, "batch", extra=args)
        self.s["goal"] = "changed"
        self.check(2, "stale", extra=args)

    def test_comfy_provenance(self):
        frame = np.zeros((20, 20, 3), np.uint8)
        cv.imwrite(str(self.work / "ref.png"), frame)
        cv.imwrite(str(self.work / "edited.png"), frame + 18)
        graph = {
            "1": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": "image-v1"}},
            "2": {"class_type": "LoadImage", "inputs": {"image": "ref.png"}},
            "3": {
                "class_type": "KSampler",
                "inputs": {"seed": 8, "image": ["2", 0], "model": ["1", 0]},
            },
            "4": {"class_type": "SaveImage", "inputs": {"images": ["3", 0]}},
        }
        receipt = {
            "A": {
                "status": {"status_str": "success", "completed": True},
                "prompt": [1, "A", graph],
                "outputs": {"4": {"images": [{"filename": "edited.png", "type": "output"}]}},
            }
        }
        put(self.work / "history.json", receipt)
        take = {
            "provider": "comfy",
            "job": "A",
            "node": 4,
            "receipt": "history.json",
            "output": "edited.png",
        }
        row, _ = source.collect(self.work, take)
        self.assertEqual((row["seed"], row["model"]), (8, "image-v1"))
        take.update(
            receipt_sha256=row["receipt"]["sha256"],
            output_sha256=row["output"]["sha256"],
            reference_sha256=[row["references"][0]["sha256"]],
        )
        self.s.update(issue="prop", methods=["repaint"], takes=[take], models={"image": "other"})
        row = self.check(1)["shots"][0]
        self.assertIn("model_mismatch_image", row["blocked"])
        self.assertIn("source_not_matched", row["blocked"])
        cv.imwrite(str(self.work / "edited.png"), frame + 25)
        with self.assertRaises(ValueError):
            source.inspect_sources(self.work, self.s, "old")
        receipt["A"]["status"]["status_str"] = "error"
        put(self.work / "history.json", receipt)
        with self.assertRaises(ValueError):
            source.collect(self.work, take)

    def test_mach3_binding(self):
        root = self.work / "artifacts/mach3-batches/test"
        job = root / "shot/attempt-02/job.json"
        job.parent.mkdir(parents=True)
        graph = {
            "1": {"class_type": "H3cLoader", "inputs": {}},
            "2": {"class_type": "H3cGenerate", "inputs": {"seed": 5}},
        }
        h = source.signature(graph)
        put(job, {"prompt_id": "p", "workflow": graph, "workflow_sha256": h})
        output = self.root / "color.mp4"
        a = {
            "number": 2,
            "state": "collected",
            "request": {"seed": 5},
            "prompt_id": "p",
            "workflow_sha256": h,
            "video": str(output),
            "video_sha256": digest(output),
            "review": {"status": "approved", "video_sha256": digest(output)},
        }
        f = root / "batch.json"
        put(
            f,
            {
                "batch_id": "test",
                "shots": {"shot": {"attempts": [{"number": 1, "state": "failed"}, a]}},
            },
        )
        row, _ = source.mach3(f, "shot", 2)
        self.assertEqual(row["failures"], 1)
        take = {
            "provider": "mach3",
            "receipt": str(f),
            "shot": "shot",
            "take": 2,
            "output_sha256": digest(output),
            "receipt_sha256": digest(f),
            "reference_sha256": [],
            "used_frames": [6, 30],
        }
        self.s.update(
            issue="action", methods=["generate"], takes=[take], models={"video": "MiniMax-H3-Metal"}
        )
        report = self.check(3, extra=["--pilot"])
        self.assertEqual(report["shots"][0]["source"]["takes"][0]["sample_mae"], [0.0] * 9)
        graph["2"]["inputs"]["seed"] = 2
        put(job, {"prompt_id": "p", "workflow": graph, "workflow_sha256": h})
        with self.assertRaises(ValueError):
            source.mach3(f, "shot", 2)

    def test_preflight_via_continuity(self):
        from film_continuity import main

        self.s.update(issue="action", methods=["generate"], models={"video": "MiniMax-H3-Metal"})
        put(self.spec, self.data)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["revision", "preflight", str(self.spec)]), 3)
        self.s["methods"] = ["pan"]
        put(self.spec, self.data)
        self.cli(1, "preflight", self.spec)
        self.s.update(methods=["generate"], result="failed")
        put(self.spec, self.data)
        self.cli(1, "preflight", self.spec)

    def test_multi_shot_only_approved_scope(self):
        self.data["shots"].append(dict(self.s, id="second", frames=[30, 34], pilot=False))
        put(self.spec, self.data)
        self.cli(3, "preflight", self.spec)
        self.check(1, "leak", "spill", ["--pilot"])
        self.check(3, "preview", extra=["--pilot"])
        notes = self.work / "notes.json"
        put(notes, decisions(self.work / "preview"))
        r = self.check(0, "confirmed", extra=["--pilot", "--decisions", notes])
        proof = self.work / "confirmed/revision.json"
        self.cli(0, "preflight", self.spec, "--pilot-report", proof)
        self.check(3, "all", "spill", ["--pilot-report", proof])
        r["decisions"]["shots"]["T"]["preserved"] = "reject"
        put(proof, r)
        self.cli(2, "preflight", self.spec, "--pilot-report", proof)

    def test_cannot_force_approval(self):
        self.check(1, "bad", "freeze")
        d = decisions(self.work / "bad")
        path = self.work / "review.json"
        put(path, d)
        self.check(1, "override", "freeze", ["--decisions", path])
        self.s.update(methods=["grade", "reuse"], from_shot="older")
        self.check(3, "trial", extra=["--pilot"])
        d = decisions(self.work / "trial")
        d["shots"]["T"]["alerts"] = {}
        put(path, d)
        self.check(3, "unexplained", extra=["--pilot", "--decisions", path])

    def test_wrong_delivery_binding(self):
        self.data["delivery_review"] = "review.json"
        put(self.work / "review.json", {"video_sha256": "wrong", "dialogue_status": "clear"})
        self.check(2)
        self.assertFalse((self.work / "draft").exists())

    def test_original_and_receipts_read_only(self):
        original = digest(self.root / "original.mp4")
        self.check()
        self.cli(2, "check", self.spec, self.root / "color.mp4", self.work / "draft")
        self.assertEqual(original, digest(self.root / "original.mp4"))
        self.data["before_sha256"] = "stale"
        self.check(2, name="stale")

    def test_measured_speaker_must_match_current_cut(self):
        after = digest(self.root / "voice.mp4")
        stem = self.work / "fixture.raw"
        stem.write_bytes(b"synthetic")
        m = self.work / "measured.json"
        cues = [{"role": "A", "kind": "visible", "start": 9, "end": 15}]
        put(m, {"source": "measured", "video_sha256": after, "cues": cues})
        put(self.work / "review.json", {"video_sha256": after, "dialogue_status": "clear"})
        put(
            self.work / "dialogue-review.json",
            {
                "status": "clear",
                "source": "measured",
                "delivery": True,
                "audio": {"status": "pass"},
                "cues": cues,
                "inputs": {
                    "video": {"sha256": after},
                    "voice": {"path": str(stem), "sha256": digest(stem)},
                    "manifest": {"path": str(m), "sha256": digest(m)},
                },
            },
        )
        self.s.update(dialogue=True, speakers={"A": [[[9, 15]], [[9, 15]]]})
        self.data["delivery_review"] = "review.json"

        def review():
            return gate.strict_review(self.work, self.data, after, [self.s])

        self.assertEqual(review()["status"], "clear")
        self.s["speakers"]["A"][1] = [[10, 15]]
        with self.assertRaises(ValueError):
            review()
        self.s["speakers"]["A"][1] = [[9, 15]]
        stem.write_bytes(b"new stem")
        with self.assertRaises(ValueError):
            review()

    def test_pilot_locks_region_and_people_but_not_later_jobs(self):
        self.s.update(issue="framing", methods=["reframe"])
        self.data["shots"].append(dict(self.s, id="second", frames=[30, 34], pilot=False))
        self.check(3, "pilot", extra=["--pilot"])
        notes = self.work / "notes.json"
        put(notes, decisions(self.work / "pilot"))
        self.check(0, "approved", extra=["--pilot", "--decisions", notes])
        proof = ["--pilot-report", self.work / "approved/revision.json"]
        self.data["shots"][1]["takes"] = [{"job":"later"}]
        put(self.spec, self.data)
        self.cli(0, "preflight", self.spec, *proof)
        self.data["shots"][1]["takes"] = []
        for field, value in (("panel", [0,0,80,44]), ("native_crop",[40,22]),
                             ("has_face", True),("dialogue", True),
                             ("faces", [[1,1,20,20]]*2),
                             ("speakers", {"B":[[[8,12]],[[8,12]]]})):
            with self.subTest(field=field):
                row = self.data if field == "panel" else self.s
                original = row.copy()
                row[field] = value
                put(self.spec,self.data)
                self.cli(2, "preflight", self.spec, *proof)
                if field == "panel":
                    self.check(2,"stale","spill",proof)
                row.clear()
                row.update(original)

    def test_optional_pilot_cannot_bypass_scope(self):
        self.check(3, "trial", extra=["--pilot"])
        notes = self.work / "notes.json"
        put(notes, decisions(self.work / "trial"))
        self.check(0, "approved", extra=["--pilot", "--decisions", notes])
        self.data["panel"] = [0, 0, 80, 44]
        self.check(2, "stale", extra=["--pilot-report", self.work / "approved/revision.json"])

"""Run with the illustrated-film environment and unittest discover."""

import contextlib
import io
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import film_trials as trials

audio = trials.audio


class FilmTrials(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "out"
        self.job = self.root / "job.json"
        self.graph = {
            "1": dict(class_type="LoadImage", inputs=dict(image="first.png")),
            "2": dict(class_type="H3cGenerate", inputs=dict(
                mode="I2V · first frame", width=576, height=384, seed=12,
                prompt="抬头", first_frame=["1", 0], steps=5, seconds=3)),
            "3": dict(class_type="SaveVideo", inputs=dict(filename_prefix="old")),
        }
        self.v = SimpleNamespace(job=self.job, size=["768x512"], out=self.out)
        self.line = dict(role="N", text="回来。", direction="轻声。")
        self.plan = dict(voices=audio.PRESETS, scenes=[dict(lines=[self.line])])
        audio.save(self.root / "plan.json", self.plan)

    def test_first_frame_batch(self):
        from PIL import Image
        from scripts.mach3_batch import Batch

        audio.save(self.root / "project.json", {})
        Image.new("RGB", (96, 64)).save(self.root / "first.png")
        req = dict(prompt="点头", reference_image_path="first.png", steps=5,
                   mode="turbo", seed=51, width=576, height=384)
        audio.save(self.job, dict(shots=[dict(id="hall", request=req)]))
        args = SimpleNamespace(project=self.root, plan=self.job,
                               size=["576x384", "768x512", "960x640"], out=self.out)
        trials.batch(args)
        self.assertFalse((self.root / "artifacts").exists())
        plan = audio.load(self.out / "plan.json")
        self.assertEqual(len(plan["shots"]), 3)
        self.assertEqual(plan["shots"][2]["id"], "hall_960x640")
        self.assertTrue(all(row["request"]["seed"] == 51 for row in plan["shots"]))
        self.assertEqual(len(Batch(self.root, "trial").initialize(plan)["shots"]), 3)
        args.size = ["576x384", "960x544"]
        with self.assertRaises(ValueError):
            trials.batch(args)

    def test_only_size_and_output_names_change(self):
        audio.save(self.job, dict(workflow=self.graph, prompt_id="old"))
        trials.shots(self.v)
        for w, h in ((576, 384), (768, 512)):
            graph = audio.load(self.out / f"{w}x{h}.json")
            self.assertEqual(set(graph), set(self.graph))
            self.assertEqual(graph["1"], self.graph["1"])
            g = graph["2"]["inputs"]
            self.assertIn(f"{w}x{h}", g.pop("filename_prefix"))
            self.assertEqual(g, dict(self.graph["2"]["inputs"], width=w, height=h))
        with self.assertRaises(FileExistsError):
            trials.shots(self.v)

    def test_wrong_aspect_or_grid(self):
        audio.save(self.job, self.graph)
        for size in ("960x544", "600x400", "576x384"):
            self.v.size = [size]
            with self.assertRaises(ValueError):
                trials.shots(self.v)
        self.assertFalse(self.out.exists())

    def test_wrong_mode_or_override(self):
        for change in (dict(mode="T2V"), dict(settings=["4", 0]), dict(continue_from="on")):
            node = self.graph["2"]
            audio.save(self.job, {**self.graph, "2": dict(node, inputs={**node["inputs"], **change})})
            with self.assertRaises(ValueError):
                trials.shots(self.v)

    def cache_take(self, measured="回来"):
        request = audio.scene_request(self.plan, self.plan["scenes"][0], self.line)
        folder = self.root / "speech" / audio.digest(request)
        audio.save(folder / "request.json", request)
        words = [dict(text=measured, begin_time=50, end_time=650)]
        sentence = dict(index=0, words=words)
        audio.save(folder / "tts.json", dict(events=[
            dict(output=dict(type="sentence-end", sentence=sentence))
        ]))
        audio.save(folder / "asr.json", dict(output=dict(
            text=measured + "。", sentence=sentence)))
        # One second of deterministic noise exercises real FFmpeg preprocessing offline.
        samples = np.random.default_rng(7).normal(0, 0.04, audio.RATE)
        audio.write_wav(folder / "voice.wav", samples)
        audio.save(folder / "receipt.json", audio.receipt(folder))
        return folder

    def test_listen_exports_source_prepared_and_pending_record(self):
        self.line.update(tempo=1.2)
        audio.save(self.root / "plan.json", self.plan)
        folder = self.cache_take()
        args = SimpleNamespace(work=self.root, line=["1.1"], out=self.out)
        trials.listen(args)
        note, = audio.load(self.out / "listening.json")
        self.assertEqual(note["line"], "1.1")
        self.assertEqual(note["request"], folder.name)
        self.assertEqual(note["listening"], "pending")
        for suffix, key in [("source", "original_s"), ("prepared", "prepared_s")]:
            with wave.open(str(self.out / f"1.1-{suffix}.wav")) as wav:
                self.assertEqual((wav.getnchannels(), wav.getframerate()), (1, audio.RATE))
                self.assertAlmostEqual(wav.getnframes() / audio.RATE, note[key])
        self.assertEqual(note["original_s"], 1.0)
        self.assertAlmostEqual(note["prepared_s"], (0.65 + 0.15) / 1.2, delta=0.05)
        self.assertEqual(audio.receipt(folder), audio.load(folder / "receipt.json"))
        with self.assertRaises(FileExistsError):
            trials.listen(args)

    def test_listen_requires_separate_tts_and_asr_homophone_review(self):
        self.line.update(text="玮儿。")
        self.cache_take(measured="伟儿")
        args = SimpleNamespace(work=self.root, line=["1.1"], out=self.out)
        for error, field, value in [
            ("Check measured text", "checked_tts", "伟儿"),
            ("resolve ASR difference", "checked_asr", "伟儿。"),
        ]:
            audio.save(self.root / "plan.json", self.plan)
            with self.assertRaisesRegex(ValueError, error):
                trials.listen(args)
            self.assertFalse(self.out.exists())
            self.line[field] = value
        audio.save(self.root / "plan.json", self.plan)
        trials.listen(args)
        self.assertEqual(audio.load(self.out / "listening.json")[0]["input"]["text"], "玮儿。")

    def test_listen_rejects_changed_cache(self):
        folder = self.cache_take()
        audio.save(folder / "asr.json", {})
        with self.assertRaisesRegex(ValueError, "changed speech evidence"):
            trials.listen(SimpleNamespace(work=self.root, line=["1.1"], out=self.out))
        self.assertFalse(self.out.exists())

    def test_no_online_fallback(self):
        args = SimpleNamespace(work=self.root, line=["1.1"], out=self.out)
        with self.assertRaisesRegex(ValueError, "Missing take"):
            trials.listen(args)
        self.assertFalse(self.out.exists())
        self.assertFalse((self.root / "speech").exists())

    def test_audit_rejects_wrong_take_count_and_external_request(self):
        index = self.root / "artifacts/production-narration.json"
        args = SimpleNamespace(revision=self.root)
        audio.save(index, dict(takes=[]))
        with self.assertRaisesRegex(ValueError, "Check order"):
            trials.audit(args)
        audio.save(index, dict(takes=[dict(request="../request.json", role="N")]))
        with self.assertRaisesRegex(ValueError, "Invalid local request path"):
            trials.audit(args)

    def test_replay_and_age_drift(self):
        recorded = audio.scene_request(self.plan, {}, self.line)
        audio.save(self.root / "takes/request.json", recorded)
        audio.save(self.root / "artifacts/production-narration.json",
                   dict(takes=[dict(request="takes/request.json", role="N")]))
        args = SimpleNamespace(revision=self.root)
        self.line.update(tempo=1.05)
        audio.save(self.root / "plan.json", self.plan)
        self.assertEqual(trials.audit(args), 0)
        self.line.update(direction="苍老、沙哑。")
        audio.save(self.root / "plan.json", self.plan)
        with contextlib.redirect_stdout(io.StringIO()) as msg:
            self.assertEqual(trials.audit(args), 1)
        self.assertIn("1.1 N instruction", msg.getvalue())

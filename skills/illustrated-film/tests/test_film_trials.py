"""Run with the illustrated-film environment and unittest discover."""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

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

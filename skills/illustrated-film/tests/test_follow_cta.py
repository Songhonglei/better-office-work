import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from follow_cta import prepare, read_text


class Closing(unittest.TestCase):
    def setUp(self):
        self.plan = {"voices": {"N": {"voice": "original"}}, "scenes": [{"lines": [
            {"role": "N", "text": "后来呢？", "tempo": 1.07, "seed": 35},
            {"role": "甲", "text": "回来了。", "pause": 1.5}]}]}

    def test_local_only(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "preferences.json"
            self.assertEqual(read_text(p), "")
            p.write_text(json.dumps({"token_plan_audition": True}))
            self.assertEqual(read_text(p), "")
            p.write_text(json.dumps({"follow_cta": " 下回见。 "}))
            self.assertEqual(read_text(p), "下回见。")
            p.write_text('{"follow_cta": true}')
            with self.assertRaises(ValueError):
                read_text(p)

    def test_same_voice_and_no_duplicate(self):
        text = "欢迎关注。下回见。"
        a = prepare(self.plan, text)
        lines = a["scenes"][-1]["lines"]
        self.assertEqual(lines[-1]["role"], "N")
        self.assertEqual(lines[-1]["tempo"], 1.07)
        self.assertEqual(lines[-1]["seed"], 35)
        self.assertEqual(lines[-2]["pause"], 1.5)
        self.assertEqual(a["voices"], self.plan["voices"])
        self.assertEqual(len(self.plan["scenes"][-1]["lines"]), 2)
        self.assertEqual(prepare(a, text), a)
        with self.assertRaises(ValueError):
            prepare(a, "新的引导词。")

    def test_empty_and_invalid(self):
        self.assertEqual(prepare(self.plan, " "), self.plan)
        with self.assertRaises(ValueError):
            prepare(self.plan, "字" * 26)

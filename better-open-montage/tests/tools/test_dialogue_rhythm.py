"""Timing regressions for the optional illustrated-dialogue checker."""

import unittest

import numpy as np

from scripts.verify_dialogue_rhythm import RATE, audit, beats, check_lines


class RhythmTests(unittest.TestCase):
    def setUp(self):
        self.fps = 25
        self.frames = 60
        self.cue = {"start": 0, "end": 60, "kind": "visible", "role": "A"}
        self.data = {
            "fps": self.fps,
            "source": "measured",
            "cues": [self.cue],
            "tracks": {"A": [0.0] * 60},
        }
        self.dry = np.zeros((60, RATE // self.fps))
        self.dry[5:45] = 0.1

    def speak(self, peaks, role="A"):
        signal = np.zeros(60)
        for i in peaks:
            signal[i - 2 : i + 3] = [0.2, 0.37, 0.55, 0.37, 0.2]
        self.data["tracks"][role] = signal.tolist()

    def check(self):
        return audit(self.data, self.dry.ravel(), self.fps, self.frames)

    def test_length_and_individual_stress(self):
        self.speak([7, 23, 42])
        self.assertEqual(self.check()["status"], "clear")
        self.data["source"] = "drive"
        self.assertEqual(self.check()["status"], "plan_only")
        self.speak([25])
        self.assertIn("too_sparse", self.check()["groups"][0]["flags"])
        self.speak(range(7, 44, 5))
        self.assertIn("too_dense", self.check()["groups"][0]["flags"])
        self.assertEqual(beats([0, 0.5, 0.47, 0.5, 0.1, 0.45, 0.3, 0]), [1, 5])

    def test_internal_pause_and_listener(self):
        self.dry[15:35] = 0.0
        self.speak([9, 25, 40])
        self.speak([9], "B")
        r = self.check()
        self.assertEqual(len(r["groups"]), 2)
        self.assertEqual(
            {item["code"] for item in r["findings"]},
            {"listener_motion", "open_in_pause"},
        )

    def test_unknown_or_motionless_role(self):
        self.assertIn("static_or_held", self.check()["groups"][0]["flags"])
        self.data["tracks"]["A"][7] = None
        self.assertIn("incomplete_visibility", self.check()["groups"][0]["flags"])
        self.data["tracks"] = {}
        self.assertIn("no_track", self.check()["groups"][0]["flags"])

    def test_skips_and_silent_voice(self):
        for kind in ["offscreen", "narration", "occluded", "still"]:
            self.cue["kind"] = kind
            self.assertEqual(self.check()["status"], "not_applicable")
        self.cue["kind"] = "visible"
        self.dry[:] = 0
        self.assertEqual(self.check()["findings"][0]["code"], "no_voice")

    def test_missing_cue_and_shift(self):
        self.speak([16, 26])
        flags = self.check()["groups"][0]["flags"]
        self.assertTrue({"late_open", "early_close"}.issubset(flags))
        self.cue["end"] = 30
        self.assertIn("unmapped_audio", {r["code"] for r in self.check()["findings"]})

    def test_no_guessing(self):
        self.data["cues"].append(dict(self.cue))
        with self.assertRaises(ValueError):
            self.check()
        self.data["cues"].pop()
        self.data["tracks"]["A"][5] = float("nan")
        with self.assertRaises(ValueError):
            self.check()

    def test_local_line_drift_and_mute(self):
        rng = np.random.default_rng(31)
        dry = np.zeros(RATE * 4)
        dry[100 : RATE // 2] = rng.normal(0, 0.1, RATE // 2 - 100)
        dry[RATE : RATE + RATE // 2] = dry[0 : RATE // 2]
        dry[RATE * 2 : RATE * 2 + RATE // 2] = dry[0 : RATE // 2]
        mix = dry.copy()
        mix[RATE:] = 0
        mix[RATE + 1600 : RATE + 1600 + RATE // 2] = dry[: RATE // 2]
        cues = [{"role": "A", "start": i * 25, "end": (i + 1) * 25} for i in range(3)]
        results = check_lines(cues, dry, mix, self.fps)
        self.assertEqual(
            [x["status"] for x in results], ["pass", "fail", "inconclusive"]
        )
        self.assertEqual(results[1]["lag_ms"], 100.0)

    def test_expression_is_opt_in_for_legacy_manifests(self):
        self.speak([7, 23, 42])
        before = self.check()
        self.assertEqual(before["status"], "clear")
        self.assertEqual(before["expression"]["missing"], [1])
        strict = audit(
            self.data, self.dry.ravel(), self.fps, self.frames, require_expression=True
        )
        self.assertEqual(strict["status"], "review")
        self.assertEqual(strict["findings"][0]["code"], "missing_expression")
        self.data["tracks"] = {}
        self.cue["kind"] = "offscreen"
        self.assertEqual(self.check()["expression"]["missing"], [])

    def test_size_tracks_voice_level_without_changing_rhythm(self):
        self.speak([7, 23, 42])
        self.cue["expression"] = {"delivery": "normal"}
        self.dry[5:12] = 0.025
        self.dry[39:45] = 0.40
        row = self.check()["groups"][0]
        self.assertEqual(row["peaks"], [7, 23, 42])
        self.assertEqual([e["target"] for e in row["expression"]], [0.4, 0.5, 0.6])
        self.assertEqual(row["flags"], ["flat_expression"])
        self.dry *= 0.5
        again = self.check()["groups"][0]
        self.assertEqual([e["target"] for e in again["expression"]], [0.4, 0.5, 0.6])
        self.data["source"] = "drive"
        self.dry[5:45] = 0.1
        self.assertEqual(self.check()["status"], "plan_only")

    def test_matching_rhythm_can_still_underplay_a_profile_accent(self):
        self.speak([7, 23, 42])
        self.cue["expression"] = {
            "delivery": "firm",
            "profile": True,
            "mouth_width_px": 36,
            "accents": [24],
        }
        row = self.check()["groups"][0]
        self.assertEqual(row["flags"], ["opening_too_small", "flat_expression"])
        self.assertEqual(row["expression"][1]["accent"], 24)
        self.data["tracks"]["A"][23] = 0.82
        self.assertEqual(self.check()["status"], "clear")
        self.cue["expression"]["accents"] = [14]
        self.assertEqual(self.check()["findings"][0]["code"], "missing_accent")

    def test_breath_and_quiet_delivery_restrain_loud_beats(self):
        self.speak([7, 23, 42])
        self.dry[5:10] = 0.8
        self.cue["expression"] = {"delivery": "firm", "breaths": [[5, 10]]}
        row = self.check()["groups"][0]
        self.assertIn("opening_too_large", row["flags"])
        self.assertEqual(row["expression"][0]["delivery"], "breath")
        self.assertLessEqual(row["expression"][0]["target"], 0.30)
        self.cue["expression"] = {"delivery": "soft"}
        self.data["tracks"]["A"][23] = 0.85
        self.data["tracks"]["A"][42] = 0.85
        self.assertIn("opening_too_large", self.check()["groups"][0]["flags"])

    def test_independent_role_levels_and_incomplete_tracking(self):
        self.data["cues"] = [
            dict(self.cue, end=25, expression={"delivery": "normal"}),
            dict(self.cue, start=25, role="B", expression={"delivery": "normal"}),
        ]
        self.speak([7, 20])
        self.speak([30, 42], "B")
        self.dry[25:45] *= 0.1
        self.assertEqual(
            self.check()["expression"]["reference_dbfs"], {"A": -20, "B": -40}
        )
        self.data["tracks"]["B"][30] = None
        r = self.check()
        self.assertEqual(r["expression"]["unscored"], [2])
        self.assertEqual(r["groups"][1]["flags"], ["incomplete_visibility"])

    def test_bad_expression_metadata_rejected(self):
        for bad in (
            {"delivery": "guess"},
            {"profile": 1},
            {"mouth_width_px": -2},
            {"mouth_width_px": float("nan")},
            {"accents": [60]},
            {"breaths": [[6, 5]]},
            {"accents": [7], "breaths": [[6, 9]]},
            {"accents": [7, 7]},
            {"accents": [False]},
            {"typo": True},
        ):
            self.cue["expression"] = {"delivery": "normal", **bad}
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.check()

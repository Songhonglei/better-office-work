"""Regression coverage for the historical-short audio/caption drift failure."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import wave

import numpy as np

from scripts.verify_media_sync import RATE, check_captions, check_waveform, decode_audio, local_match


class SyncRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(9147)
        cls.voice = np.zeros(12 * RATE, dtype=np.float32)
        # Non-periodic speech surrogate with leading/trailing silence and pauses.
        for start, end in [(0.7, 3.5), (4.0, 7.5), (8.0, 10.8)]:
            a, b = round(start * RATE), round(end * RATE)
            cls.voice[a:b] = rng.normal(0, 0.12, b - a)

    def test_same_total_duration_does_not_hide_constant_voice_offset(self):
        shift = int(0.4 * RATE)
        delayed = np.concatenate((np.zeros(shift), self.voice))[:len(self.voice)]
        result = check_waveform(self.voice, delayed, 1 / 30)
        self.assertEqual(result["status"], "fail")
        self.assertTrue(all(abs(w["lag_ms"] - 400) < 1 for w in result["windows"]))

    def test_cumulative_drift_is_detected_even_with_final_padding(self):
        shortened = np.concatenate((self.voice[:4 * RATE], self.voice[int(4.2 * RATE):8 * RATE],
                                    self.voice[int(8.2 * RATE):]))
        padded = np.pad(shortened, (0, len(self.voice) - len(shortened)))
        result = check_waveform(self.voice, padded, 1 / 30)
        self.assertEqual(result["status"], "fail")
        self.assertLess(result["windows"][-1]["lag_ms"], -350)

    def test_scaled_mix_passes_but_unrelated_audio_cannot_pass(self):
        self.assertEqual(check_waveform(self.voice, self.voice * 0.4, 1 / 30)["status"], "pass")
        unrelated = np.random.default_rng(8).normal(0, .12, len(self.voice))
        self.assertEqual(check_waveform(self.voice, unrelated, 1 / 30)["status"], "inconclusive")
        self.assertEqual(check_waveform(self.voice * 0, self.voice, 1 / 30)["status"], "inconclusive")
        muted = check_waveform(self.voice, self.voice * 0, 1 / 30)
        self.assertEqual(muted["status"], "inconclusive")
        self.assertFalse(any(window["confident"] for window in muted["windows"]))

    def test_near_silent_tail_cannot_outrank_a_real_match(self):
        rng = np.random.default_rng(619)
        length = 2 * RATE
        voice = rng.normal(0, .12, length).astype(np.float32)
        audible = voice + rng.normal(0, .007, length)
        rendered = np.concatenate((audible, voice * 1e-10)).astype(np.float32)

        lag, confidence = local_match(voice, rendered, 0, length, length)

        self.assertEqual(lag, 0)
        self.assertGreater(confidence, .99)

    def test_quiet_but_measurable_match_is_retained_after_a_loud_window(self):
        rng = np.random.default_rng(902)
        length = 2 * RATE
        voice = rng.normal(0, .12, length).astype(np.float32)
        rendered = np.concatenate((rng.normal(0, .4, length), voice * .001)).astype(np.float32)

        lag, confidence = local_match(voice, rendered, 0, length, length)

        self.assertEqual(lag, length)
        self.assertGreater(confidence, .99)

    def test_caption_presence_and_correct_text_do_not_hide_late_timing(self):
        words = [{"word": "昭君出塞。", "start": .7, "end": 2.5}]
        good = [{"text": "昭君出塞。", "start": .7, "end": 2.5}]
        self.assertEqual(check_captions(good, words, 12, .15)["status"], "pass")
        late = [{**good[0], "start": 1.1, "end": 2.9}]
        self.assertEqual(check_captions(late, words, 12, .15)["status"], "fail")
        missing = [{**good[0], "text": "昭君"}]
        self.assertEqual(check_captions(missing, words, 12, .15)["status"], "fail")

    def test_phrase_timestamp_is_not_fabricated_into_word_precision(self):
        words = [{"word": "昭君出塞。", "start": .7, "end": 2.5}]
        cues = [{"text": "昭君", "start": .7, "end": 1.3},
                {"text": "出塞。", "start": 1.4, "end": 2.5}]
        self.assertEqual(check_captions(cues, words, 12, .15)["status"], "inconclusive")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_real_mp4_cli_receipt_and_bad_fixed_slots(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def wav(path, values):
                with wave.open(str(path), "wb") as stream:
                    stream.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
                    stream.writeframes((values * 32767).astype("<i2").tobytes())

            wav(root / "voice.wav", self.voice)
            # Broken streamed/header duration says five seconds, PCM really 4.3s.
            wav(root / "short.wav", self.voice[:int(4.3 * RATE)])
            header = bytearray((root / "short.wav").read_bytes())
            header[4:8] = (36 + 5 * RATE * 2).to_bytes(4, "little")
            header[40:44] = (5 * RATE * 2).to_bytes(4, "little")
            (root / "short.wav").write_bytes(header)
            self.assertAlmostEqual(len(decode_audio(root / "short.wav")) / RATE, 4.3, places=4)
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=160x90:r=30:d=12",
                            "-i", str(root / "voice.wav"), "-c:v", "libx264", "-preset", "ultrafast",
                            "-c:a", "aac", "-t", "12", str(root / "final.mp4")], check=True)
            (root / "captions.srt").write_text("1\n00:00:00,700 --> 00:00:10,800\n昭君出塞。\n")
            (root / "transcript.json").write_text(json.dumps({"word_timestamps": [
                {"word": "昭君出塞。", "start": .7, "end": 10.8}]}))
            (root / "slots.json").write_text(json.dumps({"segments": [
                {"id": "s1", "path": "short.wav", "expected_duration_seconds": 5}]}))
            script = Path(__file__).resolve().parents[2] / "scripts/verify_media_sync.py"
            import sys
            command = [sys.executable, str(script), "--video", str(root / "final.mp4"),
                       "--reference-audio", str(root / "voice.wav"), "--subtitles", str(root / "captions.srt"),
                       "--transcript", str(root / "transcript.json"), "--timing-source", "asr",
                       "--output", str(root / "report.json")]
            good = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
            report = json.loads((root / "report.json").read_text())
            self.assertTrue(report["visual_review_required"])
            self.assertEqual(len(report["inputs"]["video"]["sha256"]), 64)
            bad = subprocess.run(command + ["--segments-json", str(root / "slots.json")], capture_output=True)
            self.assertEqual(bad.returncode, 1)
            self.assertEqual(json.loads((root / "report.json").read_text())["checks"]["segments"]["status"], "fail")
            approximate = list(command)
            approximate[approximate.index("--timing-source") + 1] = "approximate"
            self.assertEqual(subprocess.run(approximate, capture_output=True).returncode, 1)
            self.assertEqual(json.loads((root / "report.json").read_text())["automated_status"], "inconclusive")
            protected = list(command)
            protected[protected.index("--output") + 1] = str(root / "short.wav")
            original = (root / "short.wav").read_bytes()
            refusal = subprocess.run(protected + ["--segments-json", str(root / "slots.json")], capture_output=True)
            self.assertEqual(refusal.returncode, 2)
            self.assertEqual((root / "short.wav").read_bytes(), original)


if __name__ == "__main__":
    unittest.main()

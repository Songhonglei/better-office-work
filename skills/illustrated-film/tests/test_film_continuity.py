"""Offline fixtures use edited audio time, including a speaking turn across a cut."""

import contextlib
import csv
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from film_continuity import main
from film_timing import digest, read, Timing


class Continuity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "review"

    def put(self, name, obj):
        (self.root / (name + ".json")).write_text(json.dumps(obj), encoding="utf-8")

    def cli(self, *args, code=0):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            actual = main(list(map(str, args)))
        self.assertEqual(code, actual, output.getvalue())
        return output.getvalue()

    def native(self):
        script = [dict(role="N", text="雨停了。"), dict(role="甲", text="走｜吧。")]
        self.put(
            "plan",
            dict(scenes=[dict(lines=script, shots=[dict(page=0), dict(page=7)])]),
        )
        takes = [dict(script[0], start=3, end=18), dict(script[1], start=24, end=72)]
        shots = [
            dict(scene=1, shot=1, page=0, start_frame=0, end_exclusive=45),
            dict(scene=1, shot=2, page=7, start_frame=45, end_exclusive=90),
        ]
        self.put("visual_review", dict(shots=shots, dialogue_takes=takes))
        self.put("dialogue-template", dict(cues=takes, fps=30))
        self.put(
            "timeline",
            dict(
                fps=30,
                scenes=[
                    dict(
                        start=0,
                        frames=90,
                        cues=[
                            dict(text="雨停了。", first=4, last=15),
                            dict(text="走", first=27, last=34),
                            dict(text="吧。", first=57, last=69),
                        ],
                    )
                ],
            ),
        )
        self.put(
            "transcript",
            dict(
                word_timestamps=[
                    dict(word="雨停了。", start=0.11, end=0.5),
                    dict(word="走", start=0.9, end=1.12),
                    dict(word="吧。", start=1.9, end=2.3),
                ]
            ),
        )

    def archive(self):
        self.put(
            "timeline",
            dict(
                fps=24,
                frames=72,
                shots=[
                    dict(page="A", start_frame=0, frames=48),
                    dict(page="B", start_frame=48, frames=24),
                ],
            ),
        )
        self.put(
            "ranges",
            [dict(page=1, role="甲", start=2400, end=24000, text="等。", ids=[1])],
        )
        self.put(
            "cues",
            [
                dict(page=1, start=3, end=23, text="等。"),
                dict(page=2, start=48, end=70, text="完"),
            ],
        )
        self.put("cards", [["完"]])
        self.event = dict(page=1, actor="甲", start=1.2, end=1.4, file="fx.wav")

    def wav(self, name, samples, amp=0, channels=1):
        with wave.open(str(self.root / name), "wb") as f:
            f.setparams((channels, 2, 24000, 0, "NONE", ""))
            f.writeframes(amp.to_bytes(2, "little", signed=True) * samples * channels)

    def check(self, *args, code=0):
        return self.cli("check", self.root, self.out, "--rate", 24000, *args, code=code)

    def test_prepare_then_actual_cuts_and_no_mid_take_gap(self):
        self.native()
        self.cli("prepare", self.root / "plan.json", self.root / "draft")
        self.assertIn("甲", (self.root / "draft/character.csv").read_text())
        self.check()
        with (self.out / "lip.csv").open(encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        self.assertEqual(
            [r[:4] for r in rows[1:]],
            [["1", "1", "3", "18"], ["1", "2", "24", "45"], ["2", "2", "45", "72"]],
        )
        self.assertEqual(rows[1][7], "查误跟读")
        self.assertEqual(
            list(Timing(self.root, 24000).windows(0.1)), [(2, 2, 60400, 69600)]
        )
        self.assertEqual(read(self.out / "audit.json")["human_review"], "pending")
        self.check(code=2)

    def test_current_renderer_timing_contract(self):
        # Exercise the real timeline writer and camera boundaries. Stub speech only.
        import numpy as np
        from unittest.mock import patch

        engine = Path(__file__).resolve().parents[3] / "better-open-montage"
        with patch.object(sys, "path", [str(engine), *sys.path]):
            from lib import illustrated_audio as audio
            from scripts.illustrated_film import attach_checks
        plan = dict(
            voices=audio.PRESETS,
            scenes=[
                dict(lines=[dict(role="N", text="天亮了。")], shots=[dict(page=0)]),
                dict(
                    lines=[dict(role="L", text="等｜我。")],
                    shots=[dict(page=1), dict(page=2, cue=2)],
                ),
            ],
        )
        book = dict(pages=[dict(no=i, sha256=str(i)) for i in range(3)])
        speech = self.root / "mock"
        speech.mkdir()
        for name in audio.FILES.values():
            (speech / name).touch()
        takes = []
        stub = [
            (np.zeros(43200, "f"), [("天亮了。", 1121, 39848)]),
            (np.zeros(60000, "f"), [("等", 2521, 18222), ("我。", 22131, 55102)]),
        ]
        with (
            patch.object(audio, "get_take", return_value=speech),
            patch.object(audio, "prepare", side_effect=stub),
        ):
            _, timeline, _ = audio.timeline(plan, speech, self.root, dialogue=takes)
        shots = attach_checks(book, plan, timeline)
        self.put("plan", plan)
        self.put(
            "visual_review",
            dict(
                shots=shots,
                dialogue_takes=takes,
                dry_sha256=digest(self.root / "dry.wav"),
            ),
        )
        self.put("dialogue-template", dict(fps=audio.FPS, cues=takes))
        self.cli("check", self.root, self.out)
        report = read(self.out / "audit.json")
        self.assertEqual(
            (report["shots"], report["takes"], report["lip_rows"]), (3, 2, 3)
        )

    def test_stale_template(self):
        self.native()
        self.put("dialogue-template", dict(cues=[]))
        self.assertIn("Stale dialogue", self.check(code=2))

    def test_stale_take_clock(self):
        self.native()
        v = read(self.root / "visual_review.json")
        v["dialogue_takes"][1]["end"] = 66
        self.put("visual_review", v)
        self.put("dialogue-template", dict(cues=v["dialogue_takes"]))
        self.assertIn("outside recording", self.check(code=2))

    def test_changed_native_plan(self):
        self.native()
        self.put("quality_report", dict(plan_sha256="outdated"))
        self.assertIn("Stale plan", self.check(code=2))

    def test_srt_and_manifest(self):
        self.archive()
        srt = self.root / "film.srt"
        srt.write_text(
            "1\n00:00:00,125 --> 00:00:00,958\n等。\n\n2\n00:00:02,000 --> 00:00:02,917\n完\n"
        )
        self.put("files", {p.name: digest(p) for p in self.root.iterdir()})
        srt.write_text(srt.read_text().replace("等", "停"))
        self.assertIn(
            "manifest",
            self.check(
                "--manifest", self.root / "files.json", "--base", self.root, code=2
            ),
        )
        self.assertIn("SRT", self.check(code=2))

    def test_card_not_an_audio_source(self):
        self.archive()
        self.assertEqual(
            list(Timing(self.root, 24000).windows(0.1)), [(1, 1, 26400, 45600)]
        )
        self.put("cards", [])
        self.assertIn("Unmapped", self.check(code=2))

    def test_invalid_events(self):
        self.archive()
        self.wav("fx.wav", 4800, 200)
        e = self.event
        for batch, reason in [
            ([e, e], "one event"),
            ([dict(e, start=1.05)], "window"),
            ([dict(e, end=2.1)], "window"),
            ([dict(e, page=2)], "window"),
            ([dict(e, file="../fx.wav")], "outside"),
            ([dict(e, actor=["甲", "乙"])], "performer"),
            ([dict(e, gap=0.1)], "stale gap"),
            ([dict(e, end=1.45)], "length"),
        ]:
            with self.subTest(reason=reason):
                self.put("events", batch)
                self.assertIn(
                    reason, self.check("--events", self.root / "events.json", code=2)
                )

    def test_isolated_preview_and_dry_guard(self):
        self.archive()
        self.wav("fx.wav", 4800, 200)
        self.wav("bed.wav", 72000, channels=2)
        self.wav("dry.wav", 72000, amp=2000)
        self.put("events", [self.event])
        args = [
            "--events",
            self.root / "events.json",
            "--bed",
            self.root / "bed.wav",
            "--curve",
            "linear",
        ]
        initial = digest(self.root / "bed.wav")
        self.assertIn("dry audio", self.check(*args, code=2))
        self.wav("dry.wav", 72000)
        self.check(*args)
        self.assertEqual(initial, digest(self.root / "bed.wav"))
        pcm = subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                self.out / "preview.wav",
                "-f",
                "s16le",
                "-",
            ]
        )
        self.assertEqual(
            pcm, b"\0" * 28800 * 4 + b"\xc8\0" * 4800 * 2 + b"\0" * 38400 * 4
        )

    def test_stream_lock_and_frames(self):
        a, b = self.root / "a.mp4", self.root / "b.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=gray:s=96x64:r=24:d=1",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=24000:d=1",
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                a,
            ],
            check=True,
        )
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-i",
                a,
                "-c:v",
                "copy",
                "-c:a",
                "alac",
                b,
            ],
            check=True,
        )
        self.cli("compare", a, b, "--keep", "video")
        self.cli("compare", a, b, "--keep", "audio", code=1)
        self.cli("compare", a, b, "--keep", "srt", code=2)
        self.cli("frames", a, self.root / "a.png", "--frames", "0,12,23")
        self.cli("frames", a, self.root / "b.png", "--frames", "0,24", code=2)
        self.cli(
            "frames",
            a,
            self.root / "c.png",
            "--frames",
            "1",
            "--crop",
            "96:64:1:1",
            code=2,
        )

    def test_restored_track_is_not_an_original(self):
        self.native()
        self.wav("restored-voice.wav", 72000)
        f = self.root / "restored-voice.wav"
        self.check("--dry", f, "--dry-source", "original", code=2)
        self.check("--dry", f)
        doc = read(self.out / "audit.json")
        self.assertEqual(doc["voice"]["file"], f.name)
        self.assertEqual(doc["voice"]["source"], "restored")
        self.assertEqual(doc["voice"]["sha256"], doc["sha256"]["dry.wav"])
        self.assertTrue(any("Recovered" in text for text in doc["limitations"]))

    def test_track_declarations_and_missing(self):
        self.native()
        self.check("--dry-source", "original", code=2)
        self.check()
        self.assertEqual(read(self.out / "audit.json")["voice"]["source"], "missing")
        self.wav("dry.wav", 72000)
        for source in ("unknown", "original", "processed", "restored"):
            self.out = self.root / source
            self.check(*([] if source == "unknown" else ["--dry-source", source]))
            self.assertEqual(read(self.out / "audit.json")["voice"]["source"], source)

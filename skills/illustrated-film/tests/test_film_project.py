"""Offline tests including a short real local H.264/AAC render."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import film_project as fp


class ProjectTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.root = self.tmp / "夜话"
        self.rev = self.tmp / "v1"
        self.rev.mkdir()
        self.spec = self.tmp / "input.json"
        self.file = "01·灯下/夜话.mp4"
        self.doc = {
            "title": "夜话",
            "episodes": [dict(number=1, name="灯下", video=self.file)],
            "files": {self.file: "v1/film.mp4"},
        }

    def sound(self, key):
        path = self.rev / key
        path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=240:sample_rate=24000:duration=0.2",
                path,
            ],
            check=True,
        )
        return path

    def make_video(self):
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=s=96x64:r=30",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=48000",
                "-t",
                "1",
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                self.rev / "film.mp4",
            ],
            check=True,
        )

    def write(self):
        self.spec.write_text(json.dumps(self.doc, ensure_ascii=False), encoding="utf-8")

    def test_init_repeat_and_second_episode(self):
        fp.initialize(self.root, 1, "灯下")
        guide = self.root / "00·共用资源/续作指南.md"
        guide.write_text("用户的指南")
        fp.initialize(self.root, 1, "灯下")
        fp.initialize(self.root, 2, "夜归")
        self.assertEqual(guide.read_text(), "用户的指南")
        self.assertTrue((self.root / "02·夜归/原画").is_dir())
        self.assertTrue((self.root / ".续作/01·灯下/整理草稿.json").is_file())

    def test_collect_and_verify(self):
        self.make_video()
        (self.rev / "timeline.json").write_text(
            json.dumps(
                dict(
                    fps=30,
                    frames=30,
                    scenes=[
                        dict(page=0, start=0, frames=12),
                        dict(page=1, start=12, end=30),
                    ],
                )
            )
        )
        (self.rev / "film.srt").write_text(
            "1\n00:00:00,000 --> 00:00:00,800\n</script>\n"
        )
        draft = self.tmp / "draft"
        fp.collect(self.rev, draft, "夜话", 1, "灯下")
        spec = draft / "整理草稿.json"
        fp.organize(self.root, spec)
        self.assertFalse(self.root.exists())
        fp.organize(self.root, spec, True)
        fp.organize(self.root, spec, True)
        self.assertEqual(len(list((self.root / "01·灯下/连环画").glob("*.png"))), 2)
        self.assertIn(r"\u003c/script>", (self.root / fp.INDEX).read_text())
        (self.root / "01·灯下/夜话·灯下.srt").write_text("tamper")
        with self.assertRaisesRegex(ValueError, "changed"):
            fp.verify(self.root)

    def test_standard_timeline_and_cast(self):
        self.make_video()

        def save(file, value):
            f = self.rev / file
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(value))

        save("timeline.json", dict(fps=30, scenes=[dict(start=0, frames=30)]))
        save(
            "visual_review.json",
            dict(shots=[dict(start_frame=0, end_exclusive=30, page=4)]),
        )
        save("book.json", dict(pages=[dict(no=4, title="选稿")]))
        save("takes/id/request.json", dict(input=dict(text="灯亮了", voice="sample")))
        self.sound("takes/id/voice.wav")
        save("takes/id/line.json", dict(role="N"))
        save("takes/next/request.json", dict(input=dict(text="天亮了", voice="sample")))
        self.sound("takes/next/second.flac")
        self.sound("dry.wav")
        save(
            "artifacts/production-narration.json",
            dict(
                takes=[
                    dict(
                        role="N",
                        audio="takes/id/voice.wav",
                        request="takes/id/request.json",
                    ),
                    dict(
                        role="N",
                        audio="takes/next/second.flac",
                        request="takes/next/request.json",
                    ),
                ]
            ),
        )
        draft = self.tmp / "draft"
        fp.collect(self.rev, draft, "夜话", 1, "灯下")
        doc = fp.read(draft / "整理草稿.json")
        self.assertEqual(doc["episodes"][0]["pages"][0]["name"], "选稿")
        self.assertEqual(doc["episodes"][0]["voices"][0]["name"], "旁白")
        fp.organize(self.root, draft / "整理草稿.json", True)
        self.assertTrue((self.root / doc["episodes"][0]["voices"][0]["clip"]).exists())
        self.assertEqual(len(doc["episodes"][0]["voices"]), 1)
        archived = self.root / ".续作/01·灯下/v1"
        for key in (
            "takes/id/voice.wav",
            "takes/id/line.json",
            "takes/next/second.flac",
            "dry.wav",
        ):
            self.assertEqual(
                (archived / key).read_bytes(), (self.rev / key).read_bytes()
            )

    def test_legacy_index_and_edited_index(self):
        self.make_video()
        self.root.mkdir()
        index = self.root / fp.INDEX
        index.write_text("原页")
        old = fp.sha(index)
        self.write()
        with self.assertRaisesRegex(ValueError, "Conflicts"):
            fp.organize(self.root, self.spec, True)
        fp.organize(self.root, self.spec, True, old)
        self.assertEqual((self.root / f".续作/目录备份/{old}.html").read_text(), "原页")
        index.write_text("手改")
        with self.assertRaisesRegex(ValueError, "Conflicts"):
            fp.organize(self.root, self.spec, True)
        self.assertEqual(index.read_text(), "手改")

    def test_path_and_symlink(self):
        self.root.mkdir()
        (self.root / "01·灯下").symlink_to(self.rev, target_is_directory=True)
        for key in ("../out", "01·灯下/../../out", "/outside", self.file):
            with self.assertRaises(ValueError):
                fp.safe(self.root, key)
        with self.assertRaises(ValueError):
            fp.initialize(self.root, 1, "../out")

    def test_conflict_prevents_copy(self):
        self.make_video()
        self.write()
        old = self.root / self.file
        old.parent.mkdir(parents=True)
        old.write_bytes(b"keep")
        with self.assertRaisesRegex(ValueError, "Conflicts"):
            fp.organize(self.root, self.spec, True)
        self.assertEqual(old.read_bytes(), b"keep")
        self.assertFalse((self.root / fp.CATALOG).exists())

    def test_invalid_jump(self):
        self.make_video()
        self.doc["episodes"][0]["jumps"] = [dict(name="片尾", time=1.5)]
        self.write()
        with self.assertRaisesRegex(ValueError, "Outside timeline"):
            fp.organize(self.root, self.spec, True)
        self.assertFalse(self.root.exists())

    def test_inconsistent_scene_boundaries(self):
        self.make_video()
        for start, frames in [(13, 17), (11, 19), (12, 19)]:
            (self.rev / "timeline.json").write_text(
                json.dumps(
                    dict(
                        fps=30,
                        scenes=[
                            dict(start=0, frames=12),
                            dict(start=start, frames=frames, end=30),
                        ],
                    )
                )
            )
            with self.assertRaisesRegex(ValueError, "frame range"):
                fp.collect(self.rev, self.tmp / "draft", "夜话", 1, "灯下")
            self.assertFalse((self.tmp / "draft").exists())

    def test_update_cannot_drop_an_episode(self):
        self.make_video()
        self.doc["episodes"].append(dict(number=2, name="第二集", video=self.file))
        self.write()
        fp.organize(self.root, self.spec, True)
        self.doc["episodes"].pop()
        self.write()
        with self.assertRaisesRegex(ValueError, "indexed episodes"):
            fp.organize(self.root, self.spec, True)
        self.assertEqual(len(fp.read(self.root / fp.CATALOG)["episodes"]), 2)

    def test_verify_catalog_and_html_are_consistent(self):
        self.make_video()
        self.write()
        fp.organize(self.root, self.spec, True)
        path = self.root / fp.CATALOG
        original = path.read_text()
        for field, value in [
            ("video", "missing.mp4"),
            ("name", "renamed"),
            ("number", 0),
            ("jumps", [dict(name="end", time=9)]),
            ("voices", [dict(clip="unlisted", name="旁白")]),
            ("links", {"pdf": "unknown"}),
            ("pages", [dict(name="封面", time=0, image="missing")]),
            ("subtitles", "missing.srt"),
        ]:
            with self.subTest(field=field):
                doc = json.loads(original)
                doc["episodes"][0][field] = value
                path.write_text(json.dumps(doc))
                with self.assertRaises(ValueError):
                    fp.verify(self.root)
        path.write_text(original)
        fp.verify(self.root)

    def take(self):
        import film_trials as ft

        self.make_video()
        self.raw = self.sound("takes/one/voice.wav")
        self.cfg = self.raw.with_name("request.json")
        self.seal = self.raw.with_name("receipt.json")
        line = dict(role="N", text="灯｜亮了。")
        plan = dict(voices=ft.audio.PRESETS, scenes=[dict(lines=[line])])
        ft.audio.save(self.rev / "plan.json", plan)
        ft.audio.save(self.cfg, ft.audio.scene_request(plan, {}, line))
        ft.audio.save(
            self.seal, {"voice.wav": fp.sha(self.raw), "request.json": fp.sha(self.cfg)}
        )
        ft.audio.save(
            self.rev / "timeline.json", dict(fps=30, scenes=[dict(start=0, frames=30)])
        )
        self.index = self.rev / "artifacts/production-narration.json"
        ft.audio.save(
            self.index,
            dict(
                takes=[
                    dict(
                        role="N",
                        audio="takes/one/voice.wav",
                        request="takes/one/request.json",
                    )
                ]
            ),
        )
        self.draft = self.tmp / "draft"

    def test_recording_replay_new_and_flat_indexes(self):
        import film_trials as ft
        from types import SimpleNamespace

        self.take()
        self.index.rename(self.rev / self.index.name)
        fp.collect(self.rev, self.draft, "夜话", 1, "灯下")
        fp.organize(self.root, self.draft / "整理草稿.json", True)
        archive = self.root / ".续作/01·灯下/v1"
        idx = archive / "artifacts" / self.index.name
        self.assertTrue(idx.is_file())
        args = SimpleNamespace(revision=archive)
        self.assertEqual(ft.audit(args), 0)
        legacy = archive / idx.name
        idx.rename(legacy)
        self.assertEqual(ft.audit(args), 0)
        idx.write_text(legacy.read_text())
        self.assertEqual(ft.audit(args), 0)
        legacy.write_text('{"takes":[]}')
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            ft.audit(args)

    def test_corrupt_recording_and_receipt(self):
        self.take()
        self.raw.write_bytes(b"broken")
        with self.assertRaisesRegex(ValueError, "receipt"):
            fp.collect(self.rev, self.draft, "夜话", 1, "灯下")
        self.seal.unlink()
        with self.assertRaisesRegex(ValueError, "Undecodable"):
            fp.collect(self.rev, self.draft, "夜话", 1, "灯下")
        self.assertFalse(self.draft.exists())

    def test_wrong_role_or_text(self):
        self.take()
        plan = self.rev / "plan.json"
        for line in [dict(role="甲", text="灯亮了。"), dict(role="N", text="灯灭了。")]:
            plan.write_text(json.dumps(dict(scenes=[dict(lines=[line])])))
            with self.assertRaisesRegex(ValueError, "mismatch at line"):
                fp.collect(self.rev, self.draft, "夜话", 1, "灯下")

    def test_unsealed_take_drift_after_collect(self):
        self.take()
        self.seal.unlink()
        fp.collect(self.rev, self.draft, "夜话", 1, "灯下")
        spec = self.draft / "整理草稿.json"
        self.assertTrue(fp.read(spec)["recording_review"]["limitations"])
        self.raw.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "changed since collection"):
            fp.organize(self.root, spec, True)
        self.assertFalse(self.root.exists())

    def test_streaming_header(self):
        from film_recordings import decode

        path = self.tmp / "voice.wav"
        header = bytes.fromhex(
            "52494646 bfffff7f 57415645 666d7420 10000000 01000100 c05d0000 80bb0000 02001000 64617461 9bffff7f"
        )
        path.write_bytes(header + b"\x01\x00" * 2400)
        decode(path)
        tts = self.tmp / "tts.json"
        tts.write_text(
            json.dumps(
                {
                    "events": [
                        {
                            "output": {
                                "type": "sentence-end",
                                "sentence": {"words": [{"end_time": 500}]},
                            }
                        }
                    ]
                }
            )
        )
        with self.assertRaisesRegex(ValueError, "Truncated"):
            decode(path, tts)
        path.write_bytes(header + b"x")
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            decode(path)

    def test_audit_rejects_corrupt_referenced_audio(self):
        import film_trials as ft
        from types import SimpleNamespace

        self.take()
        self.seal.unlink()
        self.raw.write_bytes(b"not a recording")
        with self.assertRaisesRegex(ValueError, "Undecodable"):
            ft.audit(SimpleNamespace(revision=self.rev))

    def test_take_cannot_pair_two_different_folders(self):
        self.take()
        extra = self.raw.parent.parent / "two/request.json"
        extra.parent.mkdir()
        extra.write_bytes(self.cfg.read_bytes())
        doc = fp.read(self.index)
        doc["takes"][0]["request"] = "takes/two/request.json"
        self.index.write_text(json.dumps(doc))
        with self.assertRaisesRegex(ValueError, "Mixed take"):
            fp.collect(self.rev, self.draft, "夜话", 1, "灯下")

    def test_mismatched_voice_track_in_review(self):
        self.take()
        self.sound("dry.wav")
        (self.rev / "visual_review.json").write_text(
            json.dumps({"dry_sha256": "0" * 64})
        )
        with self.assertRaisesRegex(ValueError, "different voice track"):
            fp.collect(self.rev, self.draft, "夜话", 1, "灯下")

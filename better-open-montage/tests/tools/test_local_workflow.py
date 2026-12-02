"""Workflow regressions: measured boundaries, cloud retry guards and local export."""
import contextlib
import io
import json
import os
import shutil
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

from scripts.align_narration import aligned_phrases
from scripts.sync_local_workflow import export
from scripts.prepare_upstream_update import reference_redirect_content


class LocalWorkflowTests(unittest.TestCase):
    def test_coarse_asr_unit_cannot_be_presented_as_measured_clause_boundaries(self):
        request = {"input": {"text": "昭君，出塞。"}}
        native = {"events": [{"output": {"type": "sentence-end", "sentence": {"words": [
            {"text": "昭君，"}, {"text": "出塞。"}]}}}]}
        asr = {"output": {"text": "昭君出塞", "sentence": {"words": [
            {"text": "昭君出塞", "begin_time": 0, "end_time": 1000}]}}}
        with self.assertRaisesRegex(ValueError, "splits an ASR unit"):
            aligned_phrases(request, native, asr, 600, {})

    def test_existing_synthesis_and_video_records_prevent_repeat_requests(self):
        from scripts import token_plan_speech, token_plan_video
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"TOKEN_PLAN_API_KEY": "fixture-no-prefix"}):
            root = Path(tmp)
            record = root / "pending.json"
            record.write_text('{"state":"submission_unknown"}')
            for module, arguments in [(token_plan_speech, ["synthesize", "--audio", str(root/"voice.wav"), "--result", str(record)]),
                                      (token_plan_video, ["submit", "--job", str(record)])]:
                with mock.patch("sys.argv", ["client", *arguments]), mock.patch.object(module.requests, "post") as post:
                    with self.assertRaises(SystemExit):
                        module.main()
                    post.assert_not_called()
            self.assertEqual(json.loads(record.read_text())["state"], "submission_unknown")

    def test_literal_key_with_no_sk_sp_prefix_is_accepted(self):
        from scripts import token_plan_speech
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {}, clear=True):
            root=Path(tmp)
            env=root/"fixture.env"
            env.write_text("TOKEN_PLAN_API_KEY='custom-key-$literal'\n")
            (root/"voice.wav").write_bytes(b"fixture audio")
            response=mock.Mock(ok=True,status_code=200)
            response.text=json.dumps({"output":{"text":"fixture", "sentence":{"words":[]}}})
            arguments=["speech","recognize","--audio",str(root/"voice.wav"),"--result",str(root/"result.json"),"--env-file",str(env)]
            with mock.patch("sys.argv",arguments), mock.patch.object(token_plan_speech.requests,"post",return_value=response) as post, contextlib.redirect_stdout(io.StringIO()):
                token_plan_speech.main()
            self.assertEqual(post.call_args.kwargs["headers"]["Authorization"],"Bearer custom-key-$literal")

    def test_export_preserves_code_and_fonts_excludes_private_and_optional_assets(self):
        def git(root,*args):
            return subprocess.check_output(["git","-C",str(root),*args],stderr=subprocess.PIPE)
        def init(root):
            root.mkdir()
            git(root,"init","-q")
            git(root,"config","user.name","Fixture")
            git(root,"config","user.email","fixture@example.invalid")
        with tempfile.TemporaryDirectory() as tmp:
            source, repo=Path(tmp)/"source",Path(tmp)/"repo"
            init(source)
            init(repo)
            profile=json.loads((Path(__file__).resolve().parents[2]/"UPSTREAM.json").read_text())
            metadata={"workflow_role":"local-corrected-workflow","prefix":"better-open-montage",
                      "excluded_video_extensions":[".mp4"],"excluded_path_globs":profile["excluded_path_globs"],
                      "skill_links":{".claude/skills":"../.agents/skills"},
                      "reference_redirects":{
                          ".agents/skills/avatar-video/references/voice.md":
                          ".agents/skills/heygen/references/voice.md"}}
            old_reference=next(iter(metadata["reference_redirects"]))
            canonical_reference=metadata["reference_redirects"][old_reference]
            (source/"UPSTREAM.json").write_text(json.dumps(metadata))
            (source/".gitignore").write_text(".env\nprojects/\n")
            (source/".env.example").write_text("TOKEN_PLAN_API_KEY=\n")
            (source/".env").write_text("private fixture key")
            (source/"workflow.py").write_text("local_fix = True\n")
            (source/"font.ttf").write_bytes(b"needed font")
            (source/"docs/images").mkdir(parents=True)
            (source/"docs/images/demo.png").write_bytes(b"optional screenshot")
            sample_paths=[".agents/skills/manimgl-best-practices/examples/added.py",
                          ".agents/skills/manimce-best-practices/examples/added.py",
                          ".agents/skills/hyperframes-animation/examples/added.html",
                          ".agents/skills/hyperframes-registry/examples/added.js",
                          ".agents/skills/remotion-to-hyperframes/assets/test-corpus/added.js",
                          ".cache/webpack/added.pack"]
            for name in sample_paths:
                path=source/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text("new upstream example must not return")
            for name in (old_reference,canonical_reference):
                path=source/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text("full canonical guide\n"*80)
            for name in (".cursor/rules/new.mdc", ".github/workflows/new.yml"):
                path=source/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text("tracked source config must not export")
            for folder in (".agents/skills/voice", ".claude/skills/voice"):
                (source/folder).mkdir(parents=True)
                (source/folder/"SKILL.md").write_text("canonical voice guide")
            git(source,"add",".")
            git(source,"commit","-qm","local source")
            shutil.rmtree(source/".claude/skills")
            (source/".claude/skills").symlink_to("../.agents/skills",target_is_directory=True)
            destination=repo/"better-open-montage"
            (destination/"docs/images").mkdir(parents=True)
            (destination/"docs/images/demo.png").write_bytes(b"old screenshot")
            (destination/".claude/skills/voice").mkdir(parents=True)
            (destination/".claude/skills/voice/SKILL.md").write_text("old copied guide")
            (destination/old_reference).parent.mkdir(parents=True,exist_ok=True)
            (destination/old_reference).write_text("old copied guide\n"*80)
            for name in (".cursor/rules/old.mdc", ".github/workflows/old.yml"):
                path=destination/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text("stale nested config")
            outer_ci=repo/".github/workflows/keep.yml"
            outer_ci.parent.mkdir(parents=True)
            outer_ci.write_text("keep outer repository CI")
            git(repo,"add",".")
            git(repo,"commit","-qm","previous export")
            (repo/"unrelated-plan.md").write_text("leave this alone")
            result=export(source,destination)
            self.assertFalse(result["apply"])
            self.assertTrue((destination/"docs/images/demo.png").exists())
            unknown=destination/".claude/skills/private-note.md"
            unknown.write_text("untracked user content")
            with self.assertRaisesRegex(ValueError,"Untracked skill content"):
                export(source,destination,True)
            self.assertEqual((destination/".claude/skills/voice/SKILL.md").read_text(),"old copied guide")
            unknown.unlink()
            result=export(source,destination,True)
            self.assertFalse((destination/"docs/images/demo.png").exists())
            self.assertFalse((destination/".env").exists())
            self.assertFalse((destination/".cursor/rules/old.mdc").exists())
            self.assertFalse((destination/".github/workflows/old.yml").exists())
            self.assertFalse((destination/".cursor/rules/new.mdc").exists())
            self.assertFalse((destination/".github/workflows/new.yml").exists())
            self.assertTrue(all(not (destination/name).exists() for name in sample_paths))
            entry=(destination/old_reference).read_text()
            self.assertNotIn("full canonical guide",entry)
            self.assertIn("../../heygen/references/voice.md",entry)
            self.assertEqual((destination/canonical_reference).read_text(),"full canonical guide\n"*80)
            with self.assertRaises(ValueError):
                reference_redirect_content(old_reference,"../../private.md")
            self.assertEqual(outer_ci.read_text(),"keep outer repository CI")
            self.assertEqual((destination/"font.ttf").read_bytes(),b"needed font")
            self.assertTrue((destination/".env.example").exists())
            self.assertTrue((destination/".claude/skills").is_symlink())
            self.assertEqual((destination/".claude/skills/voice/SKILL.md").read_text(),"canonical voice guide")
            self.assertEqual((repo/"unrelated-plan.md").read_text(),"leave this alone")
            with self.assertRaisesRegex(ValueError,"tracked changes"):
                export(source,destination,True)
            with self.assertRaisesRegex(ValueError,"never the repository root"):
                export(source,repo)
            git(repo,"add","-A","--","better-open-montage")
            git(repo,"commit","-qm","deduplicated export")
            (source/old_reference).write_text("reintroduced full duplicate\n"*100)
            repeated=export(source,destination,True)
            self.assertFalse(repeated["reference_redirects"])
            self.assertEqual((destination/old_reference).read_text(),entry)
            clone=Path(tmp)/"clone"
            git(repo,"clone","--quiet","--no-hardlinks",str(repo),str(clone))
            alias=clone/"better-open-montage/.claude/skills"
            self.assertTrue(alias.is_symlink())
            self.assertEqual(os.readlink(alias),"../.agents/skills")
            self.assertEqual((alias/"voice/SKILL.md").read_text(),"canonical voice guide")
            self.assertFalse((clone/"better-open-montage/.cursor").exists())
            self.assertFalse((clone/"better-open-montage/.github").exists())
            self.assertEqual((clone/".github/workflows/keep.yml").read_text(),"keep outer repository CI")
            self.assertEqual((clone/"better-open-montage"/old_reference).read_text(),entry)
            self.assertTrue(all(not (clone/"better-open-montage"/name).exists() for name in sample_paths))


if __name__ == "__main__":
    unittest.main()

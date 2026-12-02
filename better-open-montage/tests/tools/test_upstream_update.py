"""Exercise real Git patch application and preservation of local enhancements."""
import json
import subprocess
import tempfile
from pathlib import Path
import unittest

from scripts.prepare_upstream_update import prepare, reference_redirect_content


class FilteredUpgradeTests(unittest.TestCase):
    def test_video_filter_and_three_way_local_change_preservation(self):
        def git(root, *args):
            return subprocess.check_output(["git", "-C", str(root), *args], stderr=subprocess.PIPE).decode().strip()

        def init(root):
            root.mkdir()
            git(root, "init", "-q")
            git(root, "config", "user.name", "Fixture")
            git(root, "config", "user.email", "fixture@example.invalid")

        with tempfile.TemporaryDirectory() as tmp:
            profile=json.loads((Path(__file__).resolve().parents[2]/"UPSTREAM.json").read_text())
            old_reference=next(iter(profile["reference_redirects"]))
            canonical_reference=profile["reference_redirects"][old_reference]
            sample_paths=[".agents/skills/manimgl-best-practices/examples/new.py",
                          ".agents/skills/manimce-best-practices/examples/new.py",
                          ".agents/skills/hyperframes-animation/examples/new.html",
                          ".agents/skills/hyperframes-registry/examples/new.js",
                          ".agents/skills/remotion-to-hyperframes/assets/test-corpus/new.js",
                          ".cache/webpack/new.pack"]
            upstream, target = Path(tmp)/"upstream", Path(tmp)/"target"
            init(upstream)
            git(upstream, "remote", "add", "origin", "https://github.com/OpenMontageInc/OpenMontage.git")
            base_text = "value = 1\n" + "\n".join(f"# context {n}" for n in range(30)) + "\n"
            (upstream/"tool.py").write_text(base_text)
            (upstream/"demo.mp4").write_bytes(b"omitted base video")
            (upstream/"README.md").write_text("upstream promotion")
            for name in (old_reference,canonical_reference):
                path=upstream/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text("base guide\n")
            for name in (".cursor/rules/existing.mdc", ".github/workflows/existing.yml"):
                path=upstream/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text("old upstream config")
            git(upstream, "add", ".")
            git(upstream, "commit", "-qm", "base")
            base = git(upstream, "rev-parse", "HEAD")
            (upstream/"tool.py").write_text(base_text.replace("value = 1", "value = 2"))
            (upstream/"demo.mp4").write_bytes(b"omitted revised video")
            (upstream/"NEW.MP4").write_bytes(b"omitted uppercase video")
            (upstream/"README.md").write_text("new promotion with an embedded video")
            (upstream/"docs/images").mkdir(parents=True)
            (upstream/"docs/images/screenshot.png").write_bytes(b"optional screenshot")
            (upstream/".claude/skills/voice").mkdir(parents=True)
            (upstream/".claude/skills/voice/SKILL.md").write_text("upstream copied guide must not return")
            (upstream/old_reference).write_text("reintroduced copied full guide\n")
            (upstream/canonical_reference).write_text("updated canonical guide\n")
            for name in sample_paths:
                path=upstream/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text("new upstream sample must not return")
            for name in (".cursor/rules/existing.mdc", ".github/workflows/existing.yml",
                         ".cursor/commands/new.md", ".github/ISSUE_TEMPLATE/new.yml"):
                path=upstream/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text("updated or added upstream config must not return")
            git(upstream, "add", ".")
            git(upstream, "commit", "-qm", "upgrade")
            metadata = {"imported_commit":base, "upstream_repository":"official",
                        "excluded_video_extensions":[".mp4", ".webm"],
                        "excluded_path_globs":profile["excluded_path_globs"],
                        "skill_links":{".claude/skills":"../.agents/skills"},
                        "reference_redirects":profile["reference_redirects"],
                        "local_owned_paths":["README.md"]}
            patch, result = prepare(upstream, metadata, "HEAD")
            self.assertEqual(result["included_changed_paths"], [canonical_reference,"tool.py"])
            self.assertEqual(len(result["excluded_videos"]), 2)
            excluded={item["path"] for item in result["excluded_resources"]}
            self.assertTrue({"docs/images/screenshot.png", ".cursor/commands/new.md",
                             ".github/ISSUE_TEMPLATE/new.yml", ".cursor/rules/existing.mdc",
                             ".github/workflows/existing.yml"}.issubset(excluded))
            init(target)
            prefix=target/"better-open-montage"
            prefix.mkdir()
            (prefix/"tool.py").write_text(base_text)
            for name,content in [(canonical_reference,b"base guide\n"),
                                 (old_reference,reference_redirect_content(old_reference,canonical_reference))]:
                path=prefix/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(content)
            git(target, "add", ".")
            git(target, "commit", "-qm", "vendor snapshot")
            (prefix/"tool.py").write_text(base_text + "local_sync_fix = True\n")
            git(target, "commit", "-qam", "local enhancement")
            patch_path=Path(tmp)/"upgrade.patch"
            patch_path.write_bytes(patch)
            git(target, "apply", "--3way", "--directory=better-open-montage", str(patch_path))
            merged=(prefix/"tool.py").read_text()
            self.assertIn("value = 2", merged)
            self.assertIn("local_sync_fix = True", merged)
            self.assertFalse((prefix/"demo.mp4").exists())
            self.assertFalse((prefix/".cursor").exists())
            self.assertFalse((prefix/".github").exists())
            self.assertTrue(all(not (prefix/name).exists() for name in sample_paths))
            self.assertEqual((prefix/canonical_reference).read_text(),"updated canonical guide\n")
            self.assertEqual((prefix/old_reference).read_bytes(),reference_redirect_content(old_reference,canonical_reference))


if __name__ == "__main__":
    unittest.main()

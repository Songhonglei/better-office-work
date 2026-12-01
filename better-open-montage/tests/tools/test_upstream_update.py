"""Exercise real Git patch application and preservation of local enhancements."""
import subprocess
import tempfile
from pathlib import Path
import unittest

from scripts.prepare_upstream_update import prepare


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
            upstream, target = Path(tmp)/"upstream", Path(tmp)/"target"
            init(upstream)
            git(upstream, "remote", "add", "origin", "https://github.com/OpenMontageInc/OpenMontage.git")
            base_text = "value = 1\n" + "\n".join(f"# context {n}" for n in range(30)) + "\n"
            (upstream/"tool.py").write_text(base_text)
            (upstream/"demo.mp4").write_bytes(b"omitted base video")
            (upstream/"README.md").write_text("upstream promotion")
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
            git(upstream, "add", ".")
            git(upstream, "commit", "-qm", "upgrade")
            metadata = {"imported_commit":base, "upstream_repository":"official",
                        "excluded_video_extensions":[".mp4", ".webm"],
                        "excluded_path_globs":["docs/images/**"],
                        "skill_links":{".claude/skills":"../.agents/skills"},
                        "local_owned_paths":["README.md"]}
            patch, result = prepare(upstream, metadata, "HEAD")
            self.assertEqual(result["included_changed_paths"], ["tool.py"])
            self.assertEqual(len(result["excluded_videos"]), 2)
            self.assertEqual(len(result["excluded_resources"]), 3)
            init(target)
            prefix=target/"better-open-montage"
            prefix.mkdir()
            (prefix/"tool.py").write_text(base_text)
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


if __name__ == "__main__":
    unittest.main()

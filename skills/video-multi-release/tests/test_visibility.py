"""No platform access. Use an isolated browser profile for a local DOM fixture."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from visibility import classify, resolve


class VisibilityTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.video = self.root / "film.mp4"
        self.video.write_bytes(b"standalone")

    def test_risk(self):
        self.assertEqual(classify("standard", "双女主，女性故事"), "standard")
        self.assertEqual(classify("standard", "确认发布文艺竞赛版"), "sensitive")
        self.assertEqual(classify("uncertain", "标题"), "uncertain")
        with self.assertRaises(ValueError):
            classify("public", "")

    def test_sensitive_derivatives_and_renames(self):
        guard = self.root / "private-only"
        copy = self.root / "web.mp4"
        copy.write_bytes(b"resized")
        self.assertEqual(resolve(self.video, copy, "sensitive", "", guard), "sensitive")
        renamed = copy.rename(self.root / "renamed.mp4")
        for path in (self.video, renamed):
            self.assertEqual(resolve(path, path, "standard", "", guard), "sensitive")

    def test_release_entry(self):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                        "color=c=white:s=64x64:d=2", str(self.video)], check=True)
        stub = self.root / "ego-browser"
        stub.write_text("""#!/bin/sh
cat > "$CAPTURE"
node --input-type=module --check < "$CAPTURE" || exit 42
echo 'audience_checked: self'
if grep -q '"mode": *"publish"' "$CAPTURE"; then
    [ "$MISS_CHECK" = 1 ] || echo 'audience_checked: self'
    echo '=== OK (submitted_pending_visibility) ==='
else
    echo '=== OK (stage) ==='
fi
""")
        stub.chmod(0o700)
        capture = self.root / "captured.js"
        env = dict(PATH=str(self.root)+os.pathsep+os.environ["PATH"], HOME=str(self.root),
                   VIDEO=str(self.video), TITLE='测试', CAPTURE=str(capture), BGM_NOTICE='0',
                   PLATFORMS='xhs', WB_SKILLS_DATA=str(self.root))
        def run(expected=0, **options):
            result = subprocess.run(["bash", str(SCRIPTS / "release.sh")], env={**env, **options},
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            self.assertEqual(result.returncode, expected, result.stdout[-1000:])
            return json.loads(capture.read_text().splitlines()[0].split(" = ", 1)[1].rstrip(";"))
        run(expected=41, MODE="publish", MISS_CHECK="1")
        self.assertEqual(run(MODE="publish")["contentRisk"], "uncertain")
        self.assertEqual(run(CONTENT_RISK="standard")["contentRisk"], "standard")
        self.assertEqual(run(CONTENT_RISK="sensitive", PLATFORMS="douyin")["contentRisk"], "sensitive")
        params = run(FINISH="1", SPACE_ID="7", CONTENT_RISK="standard", PLATFORMS="channels")
        self.assertTrue(params["finish"])
        self.assertEqual(params["mode"], "publish")
        self.assertEqual(params["contentRisk"], "sensitive")
        receipt = json.loads((self.root / 'publish_log.jsonl').read_text().splitlines()[-1])
        self.assertEqual(receipt['required_visibility'], 'self')
        self.assertEqual(receipt['state'], 'submitted_pending_visibility')

    def test_browser_controls(self):
        browser = (shutil.which("chromium") or shutil.which("google-chrome")
                   or "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        if not Path(browser).exists():
            self.skipTest("No local headless Chromium")
        fixture = self.root / "audience.html"
        fixture.write_text('<meta charset="utf-8"><body><script>' +
                           (SCRIPTS / 'visibility.mjs').read_text() +
                           (SCRIPTS.parent / 'tests/visibility_fixture.js').read_text() +
                           '</script></body>')
        result = subprocess.run([browser, "--headless", "--disable-gpu", "--disable-background-networking",
                                 "--no-first-run", "--no-default-browser-check",
                                 "--user-data-dir=" + str(self.root / "profile"),
                                 "--virtual-time-budget=10000", "--dump-dom", fixture.as_uri()],
                                text=True, capture_output=True, timeout=45)
        self.assertIn('<body>PASS</body>', result.stdout, result.stdout[-400:] + result.stderr[-320:])

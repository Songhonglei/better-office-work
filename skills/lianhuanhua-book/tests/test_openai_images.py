"""OpenAI Images route coverage using a loopback mock with no paid calls."""
import base64
import http.server
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

from test_partner import png

SKILL = Path(__file__).resolve().parent.parent
KEY = "sk-proj-" + "synthetic_fixture_" * 3


class ImagesMock(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.requests.append((self.path, dict(self.headers), raw))
        if self.server.disconnect:
            self.close_connection = True
            return
        if self.server.before_reply:
            self.server.before_reply()
        body = json.dumps({
            "data": [{"b64_json": base64.b64encode(self.server.raw).decode()}],
            "usage": {"input_tokens_details": {"text_tokens": 100, "image_tokens": 0}, "output_tokens": 1375},
        }).encode()
        if self.server.status != 200:
            body = json.dumps({"error": {"message": KEY}}).encode()
        self.send_response(self.server.status)
        self.send_header("X-Request-Id", "req_testing123")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class OpenAIImages(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "book"
        subprocess.run([sys.executable, str(SKILL / "pipeline/init_project.py"), str(self.root)],
                       check=True, capture_output=True)
        self.story_path = self.root / "stories/test-book.json"
        self.story = {"slug": "test-book", "title": "Test", "book": "Test", "style": "lianhuanhua-baimiao",
                      "cast": [], "page_count": 2,
                      "output": {"width": 1536, "height": 1024, "fit": "strict"},
                      "pages": [{"no": 0, "kind": "cover", "title": "Cover", "who": [],
                                 "scene": "An empty road in moonlight", "caption": ""},
                                {"no": 1, "kind": "page", "title": "Road", "who": [],
                                 "scene": "A wooded hill", "caption": "Night falls."}]}
        self.write_story()
        self.book = self.root / "assets/images/test-book"
        self.progress = self.book / "progress.json"
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), ImagesMock)
        server.requests, server.disconnect, server.before_reply = [], False, None
        server.raw = png()
        server.status = 200
        self.mock = server
        self.root_url = f"http://127.0.0.1:{server.server_port}/v1/images"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def write_story(self):
        self.story_path.write_text(json.dumps(self.story))

    def cli(self, *args, success=True, key=KEY, page=0):
        # Execute the normal main(), substituting only the hard-coded endpoint in this process.
        wrapper = ("import openai_images;"
                   f"openai_images.API_ROOT={self.root_url!r};"
                   "openai_images.main()")
        command = [sys.executable, "-c", wrapper, "--slug", "test-book", "--page", str(page), *args]
        env = dict(os.environ, OPENAI_API_KEY=key, PYTHONPATH=str(self.root / "pipeline"))
        result = subprocess.run(command, env=env, cwd=self.root, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        self.assertNotIn(KEY, result.stdout + result.stderr)
        return result

    def paid(self, *args, **kwargs):
        return self.cli("--quality", "medium", "--allow-paid", "--budget-usd", "0.10", *args, **kwargs)

    def row(self, page=0):
        return json.loads(self.progress.read_text())["pages"][str(page)]

    def progress_cli(self, *args, success=True):
        result = subprocess.run([sys.executable, "pipeline/progress.py", "--slug", "test-book", *args],
                                cwd=self.root, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result

    def test_offline_preview_missing_key_and_usd_gate_create_no_request(self):
        preview = json.loads(self.cli("--quality", "medium", "--dry-run", key="").stdout)
        self.assertEqual((preview["request"]["size"], preview["references"], preview["request"]["n"]),
                         ("1536x1024", 0, 1))
        self.assertEqual(preview["published_output_usd"], "0.041")
        self.assertEqual(preview["suggested_reservation_usd"], "0.05")
        self.cli("--quality", "medium", success=False)
        self.cli("--quality", "medium", "--allow-paid", "--budget-usd", "0.01", success=False)
        self.cli("--quality", "medium", "--allow-paid", "--budget-usd", "Infinity", success=False)
        self.paid(success=False, key="")
        self.assertEqual(self.mock.requests, [])
        self.assertFalse(self.progress.exists())

    def test_one_generation_archives_usage_and_is_idempotent(self):
        self.paid()
        self.cli("--resume", key="")
        self.assertEqual(len(self.mock.requests), 1)
        path, headers, raw = self.mock.requests[0]
        headers = {name.lower(): value for name, value in headers.items()}
        body = json.loads(raw)
        self.assertEqual((path, body["model"], body["n"]), ("/v1/images/generations", "gpt-image-2", 1))
        self.assertEqual(headers["authorization"], "Bearer " + KEY)
        row = self.row()
        self.assertEqual(len(row["versions"]), 1)
        version = row["versions"][0]
        self.assertEqual((version["backend"], version["review"]), ("openai-images", "pending"))
        meta = version["metadata"]
        self.assertEqual(meta["prompt_id"], headers["x-client-request-id"])
        self.assertEqual(meta["request_id"], "req_testing123")
        self.assertEqual(meta["usage_cost_estimate_usd"], "0.041750")
        self.assertEqual(meta["billing_status"], "unknown")
        self.assertEqual(meta["actual_size"], [1536, 1024])
        for file in self.book.rglob("*"):
            if file.is_file():
                self.assertNotIn(KEY.encode(), file.read_bytes())

    def test_references_use_one_edit_and_keep_selected_qwen_page(self):
        art = self.root / "cover.png"
        art.write_bytes(png(color="blue"))
        original = self.progress_cli("import", "--page", "0", "--file", str(art), "--backend", "qwen-q6").stdout.strip()
        self.progress_cli("approve", "--page", "0", "--note", "Synthetic review")
        self.story["cast"] = [{"name": "Traveler", "anchor": "dark coat", "reference": "traveler.png"}]
        self.story["pages"][1]["who"] = ["Traveler"]
        self.story["pages"][1]["page_refs"] = [{"page": 0, "version": original,
                                               "preserve": "the road", "change": "add a traveler"}]
        (self.book / "cast").mkdir()
        (self.book / "cast/traveler.png").write_bytes(png((128, 128)))
        self.write_story()
        self.paid(page=1)
        self.assertEqual(self.row()["selected"], original)
        path, _, body = self.mock.requests[0]
        self.assertEqual(path, "/v1/images/edits")
        self.assertEqual(body.count(b'name="image[]"'), 2)
        self.assertIn(b'filename="reference_1.png"', body)
        self.assertIn(b'filename="reference_2.jpg"', body)
        self.assertNotIn(b"input_fidelity", body)

    def test_disconnect_preserves_request_and_blocks_retry_until_reconciliation(self):
        self.mock.disconnect = True
        self.paid(success=False)
        job = self.row()["job"]
        self.assertEqual((job["status"], job["billing_status"]), ("uncertain", "unknown"))
        self.cli("--resume", success=False, key="")
        self.paid(success=False)
        self.progress_cli("forget-job", "--page", "0", "--note", "try", success=False)
        self.progress_cli("settle-paid", "--page", "0", "--billing", "not-charged", "--note", "Mock usage checked")
        self.assertEqual(len(self.mock.requests), 1)
        self.assertEqual(self.row()["abandoned_jobs"][0]["billing_status"], "not-charged")

    def test_http_error_body_stays_private_and_keeps_request_id(self):
        self.mock.status = 401
        result = self.paid(success=False)
        self.assertIn("OpenAI HTTP 401", result.stderr)
        job = self.row()["job"]
        self.assertEqual((job["http_status"], job["request_id"]), (401, "req_testing123"))
        self.assertEqual(len(self.mock.requests), 1)
        self.assertNotIn(KEY.encode(), self.progress.read_bytes())

    def test_changed_context_recovers_only_local_image(self):
        first = self.story["pages"][0]["scene"]
        def change():
            self.story["pages"][0]["scene"] = "Changed during generation"
            self.write_story()
        self.mock.before_reply = change
        self.paid(success=False)
        self.assertEqual(self.row()["job"]["status"], "downloaded")
        self.assertFalse(self.row()["versions"])
        self.story["pages"][0]["scene"] = first
        self.write_story()
        self.cli("--resume", key="")
        self.assertEqual(len(self.mock.requests), 1)
        self.assertEqual(len(self.row()["versions"]), 1)

    def test_wrong_size_is_rejected_without_an_archive(self):
        self.mock.raw = png((128, 128))
        self.paid(success=False)
        self.assertEqual(self.row()["job"]["status"], "invalid_output")
        self.assertEqual(self.row()["versions"], [])
        self.assertFalse(list(self.book.rglob("output.image")))


if __name__ == "__main__":
    unittest.main()

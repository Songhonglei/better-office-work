"""Paid-path regressions with a loopback fake and synthetic images."""
import copy
import hashlib
import http.server
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

from PIL import Image, PngImagePlugin

SKILL = Path(__file__).resolve().parent.parent
NODE = "OpenAIGPTImageNodeV2"
SECRET = "comfyui-" + "x" * 46
BADGE = "simulated Comfy price schema"

SCHEMAS = {
    NODE: {
        "api_node": True,
        "input": {"required": {
            "prompt": ["STRING", {}],
            "model": ["COMFY_DYNAMICCOMBO_V3", {"options": [{"key": "gpt-image-2",
                "inputs": {"required": {
                    "size": ["COMBO", {"options": ["1536x1024"]}],
                    "quality": ["COMBO", {"options": ["low", "medium"]}],
                    "background": ["COMBO", {"options": ["opaque"]}],
                    "custom_width": ["INT", {"min": 480, "max": 3840, "step": 16}],
                    "custom_height": ["INT", {"min": 480, "max": 3840, "step": 16}],
                    "images": ["COMFY_AUTOGROW_V3", {"template": {"input": {"required": {"image": ["IMAGE", {}]}},
                        "names": ["image_1", "image_2", "image_3"], "min": 0}}],
                }}}]}],
            "n": ["INT", {"min": 1, "max": 1}],
            "seed": ["INT", {"min": 0, "max": 4294967295}],
        }},
        "output": ["IMAGE"],
        "price_badge": {"expr": BADGE},
    },
    "LoadImage": {"input": {"required": {"image": [["mock.png"], {"image_upload": True}]}}},
    "SaveImage": {"output_node": True, "input": {"required": {"images": ["IMAGE", {}]}}},
}


def png(size=(1536, 1024), color="gray", metadata=None):
    image = Image.new("RGB", size, color)
    out = io.BytesIO()
    image.save(out, "PNG", pnginfo=metadata)
    return out.getvalue()


class ComfyMock(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def respond(self, content, code=200):
        if not isinstance(content, bytes):
            content = json.dumps(content).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_POST(self):
        server = self.server
        server.calls.append(("POST", self.path))
        data = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/upload/image":
            filename = data.split(b'filename="', 1)[1].split(b'"', 1)[0].decode()
            server.uploads.append(filename)
            self.respond({"name": filename, "subfolder": ""})
            return
        body = json.loads(data)
        server.requests.append(body)
        server.prompt_id = body["prompt_id"]
        if server.gate is not None:
            server.gate.wait(5)
        if server.lost:
            self.close_connection = True
            return
        if server.leak_error:
            self.respond({"error": SECRET}, 503)
            return
        self.respond({"prompt_id": server.prompt_id})

    def do_GET(self):
        server = self.server
        server.calls.append(("GET", self.path))
        jid = server.prompt_id
        if self.path == "/system_stats":
            self.respond({"system": {"comfyui_version": "0.42.0"}})
        elif self.path.startswith("/object_info/"):
            node = self.path.rsplit("/", 1)[1]
            self.respond({node: server.schemas[node]} if node in server.schemas else {})
        elif self.path == "/queue":
            running = [[0, jid]] if jid and server.known and not server.ready else []
            self.respond({"queue_running": running, "queue_pending": []})
        elif self.path == f"/history/{jid}":
            if jid and server.known and server.ready:
                image = {"filename": "result.png", "subfolder": "", "type": "output"}
                self.respond({jid: {"status": {"completed": True}, "outputs": {"8": {"images": [image] * server.images}}}})
            else:
                self.respond({})
        elif self.path.startswith("/view?"):
            self.respond(server.output, 503 if server.download_failure else 200)
        else:
            self.respond({}, 404)


class Partner(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name) / "project"
        subprocess.run([sys.executable, str(SKILL / "pipeline/init_project.py"), str(self.root)],
                       check=True, capture_output=True)
        self.book = self.root / "assets/images/test-book"
        self.story_file = self.root / "stories/test-book.json"
        self.story = {"slug": "test-book", "title": "Test", "book": "Test", "author": "Example", "style": "lianhuanhua-baimiao",
                      "cast": [], "page_count": 4, "generation": {"width": 1248, "height": 832},
                      "output": {"width": 1536, "height": 1024, "fit": "strict"},
                      "pages": [dict(no=i, kind="cover" if i == 0 else "page", title=f"P{i}", who=[],
                                     caption="caption", scene="mountain scene") for i in range(4)]}
        self.save_story()
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), ComfyMock)
        self.fake = server
        self.server = f"http://127.0.0.1:{server.server_port}"
        server.schemas = copy.deepcopy(SCHEMAS)
        server.calls, server.requests, server.uploads = [], [], []
        server.output = png()
        server.images = 1
        server.prompt_id = None
        server.gate = None
        server.known = server.ready = True
        server.lost = server.leak_error = server.download_failure = False
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def save_story(self):
        self.story_file.write_text(json.dumps(self.story))

    def options(self, key):
        env = dict(os.environ, COMFY_ACCOUNT_API_KEY=key, PYTHONPATH=str(self.root / "pipeline"))
        return {"cwd": self.root, "env": env, "text": True, "capture_output": True, "timeout": 10}

    def command(self, module, *args):
        if module == "comfyui":
            # Pin the fake's price metadata. The production signature is checked against real ComfyUI in smoke testing.
            wrapper = ("import hashlib, runpy, comfyui_gpt;"
                       f"comfyui_gpt.BADGE_SHA=hashlib.sha256({BADGE!r}.encode()).hexdigest();"
                       "runpy.run_path('pipeline/comfyui.py', run_name='__main__')")
            return [sys.executable, "-c", wrapper, "--slug", "test-book", *args]
        return [sys.executable, f"pipeline/{module}.py", "--slug", "test-book", *args]

    def cli(self, module, *args, success=True, key=SECRET):
        result = subprocess.run(self.command(module, *args), **self.options(key))
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        self.assertNotIn(SECRET, result.stdout + result.stderr)
        return result

    def gpt(self, *args, page=0, **kwargs):
        return self.cli("comfyui", "--preset", "gpt-image", "--page", str(page), "--server", self.server,
                        *args, **kwargs)

    def paid(self, *args, **kwargs):
        return self.gpt("--model", "gpt-image-2", "--quality", "medium", "--allow-paid",
                        "--max-jobs", "1", "--budget-credits", "60", *args, **kwargs)

    def row(self, page=0):
        return json.loads((self.book / "progress.json").read_text())["pages"][str(page)]

    def with_references(self, count, *, page=1):
        path = self.book / "cast"
        path.mkdir(parents=True, exist_ok=True)
        names = [f"Character-{i}" for i in range(count)]
        for i, name in enumerate(names):
            (path / f"{i}.png").write_bytes(png((128, 128), color=(i, 0, 0)))
        self.story["cast"] = [dict(name=name, anchor=f"portrait {i}", reference=f"{i}.png")
                              for i, name in enumerate(names)]
        self.story["pages"][page]["who"] = list(reversed(names))
        self.save_story()

    def test_offline_preview_and_actual_dynamic_read_only_probe_for_zero_through_three_references(self):
        base = ("--model", "gpt-image-2", "--quality", "medium")
        for count in range(4):
            with self.subTest(count=count):
                self.with_references(count)
                self.fake.calls.clear()
                graph = json.loads(self.gpt(*base, "--dry-run", page=1).stdout)
                inputs = graph["1"]["inputs"]
                self.assertEqual(inputs["model.size"], "1536x1024")
                self.assertEqual(inputs["n"], 1)
                self.assertEqual((inputs["model.custom_width"], inputs["model.custom_height"]), (1536, 1024))
                self.assertEqual(len([key for key in inputs if "model.images." in key]), count)
                if count:
                    self.assertIn(f"参考图 1 对应人物「Character-{count-1}」", inputs["prompt"])
                    self.assertEqual(graph[inputs["model.images.image_1"][0]]["class_type"], "LoadImage")
                estimate = json.loads(self.gpt(*base, "--estimate", page=1).stdout)
                self.assertEqual(estimate["pages"][0]["references"], count)
                self.assertFalse(estimate["provider_hard_cap"])
                self.assertEqual(self.fake.calls, [])
                self.gpt(*base, "--probe", page=1, key="")
                self.assertTrue(all(method == "GET" and route.startswith("/object_info/")
                                    for method, route in self.fake.calls))
        self.with_references(4)
        self.gpt(*base, "--dry-run", page=1, success=False)

    def test_cross_page_reference_is_pinned_and_cropped_as_the_third_slot(self):
        self.with_references(2)
        source = self.root / "source.png"
        source.write_bytes(png(color="green"))
        version = self.cli("progress", "import", "--page", "0", "--file", str(source)).stdout.strip()
        self.cli("progress", "approve", "--page", "0", "--note", "Synthetic source approved")
        self.story["pages"][1]["page_refs"] = [
            {"page": 0, "version": version, "preserve": "the wall", "change": "add two figures",
             "box": [0.0, 0.0, 0.5, 0.5]}]
        self.save_story()
        self.paid(page=1)
        metadata = self.row(1)["versions"][0]["metadata"]
        ref = metadata["reference_slots"][2]
        self.assertEqual((ref["kind"], ref["version"]), ("page", version))
        path = self.book / "partner-jobs" / metadata["prompt_id"] / "references/03.png"
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), ref["sha256"])
        with Image.open(path) as cropped:
            self.assertEqual(cropped.size, (768, 512))
        self.assertEqual(self.fake.requests[0]["prompt"]["1"]["inputs"]["model.images.image_3"], ["4", 0])
        self.assertIn("参考图 3 来自已审第 0 页", metadata["rendered_prompt"])

    def test_seed_and_embedded_server_credentials_are_rejected_before_network(self):
        args = ("--model", "gpt-image-2", "--quality", "medium", "--dry-run")
        result = self.gpt(*args, "--seed", "0", success=False)
        self.assertIn("GPT Image does not use it", result.stderr)
        result = self.cli("comfyui", "--preset", "gpt-image", "--page", "0", *args,
                          "--server", f"http://:{SECRET}@127.0.0.1:8188", success=False)
        self.assertIn("without credentials", result.stderr)
        self.assertEqual(self.fake.calls, [])

    def test_external_symlink_references_stop_before_upload(self):
        self.with_references(1)
        outside = self.root / "unrelated.png"
        outside.write_bytes(png((192, 128)))
        cast = self.book / "cast/0.png"
        cast.unlink()
        cast.symlink_to(outside)
        result = self.paid(page=1, success=False)
        self.assertIn("this book's cast directory", result.stderr)
        cast.unlink()
        cast.write_bytes(outside.read_bytes())

        version = self.cli("progress", "import", "--page", "0", "--file", str(outside)).stdout.strip()
        self.cli("progress", "approve", "--page", "0", "--note", "Synthetic source approved")
        self.story["pages"][1]["page_refs"] = [
            {"page": 0, "version": version, "preserve": "the wall", "change": "add a figure"}]
        self.save_story()
        archived = self.book / "versions/000" / version / "render.jpg"
        external_render = self.root / "unrelated-render.jpg"
        archived.rename(external_render)
        archived.symlink_to(external_render)
        result = self.paid(page=1, success=False)
        self.assertIn("this book's versions directory", result.stderr)
        self.assertEqual(self.fake.calls, [])

    def test_unsupported_node_settings_never_upload(self):
        self.with_references(1)
        self.gpt("--model", "gpt-image-2", "--quality", "high", "--probe", page=1, success=False)
        self.fake.schemas[NODE]["input"]["required"]["model"][1]["options"][0]["inputs"]["required"][
            "images"][1]["template"]["names"] = []
        self.paid(page=1, success=False)
        self.assertTrue(all(method == "GET" for method, _ in self.fake.calls))
        self.assertFalse((self.book / "progress.json").exists())

    def test_payment_required_budget_batch_and_credentials_gate(self):
        self.with_references(1)
        base = ("--model", "gpt-image-2", "--quality", "medium")
        self.gpt(*base, page=1, success=False)
        self.gpt(*base, "--allow-paid", "--budget-credits", "1", "--max-jobs", "1", page=1, success=False)
        self.paid(page=1, key="", success=False)
        self.cli("comfyui", "--preset", "gpt-image", "--pages", "0", "1", "--server", self.server,
                 *base, "--allow-paid", "--budget-credits", "60", "--max-jobs", "2", success=False)
        self.fake.schemas[NODE]["price_badge"]["expr"] = "unreviewed price"
        result = self.gpt(*base, "--probe", page=1, key="", success=False)
        self.assertIn("node schema matches, but the local price badge changed", result.stderr)
        self.paid(page=1, success=False)
        self.assertEqual(self.fake.requests, [])
        self.assertEqual(self.fake.uploads, [])
        self.assertFalse((self.book / "progress.json").exists())

    def test_custom_workflow_cannot_bypass_guard(self):
        path = self.root / "workflows/custom.api.json"
        path.write_text(json.dumps({"1": {"class_type": NODE, "inputs": {"prompt": "{{prompt}}"}},
                                    "8": {"class_type": "SaveImage", "inputs": {"images": ["1", 0]}}}))
        res = self.cli("comfyui", "--workflow", str(path), "--output-node", "8", "--page", "0",
                       "--server", self.server, success=False)
        self.assertIn("guarded", res.stderr)
        self.assertEqual(self.fake.requests, [])

    def test_submit_reserved_id_response_loss_recovery_and_idempotent_archive(self):
        self.with_references(2)
        self.fake.lost = True
        self.paid(page=1, success=False)
        task = self.row(1)["job"]
        self.assertEqual(task["status"], "uncertain")
        self.assertEqual(self.fake.requests[0]["prompt_id"], task["prompt_id"])
        self.assertEqual(self.fake.requests[0]["extra_data"], {"api_key_comfy_org": SECRET})
        self.assertEqual(len(self.fake.uploads), 2)
        self.cli("progress", "forget-job", "--page", "1", "--note", "try", success=False)
        self.gpt("--resume", page=1, key="")
        self.cli("comfyui", "--preset", "gpt-image", "--page", "1", "--resume", key="")
        row = self.row(1)
        self.assertEqual(len(row["versions"]), 1)
        self.assertEqual(len(self.fake.requests), 1)
        version = row["versions"][0]
        meta = version["metadata"]
        self.assertEqual(version["review"], "pending")
        self.assertEqual(meta["actual_size"], [1536, 1024])
        self.assertEqual(meta["comfy_version"], "0.42.0")
        self.assertEqual(meta["prompt_id"], task["prompt_id"])
        self.assertIsNone(meta["actual_credits"])
        path = self.book / "partner-jobs" / task["prompt_id"]
        self.assertEqual(len(list((path / "references").iterdir())), 2)
        self.assertEqual(meta["workflow_sha256"], hashlib.sha256((path / "submitted.api.json").read_bytes()).hexdigest())
        for f in self.book.rglob("*"):
            if f.is_file():
                self.assertNotIn(SECRET.encode(), f.read_bytes())

    def test_context_changed_result_is_retained_without_replacing_previous_selection(self):
        src = self.root / "example.png"
        src.write_bytes(png(color="red"))
        self.cli("progress", "import", "--page", "0", "--file", str(src))
        selected = self.row()["selected"]
        self.fake.download_failure = True
        self.paid("--candidate", success=False)
        self.story["pages"][0]["scene"] = "a different story scene"
        self.save_story()
        self.fake.download_failure = False
        self.gpt("--resume", key="", success=False)
        row = self.row()
        self.assertEqual(row["selected"], selected)
        self.assertEqual(len(row["versions"]), 1)
        self.assertTrue((self.book / "partner-jobs" / row["job"]["prompt_id"] / "output.image").is_file())
        self.story["pages"][0]["scene"] = "mountain scene"
        self.save_story()
        self.gpt("--resume", key="")
        self.assertEqual(self.row()["selected"], selected)
        self.assertEqual(len(self.row()["versions"]), 2)
        self.assertEqual(len(self.fake.requests), 1)

    def test_missing_queue_keeps_credits_reserved_and_preserves_reconciliation(self):
        self.fake.lost = True
        self.fake.known = False
        self.paid(success=False)
        self.gpt("--resume", key="", success=False)
        self.paid(page=2, success=False)
        job = self.row()["job"]
        self.assertEqual(job["reserved_credits"], 60)
        self.cli("progress", "settle-paid", "--page", "0", "--billing", "charged", "--note", "Verified mock bill")
        self.assertEqual(self.row()["abandoned_jobs"][0]["billing_status"], "charged")
        self.assertEqual(len(self.fake.requests), 1)

    def test_paid_concurrency_blocks_second_page_while_first_is_submitting(self):
        self.fake.gate = threading.Event()
        args = self.command("comfyui", "--preset", "gpt-image", "--page", "0",
                            "--server", self.server, "--model", "gpt-image-2", "--quality", "medium",
                            "--allow-paid", "--max-jobs", "1", "--budget-credits", "60")
        opts = self.options(SECRET)
        with subprocess.Popen(args, cwd=opts["cwd"], env=opts["env"], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) as first:
            try:
                # Wait for the test server to capture the prompt before attempting the second request.
                for _ in range(25):
                    if self.fake.requests:
                        break
                    self.fake.gate.wait(0.1)
                self.assertEqual(len(self.fake.requests), 1)
                self.paid(page=2, success=False)
            finally:
                self.fake.gate.set()
                out, err = first.communicate(timeout=8)
        self.assertEqual(first.returncode, 0, out + err)
        self.assertEqual(len(self.fake.requests), 1)

    def test_provider_errors_and_png_credentials_are_redacted(self):
        self.fake.leak_error = True
        self.fake.known = False
        self.paid(success=False)
        self.cli("progress", "settle-paid", "--page", "0", "--billing", "not-charged",
                 "--note", "The mock rejected submission")
        self.fake.leak_error = False
        self.fake.known = True
        meta = PngImagePlugin.PngInfo()
        meta.add_text("zipped", SECRET, zip=True)
        self.fake.output = png(metadata=meta)
        self.paid(page=2, success=False)
        self.assertEqual(self.row(2)["job"]["status"], "invalid_output")
        self.assertEqual(self.row(2)["versions"], [])
        self.assertFalse(list(self.book.rglob("output.image")))

    def test_wrong_size_bad_bytes_and_multiple_outputs_preserve_no_candidate(self):
        for page, (raw, count) in enumerate(((png((256, 256)), 1), (b"bad", 1), (png(), 2))):
            self.fake.output, self.fake.images = raw, count
            self.paid(page=page, success=False)
            self.assertEqual(self.row(page)["versions"], [])
            self.cli("progress", "settle-paid", "--page", str(page), "--billing", "charged", "--note", "Mock")

    def test_external_candidate_never_selects_over_a_qwen_version(self):
        src = self.root / "example.png"
        src.write_bytes(png((1248, 832), color="red"))
        v = self.cli("progress", "import", "--page", "0", "--file", str(src), "--backend", "qwen-q6").stdout.strip()
        self.cli("progress", "approve", "--page", "0", "--note", "Synthetic Qwen fixture")
        before = (self.book / "000.jpg").read_bytes()
        src.write_bytes(png(color="blue"))
        self.cli("progress", "import", "--page", "0", "--file", str(src), "--backend", "external", "--candidate")
        self.assertEqual(self.row()["selected"], v)
        self.assertEqual((self.book / "000.jpg").read_bytes(), before)
        self.assertEqual(self.row()["versions"][0]["review"], "approved")
        self.fake.output = src.read_bytes()
        self.paid("--candidate")
        self.assertEqual(self.row()["selected"], v)
        self.assertEqual(self.row()["versions"][0]["review"], "approved")
        self.assertEqual(self.row()["versions"][2]["metadata"]["actual_size"], [1536, 1024])
        self.assertEqual((self.book / "000.jpg").read_bytes(), before)


if __name__ == "__main__":
    unittest.main()

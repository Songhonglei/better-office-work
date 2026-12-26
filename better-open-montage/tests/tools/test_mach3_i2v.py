"""MacH3 I2V contract without starting an engine or uploading any data."""

import hashlib
import json
from unittest import mock

import pytest
from PIL import Image

from scripts.mach3_batch import Batch
from tools.base_tool import ToolResult, ToolStatus
from tools.video.comfyui_video import ComfyUIVideo
from tools.video.mach3_metal_video import MacH3MetalVideo
from tools.video.video_selector import VideoSelector


@pytest.fixture
def shot(tmp_path):
    (tmp_path / "project.json").write_text("{}")
    Image.new("RGB", (48, 32), "red").save(tmp_path / "ink.jpg")
    return dict(
        prompt="turn",
        width=768,
        height=512,
        steps=5,
        mode="turbo",
        seed=88,
        reference_image_path=str(tmp_path / "ink.jpg"),
    )


def test_same_path_change_and_graph(shot, tmp_path):
    tool = MacH3MetalVideo()
    key = tool.cache_key(shot)
    g = tool.build_workflow(shot)
    digest = hashlib.sha256((tmp_path / "ink.jpg").read_bytes()).hexdigest()
    assert g["5"] == dict(
        class_type="LoadImage", inputs=dict(image=f"mach3-{digest}.jpg")
    )
    assert g["2"]["inputs"]["first_frame"] == ["5", 0]
    assert g["2"]["inputs"]["mode"] == "I2V · first frame"
    assert g["2"]["inputs"]["steps"] == 5
    assert g["2"]["inputs"]["continue_from"] == "off"
    assert g["3"]["inputs"]["audio"] == ["2", 1]
    Image.new("RGB", (48, 32), "green").save(tmp_path / "ink.jpg")
    assert key != tool.cache_key(shot)


@pytest.mark.parametrize(
    "change",
    [
        dict(reference_image_path=""),
        dict(steps=0),
        dict(seed=-1),
        dict(width=768.4),
        dict(operation="text_to_video"),
        dict(reference_image_url="https://example.org"),
        dict(duration=True),
        dict(reference_image_paths=["unused"]),
        dict(steps=2.5),
        dict(reference_sha256="invalid"),
    ],
)
def test_no_silent_text_fallback(shot, change, tmp_path):
    tool = MacH3MetalVideo()
    with mock.patch("requests.get") as get, mock.patch("requests.post") as post:
        bad = tool.execute({**shot, **change, "output_path": str(tmp_path / "out.mp4")})
        assert not bad.success
        assert not tool.execute(
            dict(prompt="turn", operation="image_to_video", output_path="unused.mp4")
        ).success
        get.assert_not_called()
        post.assert_not_called()


def test_direct_probe_and_selector(shot, tmp_path):
    tool = MacH3MetalVideo()
    response = mock.Mock()
    response.json.return_value = {
        "H3cGenerate": {
            "input": dict(
                required={"mode": [["I2V · first frame"]]},
                optional={"first_frame": ["IMAGE"]},
            )
        }
    }
    with (
        mock.patch.object(VideoSelector, "_providers", return_value=[tool]),
        mock.patch.object(tool._client, "has_node", return_value=True),
        mock.patch("requests.get", return_value=response),
        mock.patch.object(
            tool._client, "upload_image", side_effect=lambda p, n: n
        ) as up,
        mock.patch.object(
            ComfyUIVideo, "execute", return_value=ToolResult(success=True, data={})
        ) as generate,
    ):
        assert tool.operation_statuses()["image_to_video"] == ToolStatus.AVAILABLE.value
        result = VideoSelector().execute(
            {
                **shot,
                "preferred_tool": tool.name,
                "output_path": str(tmp_path / "test.mp4"),
            }
        )
        assert result.success, result.error
        assert result.data["operation"] == "image_to_video"
        up.assert_called_once()
        assert json.loads(generate.call_args.args[0]["workflow_json"])["2"]["inputs"][
            "first_frame"
        ] == ["5", 0]
        response.json.return_value = {}
        assert (
            tool.operation_statuses()["image_to_video"] == ToolStatus.UNAVAILABLE.value
        )


def test_no_upload_when_busy_or_incompatible(shot, tmp_path):
    tool = MacH3MetalVideo()
    shot.update(output_path=str(tmp_path / "film.mp4"))
    with (
        mock.patch("requests.get") as get,
        mock.patch.object(tool._client, "upload_image") as up,
        mock.patch.object(tool, "_supports_i2v", return_value=False),
    ):
        for busy in (True, False):
            get.return_value.json.return_value = {"queue_running": [1] if busy else []}
            assert not tool.execute(shot).success
        up.assert_not_called()


def test_upload_once_resume_without_source(shot, tmp_path):
    tool = MacH3MetalVideo()
    paths = dict(
        job_path=str(tmp_path / "job.json"), output_path=str(tmp_path / "clip.mp4")
    )
    with (
        mock.patch("requests.get") as get,
        mock.patch.object(tool, "_supports_i2v", return_value=True),
        mock.patch.object(
            tool._client, "upload_image", side_effect=lambda p, n: n
        ) as up,
        mock.patch.object(tool._client, "submit", return_value="fixed") as submit,
        mock.patch.object(
            ComfyUIVideo, "execute", return_value=ToolResult(success=True, data={})
        ) as render,
    ):
        get.return_value.json.return_value = {}
        result = tool.execute(dict(**shot, **paths, job_action="submit"))
        assert result.success, result.error
        assert not tool.execute(dict(**shot, **paths, job_action="submit")).success
        (tmp_path / "ink.jpg").unlink()
        resumed = tool.execute(dict(**paths, job_action="resume"))
        assert (
            resumed.success
            and resumed.data["first_frame"] == result.data["first_frame"]
        )
        up.assert_called_once()
        submit.assert_called_once()
        assert render.call_args.args[0]["resume_prompt_id"] == "fixed"


def test_batch_pins_project_frame(shot, tmp_path):
    batch = Batch(tmp_path, "pilot")
    shot["reference_image_path"] = "ink.jpg"
    plan = dict(shots=[dict(id="scene", request=shot)])
    batch.initialize(plan)
    Image.new("RGB", (48, 32), "black").save(tmp_path / "ink.jpg")
    with mock.patch("requests.get") as get:
        result = batch.operate("submit")["shots"][0]
        assert result["state"] == "not_submitted" and "changed" in result["error"]
        get.assert_not_called()
    shot["reference_image_path"] = "../outside.jpg"
    with pytest.raises(ValueError, match="inside"):
        Batch(tmp_path, "other").initialize(plan)

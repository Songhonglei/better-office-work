"""MacH3/Wan3 discovery and exact routing, without generating or spending credits."""
import json
import tempfile
from pathlib import Path
from unittest import mock
from tools.video.mach3_metal_video import MacH3MetalVideo
from tools.video.token_plan_wan3_video import TokenPlanWan3Video
from tools.video.video_selector import VideoSelector
from tools.video.comfyui_video import ComfyUIVideo
from tools.base_tool import ToolResult,ToolStatus


def test_base_turbo_graphs_have_native_audio_and_no_cloud_nodes():
    for mode,steps in [('base',8),('turbo',6)]:
        g=MacH3MetalVideo.build_workflow({'prompt':'tea','mode':mode,'aspect_ratio':'9:16'})
        assert g['2']['inputs']['steps']==steps
        assert g['2']['inputs']['width']==544
        assert g['2']['inputs']['height']==960
        assert g['3']['inputs']['audio']==['2',1]
        assert g['1']['inputs']['lora']==('turbo' if mode=='turbo' else '')
        assert g['2']['inputs']['frames']==0


def test_mac_invalid_length_has_no_queue_or_generation_side_effect():
    tool=MacH3MetalVideo()
    with mock.patch('requests.get') as get:
        assert not tool.execute({'prompt':'tea','duration':30,'output_path':'unused.mp4'}).success
        get.assert_not_called()


def test_mac_busy_queue_refuses_to_unload_or_submit():
    response=mock.Mock();response.json.return_value={'queue_running':[1],'queue_pending':[]}
    with mock.patch('requests.get',return_value=response),mock.patch.object(ComfyUIVideo,'execute') as generate:
        result=MacH3MetalVideo().execute({'prompt':'tea','output_path':'unused.mp4'})
        assert not result.success
        generate.assert_not_called()


def test_exact_selector_choice_dispatches_mac_graph_not_wan():
    tool=MacH3MetalVideo();response=mock.Mock();response.json.return_value={'queue_running':[],'queue_pending':[]}
    with mock.patch.object(VideoSelector,'_providers',return_value=[tool]),mock.patch.object(tool,'get_status',return_value=ToolStatus.AVAILABLE),mock.patch('requests.get',return_value=response),mock.patch.object(ComfyUIVideo,'execute',return_value=ToolResult(success=True,data={})) as generate:
        result=VideoSelector().execute({'preferred_tool':'mach3_metal_video','prompt':'tea','output_path':'unused.mp4'})
        assert result.success
        assert result.data['selected_tool']=='mach3_metal_video'
        sent=generate.call_args.args[0]
        assert json.loads(sent['workflow_json'])['2']['class_type']=='H3cGenerate'
        assert sent['output_node']=='4'


def test_wan_existing_record_never_starts_a_paid_call():
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/'job.json';path.write_text('{"state":"RUNNING"}')
        with mock.patch('subprocess.run') as run:
            result=TokenPlanWan3Video().execute({'prompt':'tea','job_path':str(path)})
            assert not result.success
            run.assert_not_called()


def test_wan_selector_keeps_job_path_and_exact_provider():
    tool=TokenPlanWan3Video()
    with mock.patch.object(VideoSelector,'_providers',return_value=[tool]),mock.patch.object(tool,'get_status',return_value=ToolStatus.AVAILABLE),mock.patch.object(tool,'execute',return_value=ToolResult(success=True,data={'state':'PENDING','generation_completed':False})) as execute:
        result=VideoSelector().execute({'preferred_tool':'token_plan_wan3_video','prompt':'tea','job_path':'fixture.json'})
        assert result.success and result.data['state']=='PENDING'
        assert execute.call_args.args[0]['job_path']=='fixture.json'


def test_allowed_providers_also_limits_rank_menu():
    local=MacH3MetalVideo();wan=TokenPlanWan3Video()
    class Other:
        name='other';provider='unrequested';capability='video_generation'
    result=VideoSelector()._filter_candidates({'operation':'rank','target_operation':'text_to_video',
        'allowed_providers':['token_plan']},[local,wan,Other()])
    assert result==[wan]


def test_mac_cache_distinguishes_resolution_and_orientation():
    tool = MacH3MetalVideo()
    inputs = {'prompt': 'tea', 'seed': 7, 'resolution': '544P', 'aspect_ratio': '16:9'}
    assert tool.cache_key(inputs) != tool.cache_key({**inputs, 'resolution': '768P'})
    assert tool.cache_key(inputs) != tool.cache_key({**inputs, 'aspect_ratio': '9:16'})


def test_mac_busy_queue_can_be_explicitly_enqueued_without_interrupt():
    response=mock.Mock();response.json.return_value={'queue_running':[1],'queue_pending':[2]}
    with mock.patch('requests.get',return_value=response),mock.patch.object(ComfyUIVideo,'execute',return_value=ToolResult(success=True,data={})) as generate:
        result=MacH3MetalVideo().execute({'prompt':'tea','output_path':'unused.mp4','queue_when_busy':True})
        assert result.success
        assert generate.call_count == 1
        assert generate.call_args.args[0]['queue_when_busy'] is True


def test_mac_queue_opt_in_requires_literal_true():
    response=mock.Mock();response.json.return_value={'queue_running':[1],'queue_pending':[]}
    with mock.patch('requests.get',return_value=response),mock.patch.object(ComfyUIVideo,'execute') as generate:
        for value in [False, 'false', 'true', 1]:
            result=MacH3MetalVideo().execute({'prompt':'tea','output_path':'unused.mp4','queue_when_busy':value})
            assert not result.success
        generate.assert_not_called()


def test_mac_durable_submit_reserves_once_and_resume_reuses_graph(tmp_path):
    tool = MacH3MetalVideo()
    job = tmp_path / "job.json"
    inputs = {"prompt": "test", "output_path": str(tmp_path / "clip.mp4"), "job_path": str(job)}
    queue = mock.Mock()
    queue.json.return_value = {"queue_running": [], "queue_pending": []}

    def accepted(workflow):
        reservation = json.loads(job.read_text())
        assert reservation["state"] == "submitting"
        assert reservation["workflow"] == workflow
        return "submitted-1"

    with mock.patch("requests.get", return_value=queue), mock.patch.object(
        tool._client, "submit", side_effect=accepted
    ) as submit, mock.patch.object(
        ComfyUIVideo, "execute", return_value=ToolResult(success=True, data={})
    ) as wait:
        submission = tool.execute({**inputs, "job_action": "submit"})
        assert submission.success and not submission.data["generation_completed"]
        saved = json.loads(job.read_text())
        assert saved["prompt_id"] == "submitted-1"
        assert not tool.execute({**inputs, "job_action": "submit"}).success
        wait.assert_not_called()
        resumed = tool.execute({**inputs, "prompt": "changed caller prompt", "job_action": "resume"})
        assert resumed.success and resumed.data["generation_completed"]
        submit.assert_called_once()
        sent = wait.call_args.args[0]
        assert sent["resume_prompt_id"] == "submitted-1"
        assert sent["_resume_client_id"] == saved["client_id"]
        assert json.loads(sent["workflow_json"]) == saved["workflow"]
        assert sent["prompt"] == "test"


def test_mac_unknown_submit_does_not_auto_retry(tmp_path):
    import requests

    tool = MacH3MetalVideo()
    job = tmp_path / "job.json"
    inputs = {"prompt": "test", "job_path": str(job), "job_action": "submit"}
    queue = mock.Mock()
    queue.json.return_value = {}
    with mock.patch("requests.get", return_value=queue), mock.patch.object(
        tool._client, "submit", side_effect=requests.Timeout
    ) as submit:
        assert not tool.execute(inputs).success
        assert tool.execute({**inputs, "job_action": "status"}).data["state"] == "submission_unknown"
        assert not tool.execute(inputs).success
        submit.assert_called_once()

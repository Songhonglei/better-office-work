"""MacH3 Metal T2V using the user's existing ComfyUI node pack, not hosted H3."""
import json
import math
import uuid
from pathlib import Path
import requests
from tools._comfyui.client import ComfyUIError
from tools.video.comfyui_video import ComfyUIVideo
from tools.base_tool import BaseTool, ToolStatus, ToolResult, ResourceProfile, RetryPolicy


class MacH3MetalVideo(ComfyUIVideo):
    name = 'mach3_metal_video'
    provider = 'mach3_metal'
    version = '0.1.0'
    capabilities = ['text_to_video']
    supports = {'text_to_video': True, 'native_audio': True, 'offline': True, 'seed': True}
    fallback = None
    fallback_tools = []
    retry_policy = RetryPolicy(max_retries=0)
    resource_profile = ResourceProfile(cpu_cores=2, ram_mb=32000, vram_mb=0, disk_mb=2000)
    best_for = ['Apple Silicon local MiniMax-H3 with native stereo audio', 'MacH3 Metal base or Turbo short shots']
    install_instructions = 'Use an already configured MacH3 Metal ComfyUI server exposing H3cLoader/H3cGenerate/CreateVideo/SaveVideo. Set COMFYUI_VIDEO_SERVER_URL if needed. No automatic service switching or model download.'
    agent_skills = ['comfyui', 'minimax-h3']
    idempotency_key_fields = [
        'prompt', 'duration', 'resolution', 'aspect_ratio', 'width', 'height',
        'mode', 'seed', 'resume_prompt_id', 'job_path', 'job_action', 'queue_when_busy',
    ]
    input_schema = {'type': 'object', 'required': ['prompt', 'output_path'], 'properties': {
        'model': {'type':'string','enum':['MiniMax-H3-Metal']}, 'prompt': {'type':'string'}, 'operation': {'type':'string','enum':['text_to_video']},
        'output_path': {'type':'string'}, 'duration': {'type':'number','minimum':.25,'maximum':15,'default':5},
        'resolution': {'type': 'string', 'enum': ['544P', '768P'], 'default': '544P'},
        'aspect_ratio': {'type': 'string', 'enum': ['16:9', '9:16', '1:1'], 'default': '16:9'},
        'width': {'type': 'integer', 'description': 'Override the width chosen by the preset.'},
        'height': {'type': 'integer', 'description': 'Override the height chosen by the preset.'},
        'mode': {'type':'string','enum':['base','turbo'],'default':'base'},
        'seed': {'type':'integer','default':42}, 'timeout_seconds': {'type':'integer','default':3600},
        'queue_when_busy': {'type':'boolean','default':False,'description':'Explicitly enqueue behind existing ComfyUI jobs; execution remains serial. Never interrupts the running job.'},
        'job_path': {'type':'string','description':'Persistent ComfyUI job record, required for submit/status/resume.'},
        'job_action': {'type':'string','enum':['run','submit','status','resume'],'default':'run'},
        'resume_prompt_id': {'type':'string','description':'Recover an existing ComfyUI job; never resubmit on timeout.'}}}

    def get_status(self):
        return ToolStatus.AVAILABLE if all(self._client.has_node(n) for n in ['H3cLoader','H3cGenerate','CreateVideo','SaveVideo']) else ToolStatus.UNAVAILABLE

    def operation_statuses(self):
        return {'text_to_video': self.get_status().value}

    def get_info(self):
        info=BaseTool.get_info(self)
        info['operation_statuses']=self.operation_statuses()
        info['model_catalog']={'MiniMax-H3-Metal': {'lanes':['base','turbo'],'fps':24}}
        info['resource_profile_note']='Apple unified memory, not CUDA VRAM;32GB is a planning floor, not a guarantee for arbitrary dimensions.'
        return info

    def estimate_cost(self, inputs):
        return 0.0  # Local compute, no hosted API billing.

    def allows_asset_cache(self, inputs):
        return inputs.get("job_action", "run") == "run" and not (
            inputs.get("job_path") or inputs.get("resume_prompt_id"))

    @staticmethod
    def build_workflow(inputs):
        duration = float(inputs.get('duration', 5))
        resolution=inputs.get('resolution','544P')
        if resolution not in ['544P','768P']: raise ValueError('MacH3 named resolution must be544P or768P; use explicit dimensions otherwise')
        w,h=(1344,768) if resolution=='768P' else (960,544)
        aspect=inputs.get('aspect_ratio','16:9')
        if aspect=='9:16':w,h=h,w
        elif aspect=='1:1':w=h=768 if resolution=='768P' else 544
        elif aspect!='16:9':raise ValueError('Unsupported aspect ratio')
        width,height=int(inputs.get('width',w)),int(inputs.get('height',h))
        mode = inputs.get('mode','base')
        if not math.isfinite(duration) or not .25 <= duration <= 15 or mode not in ['base','turbo']:
            raise ValueError('MacH3 supports .25..15 seconds; mode must be base or turbo')
        if any(v < 64 or v > 2048 or v % 32 for v in [width,height]):
            raise ValueError('MacH3 dimensions must be multiples of32 within64..2048')
        prefix='openmontage-mach3/'+uuid.uuid4().hex
        return {'1':{'class_type':'H3cLoader','inputs':{'engine_dir':'','model_dir':'','keep_resident':False,
            'lora':'turbo' if mode=='turbo' else '', 'lora_scale':1.,'sampler':'euler','scheduler':'linear',
            'shift':0.,'speed':'exact','save_context':False,'preview':False,'reference_image_size':'max'}},
            '2':{'class_type':'H3cGenerate','inputs':{'engine':['1',0],'mode':'T2V · text to video',
                'prompt':inputs['prompt'],'width':width,'height':height,'seconds':duration,'frames':0,
                'steps':6 if mode=='turbo' else 8,'seed':int(inputs.get('seed',42)),
                'filename_prefix':prefix,'continue_from':'off'}},
            '3':{'class_type':'CreateVideo','inputs':{'images':['2',0],'audio':['2',1],'fps':['2',2]}},
            '4':{'class_type':'SaveVideo','inputs':{'video':['3',0],'filename_prefix':prefix,'format':'auto','codec':'auto'}}}

    def execute(self, inputs):
        try:
            if inputs.get('model','MiniMax-H3-Metal')!='MiniMax-H3-Metal':raise ValueError('This entry is local MacH3 Metal only')
            if inputs.get('operation','text_to_video') != 'text_to_video':
                raise ValueError('This adapter currently exposes T2V only; no automatic mode fallback')
            action = inputs.get("job_action", "run")
            if action not in {"run", "submit", "status", "resume"}:
                raise ValueError("Unsupported MacH3 job_action")
            path = Path(inputs["job_path"]) if inputs.get("job_path") else None
            output_path = inputs.get("output_path")
            if path and output_path and path.resolve() == Path(output_path).resolve():
                raise ValueError("Job record and video must have separate paths")
            if action != "run" and path is None:
                raise ValueError("job_path is required for submit, status and resume")
            if action in {"run", "resume"} and not output_path:
                raise ValueError("output_path is required to download a MacH3 video")
            if inputs.get("resume_prompt_id") and path:
                raise ValueError("Use either job_action=resume with job_path or the legacy resume_prompt_id")
            record = None
            if action in {"status", "resume"}:
                record = self._client.read_job(path)
                if not record.get("prompt_id"):
                    if action == "status":
                        return ToolResult(success=True, data={"state": "submission_unknown", "job_path": str(path)})
                    raise ValueError("Submission outcome unknown. Check ComfyUI queue/history for the saved workflow before resubmitting.")
                if action == "status":
                    status = self._client.job_status(record["prompt_id"])
                    return ToolResult(success=True, data={
                        **status, "prompt_id": record["prompt_id"], "job_path": str(path),
                        "generation_completed": status["state"] == "completed",
                    })
                workflow = record["workflow"]
            else:
                workflow = self.build_workflow(inputs)
            if record is None and not inputs.get('resume_prompt_id'):
                response=requests.get(self._client.server_url+'/queue',timeout=5);response.raise_for_status();queue=response.json()
                if (queue.get('queue_running') or queue.get('queue_pending')) and inputs.get('queue_when_busy') is not True:
                    raise ValueError('ComfyUI has existing tasks; wait for them. No model unload or service switch performed.')
            if path and record is None:
                record = self._client.submit_recorded(workflow, "4", path)
                if action == "submit":
                    return ToolResult(success=True, data={
                        "state": "submitted", "prompt_id": record["prompt_id"], "job_path": str(path),
                        "workflow_sha256": record["workflow_sha256"], "generation_completed": False,
                    })
            if record:
                generated = workflow["2"]["inputs"]
                inputs = {
                    **inputs,
                    "prompt": generated["prompt"],
                    "seed": generated["seed"],
                    "duration": generated["seconds"],
                    "mode": "turbo" if workflow["1"]["inputs"]["lora"] == "turbo" else "base",
                    "resume_prompt_id": record["prompt_id"],
                    "_resume_client_id": record["client_id"],
                }
            lane = inputs.get('mode', 'base')
            model_stack = [
                {'role': 'engine', 'name': 'h3.c Metal'},
                {'role': 'model', 'name': 'MiniMax-H3 FL2VA (server configured)'},
            ]
            if lane == 'turbo':
                model_stack.append({'role': 'lora', 'name': 'MacH3 Turbo (server configured)'})
            result = super().execute({
                **inputs,
                'model_family': 'minimax_h3_local',
                'workflow_json': json.dumps(workflow),
                'output_node': '4',
                'workflow_name': f'MacH3 Metal {lane}',
                'workflow_model': 'MiniMax-H3 via h3.c Metal',
                'workflow_model_stack': model_stack,
            })
            if path:
                result.data.update(job_path=str(path), prompt_id=record["prompt_id"])
                result.data["generation_completed"] = result.success
            result.data['selected_provider']=self.provider
            result.data['requested_seconds']=float(inputs.get('duration',5))
            result.data['timing_note']='Engine aligns to its17-frame grid at24fps; use decoded/probed output length.'
            return result
        except ComfyUIError as exc:
            return ToolResult(success=False, error=str(exc), data={"prompt_id": exc.prompt_id} if exc.prompt_id else {})
        except (ValueError, OSError, KeyError, TypeError, requests.RequestException) as exc:
            return ToolResult(success=False,error=str(exc))

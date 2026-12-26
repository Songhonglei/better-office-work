"""MacH3 Metal T2V and first-frame I2V using the user's existing ComfyUI node pack, not hosted H3."""
import hashlib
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
    version = '0.2.0'
    capabilities = ['text_to_video', 'image_to_video']
    supports = {'image_to_video': True, 'text_to_video': True, 'native_audio': True, 'offline': True, 'seed': True}
    fallback = None
    fallback_tools = []
    retry_policy = RetryPolicy(max_retries=0)
    resource_profile = ResourceProfile(cpu_cores=2, ram_mb=32000, vram_mb=0, disk_mb=2000)
    best_for = ['Apple Silicon local MiniMax-H3 with native stereo audio', 'MacH3 Metal base or Turbo short shots']
    install_instructions = 'Use an already configured MacH3 Metal ComfyUI server exposing H3cLoader/H3cGenerate/CreateVideo/SaveVideo. Set COMFYUI_VIDEO_SERVER_URL if needed. No automatic service switching or model download.'
    agent_skills = ['comfyui', 'minimax-h3']
    idempotency_key_fields = [
        'prompt', 'duration', 'resolution', 'aspect_ratio', 'width', 'height',
        'operation', 'reference_image_path', 'steps', 'mode', 'seed', 'resume_prompt_id', 'job_path', 'job_action', 'queue_when_busy',
    ]
    input_schema = {'type': 'object', 'required': ['prompt', 'output_path'], 'properties': {
        'model': {'type':'string','enum':['MiniMax-H3-Metal']}, 'prompt': {'type':'string'}, 'operation': {'type':'string','enum':['text_to_video','image_to_video']},
        'reference_image_path': {'type':'string','description':'A local PNG, JPEG or WebP first frame for I2V.'},
        'steps': {'type':'integer','minimum':2,'maximum':100},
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
        base = self.get_status()
        image = base == ToolStatus.AVAILABLE and self._supports_i2v()
        return {"text_to_video": base.value, "image_to_video": (
            ToolStatus.AVAILABLE if image else ToolStatus.UNAVAILABLE).value}

    def _supports_i2v(self):
        if not self._client.has_node("LoadImage"):
            return False
        try:
            response = requests.get(self._client.server_url + "/object_info/H3cGenerate", timeout=10)
            response.raise_for_status()
            spec = response.json()["H3cGenerate"]["input"]
            return ("I2V · first frame" in spec["required"]["mode"][0]
                    and spec["optional"]["first_frame"][0] == "IMAGE")
        except (requests.RequestException, ValueError, TypeError, KeyError, IndexError):
            return False

    @staticmethod
    def _frame(inputs):
        from PIL import Image
        path = Path(inputs["reference_image_path"])
        with Image.open(path) as image:
            suffix = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}.get(image.format)
            if not suffix or getattr(image, "n_frames", 1) != 1:
                raise ValueError("Expected a single PNG, JPEG or WebP first frame")
            image.load()
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        if inputs.get("reference_sha256", sha) != sha:
            raise ValueError("First frame changed since batch planning")
        return path, "mach3-" + sha + suffix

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
        if not isinstance(inputs.get("prompt"), str) or not inputs["prompt"].strip():
            raise ValueError("Expected a non-empty prompt")
        seed = inputs.get("seed", 42)
        if type(seed) is not int or not 0 <= seed < 2**63:
            raise ValueError("MacH3 seed must be a nonnegative integer below 2**63")
        if type(inputs.get("duration", 5)) not in (int, float):
            raise ValueError("Expected numeric duration")
        duration = float(inputs.get('duration', 5))
        resolution=inputs.get('resolution','544P')
        if resolution not in ['544P','768P']: raise ValueError('MacH3 named resolution must be544P or768P; use explicit dimensions otherwise')
        w,h=(1344,768) if resolution=='768P' else (960,544)
        aspect=inputs.get('aspect_ratio','16:9')
        if aspect=='9:16':w,h=h,w
        elif aspect=='1:1':w=h=768 if resolution=='768P' else 544
        elif aspect!='16:9':raise ValueError('Unsupported aspect ratio')
        width,height=inputs.get('width',w),inputs.get('height',h)
        mode = inputs.get('mode','base')
        if not math.isfinite(duration) or not .25 <= duration <= 15 or mode not in ['base','turbo']:
            raise ValueError('MacH3 supports .25..15 seconds; mode must be base or turbo')
        if any(type(v) is not int or v < 64 or v > 2048 or v % 32 for v in [width,height]):
            raise ValueError('MacH3 dimensions must be multiples of32 within64..2048')
        ref = inputs.get("reference_image_path")
        if "reference_image_path" in inputs and (not isinstance(ref, (str, Path)) or not str(ref).strip()):
            raise ValueError("Expected a non-empty local first-frame path")
        op = inputs.get("operation", "image_to_video" if ref else "text_to_video")
        if any(inputs.get(k) for k in ("reference_image_url", "image_url", "reference_image_paths",
                                       "reference_image_urls", "last_frame_path", "last_frame_url")):
            raise ValueError("MacH3 requires a local reference_image_path")
        if op not in ("image_to_video", "text_to_video") or (op == "image_to_video") != bool(ref):
            raise ValueError("Use image_to_video with reference_image_path or text_to_video without one")
        steps = inputs.get("steps", 6 if mode == "turbo" else 8)
        if type(steps) is not int or not 2 <= steps <= 100:
            raise ValueError("MacH3 steps must be an integer in 2..100")
        prefix='openmontage-mach3/'+uuid.uuid4().hex
        graph = {'1':{'class_type':'H3cLoader','inputs':{'engine_dir':'','model_dir':'','keep_resident':False,
            'lora':'turbo' if mode=='turbo' else '', 'lora_scale':1.,'sampler':'euler','scheduler':'linear',
            'shift':0.,'speed':'exact','save_context':False,'preview':False,'reference_image_size':'max'}},
            '2':{'class_type':'H3cGenerate','inputs':{'engine':['1',0],'mode':'T2V · text to video',
                'prompt':inputs['prompt'],'width':width,'height':height,'seconds':duration,'frames':0,
                'steps':steps,'seed':seed,
                'filename_prefix':prefix,'continue_from':'off'}},
            '3':{'class_type':'CreateVideo','inputs':{'images':['2',0],'audio':['2',1],'fps':['2',2]}},
            '4':{'class_type':'SaveVideo','inputs':{'video':['3',0],'filename_prefix':prefix,'format':'auto','codec':'auto'}}}

        if ref:
            _, name = MacH3MetalVideo._frame(inputs)
            graph["5"] = {"class_type": "LoadImage", "inputs": {"image": name}}
            graph["2"]["inputs"].update(mode="I2V · first frame", first_frame=["5", 0])
        return graph

    def execute(self, inputs):
        try:
            if inputs.get('model','MiniMax-H3-Metal')!='MiniMax-H3-Metal':raise ValueError('This entry is local MacH3 Metal only')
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
                if "first_frame" in workflow["2"]["inputs"]:
                    if path and path.exists():
                        raise ValueError("Existing job record. Use status or resume")
                    if not self._supports_i2v():
                        raise ValueError("Server lacks LoadImage or MacH3 first-frame I2V")
                    frame = Path(inputs["reference_image_path"])
                    if any(frame.resolve() == Path(x).resolve() for x in (path, output_path) if x):
                        raise ValueError("Keep the first frame separate from output and job files")
                    name = workflow["5"]["inputs"]["image"]
                    uploaded = self._client.upload_image(frame, name)
                    if uploaded != name or self._frame(inputs)[1] != name:
                        raise ValueError("Image changed or server renamed the upload; inspect before submitting")
            source = workflow.get("5", {}).get("inputs", {}).get("image")
            op = "image_to_video" if "first_frame" in workflow["2"]["inputs"] else "text_to_video"
            inputs = {**inputs, "operation": op}
            if path and record is None:
                record = self._client.submit_recorded(workflow, "4", path)
                if action == "submit":
                    return ToolResult(success=True, data={
                        "state": "submitted", "operation": op, "first_frame": source, "prompt_id": record["prompt_id"], "job_path": str(path),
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
            result.data.update(operation=op, first_frame=source, steps=workflow["2"]["inputs"]["steps"])
            result.data['selected_provider']=self.provider
            result.data['requested_seconds']=float(inputs.get('duration',5))
            result.data['timing_note']='Engine aligns to its17-frame grid at24fps; use decoded/probed output length.'
            return result
        except ComfyUIError as exc:
            return ToolResult(success=False, error=str(exc), data={"prompt_id": exc.prompt_id} if exc.prompt_id else {})
        except (ValueError, OSError, KeyError, TypeError, requests.RequestException) as exc:
            return ToolResult(success=False,error=str(exc))

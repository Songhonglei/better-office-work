"""Registry entry for the retained Token Plan Wan3 async job client."""
import json
import os
from pathlib import Path
import subprocess
import sys
from dotenv import dotenv_values
from tools.base_tool import BaseTool, ToolResult, ToolStatus, ToolRuntime, ToolTier, RetryPolicy

ROOT=Path(__file__).resolve().parents[2]


class TokenPlanWan3Video(BaseTool):
    name='token_plan_wan3_video'
    version='0.1.0'
    tier=ToolTier.GENERATE
    capability='video_generation'
    provider='token_plan'
    runtime=ToolRuntime.API
    capabilities=['text_to_video']
    supports={'text_to_video':True,'multi_shot':True,'seed':True}
    best_for=['Existing Token Plan wan3.0-video, native multi-shot30s1080P']
    retry_policy=RetryPolicy(max_retries=0)
    fallback_tools=[]
    agent_skills=['dashscope','ai-video-gen']
    install_instructions='Reuse TOKEN_PLAN_API_KEY or a local TOKEN_PLAN_ENV_FILE pointing to existing private configuration. Uses the Token Plan endpoint, not standard DashScope.'
    input_schema={'type':'object','required':['job_path'],'properties':{
        'model':{'type':'string','enum':['wan3.0-video']},'prompt':{'type':'string'},'operation':{'type':'string','enum':['text_to_video','status','download'],'default':'text_to_video'},
        'job_path':{'type':'string','description':'Persistent job JSON; required to avoid duplicate paid submission'},
        'output_path':{'type':'string'},'duration':{'type':'integer','minimum':2,'maximum':30,'default':5},
        'resolution':{'type':'string','enum':['480P','720P','1080P'],'default':'1080P'},
        'aspect_ratio':{'type':'string','enum':['16:9','9:16','1:1'],'default':'16:9'},
        'seed':{'type':'integer','default':42},'audio':{'type':'boolean','default':False}}}

    def get_info(self):
        info=super().get_info()
        info['billing_source']='Existing Token Plan Credits; USD conversion unknown'
        return info

    def _env_file(self):
        local=dotenv_values(ROOT/'.env',interpolate=False)
        return Path(os.environ.get('TOKEN_PLAN_ENV_FILE') or local.get('TOKEN_PLAN_ENV_FILE') or ROOT/'.env').expanduser()

    def get_status(self):
        key=os.environ.get('TOKEN_PLAN_API_KEY') or dotenv_values(self._env_file(),interpolate=False).get('TOKEN_PLAN_API_KEY')
        return ToolStatus.AVAILABLE if key else ToolStatus.UNAVAILABLE

    def execute(self, inputs):
        try:
            if inputs.get('model','wan3.0-video')!='wan3.0-video':raise ValueError('This entry is wan3.0-video only')
            job=Path(inputs['job_path']).resolve();op=inputs.get('operation','text_to_video')
            if op not in ['text_to_video','status','download']:raise ValueError('Unsupported Wan3 operation')
            if op=='text_to_video':
                if job.exists():raise ValueError('Job exists; use status or download, do not resubmit')
                duration=float(inputs.get('duration',5))
                if not 2<=duration<=30 or not duration.is_integer():raise ValueError('Wan3 duration must be an integer2..30')
                if inputs.get('resolution','1080P') not in ['480P','720P','1080P']:raise ValueError('Invalid resolution')
                if inputs.get('aspect_ratio','16:9') not in ['16:9','9:16','1:1']:raise ValueError('Invalid aspect ratio')
                if not inputs.get('prompt'):raise ValueError('prompt is required for generation')
                request=job.with_name(job.stem+'-request.json');job.parent.mkdir(parents=True,exist_ok=True)
                with request.open('x') as stream:json.dump({'model':'wan3.0-video','input':{'prompt':inputs['prompt']},
                    'parameters':{'duration':int(duration),'resolution':inputs.get('resolution','1080P'),
                    'ratio':inputs.get('aspect_ratio','16:9'),'audio':inputs.get('audio',False),
                    'seed':int(inputs.get('seed',42)),'prompt_extend':False}},stream,ensure_ascii=False,indent=2)
            cmd=[sys.executable,str(ROOT/'scripts/token_plan_video.py'),'submit' if op=='text_to_video' else op,
                '--job',str(job),'--env-file',str(self._env_file())]
            if op=='text_to_video':cmd+=['--request',str(request)]
            if op=='download':
                if not inputs.get('output_path'):raise ValueError('output_path required for download')
                cmd+=['--output',inputs['output_path']]
            done=subprocess.run(cmd,capture_output=True,text=True,timeout=240)
            if done.returncode: return ToolResult(success=False,error=done.stderr.strip() or 'Token Plan client failed',data={'job_path':str(job)},cost_usd=None)
            state=json.loads(job.read_text())
            return ToolResult(success=True,data={'job_path':str(job),'task_id':state.get('task_id'),'state':state.get('state'),
                'generation_completed':state.get('state')=='SUCCEEDED','poll_after_seconds':state.get('poll_after_seconds'),
                'billing_source':'existing Token Plan Credits; USD conversion unknown'},
                artifacts=[inputs['output_path']] if op=='download' else [],model='wan3.0-video',cost_usd=None)
        except (OSError,ValueError,KeyError,subprocess.SubprocessError) as exc:
            return ToolResult(success=False,error=str(exc),cost_usd=None)

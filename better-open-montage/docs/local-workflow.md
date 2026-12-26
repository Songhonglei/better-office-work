# 本地修正后的制作流程

此目录保存本地实际修正过的源码与流程，不是上游宣传案例合集。
依赖安装见 [README](../README.md)，音画字幕验收标准见 [同步 Skill](../skills/core/subtitle-sync.md)。
继续使用 Cinematic 管线的研究、方案、脚本、分镜、素材、剪辑、合成及检查点；
本地 Token Plan 客户端属于该管线允许的 custom scripts 路径，不跳过资产记录或审批。
已有授权与模型选择继续有效，不因恢复项目而重新询问同一决定。

## 有声连环画

已有选稿按 [illustrated-film](../../skills/illustrated-film/SKILL.md) 的 cinematic 自定义脚本路线运行。`scripts/illustrated_film.py` 读取选稿、旁白和场景配置，复用语音客户端、正式旁白证据与同步验收，默认将同页叠化改为连续取景，保护标出的主体、衔接同图跨场镜头并生成运镜对照图，逐帧核对硬字幕和插画区的异常跳动，复验运镜落点。按[抖动检查与修复](../skills/core/illustrated-motion.md)复核 motion.json，旧片用 motion-check 定位，确认同图重影后用 motion-fix 另存并复验。安装 `requirements-illustrated.txt` 和 FFmpeg 即可使用独立入口。向发布层交付验收通过的版本目录，保留本地中间文件。

## 1. 项目与配置

所有请求、任务状态、素材及结果写入 `projects/<id>/`。云端调用前沿用已有方案确定的
模型、声线、费用和渲染方式。客户端优先读取环境变量 `TOKEN_PLAN_API_KEY`，否则读取
仓库根目录 `.env`；可用 `--env-file <已有本机配置路径>` 复用现有配置，不提交真实 Key。
Key 不要求特定前缀；不要把普通 DashScope 地址与 Token Plan 套餐端点混用。

本地已经跑通的路线：视频 `wan3.0-video`；语音 `qwen-audio-3.0-tts-plus`，
声线 `longanlingxin`；识别 `qwen-audio-3.0-asr-flash`。这记录的是本次已验证配置，
不是所有新项目必须使用的模型，也不代替当前账号权限检查。

### 正式旁白验收

中文纪实片优先走本机已经配置的千问 Token Plan 路线。影片有正式旁白时，
在 `project.json` 写入 `"narration_required": true`，方案记录明确的模型、音色 ID、
选择依据以及各段的情绪、重音和停顿。先生成代表性样音，包含片头、情绪转折和收尾。
样音和文字不足以决定声线或讲述风格时，给用户听候选再确认。禁止用系统朗读、
占位音色或草稿 TTS 构建正式成片。服务或选定音色失败时说明原因并核实替代方案。

合成前保存 `artifacts/production-narration.json`。其中 `selection` 包含 `provider`、
`model`、`voice`、`reason`、`performance_direction`、`selection_status`
（`editor_selected` 或 `user_confirmed`）。`sample` 包含 `audio`、`request`、
`synthesis`，`takes` 列出每段的 `request`、`synthesis`、`recognition`。
`mix` 和 `subtitles` 各记录项目内 `path` 和 `sha256`。保留正式稿、真实 TTS
时间戳和独立识别结果。当前渲染校验使用 Token Plan 的请求和时间戳格式。

`video_compose` 的三个合成入口都会核查生产旁白记录。即使没有显式标记，
Cinematic 项目的素材清单中声明 `type: narration` 也会触发。校验会阻止系统或
占位声线、未决选声、缺失样音或 ASR，以及过期或替换过的混音和字幕进入合成。
成片再核对发音、气口、情绪、混音响度和字幕起止。无法实际试听时，标记听感待试听，
保留试听文件，区分技术通过和听感确认。

## 2. 生成与恢复素材

视频请求 JSON 由已审核分镜产生，必须明确 `model`、`input`、`parameters`；保留返回任务 ID：

```bash
python scripts/token_plan_video.py submit --job projects/<id>/artifacts/video-job.json --request projects/<id>/artifacts/video-request.json
python scripts/token_plan_video.py status --job projects/<id>/artifacts/video-job.json
python scripts/token_plan_video.py download --job projects/<id>/artifacts/video-job.json --output projects/<id>/assets/video/source.mp4
```

`submit` 发现已有任务记录会停止；网络响应不明确时先核查任务，不能自动重提付费生成。
`status` 查询原任务，`download` 仅在成功后保存结果。不要把脚本退出当作云任务完成。

语音请求 JSON 明确模型及 `input.text`、`voice`、`format="wav"`、采样率、语速、
`word_timestamp_enabled=true` 和当前模型支持的朗诵指令。长篇按第 8 节逐章生成和对齐。
先试听发音、换气、情感起伏，声音机械时调整演绎并重录。

```bash
python scripts/token_plan_speech.py synthesize --request projects/<id>/artifacts/tts-request.json --audio projects/<id>/assets/audio/voice-raw.wav --result projects/<id>/artifacts/tts-response.json
ffmpeg -i projects/<id>/assets/audio/voice-raw.wav -ar 48000 -ac 1 -c:a pcm_s16le projects/<id>/assets/audio/voice-clean.wav
python scripts/token_plan_speech.py recognize --audio projects/<id>/assets/audio/voice-clean.wav --result projects/<id>/artifacts/asr-response.json
```

客户端记录 TTS 处理中状态并保留原始时间戳。输出已存在时拒绝重做，需先检查记录。
流式 WAV 头可能带占位长度，必须重新导出并按解码样本计数，不信任声明时长。

## 3. 统一音频、字幕与剪辑时间轴

下面的 30 秒、600 毫秒只是此次项目参数，新片按审核时长传入：

```bash
python scripts/align_narration.py --project projects/<id> --audio projects/<id>/assets/audio/voice-clean.wav --tts-request projects/<id>/artifacts/tts-request.json --tts-response projects/<id>/artifacts/tts-response.json --asr-response projects/<id>/artifacts/asr-response.json --duration 30 --offset-ms 600
```

生成 `assets/audio/narration.wav`、`assets/subtitles.srt`、`artifacts/caption-timing.json`
与 `artifacts/narration-transcript.json`。音频按真实 PCM 样本补齐，ASR 句界与插入偏移同步变化。
脚本要求一段连续 TTS 的最终 native 时间戳，核对原稿与独立 ASR；不按字数猜测边界。
如果句界落在粗粒度识别单元内部，应重新细化对齐，而不是冒充逐字精度。

已核对的文字等价关系可通过 `--normalization-json` 显式传入，例如本次的
`{"三十三":"33"}`；不自动把不同文本当作一致。语音超长则调整脚本或时长，不截掉文字。
输出存在时换用新的项目输出位置，保留旧版成片供比较。

剪辑阶段将实测语句对应到画面动作，再交给现有 `audio_mixer` / `video_compose`。
Remotion 严格字幕使用 `lingerMs: 0, animateEntrance: false`；保留 `caption_pages`
或测量得到的 SRT，不重新平均分配 5 秒字幕。

## 4. 成片验证

```bash
python scripts/verify_media_sync.py --video projects/<id>/renders/final.mp4 --reference-audio projects/<id>/assets/audio/narration.wav --subtitles projects/<id>/assets/subtitles.srt --transcript projects/<id>/artifacts/narration-transcript.json --timing-source asr --output projects/<id>/artifacts/media-sync-check.json
```

参照干声来自独立准备的完整时间轴，不能从最终混音反向抽取来做循环自证。
同时完整解码 MP4、检查烧录字幕边界帧、看片试听画面含义与情绪，记录到项目验收文件。
自动数值通过不等于画面语义、实际字幕显现和声音情绪已经验收。
修改声音、语速、停顿或插入位置后，重新对齐、混音、渲染和复验。

## 5. 本地修复与同步

本地 OpenMontage 是源码修复入口；本目录是过滤资源后的可维护副本。
用 `scripts/sync_local_workflow.py --source <本地目录>` 预览，再加 `--apply` 执行；
脚本只同步公开源码、配置样例和测试，不改源目录、不处理私密项目、不自动提交或推送。
目标目录有未提交的已跟踪修改时会停止，避免覆盖直接在目标上做的修复。

上游更新用过滤补丁合入；本地 README 由本流程维护，上游宣传页不重新覆盖。
截图、宣传素材、示例贴图/音效按 `UPSTREAM.json` 过滤；需要其他上游示例时在独立
上游 checkout 中使用相应资源。保留程序源码不代表每个被裁掉素材的示例都能直接播放。

## 6. 声音换版与验收工具

先明确讲述或朗诵、声线、情绪转折，并尽早给用户试听。沿用已明确的风格及完整制作授权；
用户修订声音后，字幕、镜头锚点、混音、成片和旧验收均需重建。创意选择记录为代理选择，
不要伪称用户逐项批准。不要将单次试片的30秒、600毫秒或具体模型规定为所有项目默认值。

以下命令只使用已缓存语音与时间戳，不调用付费模型：

```bash
python scripts/narration_revision.py prepare --project projects/<id> --revision voice-v2 --audio <clean.wav> --tts-request <request.json> --tts-response <tts.json> --asr-response <asr.json> --duration 30 --offset-ms 600
python scripts/narration_revision.py mix --project projects/<id> --music <authorized-music.wav> --music-volume 0.3
python scripts/narration_revision.py check --project projects/<id>
```

`prepare` 的4个输入参数均为已有文件；`--project` 必须包含 `project.json`；
`--revision` 是新的唯一字母数字名称，可含短横线和下划线。`--duration` 是完整时间轴秒数，
`--offset-ms` 默认600且可调整。输出位于 `revisions/<revision>/`；失败保留原活动版本，
不覆盖旧素材。`mix` 不传 `--music` 则只有旁白，`--music-volume` 为0到1、默认0.3。
`check` 检查活动版本输入/输出哈希；成功退出0，缺失、过期或参数错误退出非零。
数字等已核对文字等价关系通过 `prepare --normalization-json <equivalents.json>` 传入，
此可选文件也纳入哈希检查；不自动把不同文稿视为一致。渲染前后均检查活动版本，
中途换声会使该次输出返回失败，不能沿用旧验收。
写入锁残留时先核查是否仍有写入进程，再移走锁文件恢复；不要重复生成云端素材。

剪辑记录 `metadata.narration_revision`，字幕 `source` 指向该版 SRT；Remotion atelier
props 顶层 `captions` 使用该版 `caption_pages` 的实际文字与毫秒时间。向 `video_compose`
传该版 `mix.wav` 为 `audio_path`。渲染前会拒绝混用旧版文件；工具不自动修改创意剪辑。
每次渲染后重跑数值验证，并对新 MP4 提取边界帧：

```bash
python scripts/review_caption_frames.py --video <final.mp4> --subtitles <measured.srt> --output <new-review-dir>
```

该工具的3个路径参数均必填，输出目录必须不存在；默认提取底部25%，
`--crop-bottom 0` 提取全帧；`--max-cues` 默认100，超出时显式提高限制。
退出0只表示提取完成，`review.json` 的状态仍为 `unverified`，须实际看片、试听。
OCR 可选，识别出疑似文字时人工复核，不能自动判字幕失败。

视频状态只查询已保存任务ID。客户端提供 `poll_after_seconds`（15到60秒）及状态变化历史；
交互执行中依建议间隔查询，只有状态变化、失败或需要用户处理时重点更新，避免反复播报。
查询超时不等于生成失败，不重新提交；等待多久也不视为审批或完成。
Token Plan 精确消耗由服务 `usage` 留证，美元换算未知时估算填 `null`，
并声明 `estimate_status: unknown` / `billing_source`；不能以0占位暗示免费。

测试依赖分层：离线同步测试仅需 `requirements-sync.txt`；整条本地流程安装
`requirements.txt`；字幕契约等 pytest 测试另装 `requirements-dev.txt`。
看板启动会校验 `projects_root`，已有其他目录服务时使用空闲端口，不停止旧服务。
检查点调用使用 `write_checkpoint(PROJECTS_DIR, project_id, ...)`；`init_project()` 返回的
单个项目目录不能作为 `pipeline_dir`。

### 审定稿字幕与镜头时间轴

字幕字形来自审定稿；TTS 与 ASR 原始响应保留作校验。经人工核实的同音字可在
`--normalization-json` 显式登记。按波形或试听核实的局部时间调整用
`prepare --timing-review <review.json>`，格式为
`{"asr_sha256":"<原始 ASR 文件哈希>","changes":[{"cue":1,"text":"陈塘关，","startMs":740,"evidence":"已检查弱字头波形"}]}`。
`cue` 从1起算，时间是包含旁白插入偏移的全局毫秒。原始 ASR 不改动。

Atelier 可用 `narration_revision.py props --project <project> --plan <plan.json> --public-dir <public> --output <props.json>`
一次生成 `shots`、逐条 `captions`、帧率和时长。计划包含 `fps`、`audio` 与按顺序排列的
`shots`（每项 `id`、`src`、可选 `source_in_seconds`/`source_out_seconds`）。
首镜从第0帧开始，后续镜头用 `start_cue` 绑定当前字幕，可用 `lead_ms` 提前切画。
在 public 中放当前混音和已审看片段。编排工具用 FFprobe 验证素材时长，
与烧录字幕共用量化规则。定制组件用 `calculateMetadata` 读取 `fps` 和 `durationInFrames`，
将 `sourceStartFrame` 传给 `trimBefore`，将 `playbackRate` 传给视频组件。
合成仍按同步 Skill 逐项验收。

## 7. 并列选择 MacH3 Metal 与 Token Plan Wan3

两项均注册为 `video_generation`，由 `video_selector` 发现；显式选择
`preferred_tool`，不静默切模型。`h3_max_video` 是另一个云端服务，不是本机 MacH3。

| 选择 | 精确工具名 | 当前接入范围 | 调用与计时 |
|---|---|---|---|
| 本地 MacH3 Metal | `mach3_metal_video` | MiniMax-H3 / h3.c，T2V 与首帧 I2V，默认 base 8 步或 turbo 6 步，原生音频 | 已配置 ComfyUI 的 H3c 节点；0.25至15秒、24fps、17帧网格，必须实测返回长度 |
| Token Plan Wan3 | `token_plan_wan3_video` | `wan3.0-video` 文生视频，多镜头 | 保留已有套餐客户端；2至30整数秒、480P/720P/1080P，异步任务需继续查询和下载 |

本地模型与权重保留在原安装位置，不导入本仓库。依赖为 requirements.txt、
现有 MacH3 Metal ComfyUI 服务、h3.c引擎和模型；不需在OpenMontage内重装PyTorch。
服务默认沿用 `COMFYUI_VIDEO_SERVER_URL` / `COMFYUI_SERVER_URL` / localhost:8188。
服务、模型与当前任务继续由 ComfyUI 管理。共享队列忙时默认拒绝新提交。
MacH3原生有声，若采用独立TTS必须在剪辑中明确静音/混音；同步流程保持不变。

示例仅表达已授权生成时的参数；查询可选项用 `operation: rank`，不会生成：

```python
from tools.tool_registry import registry
registry.discover()
registry.get('video_selector').execute({
    'operation': 'rank', 'prompt': '雪夜茶盏',
    'allowed_providers': ['mach3_metal', 'token_plan'],
})
# 本地生成参数：preferred_tool='mach3_metal_video', prompt=..., output_path=...,
# duration=5, mode='base'或'turbo', resolution='544P'或'768P', aspect_ratio='16:9'
# 可用width/height明确覆盖尺寸，必须为32的倍数，64至2048；高尺寸不保证内存充足。
# 云端生成参数：preferred_tool='token_plan_wan3_video', prompt=...,
# job_path='projects/<id>/artifacts/wan3-job.json', duration=30, resolution='1080P'
```

Turbo分支需要本机已安装Turbo LoRA，不自动下载。
MacH3 首帧图生视频使用 `operation="image_to_video"` 和 `reference_image_path`，传本地单张 PNG、JPEG 或 WebP。支持 `steps`（整数 2 至 100）。先查服务的 `image_to_video` 能力，首帧仅上传至配置的 ComfyUI。尾帧、多参考及续拍仍走专门工作流。
需要角色一致性时，可用已安装节点的原生工作流验证参考图或续拍，再决定是否批量生成。

Wan3的 `status` / `download` 操作直接调用 `registry.get('token_plan_wan3_video')`，
传同一 `job_path`；下载另传 `output_path`。PENDING/RUNNING仅表示提交成功，不代表已有视频。
凭据优先环境 TOKEN_PLAN_API_KEY；也可在环境或本机.env中设 TOKEN_PLAN_ENV_FILE，指向
已有私密.env。使用 `--env-file` 的旧客户端仍保留。套餐美元换算未知，不当作免费。

MacH3 默认在队列忙时停止。明确需要排队时传 `queue_when_busy: true`，
任务排在已有 ComfyUI 任务之后，由服务串行执行；不会中断当前任务或立即卸载其模型。
每镜使用唯一的 `job_path`。通过选择器传 `job_action: submit` 可先保存提交记录并返回；
`run` 同步等待。用同一 `job_path` 执行 `status` 查 queued/running/completed/failed，
执行 `resume` 等待并把 MP4 保存到 `output_path`。例如：

```python
selector = registry.get("video_selector")
request = {
    "preferred_tool": "mach3_metal_video",
    "prompt": "红绫在风中展开",
    "output_path": "projects/<id>/assets/video/sea.mp4",
    "job_path": "projects/<id>/artifacts/sea-job.json",
    "mode": "turbo", "duration": 4, "job_action": "submit",
}
submitted = selector.execute(request)
status = selector.execute({**request, "job_action": "status"})
clip = selector.execute({**request, "job_action": "resume"})
```

提交成功只表示服务器接单。记录保存服务器地址、客户端 ID、原始工作流及哈希；
`submission_unknown` 时用记录里的工作流去 ComfyUI 核对队列或历史，确认结果前保留记录。
旧项目仍可用 `resume_prompt_id`；哈希从原任务历史读取。WebSocket 优先使用已安装的
`websocket-client` 或 `requirements.txt` 自带的 `websockets`，断线时读 REST 历史。
结果分别记录服务器排队、推理和下载秒数，进度消息集中在正常等待入口。

MacH3 T2V 的估时以同机器同规格试片为准。本机一次 960×544 Turbo 实测中，
4秒请求约5分钟、8秒请求约13分钟，另计排队和渲染。用实测素材长度剪辑，
在成本较高时优先验证最难镜头与角色连续性。

## 8. 长篇纪实片

### 人物与画面预检

在分镜锁定时列出关键人物及其出镜要求。成片默认每位关键人物都需要一张可辨认的档案肖像和一张真实合照。人物可按分镜需要显式设置 `required`。网搜到的资料先登记来源和署名，再核对公开发布权。实际剪辑选中的镜头要引用清单中的 `asset_id`。合照用 `people` 记录至少两位人物，合成补景声明为 `kind: synthetic`。

```json
{
  "subjects": [{"id": "mentor", "required": ["portrait", "group"]}],
  "assets": [{
    "id": "mentor-group", "kind": "group", "path": "assets/images/mentor-group.jpg",
    "source": "https://example.org/archive/group-photo", "credit": "Archive / photographer",
    "rights": {"status": "unverified"},
    "people": [{"subject": "mentor", "face": [0.2, 0.1, 0.35, 0.4]}, {"subject": "colleague"}]
  }]
}
```

可为每张脸提供原图归一化边框 `[left, top, right, bottom]`。封面式裁切截断已标注的脸会让预检失败。缺少脸框的裁切及人物视频需要看片确认。`contain` 保留原图内容。`cover` 可用 `anchor: [x, y]` 调整裁切位置。自制及合成画面可用项目内 `creation_record` 记录制作来源。取得具体发布许可后才写 `rights.status: cleared`，同时给出 `rights.evidence`。图片来源、照片文字说明和公开可访问状态各自不能代替许可。

```bash
python scripts/documentary.py preflight --project "$PROJECT" --manifest "$ASSET_MANIFEST" \
  --plan "$FRAME_PLAN" --subtitles "$SRT" --contact-sheet "$PROJECT/artifacts/contact.jpg" \
  --report "$PROJECT/artifacts/documentary-preflight.json"
```

省略 `--plan` 可先查素材库存。进入成片前用真实帧计划再查一次。技术预检与发布权分别报告，授权待查的镜头仍可生成内部剪辑预览。

帧计划预检和正式导出都会运行以下检查。运行 `preflight` 时可用 `--report` 保存完整报告。

- **画面重复**。`picture_repeats` 按成片实际采用的源入点、剪辑区间和裁切抽帧。连续约 0.8 秒的画面匹配会列出两个镜头 ID 和成片时间码，素材改名、重新编码或截取不同区间后仍可比对。导演根据报告保留有意的回闪和蒙太奇呼应，并替换无意重复。报告会注明跳过的短镜头和解码失败，需要时逐条看片。
- **标题停留**。在帧计划的 `title_cues` 中记录每个角标、城市名或章节标题的 `id`、`text`、`first_frame`、`fade_from_frame` 和 `end_frame`。帧号使用全片时间轴。`first_frame` 是完整显示的首帧，`fade_from_frame` 是淡出起点，`end_frame` 是标题消失后的边界。无淡出时后两者相同。完整显示不足 3 秒会阻止导出。连续显示的标题可以跨镜头。只有确认全片无标题时才使用空数组。旧项目缺少时序会显示 `unverified`，已烧在素材里的标题需从制作时序或看片补录。
- **局部清晰度**。`local_sharpness` 按选用的源入点和裁切抽帧，常规抽样通常每秒 4 帧，每镜头最多 160 个常规样本。在 macOS 用 Apple Vision 逐脸检测，并在相邻帧关联脸框。通用区域比较同一镜头里构图相近的画面。可在镜头中填写 `sharpness_regions: [{"id":"letter","box":[0.2,0.3,0.7,0.6]}]`，用成片的归一化左、上、右、下坐标标出必须看清的区域。报告列出持续偏软和人脸跟踪中断，另记太小或缺乏纹理的采样数。正常远景和虚化结合看片判断。缺少 Vision 时，网格和手动区域仍可用，报告会记录人脸检查的覆盖缺口。
- **首尾和转头区间**。每条视频镜头的前后半秒逐帧取样。填写 `sharpness_focus: [{"id":"head-turn","first_frame":13,"end_frame":32}]` 可增加转头等区间。这里用镜头内相对帧号，包含首帧、排除结束帧。报告的 `dense_coverage` 显示每区间的成片帧号、取样数和检到脸的帧数，`sampling: "dense"` 标记短时清晰度提示。已跟踪的人脸使用同一条轨迹的清楚帧作比较。可配合手动区域检查侧脸和眼部细节。
- **关键动作锁帧**。在镜头填写 `action_locks: [{"id":"bag-lift-turn","first_frame":20,"end_frame":94,"box":[0.22,0.04,0.92,0.94]}]`。区间同样使用镜头相对帧号，`box` 可选，建议圈住手、包带和人物侧脸。预检报告记录锁定区间。试片替换和局部锐化在预览、应用时都会比较原片对应帧，检查缺失动作、可分辨的错帧和构图变化。校验基于低分辨率画面结构，仍需看片确认手部、包带等细节。

预检加 `--sharpness-evidence artifacts/sharpness-frames` 可保存带框全景和原输出尺寸局部图。检查报告中标为 `repairable` 的轻度软焦候选后，生成待确认预览。

```bash
python scripts/documentary.py sharpness-preview --project "$PROJECT" \
  --plan "$FRAME_PLAN" --manifest "$ASSET_MANIFEST" --subtitles "$SRT" \
  --from-report "$PROJECT/artifacts/documentary-preflight.json" --finding "$FINDING" \
  --review-dir artifacts/sharpness-candidate
```

请用户查看候选素材与 `comparison.png`，明确确认具体方案后再执行下列命令。`CONFIRM` 是所选预览的确认码。确认码绑定帧计划、原素材、对比图和候选文件。轻度修复使用带羽化的局部锐化，严重失焦、持续移动的人脸和跟踪中断交给看片剪辑。修复本身只作用于该区域与区间。

已有超分、重生成或剪入点调整的试片时，用以下命令制作带接缝的并排预览。两个帧号使用全片时间轴。试片须用计划分辨率与帧率，帧数等于所选区间的长度。审批文件的 `application_scope` 记录实际应用区间、镜头边界和预览上下文。短试片扩到更长区间需要生成对应长度的试片并重新确认。

```bash
python scripts/documentary.py picture-preview --project "$PROJECT" \
  --plan "$FRAME_PLAN" --manifest "$ASSET_MANIFEST" --subtitles "$SRT" \
  --shot metro --candidate assets/video/metro-trial.mp4 \
  --first-frame 4909 --end-frame 4999 --review-dir artifacts/metro-trial-review
```

左侧为原画面，右侧为候选。查看 `comparison.mp4` 后，沿用下列 `sharpness-apply` 命令传入这次的审批文件和确认码。同一确认码应用的帧段由审批文件确定。应用后在 `approved-repair.json` 核对 `applied_scope` 及动作锁帧证据。带该素材清单正式导出时，预检还会核对批准的镜头边界、入点、裁切和候选哈希。

```bash
python scripts/documentary.py sharpness-apply --project "$PROJECT" \
  --plan "$FRAME_PLAN" --manifest "$ASSET_MANIFEST" --subtitles "$SRT" --mix "$MIX" \
  --approval artifacts/sharpness-candidate/approval.json --confirm "$CONFIRM" \
  --revision-dir artifacts/sharpness-approved --output renders/master-sharpness-revision.mp4
```

确认后会保存新的计划、素材清单和确认记录，并按原时间轴导出新成片。若导出阶段失败，可用修订目录下的 `plan.json` 和 `assets.json` 从正常导出入口重试。新成片仍需检查修复区域是否有锐化光晕，以及整段动作是否连贯。

### 千问样音、逐章生成和预算

选同一小段文案比较具名候选音色，包含生僻人名、数字和一次语气转折。沿用现有 Token Plan 配置。选声或演绎方向拿不准时，把代表性样音给用户确认。对明确选定的样音保留试听意见和音频哈希。每章写明重音、气口和语速。

```bash
python scripts/narration_revision.py audition --project "$PROJECT" --sample-id mentor-a \
  --request "$PROJECT/artifacts/mentor-a-request.json"
python scripts/narration_revision.py generate-take --project "$PROJECT" --take-id chapter-01-v1 \
  --plan artifacts/chapter-plan.json --request "$PROJECT/artifacts/chapter-01-request.json"
python scripts/narration_revision.py prepare-chapters --project "$PROJECT" --revision feature-01 \
  --plan artifacts/chapter-plan.json
python scripts/narration_revision.py mix --project "$PROJECT" --music "$MUSIC"
```

`audition` 与 `generate-take` 会调用 Token Plan，已完整保存的同 ID 请求可复用。保留超时或待响应记录，核对结果后才安排新的请求。试听和逐章合成均要求具名 Qwen 音色，系统配音及草稿 TTS 由正式旁白门禁拦截。单章返工用新 take ID，其他章继续引用已有文件。

章节计划包含正式旁白的 `selection` 和 `sample`，样音附 `listening: {status: "pass", audio_sha256: "...", notes: "..."}`。准备一组 `chapters`，每章记录 `id`、`audio`、`request`、`synthesis`、`recognition` 和可选的 `recognition_input`、`budget_ms`、`captions`。默认按标点断句，必要时显式给字幕列表，并保留原稿字词。人名或数字的书写差异用 `native_equivalents` 或 `asr_equivalents` 明确说明。填写 `equivalence_notes`，自然发音错误要重录。总预算用 `duration_ms`，另有 `lead_ms`、`gap_ms`、`tail_ms`，章节合成按测得的 48 kHz 采样数拼接。

超出单章或全片预算时，先调整相应章节的文案或演绎再生成。审看 ASR 标出的字幕边界差异。混音生成正式旁白证明，改动样音、原始录音、识别结果、音乐或时间轴后都需要新修订。最终仍要实际试听成片，确认发音、情绪、气口及混音。

### 共用帧时间轴和增量导出

`options.exact_timeline` 为 `video_compose` 的 `compose` 和获批 FFmpeg 路由的 `render` 提供同一份帧计划。设置偶数 `width`、`height`，整数 `fps` 和 `duration_frames`。每个镜头提供唯一 `id`、项目内 `source`、`asset_id` 和 `at_frame` 或 `at_cue`。首镜头从 0 开始，`at_cue` 从 1 开始。视频可给 `source_in_ms`，素材不足默认报错，确实需要定格时显式设置 `hold_last_frame: true`。正式旁白的 `narration_revision` 必须与活动修订相同。烧录字幕指定支持相应语言的 `subtitle_font`，`burn_subtitles: false` 用于已有内嵌字幕或需另交字幕的版本。

```bash
python scripts/documentary.py compile --project "$PROJECT" --plan "$FRAME_PLAN" --subtitles "$SRT"
python scripts/documentary.py render --project "$PROJECT" --plan "$FRAME_PLAN" --manifest "$ASSET_MANIFEST" \
  --mix "$MIX" --subtitles "$SRT" --output renders/master.mp4
```

SRT、镜头和最终视频使用同一套整帧边界。镜头片段按素材字节、裁切、解码区间、视觉规格和烧录字幕缓存。最终只混入一次 AAC 音频，并核查视频帧数、音轨时长及输入哈希。导出旁附 `master.timeline.json`，记录帧区间、缓存命中和成片哈希。对片头、字幕切换、镜头交界和最后一秒抽帧复查。

### MacH3 批次与成片验收

首帧批次可在 request 内加 `operation`、工程内的 `reference_image_path`、宽高和步数，初始化时锁定图片摘要。见[分辨率试镜及首帧示例](../../skills/illustrated-film/references/production.md)与[逐镜跟踪及口型](../../skills/illustrated-film/references/face-performance.md)。

批次计划用 `{"shots":[{"id":"hall","request":{"prompt":"...","duration":3.25,"mode":"turbo","seed":42}}]}`。逐镜头记录执行状态、实际视频时长和审核意见。能从服务拿到开始时间时报告排队时长。

```bash
python scripts/mach3_batch.py init --project "$PROJECT" --batch feature --plan "$MACH3_PLAN"
python scripts/mach3_batch.py submit --project "$PROJECT" --batch feature --queue-when-busy
python scripts/mach3_batch.py status --project "$PROJECT" --batch feature
python scripts/mach3_batch.py collect --project "$PROJECT" --batch feature
python scripts/mach3_batch.py review --project "$PROJECT" --batch feature --shot hall --verdict approved --note "镜头及内容已核对"
```

`collect` 只下载已完成任务；已有任务记录可用 `adopt --shot <id> --job <job.json>` 接入。状态未知或运行中的任务继续查同一批次；明确失败或看片标为 `rejected` 的镜头才可用 `retry --shot <id>` 重跑。它保留先前尝试，并可用 `--adjustments` 调整分镜参数。实际时长以下载文件为准，避免按 MacH3 请求秒数锁剪辑点。

用 `verify_media_sync.py` 生成独立技术校验。另作听感、字幕和画面检查，各提交 `{status: "pass"|"fail", video_sha256: "...", notes: "..."}`。与同一个成片哈希、混音和字幕核对一致后，使用独立发布检查。

```bash
python scripts/documentary.py release-check --project "$PROJECT" --manifest "$ASSET_MANIFEST" \
  --video renders/master.mp4 --sync "$SYNC_REPORT" --listening "$LISTENING_REVIEW" --visual "$VISUAL_REVIEW" \
  --report "$PROJECT/artifacts/release-check.json"
```

使用逐帧纪实流程的发布阶段读取这份报告。技术、听感、画面及公开发布权各自过关后，才将该版本标记为可发布。

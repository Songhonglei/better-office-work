# 本地修正后的制作流程

此目录保存本地实际修正过的源码与流程，不是上游宣传案例合集。
依赖安装见 [README](../README.md)，音画字幕验收标准见 [同步 Skill](../skills/core/subtitle-sync.md)。
继续使用 Cinematic 管线的研究、方案、脚本、分镜、素材、剪辑、合成及检查点；
本地 Token Plan 客户端属于该管线允许的 custom scripts 路径，不跳过资产记录或审批。
已有授权与模型选择继续有效，不因恢复项目而重新询问同一决定。

## 1. 项目与配置

所有请求、任务状态、素材及结果写入 `projects/<id>/`。云端调用前沿用已有方案确定的
模型、声线、费用和渲染方式。客户端优先读取环境变量 `TOKEN_PLAN_API_KEY`，否则读取
仓库根目录 `.env`；可用 `--env-file <已有本机配置路径>` 复用现有配置，不提交真实 Key。
Key 不要求特定前缀；不要把普通 DashScope 地址与 Token Plan 套餐端点混用。

本地已经跑通的路线：视频 `wan3.0-video`；语音 `qwen-audio-3.0-tts-plus`，
声线 `longanlingxin`；识别 `qwen-audio-3.0-asr-flash`。这记录的是本次已验证配置，
不是所有新项目必须使用的模型，也不代替当前账号权限检查。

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
`word_timestamp_enabled=true` 和当前模型支持的朗诵指令。连续一段旁白可避免分段累计偏移；
先试听发音、换气、情感起伏，不能靠 EQ 或统一拉伸补救机械朗读。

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

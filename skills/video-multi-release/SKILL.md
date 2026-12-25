---
name: video-multi-release
description: "当用户需要制作中文口播或混剪视频、配音、字幕与封面、将连环画成片打包为三平台封面和文案，或向小红书、视频号和抖音分发视频时使用。"
metadata:
  version: "1.9.1"
  bins: [ffmpeg, ffprobe, python3, node, npm, npx, ego-browser]
  python_optional: [PIL]
  displayName: 口播视频制作与多平台发布
  openclaw:
    requires:
      env:
        - DASHSCOPE_API_KEY
    primaryEnv: DASHSCOPE_API_KEY
---

# 口播视频制作与多平台发布

只做成片时停在质检与本地交付。`scripts/produce.py` 负责制作和恢复，`scripts/release.sh` 负责上传与发布。小红书纯图文用 `xhs-image-note-release`。

连环画视频按 [有声连环画发布材料](references/illustrated.md) 走 `scripts/illustrated_release.py`，复用 `illustrated-film` 或旧版 OpenMontage 验收的母版。需要从书稿开始时，先用 `lianhuanhua-book` 导出，再用 `illustrated-film` 合成。只做封面无需配音密钥或平台登录。

## 依赖

- 制作前检查 Python 3、FFmpeg / ffprobe、Node.js、npm 和 npx。卡片路径使用 HyperFrames、Chrome 与 `xhs-image-note-release` 的卡片生成器。字幕栅格化需要 Pillow。见[依赖与音乐署名](workflow-details.md#deps)。
- 配音需要 `DASHSCOPE_API_KEY`。首次配置见[账号与密钥](workflow-details.md#setup)，`scripts/onboard.sh --verify` 会真实调用 TTS。保留既有 WorkBuddy 数据目录，密钥不进入命令、代码或日志。
- 上传需要 `ego-browser` 和目标平台登录态。先读[硬边界](workflow-details.md#limits)、[平台差异](workflow-details.md#platforms)与[账号锁定](workflow-details.md#accounts)。锁定默认关闭，仍要核对账号、平台和作品。文案先查[跨平台发布限制](workflow-details.md#copy-rules)。

## 制作与验收

按[快速开始](workflow-details.md#start)选择项目目录与已有素材，保留任务指定的画幅、语言和交付范围。

| 环节 | 按需读取 | 主要脚本 |
|---|---|---|
| 生成素材、混剪、恢复 | [制作入口](workflow-details.md#production) · [混剪与缓存](references/mixed-production.md) | `produce.py`、`production_common.py`、`comfy_assets.py`、`render_mixed.py` |
| 卡片与标题 | [卡片制作](references/card-production.md) · [安全区与逐张复核](references/card-text-safety.md) | `gen_cards.py`、`find_safe_area.py`、`title_safe_check.py`、`cards_contact_sheet.py` |
| 旁白、时间轴与混音 | [音色与时长](references/voice-and-timing.md) | `estimate.py`、`tts.py`、`build_composition.py`、`mix_audio.py`、`rebuild.sh` |
| 字幕与成片检查 | [字幕要求](references/subtitle-prompt.md) · [质量检查](workflow-details.md#production) | `subtitle_track.py`、`subtitle_variants.py`、`verify_sync.py`、`quality_check.py`、`release_receipt.py` |
| 封面与话题 | [独立封面](workflow-details.md#covers) · [热点关联](workflow-details.md#topics) | `gen_covers.py`、`hot_topics.py` |

脚本位于 `scripts/`。接续制作时核对当前素材、旁白和时间轴，逐平台确认字幕与成片匹配。交付前检查本轮 `out/quality_report.json` 并抽看字幕，旧报告不能证明新成片通过。

封面单独生成，核对竖版 3:4、抖音横版 4:3 和备用 16:9。清单写入或校验失败时先修复再复核，不用旧清单证明本轮成功。使用曲库时按[曲目许可](assets/music/README.md)署名。

## 上传与发布

**敏感作品只允许「仅自己可见」**。先检查实际成片、封面、配音字幕、文案及历史审核结果。即使用户确认发原版、继续发布、三端同步或定时发布，也必须在每个平台提交前选中并重新读回「仅自己可见」。没有入口、状态不明、权限回退或只能选好友时停止该平台，不得先公开再转私密。手动操作、脚本、恢复草稿、换片、重发同样执行。私密投稿仍可能触发审核及账号处罚，不用它试探已被禁止的内容。

按[敏感内容与可见范围](references/release-behavior.md#visibility)由助手传入 `CONTENT_RISK=sensitive`。风险未排除或未判定按 `uncertain`，同样仅限本人。只有经复核的普通作品才用 `standard` 走常规流程。发布后逐平台核对作品实际权限，单列审核结果。

**优先上传验收通过的最终原片**（默认 `MAX_VIDEO_MB=0`）。上传失败先查网络、超时和后台记录。仅在原片重试仍失败或平台明确限额时，为受影响的平台单独制作副本。1080p 视频目标码率 **6–8 Mbps**，保留原分辨率、帧率、时长和原音轨，不覆盖母版。按[上传画质与复核](references/release-behavior.md#upload-quality)验收，逐平台记录实际使用版本。

**抖音、视频号、小红书默认关联「上海市」**。用户明确指定其他地点或不显示位置时按当次要求执行。先用 `MODE=stage` 填表，再由助手在各平台编辑页[选择并核实发布位置](references/release-behavior.md#release-city)，按授权保存或发布。换片、换封面、恢复草稿及续跑后重新核实，逐平台记录位置。

1. 明确设置 `PLATFORMS`，只操作指定平台。`MODE=stage` 会上传并填表，`draft` 保存草稿（抖音退回 stage）。`publish` 和 `FINISH=1` 都需要明确发布授权。详见[发布行为](references/release-behavior.md)和[平台规格](references/platform-specs.md)。
2. 替换线上作品须有删除和重发授权。先按[替换流程](references/replace-published-video.md)记录旧稿全部参数、封面和平台差异，确认材料齐全再操作。
3. 保存草稿或发布前，在每个平台的实际封面预览中逐张检查已选图片、裁切和缩略图。核对书名和文案清楚，关键人物未被裁掉或被界面遮挡，抖音的横竖两栏分别显示正确封面。自定义封面回退到视频首帧时，先修正并复核。
4. **原创声明是提交前必查项。** 抖音、小红书、视频号逐个平台检查。对符合条件的原创作品，只要平台提供可用的「原创声明」或「声明原创」入口，就必须勾选、完成确认，并在提交前回读开关已选中或页面显示「已声明原创」。已选中时保留。AI 标注单独核对，不能代替原创声明。
   - 存草稿、立即或定时发布、重发及编辑已发布作品均适用。换片、换封面、加入合集、恢复草稿或续跑后重新核实。若选择被重置，重新勾选并回读。
   - 脚本不能核实时先用 `MODE=stage` 填表，在实际编辑页完成核验。**有可用入口却未选中或无法确认时，暂停该平台提交**，不得用 `publish` 或 `FINISH=1` 跳过。点击成功或弹窗关闭不足以证明已选中。
   - 检查更多设置和声明弹窗。确认平台无入口、功能被禁用或作品不符合条件时，如实记录原因，不虚报原创。逐平台报告声明状态，区分已勾选和平台审核通过。
5. 按[发布后核验](workflow-details.md#verify)回查后台，逐平台记录账号、素材版本、执行模式和实际结果。仅填表、已存草稿、已发布、待核实分别报告。短信验证交给本人处理，状态未知先回查，禁止直接重发。
6. 失败查[错误码](references/error-handling.md)、[重跑条件](workflow-details.md#errors)及[平台问题](references/platform-pitfalls.md)。`xhs.mjs`、`channels.mjs` 和 `douyin.mjs` 分别处理三个平台，界面基线见 [UI 锚点](references/platform-ui-anchors.json)。

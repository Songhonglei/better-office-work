# video-multi-release v1.9.0

[连环画成片转三平台封面与文案](references/illustrated.md) 支持离线准备，上传另行授权。

中文口播视频的**制作 + 发布**一条链：卡片/混剪素材 → Qwen 分段配音 → 音频驱动时间轴 → 混音 →
烧录字幕 → 质检 → 发小红书 / 视频号 / 抖音。

和普通「一键发布脚本」的区别在于它假设事情会出错：每一步都有前置校验、回执与恢复点，
参数在动手之前就校验完，失败有固定退出码，发布后强制回读线上状态核验。

## 能干什么

| 环节 | 做什么 |
|---|---|
| 素材 | 本地 ComfyUI 生成配图；按 `voice_script.json` 的 `visual` 字段决定每段用卡片、图片还是视频 |
| 卡片 | 生成竖版卡片并自动找暗部留白叠字；输出全检联系表，强制逐张目视复核 |
| 配音 | Qwen TTS 分段合成，支持音色预设与语速；先估算时长，避免成片失控 |
| 时间轴 | 音频实测时长驱动，不按字数估；落盘 `timeline.json`，改稿重跑即增量 |
| 混音 | 人声铺设 + BGM 垫底 + limiter；有内容指纹，输入没变就跳过 |
| 字幕 | 按平台档位烧录，文字按墨迹在底板里双居中，标点不出现在行首 |
| 质检 | 时长／黑帧／静音／字幕文字与时间覆盖，产出 `quality_report.json`；不过闸门不许发 |
| 发布 | 小红书、视频号、抖音；`stage`（上传并填表）／`draft`（草稿）／`publish`（真发）三种模式 |

## 依赖

- `ffmpeg` / `ffprobe`、Python 3 + Pillow、Node.js
- `ego-browser`：真实浏览器控制，平台登录态靠它
- `DASHSCOPE_API_KEY`：Qwen TTS
- ComfyUI（可选）：本地出图

```bash
bash scripts/onboard.sh          # 首次配置：写 .env（权限 600）
bash scripts/onboard.sh --verify # 真调一次 TTS 验证密钥
```

## 快速开始

按[任务入口](SKILL.md)检查依赖，进入项目目录后按[制作步骤](workflow-details.md#start)准备配音、素材与独立封面。下面假设已设置 `SKILL` 为本 Skill 的绝对路径。只需本地成片时，在质检后停止。

```bash
bash "$SKILL/scripts/rebuild.sh" "$PWD"
```

上传前先按[敏感内容与可见范围](references/release-behavior.md#visibility)判定 `CONTENT_RISK`，敏感或未判定作品只允许「仅自己可见」，提交前无法核实则停止。

仅在允许上传到对应账号后执行下例。`stage` 会上传文件并填表。`publish` 和 `FINISH=1` 需要明确的发布授权，提交后[核对管理后台](workflow-details.md#verify)。

```bash
PLATFORMS=xhs,douyin MODE=stage VIDEO="$PWD/out/final.mp4" \
  TITLE="标题" DESC="描述" TOPICS="话题1,话题2" \
  COVER="$PWD/covers/cover_3x4.png" COVER_HORIZONTAL="$PWD/covers/cover_4x3.png" \
  bash "$SKILL/scripts/release.sh"
```

非 `out/final.mp4` 的成片发布时必须带 `QUALITY_REPORT=out/quality_report-<平台>.json`，
否则质检闸门会因指纹不一致拒绝发布。

## 三平台差异（实测）

| 项 | 小红书 | 抖音 | 视频号 |
|---|---|---|---|
| 字幕底边（画面高比例） | `0.86` | `0.85` | `0.83` |
| 允许区间 | `[0.83,0.87]` | `[0.80,0.88]` | `[0.78,0.845]` |
| 底板限宽 | 不限 | `0.72W`（避右侧按钮列） | 不限 |
| 首行 UI | 昵称行 `0.90` | 昵称行 `0.875` | 时间码行 `0.849` |

档位与上下界的唯一真源是 `references/platform-ui-anchors.json`，比例一律相对**视频画面高度**，
不是整屏高度。跨平台套画面顶边是这类返工的头号原因。

## 账号锁定

多账号环境下防发错号：`config.json` 的 `accounts` 段声明期望账号，发布前在登录态确认之后、
上传之前核对，不符直接 `exit 22`，不留半成品。默认关闭，本地按需开启。

## 目录

```
SKILL.md       任务入口与发布边界
workflow-details.md  制作、质检、发布与故障处理步骤
scripts/       制作与发布脚本（Python + Node ESM + bash）
references/    平台踩坑现行结论、错误码对照、发布链路行为、卡片制作与叠字安全区、
               音色与时长、平台 UI 锚点表（按任务查阅）
assets/music/  CC-BY 背景音乐（曲目不随包分发）
tests/         单测
```

## 相关 skill

字幕位置的独立检查与修复能力已拆到 [`subtitle-safe-area`](../subtitle-safe-area/)：
任何竖屏视频（包括别人的）都能量位置、按档位重烧、从手机截图反推该烧多少。

## 许可

MIT，见 [LICENSE](LICENSE)。

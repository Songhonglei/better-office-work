# Better Open Montage

这是 [OpenMontageInc/OpenMontage](https://github.com/OpenMontageInc/OpenMontage)
的派生维护版本，放在 `Songhonglei/better-office-work` 的 `better-open-montage/`
目录中。保留上游程序源码、Skills、原版权声明和 [AGPLv3 许可证](LICENSE)。
本目录采用过滤示例视频后的源码快照导入；“派生 / fork 自上游”指代码来源，不是 GitHub 独立
Fork 仓库关系。来源基线为 [`fecb9a1`](https://github.com/OpenMontageInc/OpenMontage/commit/fecb9a1e3cc23ef84de30b272059457a427f16f8)，
不宣称已经同步到上游最新版本。机器可读记录见 [UPSTREAM.json](UPSTREAM.json)，
后续合并升级见 [维护说明](docs/upstream-maintenance.md)。

## 瘦身范围

省略 3 个上游示例视频，共 58,391,373 字节（约 58.4 MB）；原始文件路径、
Git blob 校验值和大小记录在 [UPSTREAM.json](UPSTREAM.json)。程序源码、Skills、
测试、字体、图片和小型音效保留。被省略的视频不进入本次提交及其父提交历史，
需要运行相关示例时可从对应上游提交按需取回；默认不要把视频重新提交到仓库。
后续升级也按同一扩展名策略过滤视频，先评估清单中的资源是否仍为可选示例。

## 本地增强（2026-12-02）

- [同步制作 Skill](skills/core/subtitle-sync.md)：按解码后的 PCM 样本数确认时长，
  统一旁白、字幕、剪辑的全局时间轴；禁止把名义 5 秒片段或按字数分配的字幕当作实测对齐。
- [同步检查脚本](scripts/verify_media_sync.py)：检查分段长度、成片五处语音窗口偏移、
  SRT 文本和实测转录的起止边界；保存输入 SHA-256 和阈值，弱匹配标为未确定。
- Cinematic 素材、剪辑、合成和 Reviewer 接入同一规范；换声线、语速、停顿后必须重建
  字幕并复验。画面语义、字幕实际显现、口型及情绪朗诵仍须实际看片试听。
- Remotion `CaptionOverlay` 新增可选 `lingerMs`、`animateEntrance`，严格同步时可设
  `0`、`false`；原有默认行为保留。
- 补充最小依赖清单和回归测试；保留上游 README 和其他能力，不把本次 30 秒试片
  的模型、时长、声线设为所有视频的默认值。

## 依赖与安装

### 只检查已有视频的同步

依赖：Python 3.10+、[requirements-sync.txt](requirements-sync.txt) 中的 NumPy、
可在 `PATH` 上调用的 `ffmpeg` 和 `ffprobe`。不需要 Node、GPU、ASR 模型或 API Key。

```bash
git clone https://github.com/Songhonglei/better-office-work.git
cd better-office-work/better-open-montage
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-sync.txt
# macOS，只有未安装 FFmpeg 时才需要：
brew install ffmpeg
.venv/bin/python scripts/verify_media_sync.py --help
.venv/bin/python -m unittest tests.tools.test_media_sync -v
```

测试由标准库 unittest 运行，无需 pytest。完整回归还需要 FFmpeg 的 `color`、
`libx264` 和 AAC 编码功能；缺少 FFmpeg 时真实 MP4 测试会跳过，不等于通过。
提供标准 SRT、全局时间轴上的干声和真实词/句时间戳后，按
[Skill 中的命令和输入说明](skills/core/subtitle-sync.md#4-verify-the-encoded-deliverable-and-retain-evidence)
运行。脚本不会生成声音、转录或视频，也不会调用付费 API。

### 完整视频制作

在上述环境中另装上游核心包：

```bash
.venv/bin/python -m pip install -r requirements.txt
```

按实际使用的路线选择额外依赖：

| 路线 | 额外依赖 / 配置 |
|------|-----------------|
| Remotion 渲染 | Node.js/npm，版本遵循 `remotion-composer/package.json`（本次为 22.23.4）；`npm ci --prefix remotion-composer`；可用 Chrome/Chromium |
| FFmpeg 字幕烧录 | 带 libass 的 FFmpeg、目标语言字体；先检查 `ffmpeg -filters` 和实际渲染效果 |
| 本地 ASR | 所选工具声明的 `faster-whisper` / forced-aligner 包与模型文件；下载模型和实际转录是独立步骤 |
| 本地 Piper TTS | `piper-tts`、所选声线 `.onnx` 与配套配置；不自带情绪朗诵保证 |
| 云 TTS / ASR / 视频模型 | 对应工具的依赖、网络和该端点授权；使用 `.env.example` 的本地副本填写配置，按工具注册信息确认权限 |
| 本地 GPU / MPS 生成 | 只在需要本地模型推理时装 PyTorch / 对应模型包；见 [Apple Silicon 文档](docs/apple-silicon-mps.md)。云视频生成及离线同步检查不需要它们 |

上游的普通 DashScope 适配器和 Token Plan 套餐端点不能仅凭一个同名模型视为通用。
本次项目专用的 Token Plan 客户端、任务状态、生成音视频和个人凭据仍在本地
`projects/` / `.env`，不在此源码同步范围；本版本不宣称克隆后已配置这些云服务。
要制作新片，仍按 [AGENT_GUIDE.md](AGENT_GUIDE.md) 做工具发现、套餐权限确认和
所选工具的依赖安装。不要因为使用云模型就安装整套本地 GPU 权重。

本次最小环境已验证：Python 3.12.13、NumPy 2.5.4 / 2.5.5、FFmpeg/ffprobe 9.0.2；
生产渲染曾用 Node.js 22.23.4。这是验证记录，不是全部可选模型的兼容性认证。

上游更新准备脚本 `scripts/prepare_upstream_update.py` 仅依赖 Python 标准库与 Git；
它读取已有官方上游 checkout，生成过滤视频的补丁和提交清单，不联网、不自动应用、
不推送。具体命令见 [维护说明](docs/upstream-maintenance.md)。

## 验证边界

回归覆盖声音恒定偏移、分段累计漂移、字幕迟到、弱匹配、伪造 WAV 头长度及真实
MP4 编解码。项目实片复验：旧版被拒绝；修订版五处波形窗口均为 0 ms 偏移、
12 条字幕时间边界通过。报告和原始试片保存在本地项目目录，未纳入公共源码。

数值 `pass` 只证明脚本覆盖的测量项；画面是否对应语句、烧录字幕是否可见、
声音是否自然有感情，必须按 Skill 继续实际检查后才能标记整体同步验收通过。

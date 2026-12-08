# Better Open Montage

维护我本地修正后的 OpenMontage 视频工作流：**脚本 → 云视频 / 情感旁白 → 实测对齐 → 本机混音渲染 → 音画字幕验收**。
派生自 [OpenMontage](https://github.com/OpenMontageInc/OpenMontage)，保留 [AGPLv3 许可证](LICENSE)；上游基线见 [UPSTREAM.json](UPSTREAM.json)。

## 当前工作流

- 云素材：本地已跑通 Token Plan 的 `wan3.0-video`、`qwen-audio-3.0-tts-plus` 和 `qwen-audio-3.0-asr-flash`，配置从本机环境读取。
- 同步修复：按真实解码样本数处理旁白；以实测语音边界生成字幕；换声音、语速、停顿后重新对齐。
- 本机合成：沿用 Cinematic 管线、AudioMixer 和 Remotion；严格字幕可关闭入场延迟及额外停留。
- 成片验收：核对前中后音轨偏移、字幕边界，再看片试听画面语义和声音情绪。

操作入口：[本地工作流](docs/local-workflow.md) · [同步 Skill](skills/core/subtitle-sync.md)。

## 本地视频工作台

工作台通过同一个本机地址提供项目库、Backlot 制作看板和审片改稿。浏览器可以保存分镜草稿、审脚本、试听旁白，也可以通过本机 MacH3 发起单镜候选。启动和双仓库目录说明见 [项目结构与运行文档](studio_bridge/README.md)。

## 依赖与安装

| 使用范围 | 依赖 |
|---|---|
| 已有视频同步检查 | Python 3.10+、NumPy、FFmpeg / ffprobe；无需云 Key、Node 或 GPU |
| 完整制作管线 | `requirements.txt`；Remotion 另需符合 `package.json` 的 Node/npm 与 Chrome/Chromium |
| Token Plan 客户端 | requests、python-dotenv（已列入核心依赖）；本机 `TOKEN_PLAN_API_KEY` 和对应端点权限 |
| 本地同步 / 上游补丁 | Python 标准库、Git |

```bash
cd better-office-work/better-open-montage
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
# macOS，缺少 FFmpeg 时安装：brew install ffmpeg
npm ci --prefix remotion-composer
```

仅做同步检查可改装 `requirements-sync.txt`。云端生成不需要额外安装本地 GPU 模型；
实际模型、声线和权限以选用的路径为准，不静默替换。

## 与本地保持一致

先在本地 OpenMontage 修正和验证，再同步到本目录：

```bash
python3 scripts/sync_local_workflow.py --source <本地修正后的OpenMontage目录>
# 确认预览后实际同步；脚本不会提交或推送：
python3 scripts/sync_local_workflow.py --source <本地修正后的OpenMontage目录> --apply
```

源码、工作流脚本、Skills 和测试纳入版本管理；Key、项目素材、成片、模型权重、缓存留在本机。
上游宣传视频、截图和无关示例素材不随目录发布。字体、渲染器和管线代码保留。
导出的工作流目录不包含 `.cursor`、`.github`；本地同步和上游升级均排除它们。
可选示例与转换测试语料不随工作流发布；HeyGen 重复指南使用公共正文和轻量引用入口。
Skills 只在 `.agents/skills` 维护一份；`.claude/skills` 是相对目录链接，不再复制内容。
上游升级按 [维护说明](docs/upstream-maintenance.md) 合并补丁，不用原目录覆盖本地修复。

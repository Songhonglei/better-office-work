# lianhuanhua-book v1.6.3

已有书转视频可用 [导出已审选稿](SKILL.md#已有书转连环画视频)，由 illustrated-film 续做。

把故事做成可翻读的系列插图与图文连环画。新建小人书默认采用旧印本灰调，也可选留白白描、古画或其他原创画风。 [画风与审图](references/story-schema.md#插图画风)

## 安装与快速开始

复制完整的 `lianhuanhua-book` 目录到客户端支持的位置，例如 Claude Code 的 `.claude/skills/` 或 OpenCode 的 `.opencode/skills/`。也可从任意目录直接调用此包的 Python 脚本。命令行流程使用 Python 3.10+ 和 Pillow，可在 macOS 与 Linux 的本地文件系统运行。原生 Windows 的进度锁待验证，可用 WSL 内的项目目录尝试。

以下流程使用本地图片与 Python。从技能目录运行初始化，把画册建在技能目录之外。

```bash
python3 pipeline/init_project.py /path/to/new-book
cd /path/to/new-book
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
# init 已按目录名生成 stories/<slug>.json，slug 与文件名一致
cp stories/_series.example.json stories/_series.json
# 按故事补全分镜
python pipeline/make_prompts.py --slug <slug>
# 生成图片后逐页导入
python pipeline/progress.py --slug example-story import --page 0 --file cover.png --backend manual
python pipeline/progress.py --slug example-story status
# 看图逐项写入审核记录后选用
python pipeline/progress.py --slug example-story checklist --page 0
python pipeline/progress.py --slug example-story approve --page 0 --note "画面复核通过" --checks-file review-00.json
# 导入并审核所有其余页后验收与建站
python pipeline/verify.py --slug example-story --require-approved
python pipeline/build_site.py --require-approved
python pipeline/serve.py 8788
```

用 [逐页审核 JSON 示例](references/pipeline.md#逐页审核记录) 填写 `review-00.json`。预览分镜可随时生成提示词，正式建站要求页数与故事设置一致且每页都已审核。已有选稿时，用 `import --candidate` 存成候选。

本地 Qwen 与自定义工作流见 [ComfyUI 适配](references/comfyui.md)。云端生成可用 [OpenAI Images API 直连](references/openai-images.md) 或 [ComfyUI Partner Node](references/gpt-image.md)，费用归属所选服务的账户。

本机没有 ComfyUI 也不必装模型：用 Agent 自带的文生图出图，再把成图 `import --backend imagegen` 入档，审图与验收流程相同。画幅改 1536×1024，水印按 [Agent 出图](references/agent-imagegen.md) 处理。

默认成书 12–20 页（含封面），用户指定时在 `page_count` 写入总页数（如 `28`）或范围（如 `{"min":25,"max":30}`），优先按此验收。默认阅读排版为古籍风楷体、宋体回退，正文桌面 22px / 窄屏 18px，左对齐、宽松行字距。

新模板采用 3:2 横版。默认从 1248×832 原图等比例输出 1536×1024，并在导入时检查原图比例。旧作品可继续按原有画幅验收。

已有对应 GGUF、文本编码器和 VAE 的环境，默认使用 Qwen-Image 2.1 Q6_K。用 `--preset qwen-q4` 可选择 Q4_K_M。

```bash
python pipeline/comfyui.py --slug example-story --page 0 --dry-run
python pipeline/comfyui.py --slug example-story --page 0 --probe
# 服务已就绪时再生成
python pipeline/comfyui.py --slug example-story --page 0
```

## v1.1–v1.3

- 严格分镜与图片验收，缺图、错尺寸、多余页码、损坏文件拒绝交付；建站失败保留旧站。
- 每页原图、成品、提示词及上下文指纹、模型来源、审核状态独立归档，支持续作和回退。
- 六种内置风格、自定义角色参考、可配置画幅及压缩。
- ComfyUI API 格式工作流、干跑、单页或串行批量、任务 ID 持久化和恢复。
- 静态资源真实内容哈希，完整构建避免旧页面残留。

详细工作流程见 [SKILL.md](SKILL.md)，完整接口和迁移见 [references/pipeline.md](references/pipeline.md)。原始 29 条实测经验保留于 [references/prompt-playbook.md](references/prompt-playbook.md)。

细节规则和验收记录见 [逐页跟进](references/continuity.md)。整册审图、批注与前后稿比较见 [审图工作台](references/review-workbench.md)，其余计划见 [路线图](ROADMAP.md)。

## 测试

```bash
python -m unittest discover -s tests -v
```

测试使用合成图片和模拟 ComfyUI 服务，不消耗生成额度。真实模型质量需要独立样张验证。

本阶段已在完整画册的副本上通过浏览器检查逐页批注、跨页道具和新旧稿切换。单页返工实测覆盖优先级、超时后接回同一 ComfyUI 任务、仅归档指定页候选及阅读稿保留。整页候选仍需检查构图是否漂移。

v1.5.2 已在 [390 px 手机视口](references/mobile-local-check.md) 实测批注圈选、ComfyUI Q6 局部修订、候选直达和正式单页替换。

v1.5.3 支持固定同册已审图的版本及裁图，用于 ComfyUI 整页生成。启用样张验收后，批量出图前会检查样张是否已审并选定。 [跨页参考与样张](references/comfyui.md#跨页实图参考和样张验收)

MIT © 2026 Evan Song

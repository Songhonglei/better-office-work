---
name: lianhuanhua-book
description: 将故事改编为可翻读的连环画、图文书和系列插图。支持分镜、角色定妆、跨页连续性、逐页审图、候选稿修订和静态阅读器，也可为有声连环画视频导出已审选稿。可导入任意出图工具的成图，也可通过可用的 ComfyUI 工作流生成。
metadata:
  version: "1.6.3"
---

# 连环画故事书

## 建立项目和分镜

1. 确定作品范围、输出形式、画风、时代和画面比例。整册的 `page_count` 含封面，可以是整数或 `{"min":25,"max":30}`，默认 12–20 页。单张插图按单张范围处理。
2. 在能访问项目文件并运行 Python 的环境，用 `python pipeline/init_project.py <新目录>` 从 Skill 目录初始化，目标保存到 Skill 目录之外。进入项目后按 README 安装依赖，CLI 使用 Python 3.10+ 和 Pillow。已有项目继续使用原归档。如果当前只能处理文本，交付分镜、逐页提示词、参考图顺序和审图清单，供有文件权限的环境入档。
3. 从 `stories/_template.json` 建分镜。每页指定 `who`，空镜用空数组。每个角色记录年龄、脸型、衣饰和视觉差异，定妆图放在 `assets/images/<slug>/cast/`。把关键情节画成可看见的动作、对象和结果。传统小人书默认 3:2 横版，默认本机生成 1248×832、交付 1536×1024，启用 `output.fit: "strict"`。以用户指定的画幅为准。 [故事结构](references/story-schema.md) · [逐页文案](references/storytelling.md)
4. 把跨页细节写进 `continuity`，单页风险写进 `checks`。用 `samples` 选择会暴露主要风险的样张，例如有人物参考的画面、空镜和关键动作。启用 `sample_gate` 的作品先审并选定当前样张。通过 `python pipeline/make_prompts.py --slug <slug>` 输出逐页提示词，可用 `--page N` 指定单页。 [连续性](references/continuity.md) · [提示词经验](references/prompt-playbook.md)

## 已有书转连环画视频

先查 stories 中版本、页数（含封面）、来源和增写范围。沿用用户选定版本。同名异稿以 slug 区分。核对关键动作是否有画可用，例如《鲁公女》土地祠呼唤与回家苏醒。《聂小倩》的《兰若寺》36 页版要保留身世、阿蘅、凭据追案并注明改编。需要补图时依原画风走候选稿与审图。

在本 Skill 目录执行 `python pipeline/export_film.py --book 项目根目录 --slug 选定版标识 --out 新目录`。读取原项目的故事、样张、选稿与审核记录，导出 `book.json` 和顺序编号的 `pages/*.jpg`。检查页数、版本和首尾页。仅将该包交给 `illustrated-film` 制作有声版。原书、原始候选和阅读器保持不变。

## 插图画风

- 新作未指定风格时，使用旧印本灰调（`lianhuanhua-vintage-gray`）。纸底为微暖浅灰，带细薄哑面纸纹。用明确的灰黑墨线勾勒人物、衣褶和器物，辅以平整灰面。前景浓灰、中景清楚、远景逐级转淡，背景保留门窗、山石、树皮等细节。夜景在暗灰里保留动作和道具，月光与灯火各有明暗落点。
- 留白白描（`lianhuanhua-baimiao`）和古画风格（`lianhuanhua-antique-painting`）可显式选择。用户指定风格优先，续作采用原项目设定。纸色、墨线、灰阶和样张核对见 [插图画风](references/story-schema.md#插图画风)。

## 生成或导入图片

- 任意出图工具都可交付图片。把本页提示词和角色、道具或跨页参考按顺序交给可用的出图工具，再用 `python pipeline/progress.py --slug <slug> import --page N --file <图片> --backend <真实来源>` 入档。替换已选稿时加 `--candidate`。严格模式要求原图比例与交付一致。
- 本机没有 ComfyUI 时，直接用 Agent 内置的文生图（ImageGen）出图：把 `generation` 改成 `1536×1024`、提示词原样照读、参考图只挂定妆照，导入时 `--backend imagegen`。右下角水印按 `crop_bottom: 80` 裁掉或局部清理。 [Agent 出图](references/agent-imagegen.md)
- 本机 ComfyUI 默认用 Qwen-Image 2.1 的 Q6_K 量化版（`qwen-q6`）生成和修订。可显式选择 `qwen-q4` 或已验证的 API 格式工作流。Qwen 预设支持合计 0–3 张角色和跨页参考。用 `page_refs` 固定已审版本，按需裁出道具或局部结构。用提供的 CLI 串行跑样张和缺页。 [本地 ComfyUI](references/comfyui.md)
- 用户选择自己的 OpenAI API 项目付费时，使用 `pipeline/openai_images.py`。先查看美元估价，按单页预算授权后提交，结果沿用同一套审图和选稿。 [OpenAI Images API 直连](references/openai-images.md)
- 明确选择 GPT Image 时，可试用 ComfyUI Partner Node，云端处理提示词和参考图。先离线预览，再检查本地节点与价格，取得该页的付费授权后提交。该入口目前为实验功能，适配范围、预算单位和按原任务号续跑的方法见专用说明。 [GPT Image Partner Node](references/gpt-image.md)

## 审图、修订和交付

- 为有声版或续集准备原画时，按[动作、人物和空间](references/continuity.md#动作人物和空间)核实上一页状态、受力点和下一页结果。导出后抽查 book.json 的 review_rules。动画成片另做动态复核。

- 逐页用 `progress.py ... checklist --page N` 对照分镜、参考图和相邻页。记录可见证据，包括人物视线对象、肢体方向、道具支点和空间关系。关键受伤场面按基调交代动作和伤势线索。未观察到的细节记为待核。通过后用 `approve --checks-file` 记录审核，需要修正时用 `reject` 并留下原因。
- 修改共用或单页规则后，预览影响范围。保留原始生成图及历史版本，只为受影响页制作候选。固定机位、背景和人物姿态的局部修订可走本地 ComfyUI 蒙版；整页构图或动作链变化走整页候选。复审并对照局部后，用 `approve --version <候选> --select` 更新正式选稿。超时从保存的任务号续跑。 [审图工作台](references/review-workbench.md) · [续作和归档](references/pipeline.md)
- 封面通常只展示书名和插图。正文左对齐，交稿前连读相邻三页，核对指代、因果和剧情揭晓时机。书架和阅读页保留真实署名与必要来源。 [文案和排版](references/storytelling.md)
- 全册逐项通过后，运行 `python pipeline/verify.py --slug <slug> --require-approved` 与 `python pipeline/build_site.py --require-approved`，再用 `python pipeline/serve.py 8788` 预览。核对桌面与窄屏排版及翻页。测试窄屏批注、圈选或候选稿切换时，参照 [手机宽度实测](references/mobile-local-check.md)。按用户要求发布静态站。

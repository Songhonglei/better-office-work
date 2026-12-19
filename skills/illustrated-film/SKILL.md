---
name: illustrated-film
description: 将已审连环画、小人书或故事书制成有声连环画视频，适合“像鲁公女一样”“聂小倩同款”“聊斋连环画”、同声线续作、只改片头片尾、按场景重剪、人物局部聚焦、构图保护、同图跨场衔接、自动检查画面抖动和修复同图叠化重影。可按要求启用多角色配音、多人配音，让旁白和不同人物的声音容易辨认。用 better-open-montage 渲染并验收，按需交给 video-multi-release 做封面。
metadata:
  version: "1.4.0"
---

# 有声连环画

1. 找到本 Skill 的真实目录，向上两级定位 better-office-work 仓库。读取 [操作与数据示例](references/workflow.md)。用同一检出的 `better-open-montage`，按其 `AGENTS.md`、`docs/local-workflow.md` 与 cinematic 的研究、方案、费用、分镜及验收流程工作，采用 `extensions.custom_scripts`。独立 CLI 不会自动写入导演工作台的阶段状态。
2. 先复用已有项目。只有故事时，用 `lianhuanhua-book` 制作并审核。已有书时，确认书名、版次、页数、关键情节和改编声明，导出已审包。已有 `plan.json` 时从该工作目录续做。已有成片只要封面时，直接交给 `video-multi-release`。
3. 选配音模式。用户明确说“多角色配音”“多人配音”“不同人物的声音要能区分”等时，按[多角色配音](references/multi-voice.md)执行，新建项目用 `init --multi-voice`。普通配音、故事里有多人或明确说“不要多人配音”都不触发。默认新项目男旁白和男角色沿用《鲁公女》男旁白、牛郎同款 `longanlufeng`。续作保留已有模式和选声，用户本次明确要求的调整优先。
4. 新项目用 `illustrated_film.py init` 起稿，可直接读旧旁白文本。逐场改 `plan.json`，沿用通用程序。开头让人听见一件反常的事，关键处留动作和反应，收尾从一个具体的选择谈人情。按 [剪辑与构图经验](references/story.md) 核对。时长随叙事调整。
5. 用 `speech` 离线预检。首次试音含开头、转折、结尾。仅在云端语音调用已获授权时用 `--online`。听查识别差异，尤其是人名和否定词。改一处只补相应录音。
6. 分镜先标全景、说话人特写、反应和回景。查看原图，为容易被裁掉的脸、手和道具填写 `keep_in_frame`。用 `render --revision` 保存新版，默认把同页叠化转为连续运镜，保留每个特写。按[抖动检查与修复](../../better-open-montage/skills/core/illustrated-motion.md)复核 `motion.json` 和 `motion-frames/` 的取景对照图，确认说话人的脸、动作及停留时间。用户反馈抖动或重影时，先用 motion-check 定位对应整场，对确认的重影、跳位或主体越界用 motion-fix 另存。
7. 检查同步报告和逐帧字幕，抽看片头、转折、动作、尾声和章节边界，听人声、换气、音乐及余音。保留旧版。交付 MP4、SRT、验收结果和未完成的复核项。需要封面或发布材料时交出该版整个目录。上传、存草稿、发布各按用户授权范围执行。

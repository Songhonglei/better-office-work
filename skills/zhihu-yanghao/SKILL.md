---
name: zhihu-yanghao
description: "按知乎账号运营计划选题、写回答或想法、检查折叠及执行获授权的互动与发布。支持三班任务和受限账号只读浏览。"
metadata:
  agent_created: true
---

# 知乎养号与内容复核

先读[账号和发布限制](workflow-details.md#preflight)与[风险控制](references/risk-control.md)。核对目标账号、班次和本次授权。选题、写稿不包含上传、发布或互动授权。账号受限时仅按[只读模式](workflow-details.md#readonly)运行 `scripts/browse_only.js`，停止发布、点赞、收藏、关注和评论。

## 依赖

- 使用 WorkBuddy 与登录目标账号的 `ego-browser nodejs`。按[前置依赖](workflow-details.md#setup)和[配置与调用](references/workflow.md)核对外置配置及 `config.example.json` 回退提示。连接失败时保留安全设置，检查权限或停止，不能自行关闭沙箱。
- 门禁使用 Python 3.8+ 标准库和 `text-humanize`，结果复查需要 `zhihu-cli`。生成配图才需要 `batch-image-gen`。文中的 `AskUserQuestion` 代表宿主提问能力，若不可用，直接询问用户并等到明确答复。

## 按任务执行

1. **选题和写稿**　读[选题优先级](references/topic-strategy.md)与[创作分提升套件](workflow-details.md#writing)，写前核对第 6 节。`scripts/pick_question.js` 用于选题。先亮观点，删去空泛铺垫，用具体事实支撑判断。仅写稿时交付本地草稿，不运行会写入平台的 dry run。
2. **发布回答**　所有路径都要遵守[发布前强制流程](workflow-details.md#gates)。先用 `text-humanize` 中文模式改写，运行 `scripts/humanize_gate.py`，取得绑定定稿的 `HUMANIZE_GATE_OK`，改字须重验。每次询问[配图方式](references/illustrations.md)，由用户选网络图、生成或不配图。核对编辑器、截图及定稿，用户确认后才能发布。
3. **执行范围**　按[班次与脚本](workflow-details.md#shifts)选取 `scripts/run_shift.js`、`scripts/write_answer.js`、`scripts/edit_answer.js` 或 `scripts/post_moment.js`。三班及 `scripts/like_top5.js` 的互动都有外部影响，不在仅写稿的任务中启动。
4. **两段式发布**　先读[任务空间约定](references/two-stage-publish.md)。A 段 dry run 会写入平台草稿，须有相应授权。保留空间供 B 段复用，整个任务完成后另行确认才销毁。界面变动时查[选择器](references/selectors.md)。
5. **回查与交付**　按[发布核验](workflow-details.md#verify)使用 `scripts/verify_via_cli.js`，回答还需用 `scripts/fold_audit.js` 核查创作者中心。逐条交付实际链接、明文 ID 与状态，未确认就说明原因，不能拼猜地址。无新增内容时明确说明。异常先看[关键陷阱](workflow-details.md#pitfalls)，避免重复提交。

# UGLIC Check — 本地旁白换版与音画字幕工作流

日期：2026-12-02。范围：本次修改及直接依赖；基线15c1af2。采用 glic-check1.1.0 的 U→G→L→I→C 顺序，辅以发布审计、行为回归和真实缓存重渲。已有“修复、检查、审计、发布”授权覆盖本轮修复，无新增发布渠道或付费生成。

## U — Usability & User Experience

已修复 U1：`skills/meta/checkpoint-protocol.md` 的检查点示例将 `pipeline_dir` 标为单个项目目录，正文却要求父级项目根。示例统一使用 PROJECTS_DIR；`lib/checkpoint.py` 在嵌套写入前明确拒绝错误目录。

已修复 U2：`backlot/__main__.py` 原先只看端口健康，可能连接旧源码看板。现在 health 返回 projects_root，客户端核对身份；占用时选择空闲端口并保留旧服务。真实执行使用4752，身份与精简目录一致。

已修复 U3：`docs/local-workflow.md` 第6节补全换声步骤、CLI参数、缓存失败恢复、状态查询间隔和依赖分层；声音尽早试听，已有明确风格/完整制作授权继续有效。

## G — Grammar

JSON schema、Python语法和帮助入口检查通过。`schemas/artifacts/final_review.schema.json` 接受 unverified 与未知布尔值；`proposal_packet.schema.json` 接受未知美元估算 null。实际缓存方案、实际新审核结果均完成 schema 验证。

## L — Logic

已修复 L1：`scripts/narration_revision.py` 新建不可覆盖的版本目录；准备失败保留旧活动版本，输入和输出变更可检出。显式数字等价关系继续支持，不自动替换不同文稿。

已修复 L2：`tools/video/video_compose.py` 在 render 前后核对活动版本、干声/字幕/混音哈希以及 atelier props 的实际文字和毫秒时间；旧混音或渲染途中换版均返回失败。实际重渲前已验证旧混音被拒绝。

已修复 L3：`scripts/token_plan_video.py` 查询错误保留原生成状态和任务ID，15至60秒建议间隔；提交采用独占预留，不自动重复付费请求。`token_plan_speech.py` 同样保留不确定请求记录，下载失败不重新合成。

## I — Integrity

已修复 I1：`tools/video/video_compose.py` 不再凭音量推断旁白/音乐、听感清晰度，也不凭 SRT 存在宣称烧录覆盖率1.0。自动审核返回 unverified；已测缺陷与缺少试听分开记录。

已修复 I2：`scripts/review_caption_frames.py` 输出实际编码边界帧及期望文字；相邻字幕交界正确切换，不要求无字幕空帧。52处边界及8个语义帧已实际查看。提取成功本身仍为 unverified，不冒充自动视觉验收。

已修复 I3：原生TTS/ASR句界交叉比较保留差异；本例最大起点差344ms。差异触发实际波形复核，不规定某供应商时间戳永远正确。未知Token Plan美元换算使用null，不表示免费。

## C — Containment

旧项目、旧成片、已有服务、密钥与运行环境均保留。换版和边界取帧不调用云端生成。缓存重渲使用精简目录的代码、独立版本和既有授权素材。

保留已有精简规则：不恢复 .cursor、内层.github、示例媒体、重复Skill正文或可选大示例。发布仅限 better-open-montage；外层.github和仓库内其他工作不改。

## 发布审计 — 六个模块

1. 语法与逻辑：PASS。
2. 功能完整性：PASS。
3. 边界与异常：PASS；补充了下载/请求失败时的明确恢复提示。
4. 数据与配置安全：PASS。
5. 依赖检查：原始WARN1条，已逐项复核为仓库式打包不适用的frontmatter提示；真实依赖写在requirements及流程文档，本地命名空间在正确PYTHONPATH下可发现。未伪造metadata或安装同名第三方包。
6. 文档规范：PASS；版本frontmatter为INFO，本次不发布SkillHub包。

原始完整输出见 release-audit-raw.json；分类、原文、依据和 ENV_OPTIONAL_OVERRIDE 证据见 release-audit-review.json。环境变量提示保持原分类，不升级为未声明必需变量。

## Summary

| 项目 | 结果 |
|---|---|
| U/G/L/I/C | 五维已复核，已发现真实问题均修复 |
| 未解决ERR/WARN | 0 / 0 |
| 回归 | 113通过；2项因FFmpeg缺libass跳过，Remotion实渲已验证 |
| 实片 | 30秒1080P，完整解码通过；5段音轨偏移均0ms |
| 字幕与画面 | 52边界、8语义帧已查看 |
| 实际试听 | unverified；不据此宣称情绪验收通过 |

本报告为同一执行代理的UGLIC复核与静态发布审计，不声称独立人工或多代理审计。当前无需另行确认已授权修复；仅在后续扩大范围或遇到未覆盖的实质选择时再请求决定。

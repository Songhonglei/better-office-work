---
name: xhs-image-note-release
description: >-
  当用户指定通过小红书创作平台上传图文或视频、准备页面、保存草稿或发布笔记时使用。支持话题、封面和失败接管。
slug: xhs-image-note-release
displayName: 小红书笔记发布（图文/视频）
version: 2.0.8
bins: [node, python3]
---

# 小红书图文与视频

- **License**: MIT
- **Author**: Evan Song · [github.com/Songhonglei](https://github.com/Songhonglei)
- **Repository**: https://github.com/Songhonglei/better-office-work

核实目标账号、图文或视频素材及交付方式。`scripts/publish_note.sh` 默认会发布，运行前显式指定 `MODE`。仅准备页面用 `stage`，保存草稿用 `draft`，明确授权公开发布才用 `publish`。只写文案时不启动上传。

## Dependencies

- 按[媒体判断](workflow-details.md#media)、[依赖](workflow-details.md#deps)及[前置条件](workflow-details.md#before)核对 ego-browser 登录态、素材数量、封面和平台内容限制。先检查标题、正文、话题和图片，避免引流信息。
- [核心流程](workflow-details.md#run)和[调用示例](workflow-details.md#examples)以当前版本为准。先做参数检查，再由 `scripts/publish_note.mjs` 操作页面。准备页面不保证跨回合保留，不能当成已保存草稿。
- [失败处理](workflow-details.md#failure)先看退出码、页面和创作后台，保留可接管的现场。接续时核对原账号、标题、素材与提交时间。先查已发布笔记和草稿，结果未知时不得直接重发。按需查看[错误说明](references/error-handling.md)、[浏览器步骤](references/flow-internals.md)或[发布方式](references/publish-method.md)。
- [照片背景卡片](workflow-details.md#photo)另见[背景图要求](references/photo-background.md)与[卡片生成器](references/card-generator-usage.md)。生成器为 `references/card-generator/card_generator.py`。交付前检查[注意事项](workflow-details.md#notes)，分开报告准备、草稿与已发布状态。

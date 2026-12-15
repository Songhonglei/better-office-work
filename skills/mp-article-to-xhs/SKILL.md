---
name: mp-article-to-xhs
description: "将微信公众号文章转成小红书图文卡片，支持按链接、标题或热度选题。默认存草稿，明确要求才公开发布。"
version: 1.5.0
bins: [node, python3, ego-browser]
python: [Pillow, PIL]
depends_on_skills: [xhs-image-note-release]
metadata:
  openclaw:
    requires:
      bins: [node, python3, ego-browser]
      python: [Pillow, PIL]
    emoji: "📱"
---

# 公众号文章转小红书

选定文章后沿用同一工作目录。只要求出卡片时，渲染后交付文件。转成笔记默认存草稿，只有用户明确要求公开发布时才传 `--publish`。

## 依赖

Python 3.8+、Pillow、Node.js、Chrome / Chromium 和中文字体。抓取与上传用已登录的 `ego-browser`，发布依赖 `xhs-image-note-release`。首次使用运行 `python3 scripts/doctor.py`，按[安装与登录](workflow-details.md#setup)补齐依赖。

## 按阶段执行

开始前读[四条硬规矩](workflow-details.md#rules)，按[五步流程](workflow-details.md#steps)执行当前任务涉及的步骤。示例以 WorkBuddy 安装目录为准，保留用户指定的文章、素材目录和交付范围。

1. **选题与抓取**　用 `scripts/pipeline.py` 的 `pick`、`fetch`。按[三种选题方式](workflow-details.md#pick)核对 URL、标题、状态和来源许可。`scripts/list_articles.js` 与 `scripts/fetch_article.js` 由编排器调用。
2. **卡片与校验**　按[卡片规范](workflow-details.md#cards)整理正文与全部配图。依照下方风格要求运行 `check`。漏图、重复用图、字体不匹配或退出码非零时先修正，不进入渲染或上传。
3. **渲染与交付**　`render` 调用 `scripts/mp2xhs_card.py`。按[发布说明](workflow-details.md#publish)核对目标账号、标题、正文及话题后再运行 `scripts/publish.sh`。已发布内容不得自动重发。用原文 URL 和标题核对去重记录。上传中断时先查创作后台，核实结果再用 `mark` 登记。分别报告草稿和公开发布。
4. **回查**　[数据回收](workflow-details.md#stats)用 `stats` 和 `scripts/fetch_stats.js`。遇到失败先查[退出码](workflow-details.md#errors)及[已知问题](workflow-details.md#pitfalls)。

## 风格-字体对照

在卡片配置中明确填写 `style` 与 `typeface`，按[字体方案与匹配表](workflow-details.md#fonts)选取。渲染沿用校验值，换字体后重新检查。缺字时运行 `scripts/font_audit.py`。

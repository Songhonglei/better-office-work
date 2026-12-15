---
name: invoice-auto-forward
description: >-
  当用户要从邮箱筛选发票、解析 PDF、OFD、XML 或发票链接，按配置转发或设置定时任务时使用。
slug: invoice-auto-forward
displayName: Invoice Auto Forward — 邮箱发票自动转发
version: 1.0.10
python_optional: ["pdfplumber", "pymupdf", "fitz"]
metadata: {"openclaw": {"envVars": [{"name": "INVOICE_FORWARD_CONFIG", "required": false, "description": "自定义 config.json 路径（可选）"}, {"name": "MAIL_USER", "required": false, "description": "登录邮箱，仅用于 CI/临时代跑，优先于 secrets 文件（可选）"}, {"name": "MAIL_AUTH_CODE", "required": false, "description": "IMAP/SMTP 授权码，仅用于 CI/临时代跑，优先于 secrets 文件（可选）"}]}}
---

# 邮箱发票转发

先区分本地解析、查询、转发和定时执行。发信或创建计划仅限明确授权的邮箱、收件人、抬头范围和时段。首次验证会连接真实邮箱。

## 依赖与 setup

- 首次使用按[依赖](workflow-details.md#deps)、[配置引导](workflow-details.md#setup)和 [setup 命令](workflow-details.md#configure)检查邮箱服务商、IMAP/SMTP 及[配置样例](references/config.example.json)。请在可信终端隐藏输入授权码，勿写进聊天、命令历史或版本库。
- [日常使用](workflow-details.md#run)通过 `scripts/invoice_forward.py` 操作。执行前读[行为与边界](workflow-details.md#limits)，核对发件账号、收件人和抬头白名单。手动转发默认先用 `scan` 展示待发清单，确认后再用 `run` 发送。仅在用户明确要求直接发送并跳过预览时省略这一步。
- 依据[结果说明](workflow-details.md#results)分别报告已发送、按抬头过滤、发票号重复、未解析、延后和失败。`scan` 的「将发送」只计入预览。状态不明先查发送记录，不盲目重发。按需查[排障说明](references/troubleshooting.md)。
- 仅在要求周期执行时读[定时配置](workflow-details.md#schedule)。修改转发逻辑后按[回归用例](workflow-details.md#test)检查。

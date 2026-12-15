---
name: qq-mail-manage
description: >-
  管理 QQ 邮箱，支持多账号、检索、附件、发信和确认后移至垃圾箱。通过腾讯官方 MCP 接入，可使用 Codex 或 Python 直连。
metadata:
  version: 1.5.1
  python_optional: [jsonschema, referencing]
---

# QQ 邮箱管理

- **Version**: 1.5.1
- **License**: MIT
- **Author**: Evan Song · [github.com/Songhonglei](https://github.com/Songhonglei)
- **Repository**: https://github.com/Songhonglei/better-office-work

先确认账号和操作。查询与附件读取不授权发送、转发或删除。删除只能移至垃圾箱，不能承诺恢复或永久清除。

## 依赖与接入

先核对[依赖和验证范围](workflow-details.md#deps)。Python 3.11+，需要网络。直连的现代 MCP 协议依赖 `jsonschema` 与 `referencing`，版本见 [requirements.txt](requirements.txt)。默认 Codex 后端使用 Codex CLI，显式选择 `direct_http` 时可独立使用。不要在失败后自行切换后端，凭据按[凭据契约](references/credentials.md)隔离，不在输出中回显。

- 首次安装见[接入步骤](references/onboarding.md)。`scripts/onboard.py` 与 `scripts/mail_config.py` 管理接入，`scripts/mail_credentials.py` 处理凭据。
- 根据环境选 [Codex OAuth](workflow-details.md#oauth) 或[其他 Agent](workflow-details.md#direct)。[直连说明](references/direct-http.md)覆盖 `scripts/direct_http.py`、`scripts/modern_protocol.py`。按[宿主验收](references/agent-integration.md)验证接入。

## 按任务执行

1. 查询及附件使用 `scripts/qq_mail.py`，按[查询参数](workflow-details.md#read)核对范围、时区、分页与附件结果。
2. 发信、回复或转发前先读[写入流程](workflow-details.md#write)和[交付核验](references/operation-delivery.md)。核对账号、收件人、正文、附件和授权。首次提交前保存 `--operation-id`。超时或换 Agent 后先查原回执，沿用原账号、状态目录和 ID。状态丢失时先核实投递结果，禁止换 ID 重发。使用 `scripts/qq_mail_write.py`，遵循 `scripts/write_schemas.json` 和 `scripts/verification_rules.py`。
3. [删除与回查](workflow-details.md#delete)按批准的具体邮件执行。摘要变化、目标缺失或结果未知时停止，先回查再重试。服务端要求确认时不得跳过。
4. 续期和批量操作查[操作参考](references/operations.md)。仅在指定云端发票案例时使用[专项验收](references/cloud-acceptance.md)。

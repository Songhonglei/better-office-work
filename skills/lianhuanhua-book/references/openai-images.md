# 使用自己的 OpenAI API 项目

通过 OpenAI 官方 Images API 在自己的账户项目中计费。此入口逐次生成一页一张图，支持 0–3 张定妆或已审跨页参考，归档后沿用逐页审图和候选选稿。请求无参考时走 `/v1/images/generations`，有参考时走 `/v1/images/edits`。运行环境需要能访问 `https://api.openai.com`，账户项目需要拥有出图权限。 [OpenAI Images API](https://developers.openai.com/api/docs/guides/image-generation)

## 预览与估价

```bash
python pipeline/openai_images.py --slug my-book --page 13 --quality medium --size 1536x1024 --dry-run
python pipeline/openai_images.py --slug my-book --page 13 --quality medium --size 1536x1024 --estimate
```

这两个命令在本机执行。模型为 `gpt-image-2`，与原 Partner Node 试制保持同型号。OpenAI 公告的停用日期为 2027-02-10。可显式传 `--model gpt-image-2`，使用 `low`、`medium` 或 `high`。尺寸支持 1024×1024、1024×1536 和 1536×1024。省略 `--size` 时按交付画幅选同一比例的尺寸。 [模型停用计划](https://developers.openai.com/api/docs/deprecations)

估算以 OpenAI 的标准美元费率为准，图像输出采用官方样例，提示词按本地文本长度预留。参考素材的输入令牌随图片和服务端处理变化，工具按每张 US$0.02 预留供人工判断。实际用量以项目账单为准，`--budget-usd` 控制本地能否提交。 [OpenAI 定价](https://developers.openai.com/api/docs/pricing#image-generation) · [图像输出示例](https://developers.openai.com/api/docs/guides/image-generation#historical-output-costs)

## 提交一张

确认页面、云端素材和美元预算后运行。示例的预算需要按实际授权替换。

```bash
python pipeline/openai_images.py --slug my-book --page 13 --quality medium --size 1536x1024 \
  --allow-paid --budget-usd 0.10 --prompt-key
```

由项目运行环境注入 `OPENAI_API_KEY`，或者在交互终端用 `--prompt-key` 隐藏输入。密钥只发送给该 HTTPS 请求，工作流、版本归档和日志不记录密钥。已选页加 `--candidate`，可用 `--revision-note` 写 1–2000 字符的返工说明。 `--timeout` 默认 300 秒，单位为 HTTP 读取超时秒数。 [项目密钥设置](https://platform.openai.com/settings/organization/api-keys)

## 恢复与对账

```bash
python pipeline/openai_images.py --slug my-book --page 13 --resume
```

直连 Images API 通过同一次响应返回图片。 `--resume` 只归档已经落盘的本地结果。断线或服务端未确认时保留客户端请求号、可用的服务端请求号和美元预留，先查项目 Usage 或联系 OpenAI 支持。已确认服务端状态和账务后，可用 `progress.py settle-paid` 对账，新的请求重新按授权执行。

请求快照、参考图副本和下载图在画册的 `openai-jobs/<请求号>/` 中。响应提供完整令牌用量时，归档同时记录按公开费率换算的用量估算，账务仍以项目记录为准。 [OpenAI 请求 ID](https://developers.openai.com/api/reference/overview#debugging-requests)

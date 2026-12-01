# GPT Image Partner Node（实验）

本地 ComfyUI 负责排队和回收图片，GPT Image 通过 Comfy Partner Nodes 在云端处理提示词和实际使用的参考图。此路径无需加载 Qwen 模型。实验预设支持 `OpenAIGPTImageNodeV2` 的 `gpt-image-2`、单图输出、0–3 张静态参考图和节点提供的固定尺寸。按画册比例选择尺寸。原生 3:2 用 1536×1024。 [ComfyUI 官方教程](https://docs.comfy.org/tutorials/partner-nodes/openai/gpt-image-2)

## 零付费预检

在已有画册目录运行，例如：

```bash
python pipeline/comfyui.py --slug my-book --preset gpt-image --page 3 --model gpt-image-2 --quality medium --dry-run
python pipeline/comfyui.py --slug my-book --preset gpt-image --page 3 --model gpt-image-2 --quality medium --server http://127.0.0.1:18188 --probe
python pipeline/comfyui.py --slug my-book --preset gpt-image --pages 3 4 --model gpt-image-2 --quality medium --estimate
```

`--dry-run` 和 `--estimate` 在本机执行。 `--probe` 只从指定 loopback 服务读取节点能力。三个入口全程留在本机，均不上传参考图或排队。探测会检查动态模型选项、画幅、质量、参考图连接和输出节点，并显示本机价格标识是否与估算版本一致。ComfyUI 以 `--offline` 或 `--disable-partner-nodes` 启动时需要另一已启用 Partner Nodes 的本地实例。使用独立端口、输入输出和用户目录可让两条路径同时运行。

## 费用和授权

`--estimate` 使用 ComfyUI v0.42.0 的价格标识与官方 token 单价，展示近似 credits 区间及建议预留。真实费率随实际用量变化，预留只限制本工具的新提交，服务端实扣以账户账单为准。当前价格只有估计，因此只开放逐页明确授权的提交。批量页码可用于预览和估算。实扣无法核实时归档为 `null`，保留账务未知状态。 [Comfy Partner Nodes 定价](https://docs.comfy.org/tutorials/partner-nodes/pricing)

用户确认素材上云、页码、模型、质量与预留后，用通过预检的节点并运行一次：

```bash
python pipeline/comfyui.py --slug my-book --preset gpt-image --page 3 --model gpt-image-2 --quality medium --server http://127.0.0.1:18188 --allow-paid --budget-credits 20 --max-jobs 1
```

20 credits 是参数示例。以本页估算和用户授权为准。已选页须加 `--candidate`。用运行环境注入 `COMFY_ACCOUNT_API_KEY`（ComfyUI Account API Key），认证只进入本机 `/prompt` 请求。工作流、故事、截图、日志和归档均不需要密钥。账户余额通过 Comfy 官方界面核对。 [Headless 认证](https://docs.comfy.org/development/comfyui-server/api-key-integration)

## 续跑与成图归档

```bash
python pipeline/comfyui.py --slug my-book --preset gpt-image --page 3 --resume
```

续跑从进度文件取原实例和任务号，读取队列、历史或已下载的本地文件。无已知结果时继续保留任务记录和预算占用。确认任务已结束并核实账务后，用 `progress.py --slug my-book settle-paid --page 3 --billing charged|not-charged --note <核对依据>` 归档核对结果。要产生新请求时按新的付费授权执行。

归档包含实际提交的工作流、提示词、所用参考图的字节与哈希、尺寸、任务编号和预留费用。临时输入及下载图在 `partner-jobs/<prompt-id>/`，正式候选进入原有版本目录。分镜或参考在生成期间变化时，先保留原下载，复核后再决定如何使用。全页候选与本地蒙版修订沿用现有审核与选稿方式。

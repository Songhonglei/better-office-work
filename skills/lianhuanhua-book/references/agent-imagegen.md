# 用 Agent 自带的出图模型

本机没有 ComfyUI、也没有 Qwen-Image 权重时，用 Agent 内置的文生图（WorkBuddy 的 ImageGen，或其他具备参考图能力的客户端工具）出图，再走同一套导入、审图和验收流程。**不需要 API Key，不需要装模型**；ComfyUI 只是可选的本地后端之一。

## 先改画幅，别用模板默认值

模板的 `generation` 是 `1248×832`（给 ComfyUI 用的），多数 Agent 出图工具只接受 `1536×1024`、`1024×1024` 这类档位。把分镜里的生成尺寸改成交付尺寸：

```json
"generation": { "width": 1536, "height": 1024 },
"output": { "width": 1536, "height": 1024, "fit": "strict", "crop_bottom": 0, "quality": 82, "max_kb": 450 }
```

`fit: "strict"` 只比较比例，1536×1024 与 3:2 一致，导入时直接缩放，不裁不补。

## 提示词和参考图

1. `pipeline/make_prompts.py --slug <slug> --page N` 生成 `assets/images/<slug>/prompts/NN.txt`，**整段原样**交给出图工具，不要临时改写风格后缀。
2. 参考图只挂人物定妆照，按 `cast` 顺序作为 `image1`、`image2`……**不要挂场景图**：挂了会把上一页的构图一起抄过来。
3. 单页 1—3 张就够；同框多人时，先生成一张核对「脸是否撞、衣服是否撞」，再往下批量。

## 导入与审核

```bash
python pipeline/progress.py --slug <slug> import --page N --file <成图> --backend imagegen
python pipeline/progress.py --slug <slug> status
python pipeline/progress.py --slug <slug> checklist --page N > review-N.json
# 按 rules 逐项填 pass / fail 和证据，再提交
python pipeline/progress.py --slug <slug> approve --page N --note "复核通过" --checks-file review-N.json --select
```

`--backend` 只是来源标记（自由字符串），不参与校验；写 `imagegen`、`manual`、`midjourney` 都可以，方便日后追溯。换稿时加 `--candidate`，旧选稿保留。

## 水印

ImageGen 会在右下角压一行水印，位置固定在 `1536×1024` 的右下约 320×140 区域。两条路：

**A. 裁掉（推荐，稳）**：内页在 `output` 里设 `crop_bottom: 80`，交付变 `1536×944`；封面要裁就设 `cover_crop_bottom: 80`，不裁则保留 `1536×1024` 并用 B 清。`verify.py` 按 `expected_size` 验收，数字自动一致。

**B. 局部清理（封面用）**：水印落在素纸或平坦墙面时，用周围像素的模糊底覆盖，保留硬边：

```python
from PIL import Image, ImageFilter
import random, sys

path = sys.argv[1]
im = Image.open(path).convert("L")
w, h = im.size
box = (w - 320, h - 140, w, h)          # 按实际水印位置调
reg = im.crop(box)
blur = reg.filter(ImageFilter.GaussianBlur(14))
src, low = reg.load(), blur.load()
out = reg.copy()
dst = out.load()
random.seed(7)
for y in range(reg.height):
    for x in range(reg.width):
        v, b = src[x, y], low[x, y]
        if abs(v - b) < 14:             # 平滑起伏 → 用模糊底，抹掉白字
            dst[x, y] = max(0, min(255, b + random.randint(-2, 2)))
        # 强边（石沿、树影、桌腿）保留原像素
im.paste(out, box)
im.save(path)
```

清完放大目视一次：水印字迹没了、硬边还在，才算过。**不要用图生图去水印**，整幅会被重绘。

## 与 ComfyUI 路线的差别

| | Agent 内置出图 | 本机 ComfyUI |
|---|---|---|
| 安装 | 无 | 需 ComfyUI + Qwen-Image 2.1 Q6 |
| 参考图 | 挂定妆照，最多 2—3 张 | 0—3 张，可按已审页裁局部 |
| 局部修订 | 整页重出 | 蒙版编辑，只改圈选区域 |
| 水印 | 有，需裁或清 | 无 |
| 成本 | 按张计费 | 本机算力 |

批量返工多、需要只改一只手或一处道具时，ComfyUI 的蒙版更省；其余情况 Agent 出图完全够用，验收和审图流程一模一样。

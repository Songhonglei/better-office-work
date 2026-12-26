# 裁切人脸的清晰度与局部修复

[返修决策与前后对照](revision-policy.md)　按最大放大时刻填写原生裁框和两版人脸区域，脸随镜头移动时拆段。超过 1.5 倍提示，超过 2 倍专门复核眼部、嘴、发缘和胡须。全程发虚时返回高分辨率原画或重做该镜，不能仅用锐化通过。

已有连续视频镜头用[人脸跟踪、口型驱动和局部增强](face-performance.md)处理。

剪辑时逐镜记录放大的人脸。逐个对照**实际送入放大器的像素**和成片插画区。若原画先生成小尺寸视频再裁切，应填视频中的裁切宽高。只对比镜头内的清晰度变化会漏掉全程发虚。检查同一角色的双人镜头、特写、说话中段及转头极值。

## 使用现有成片复核入口

在当前成片的 visual_review.json 顶层加入可选数组。沿用 [交付复核](delivery-review.md) 的 panel、视频摘要和调用方式。以下是一个假设示例。

```json
{
  "panel": [54, 80, 1380, 920],
  "face_crops": [
    {"name":"听者侧脸","start_frame":100,"end_exclusive":175,
     "crop_px":[249,166],"roi_px":[45,201,430,410]}
  ]
}
```

- 帧号按成片显示顺序，从 0 开始，含首不含尾。crop_px 是**整幅取景**的源宽高，roi_px 是**成片插画区内**脸部左、上、宽、高，使用像素。不要含字幕、纸边或别人的脸。移动很大、切镜或放大倍率变化时拆段。静态原画特写也要标。
- 原尺寸逐帧解码，在 index.html 查看首、中、尾三张原尺寸 PNG。review.json 中的 face_crops 列出有效帧数、取景倍率和边缘指标中位数。未标的镜头不会自动识别人脸。检查表需核对所有裁切段，空表只表示未测。
- large_upscale 提醒任一方向放大至少 3 倍。sustained_softness 提醒整段边缘指标中位数低于 0.22。insufficient_detail 表示有帧纹理不足。边缘指标是原尺寸灰度图经 2 像素高斯平滑后梯度均方根的相对损失。阈值用于连环画筛查，纹理、噪声和画法都会影响结果。放大倍率在修复后仍然不变。三项均需人工复看，禁止以锐化增分代替观感判断。

## 原帧修复

优先选择足够清楚的原片或原画，退回较宽构图。动作必须保留而仅有低分辨率视频时，可以试本机 AnimeVideo v3 四倍超分辨率。先抽一段做同帧对照，确认眼睛、口唇、须发、头巾不变形且没有纹理闪烁。保留原片和原声，不把静幅记作生成视频。

1. 从**未经放大的原素材**按对应帧号、同一裁切框提取 BGR 图像。用 `np.save("crop.npy", np.stack(crops))` 保存 uint8 的 N×高×宽×3 数组。长段分批，缓存键包含原片摘要、裁切框、帧号和模型摘要。静幅只处理一次。避免把已合成字幕或画框送入模型。
2. 复用有 PyTorch 和 NumPy 的本地解释器与可信的 `realesr-animevideov3.pth`。工具只读取显式指定的权重，支持本机 MPS、CUDA 或 CPU。缺依赖时改用高清源或退景，常规审片不用装 PyTorch。沿用 workflow.md 的 M 变量。

```bash
"$TORCHPY" "$M/scripts/restore_illustrated_crop.py" \
  --source crop.npy --output restored.npy --weights "$WEIGHTS"
```

3. 在自定义渲染脚本内将 better-open-montage 加入 Python 导入路径。逐帧从 `np.load("restored.npy", mmap_mode="r")` 取同帧结果。先对两路使用相同调色，再混合。原画静幅传 artwork=True 减弱增强。不要叠加不同时间的脸。

```python
from lib.illustrated_detail import blend_ink
panel_bgr = blend_ink(original_panel_bgr, restored_bgr, artwork=False)
```

4. 另存新版。重新绑定摘要、帧号和检查框。原尺寸并排看同一动作的峰值、闭口、转头前后帧，正常速度试听。复验错人开口、背景抖动、音频包、字幕和时长。将修复范围、漏测段、重建笔触的局限写入交付记录。

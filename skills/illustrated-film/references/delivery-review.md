# 成片动作与时间复核

在仓库根目录使用已安装的 illustrated-film Python。每次指定新的输出目录。源文件保持只读。

```bash
PY="$HOME/.local/share/illustrated-film/venv/bin/python"
REVIEW="$PWD/better-open-montage/scripts/illustrated_review.py"
"$PY" "$REVIEW" "$REV/film.mp4" --config "$REV/visual_review.json" --out "$PROOF"
"$PY" "$REVIEW" "$EDIT" --config "$EVENTS" --time 02:12 --time 02:22 --out "$OTHER_PROOF"
```

第一行命令用于标准渲染成片，逐镜导出首中末帧供复核。第二行用于外部或变速成片。仅有 MP4 时可省略 --config，默认检查全帧。时间从解码画面的首帧算起，帧号从 0 起。非零画音起点先换算到同一时基。不要把旧版快照交给新版视频。若只有旧时间码，必须先核对是否保留所有帧，再按帧号映射或使用剪辑表。

## 画面稳定性

按[硬抖动检查与局部修复](hard-jitter.md)查看 hard_jitter、跳变帧及静物框的 background。自动筛查保留有意切点标记，确认成因后才重绘。

## 事件文件

所有键可选。下例是一次复核的示意参数，按实际剪辑改写。panel 使用编码画面像素的左、上、宽、高。regions 的 box 相对该区域归一化。geometry 用同景深的头顶、脚底和参照物上、下沿，数值沿画面从上到下。ratio_range 按镜头实际设定。cuts 为有意切点。素材区间按最终时间左闭右开，每段均需来源。

```json
{
  "panel": [54,80,1380,920],
  "cuts": [3.5],
  "regions": [{"name":"袖口和手","box":[0.2,0.45,0.33,0.32],"start":2,"end":3.4}],
  "geometry": [{"name":"门口","time":2.4,"subject":[0.23,0.89],"reference":[0.08,0.90],"ratio_range":[0.7,0.9]}],
  "events": [{"name":"茶盏","before":2.3,"contact":3.1,"after":3.6,"sound":3.14,"expected":"先碰杯，杯倒，茶水留在桌上。"}],
  "segments": [{"start":0,"end":3.5,"kind":"generated","source":"take-01.mp4"},{"start":3.5,"end":5,"kind":"camera","source":"still-02.png"}]
}
```

- 输出 index.html 和 review.json。近静止、跳变、相似时间对、局部清晰度下降和相对背景位移只供筛查。只在同一稳定镜头标局部，短暂遮挡、正常说话、手势、回忆或硬切都可能触发。tracked 为可测样本数，特征不足要直接查看原片。时间长的事件需要逐帧慢看，首中末只作索引。
- 按声源标注音效实际入点 sound 和画面触点 contact。输出差值为毫秒，正数表示声晚。音效时间由剪辑表提供，须回听混音，另核对可见对白、呼吸停顿、收尾闭口与定格姿势。
- 手部按每只手的归属、骨节、年龄和受力检查。脸部看转动时头发轮廓、背景混入和移位。身高检查同景深的落脚点，镜头透视变化后重新标注。动作前后和相邻页核对物件位置、人物在场和后续回顾。
- generated 为生成视频，camera 为单图推拉，still 为静帧，other 为其他已知来源。重复覆盖同一类只算一次，混合和来源缺失给上下界。目标按最终时间计算。不得用近静止百分比或镜头数量代替。提交素材区间时记录当前成片 video_sha256 以防误用。
- 另存人工审片单，标明版本、时间、对应截图、观察、通过或待修。返修后重跑，按图像指纹及时间检查未改镜头，对比相邻镜头和原声。不要将旧审片结果覆盖到新片。检查外挂字幕长度和可读时间，系列片还要核对集数、音色、道具和首尾呼应。

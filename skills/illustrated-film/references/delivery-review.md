# 成片动作与时间复核

[返修决策与前后对照](revision-policy.md)　带声修订传入这次严格检查生成的 review.json 和同目录 dialogue-review.json。技术检查、对白检查、来源核对和观感分别出结论。草稿、空口型表、缺干声、原片未绑定或候选已变均不能证明修复成功。

## 对白与环境音复听

独听原始配音和最终干声，再静音人声检查环境音及底混，最后复听导出的成片。重点听轻声、停顿、换人接话、空旷场景和片尾。若尾字重复、拖尾盖住下一句或声音发空，逐层排查原录音、重复路由、延迟副本和混响。优先从原始分轨重混，复听修订段及前后两句，复核字幕和可见口型。归档前抽查能否按角色和场句找回对应原音。

## 成片技术检查

在仓库根目录使用已安装的 illustrated-film Python。每次指定新的输出目录。源文件保持只读。

```bash
PY="$HOME/.local/share/illustrated-film/venv/bin/python"
REVIEW="$PWD/better-open-montage/scripts/illustrated_review.py"
"$PY" "$REVIEW" "$REV/film.mp4" --config "$REV/visual_review.json" --delivery \
  --voice "$REV/dry.wav" --manifest "$REV/mouth-tracks.json" --out "$PROOF"
"$PY" "$REVIEW" "$EDIT" --draft --config "$EVENTS" --time 02:12 --time 02:22 --out "$OTHER_PROOF"
```

第一条复核命令用于交付，先按[口型清单](dialogue-rhythm.md)填好录音和可见嘴部。新渲染的配置默认联查口型，核对视频、干声和原始角色。外部剪辑用新版配置、干声及清单，显式加 `--delivery`。生成 `dialogue-review.json` 和 `review.json`，检查首页的口型状态。发现问题返回 1，缺输入或版本错配返回 2。任何非零结果均需处理。`clear` 仅表示实测未触发异常，`not_applicable` 须逐条确认确无可见对白，均需带声复看。

第二条命令仅用于画面诊断，`dialogue_status` 为 `pending`，不能作为口型交付凭证。仅有 MP4 时可省略 --config，默认检查全帧。时间从首帧算起，帧号从 0 开始。口型联查适用恒定帧率、画音同零点的成片。变帧率版按实际显示时间另做逐段复核，勿用平均帧率套算。重剪、换声或提速后重建时间线和实测轨。

已确认片段合入后，按[切点复核](approved-merge.md#复看切点及结果)对照切入、切出及页内新增切点，包括前后邻镜、接触或落点、环境声和实际播放。自动告警和人工复看各保留时点和结果。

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

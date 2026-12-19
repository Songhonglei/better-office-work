# 连环画画面抖动与重影

用在有声连环画的分镜、合成验收，以及观众反馈“这里抖了一下”“人物重影”“镜头来回跳”时。适用于 `scripts/illustrated_film.py` 的 30 fps 成片和同版快照。其他版式、实拍防抖或只有独立 MP4 时，先核对画幅与剪辑点，逐帧查看运动轨迹，不能直接套用这里的固定裁切和修复命令。

## 分镜先预防

同一张插画连续说几句话时，优先安排一个固定焦点的平缓推拉，允许字幕和人物对白在镜头内自然切换。反复把同一张脸从不同裁切位置叠化到一起，容易出现两道轮廓。确需强调反应时，检查入点和出点，按叙事选择硬切（入镜写 `"dissolve": false`）或保留有意的叠化。需要保护的镜头在渲染前设置 `"motion_lock": true`，其前后边界都不会自动合并。

## 导出和复查

新版本的 `render` 自动扫描最终 MP4。读取版本目录的 `motion.json` 和 `quality_report.json` 中的 `motion`。技术验收 `passed` 只说明原有同步和字幕等检查通过。若 `motion.status` 为 `review`，按时间码复看并记录保留或修改的理由。即使为 `clear`，仍要检查关键动作和用户反馈的区间。

旧版或局部检查可直接读取原版本目录里的成片、计划、时间线、SRT 和质量报告。文件校验不符先找回对应快照。下例在 better-open-montage 根目录运行，`WORK` 指向含 renders 的剪辑目录，版本名、时间和场号按项目替换。

```bash
PY="$HOME/.local/share/illustrated-film/venv/bin/python"
F="$PWD/scripts/illustrated_film.py"
WORK="$PWD/projects/episode-01/edit"
"$PY" "$F" --work "$WORK" motion-check --revision v1 --at 6:50 --at 6:54
"$PY" "$F" --work "$WORK" motion-check --revision v1 --scene 31
```

不指定范围则检查全片。时间支持秒、MM:SS、HH:MM:SS 和小数。每个时间选中所在整场，多处命中同一场只查一次。场号、镜头号从 1 起，页号、帧号从 0 起。输出 JSON 到标准输出，源版本只读。

- 逐帧解码左侧插画区，排除题签和字幕。对同页叠化，用首尾亮度差和中点与两端均值的差估计重影。完整 14 帧叠化、构图不同且证据充分时标为 `same_page_ghost`。检查人物眼睛、手、窗棂是否出现双边。重影信号也可能来自有意的转场。
- `check_transition` 表示需复看的转场，例如叠化太短或遇到片尾淡出。`frame_jump` 表示镜头内相邻帧变化显著高于周围。两者只提示复核。硬切、跨页转场和场界不按同图重影处理。细微持续抖动可能漏检。
- 先按原速回看前后各一秒，再逐帧核对。确认是同图叠化引起的抖动且这一场内所有可合并点都应处理，才用下面的修复命令。若要保留其中某个特写，基于该版本计划手工调整指定镜头再另存渲染。

## 局部修复和验收

```bash
"$PY" "$F" --work "$WORK" motion-fix --revision v1 --at 6:50 --at 6:54 --new-revision v2
"$PY" "$F" --work "$WORK" motion-check --revision v2 --scene 31
```

修复必须选场或时间。只合并选中场内 `repairable: true` 的连续同页叠化。保留首镜入点、焦点、起始倍率和末镜结束倍率，去掉中间裁切。带特效或锁定的镜头受保护。无可修复点时停止。离线复用本地图册和录音，版本名不可重复。

核对新版 `motion_before.json` 与 `motion.json`。分别报告 `repair.selected_before`、`selected_after`、`selected_status` 和全片 `finding_count`。修复时会逐项比对干声、混音、SRT 和时间线，再做同步、硬字幕及全片运动检查。复看人物构图、动作和邻接镜头，保留未解决项。工作区计划保持原样，后续续剪先比对新版 `renders/v2/plan.json` 和工作区修改，合入已确认的镜头调整。

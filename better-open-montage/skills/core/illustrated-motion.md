# 连环画运镜、构图和重影修复

适用于 `scripts/illustrated_film.py` 的 30 fps 连环画和同版快照。用于分镜、合成验收及“抖动、重影、特写丢失”等修订。实拍或只有外部 MP4 的项目先确认来源、画幅与剪辑点，不能套用固定插画区。

## 分镜与构图

- 全景交代人物关系。说话、反应或动作改变时，按本场字幕的 `cue` 安排近景。特写落稳后保留观察时间，下一次转移视线要有叙事理由。无新信息时允许停留。
- 同图换景别保留各镜的入点、倍率和焦点。只移动原画的取景框，避免两个位置的眼睛、手指或门框叠在一起。勿为了消除重影，把多个特写删成一次通篇慢推。
- 先在原图上确认说话人、视线方向和手上道具。检查入镜、运动中、落点及停留末帧。主体的眼睛、下巴、手和道具需要留边。次要人物可以随镜头离开画面，避免落幅时切在半张脸上。看不清主体时调整焦点或倍率。
- 沿用同一张图跨场时，让前场结束倍率与后场开始倍率、`end_focus` 与后场 `focus` 相接。保留叙事需要的硬切和跨页转场。原计划已删掉特写时，从仍含特写的历史版恢复镜头，保留最新对白和时间线。

以下是同页双人对话的示意。先见两人，转到画面右侧的说话人，再回到同框。按实际书页修改位置。坐标表示可裁去部分的比例，0 靠左或上，1 靠右或下。

```json
[
  {"page": 4, "zoom": [1, 1.08], "focus": [0.5, 0.2]},
  {"page": 4, "cue": 3, "zoom": [1.6, 1.65], "focus": [0.96, 0.25], "move_seconds": 2.4},
  {"page": 4, "cue": 5, "zoom": [1.18, 1.03], "focus": [0.55, 0.16], "end_focus": [0.5, 0.2]}
]
```

## 自动处理与复验

`render --revision v1` 默认启用 `--motion-mode auto`。按实测对白时间检查同一场内的相邻镜头。在编码前，将可处理的同页叠化改成 `camera_move: true`，围绕对白入点平滑改变取景位置和倍率。每帧只采样一次原图。移动时长根据距离和相邻镜头长度计算。`move_seconds` 可设为 0.4–6 秒，实际时长受相邻停留时间限制。

- 入镜标 `"dissolve": false` 保留硬切。特效镜头和标有 `"motion_lock": true` 的镜头保护前后两侧。时长过短时不强转，复看并调整入点。明确写出的 `camera_move` 须满足同页、未锁定且时间足够。用户只想检查时用 `--motion-mode check` 保持原分镜。
- 自动修改时，版本目录内保存 `plan_before_motion.json` 和实际使用的 `plan.json`。工作区计划保持原样。对照 `motion.json` 中的 `automatic_changes` 和每场 `camera_moves`，确认原有特写、道具和反应镜头仍在。续剪前将已确认的构图调整合入工作计划。
- 扫描最终 MP4 的插画区，排除题签和字幕。对有原图且未被淡入淡出遮盖的运镜，比较起点、中点和落点与预期取景的亮度差，记录 `pose_errors`。偏差过大标为 `camera_mismatch`。脱离图册复查时可能缺少这些采样，空列表会标为 `camera_unverified`，需找回同版原图复验。
- `same_page_ghost` 表示检测到同图双影，`check_transition` 表示需复看转场，`frame_jump` 表示相邻帧变化显著高于周边。按原速回看片段并逐帧核对可疑点。若仍有问题，按需调整焦点、倍率或节奏后另存新版。技术验收 `passed` 与运动复核分开。报告 `review` 中保留或待解决的项目。
- `clear` 无法判断说话人、眼神和构图是否合适。逐处抽看取景，尤其要对照修复前是否丢了局部聚焦。重要修订提供带原声的连续示例，覆盖推近、停留和拉回。

## 旧版定位与局部修复

在 better-open-montage 根目录运行，按项目替换版本号、场次及时间。使用与旧版一致的图册和本地录音。原版计划、时间线、字幕和视频须与验收报告的指纹一致。

```bash
PY="$HOME/.local/share/illustrated-film/venv/bin/python"
F="$PWD/scripts/illustrated_film.py"
WORK="$PWD/projects/episode-01/edit"
"$PY" "$F" --work "$WORK" motion-check --revision v1 --at 6:50 --at 6:54
"$PY" "$F" --work "$WORK" motion-fix --revision v1 --at 6:50 --at 6:54 --new-revision v2
"$PY" "$F" --work "$WORK" motion-check --revision v2 --scene 31
```

不选范围则检查全片。时间支持秒、MM:SS、HH:MM:SS 和小数。每个时间选中所在整场，同场去重。场号、镜头号从 1 起，页号、帧号从 0 起。检查输出 JSON，源版本只读。

修复必须选场或时间。只改所选场内可修复的重影，保留每个入点和构图，另存新版本。无可修复点时停止。对照 `motion_before.json` 与 `motion.json`，分别报告 `repair.selected_before`、`selected_after`、`selected_status` 和全片 `finding_count`。比对干声、混音、SRT 和时间线，再验收同步、硬字幕和整片运动。

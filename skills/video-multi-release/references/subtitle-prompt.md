# 字幕处理提示词（已独立成 skill）

完整的提示词、自检口径和标定方法在独立 skill **`subtitle-safe-area`** 里：

- 提示词正文：`~/.workbuddy/skills/subtitle-safe-area/references/subtitle-prompt.md`
- 标定方法：`~/.workbuddy/skills/subtitle-safe-area/references/calibration.md`
- 检查脚本：`.../scripts/check.py`（抽帧反量，不信回执）
- 重烧脚本：`.../scripts/reburn.py`（clean + srt → 指定档位）

单独拆出来是为了**别的项目也能用**：字幕位置这件事与卡片口播制作流程无关，
接别人的视频、改别人的模板时同样要检查。

本 skill 与它的分工：

| 事情 | 谁管 |
|---|---|
| 制作链路内烧字幕（41 条 cue 跟着 timeline 走） | 本 skill 的 `scripts/subtitle_track.py` |
| 平台档位与质检门槛 | 本 skill 的 `references/platform-ui-anchors.json`（两份同名表内容一致，改档位两边都要改） |
| 事后检查任意成片 / 从截图反推档位 / 单独重烧 | `subtitle-safe-area` |

三平台档位（比例按画面高，不是整屏）：小红书 `0.82`、抖音 `0.85`、视频号 `0.83`。

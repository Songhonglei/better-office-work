# subtitle-safe-area

竖屏短视频的字幕位置**检查 / 修复 / 标定**：量出成片里字幕黑底条实际落在画面哪里，
按小红书 / 抖音 / 视频号的平台 UI 安全区判定过高、压 UI、超宽，再按正确档位从 clean 版重烧。

字幕"看着偏高"是竖屏视频最常见的返工项，原因几乎总是同一个：档位按某个平台的某一版 UI 估的，
换平台或换次改版就错。这个工具不靠渲染回执、不靠目测，直接量画面里的黑底条。

## 三件事

```bash
SKILL=~/.workbuddy/skills/subtitle-safe-area

# 检查：抽帧反量，判 pass/warn/fail
python3 $SKILL/scripts/check.py out/final-xhs.mp4

# 修复：从 clean（无字幕）成片 + srt 重烧到正确档位
python3 $SKILL/scripts/reburn.py --clean clean.mp4 --srt subs.srt --platform xhs --out fixed.mp4

# 标定：从手机截图反推该烧多少
python3 $SKILL/scripts/calibrate.py shot.jpg --current 0.76 --platform xhs --ui-top 1618
```

## 平台档位（相对视频画面高，不是整屏）

| 平台 | 档位 | 允许区间 | 限宽 | 首行 UI（实测） |
|---|---|---|---|---|
| 小红书 | `0.82` | `[0.80, 0.85]` | 不限 | 昵称行 `0.90` |
| 抖音 | `0.85` | `[0.80, 0.88]` | `0.72W` | 昵称行 `0.875` |
| 视频号 | `0.83` | `[0.78, 0.845]` | 不限 | 时间码行 `0.849` |

## 依赖

- `ffmpeg` / `ffprobe`
- Python 3 + Pillow（重烧字幕时用；检查不需要）

## 文档

- [SKILL.md](SKILL.md) — 完整用法、判定口径、硬规则
- [references/subtitle-prompt.md](references/subtitle-prompt.md) — 可复制给别的模型的提示词
- [references/calibration.md](references/calibration.md) — 怎么用真机截图重测档位

MIT License © Evan Song

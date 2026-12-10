---
name: subtitle-safe-area
description: >
  竖屏短视频的字幕位置检查、修复与标定。给定成片或手机截图，量出字幕黑底条实际落在画面哪里，
  按小红书 / 抖音 / 视频号的平台 UI 安全区判定过高、压 UI、超宽，再按正确档位从 clean 版重烧。
  触发场景：字幕看着偏高或偏低、压住作者名/时间码/右侧按钮、换平台后位置不对、
  想用真机截图反推该烧多少档位、接手别人的视频要检查字幕合规。
  前置依赖：ffmpeg / ffprobe；重烧另需 Pillow 中文字体。
version: 1.1.0
bins: [ffmpeg, ffprobe, python3]
python_optional: [PIL]
license: MIT
homepage: https://github.com/Songhonglei/better-office-work
metadata:
  displayName: 竖屏字幕安全区检查与修复
---

# subtitle-safe-area

字幕"看着偏高"是竖屏视频最常见的返工项，而且几乎每次都是同一个原因：
**档位是按某个平台的某一版 UI 估的，换个平台或换次改版就错**。
这个 skill 不靠回执、不靠目测，直接量画面里的黑底条，再拿实测锚点表判定。

## 什么时候用

- 成片发出去了，手机上一看字幕悬在画面中间 / 贴着作者名 → 先 `check.py` 定量，再 `reburn.py` 修
- 同一条视频要发三个平台 → 一次检查三版，确认各自落在自己的安全区
- 只有手机截图、没有成片 → `calibrate.py` 反推画面映射，读出该烧多少档位
- 接手别人的视频 / 别人的模板 → 先量再说，别信模板注释里写的比例

## 三条命令

```bash
SKILL=~/.workbuddy/skills/subtitle-safe-area

# 1) 检查：量底边、判合规（平台可从文件名猜，如 final-xhs.mp4）
python3 $SKILL/scripts/check.py out/final-xhs.mp4
python3 $SKILL/scripts/check.py out/final.mp4 --platform douyin --samples 12

# 2) 修复：从 clean（无字幕）成片 + srt 重烧到正确档位
python3 $SKILL/scripts/reburn.py --clean clean.mp4 --srt subs.srt \
        --platform xhs --out fixed-xhs.mp4
# 不给 --clean 时只干跑，输出每条 cue 的 bbox，用于核对位置再动手

# 3) 标定：从手机截图反推"该烧多少"
python3 $SKILL/scripts/calibrate.py shot.jpg --current 0.76 --platform xhs --ui-top 1618
```

`check.py` 退出码 1 = 有 fail，可以串进流水线；`warn` 不算失败但要看。

## 判定口径

`check.py` 输出 `verdict` 与 `problems`，含义固定：

| verdict / blocker | 含义 | 处置 |
|---|---|---|
| `pass` | 落在 `[min_bottom, max_bottom]` 且与档位差 ≤ 0.02 | 不动 |
| `edge_off_anchor` | 检出值与锚点档位差 > 0.02 | 按锚点重烧 |
| `too_high` | 低于 `min_bottom`：字幕悬在画面中部 | 往上调档（数字加大） |
| `over_ui` | 高于 `max_bottom`：会压平台 UI | 往下调档（数字减小） |
| `too_wide` | 底板宽超过 `max_width_ratio` | 该平台要限宽换行 |
| `unstable` | 各帧检出多个底边簇 | 字幕档位不统一，先统一再谈位置 |

`measured_edge` 是**底板底边**占画面高的比例（不是文字基线、不是墨迹底）。
检出精度实测 ±0.003（2026-12-10 三版成片真值 0.82 / 0.85 / 0.83，检出 0.8177 / 0.8479 / 0.8281；
小红书档位当晚再上调到 0.86，检测算法不变）。

## 三平台档位（真源：`references/platform-ui-anchors.json`）

| 平台 | 档位 | 允许区间 | 限宽 | 首行 UI（实测） |
|---|---|---|---|---|
| 小红书 | `0.86` | `[0.83, 0.87]` | 不限 | 昵称行 `0.90` |
| 抖音 | `0.85` | `[0.80, 0.88]` | `0.72W` | 昵称行 `0.875` |
| 视频号 | `0.83` | `[0.78, 0.845]` | 不限 | 时间码行 `0.849` |

比例一律相对**视频画面高度**，不是整屏高度。同一台手机上，视频号详情页画面高约整屏 79%、
顶部留 197px；小红书/抖音是全屏沉浸式，画面顶边被顶栏渐变压暗、实际 `y0≈250`。
**跨平台套 y0 是这类返工的头号原因。**

## 硬规则

1. **重烧必须从 clean 版出发**。在已带字幕的成片上再叠一层，旧字幕会露在下面。
   没有 clean 版就只做检查、把 `suggest_edge` 给人，让他回原工程重出。
2. **不要为了塞进一行缩字号**。超宽就换行，宁可两行；行数上限 3，超过说明这条 cue 该拆。
3. **标点不出现在行首**。撞上就把上一行末字一起带到下一行。
4. **底板是半透明烟灰（alpha 120），不是纯黑条**；纯黑横穿画面会压住主体、抢注意力。
5. **文字按墨迹在底板里双居中**，不是按 em 框——按 em 框排会整体偏高约 0.26em，
   肉眼就是"字浮在条子上沿"。
6. **判"没问题"要给数值**。`check.py` 的 `measured_edge`、`gap_ratio` 就是数值；
   说"看起来可以"等于没验证。
7. **真机截图是最终验收**。自动检测认得出底板，认不出底部渐变压暗区——
   同样的余量在亮画面上是舒服的，压在渐变上就显脏。`calibrate.py` 的 `theory_edge`
   只作参考，正式推荐值仍取锚点表。

## 复刻提示词

要交给别的模型或工具复刻这套规格，直接复制 [references/subtitle-prompt.md](references/subtitle-prompt.md)
里 `---` 之间的正文。数字全部来自实测，改任何一条都要按
[references/calibration.md](references/calibration.md) 重测。

## 依赖

- `ffmpeg` / `ffprobe`：抽帧、烧录
- Python 3 + Pillow：光栅化中文字幕（`STHeiti Medium.ttc` 优先，可用 `--font` 指定）
- 不依赖 numpy、不依赖任何视频制作框架；与 `video-multi-release` 的对应脚本实现一致，
  但两边可以独立使用

## 目录

```
scripts/
├── check.py       量成片字幕位置 → 判定（pass/warn/fail）
├── reburn.py      从 clean + srt 按档位重烧（含 dry-run bbox 计算）
├── detect.py      底板检测算法：局部压暗 + 白字描边 + 居中长条，跨帧聚类
├── calibrate.py   真机截图标定：反推画面顶边 y0、余量、推荐档位
references/
├── platform-ui-anchors.json  平台 UI 锚点实测表（档位/区间/限宽/首行 UI 的唯一真源）
├── subtitle-prompt.md        字幕规格复刻提示词
└── calibration.md            怎么用真机截图重测档位（含这次的完整推导）
```

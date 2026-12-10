# 选音色与控时长

写 `voice_script.json`、配音超时、成片比预期长一截时读这一份。

结论先行：**默认 `rate=1.12`、指令只写语气不写快慢、配之前先 `estimate.py`**。

## 音色预设

内置四套，都在 `scripts/tts.py` 的 `PRESETS` 里：

| preset | 音色 | 年龄/特质 | 适用 |
|---|---|---|---|
| `female` | 龙蝶霜鸾 `longdieshuangluan` | 40 岁 电台质感 | 哲思随笔、深夜电台感 |
| `female-warm` | 龙昕筝荷 `longxinzhenghe` | 42 岁 温柔坚韧 | 情感向、叙事 |
| `male` | 龙朗涟玥 `longlanglianyue` | 55 岁 浑厚沉稳 | 有声书感、沉稳讲述 |
| `male-narrative` | 龙荷松蕊 `longhesongrui` | 44 岁 叙事沉浸 | 讲故事 |

**模型只能用 `qwen-audio-3.0-tts-plus`。** 3.1 系列在 token-plan 端点返回 404 `Model not exist`。
音色必须属于该模型的基础音色，跨模型混用报 `[cosyvoice:]Engine error [411]`。

选音色别只看名字，用官方年龄 + 特质两列筛，`docs.bailian.console.aliyun.com/zh/model-studio/qwen-audio-tts-voice-list`。
系统音色里女性最大只有 25-30 岁，要「岁月沉淀感」必须从 597 个基础音色里挑。

## 配音时长是怎么变成视频时长的

`build_composition.py` 读每段音频的真实时长，算出每张卡的 `data-start` / `data-duration`，
同时把这条时间轴落盘成 `<project>/timeline.json`（**当前工作目录 CWD**，不随 `--out` 变化——所以必须在项目目录执行）。
`mix_audio.py` 读的是**同一份**时间轴，所以音画不会各算一遍导致错位——这是配音视频最容易翻车的地方。

时间轴公式：

```
卡片 i 起点 = pre + Σ(前面各段音频时长) + i × gap
卡片 i 可见 = 音频i时长 + gap（中间卡，留给下一卡的转场）
末卡 可见 = 末卡音频 + tail            ← 末卡不再叠 gap
总时长 total = 末卡 start + 末卡音频 + tail
```

默认 `pre=0.6 gap=0.45 tail=1.5`（与 `rebuild.sh` 一致；`build_composition.py` 单独调用时 gap 默认 0.5，以 rebuild.sh 为准）。想更从容就调大 gap。
末卡原先也叠了 gap，导致末卡结束比 root 的 `total` 晚 `gap` 秒（GSAP 尾巴越界），
2026-11-10 审计后修掉，现在末卡结束与 `total` 严格相等。

## 时长失控的头号原因

**`rate < 1.0` 再叠加指令里写「语速偏慢」，两者会叠加放大。**

实测同一句 30 字：

| 配置 | 时长 |
|---|---|
| rate 0.9 + 「语速偏慢」 | 10.34s |
| rate 1.0 + 「语速偏慢」 | 8.66s |
| rate 1.0 + 「语速自然」 | 9.07s |
| **rate 1.15 + 「语速自然」** | **7.68s** |

所以默认 `rate=1.12`，并且指令里**只说语气、不说快慢**。
6 段 150 字左右，配出来约 36-40 秒；想要 30 秒内必须砍字，不是调参数能解决的。

**配之前先估**，别配完才发现超时长：

```bash
python3 $SKILL/scripts/estimate.py --script voice_script.json --target 180   # 按 3.7 字/秒估，算要砍多少字
```

实测 `male-narrative` rate=1.12 约 3.7 字/秒，1036 字 → 245s，比 180s 目标多 65s。
`tts.py` 还会在每段标出 >10s / <5s 的节奏不均段落。

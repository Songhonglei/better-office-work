# 平台硬规格（参数与端点）

查数字用这一份：尺寸、时长、体积、编码、封面比例、字段长度、TTS 端点与参数、ego 环境事实。

**这里不放选择器，也不放操作判据。** 两者的真源都在别处：

| 想知道 | 去看 |
|---|---|
| 某个按钮/输入框的选择器 | `scripts/xhs.mjs` 的 `SEL`、`scripts/douyin.mjs` 的 `TITLE_SEL` / `EDITOR_SEL`、`scripts/channels.mjs` 里的查询（**代码即真源**） |
| 「点了没反应 / 上传看着完成其实没有」 | [platform-pitfalls.md](platform-pitfalls.md) |
| 卡在某个退出码 | [error-handling.md](error-handling.md) |

> v1.8.8 起本文删掉了各平台 DOM 结构与选择器清单：那份清单每改一次页面就过期一次，
> 抄在文档里只会误导。要核对选择器直接读 mjs。

## 视频规格

| | 视频号助手 | 抖音创作 | 小红书 |
|---|---|---|---|
| 比例 | 0.33 ~ 3.0（建议 16:9 / 9:16） | 16:9 / 9:16 / 3:4 / 4:3 / 9:19.5 | 9:16 / 3:4 |
| 时长 | 3 秒 ~ 8 小时 | ≤ 1 小时 | 无明确上限 |
| 体积 | ≤ 20GB | ≤ 16GB | — |
| 分辨率 | 建议 1080p+ | 支持 4K | — |
| 码率 | 建议 ≥ 10Mbps | 越高越好 | — |
| 编码 | H.264 最稳（H.265 需 Safari/Windows 装扩展） | H.264 推荐 | H.264 |

抖音官方口径「> 40 秒建议横版」是给实拍内容的，卡片竖版口播不适用——竖版是我们三个平台的默认。

我们统一用 **1080×1920 / 30fps / H.264 High / yuv420p / bt709 / AAC 48kHz**，三个平台都吃。

**码率不必凑。** 官方「建议 ≥10Mbps」针对实拍素材；静态卡片 CRF 16 渲出来只有 3.5Mbps，
是内容本身压缩效率高，放大文件没有收益。真正会出问题的是大面积渐变——测过顶部延伸渐变区
120px 内只跨 2~3 个色阶，源本身平缓，提码率解决不了，要加 dither（目前未做）。

## 封面规格

| | 小红书 | 视频号 | 抖音 |
|---|---|---|---|
| 竖封面 | 3:4 —— `covers/cover_3x4.png` 1080×1440 | 3:4 —— 同一张 | 3:4（竖 tab）—— 同一张 |
| 横封面 | 不需要 | **不接受**（传了会被忽略） | **4:3** —— `covers/cover_4x3.png` 1440×1080 |
| 备用 | — | 分享卡按竖版缩放 | — |

`cover_16x9.png`（1920×1080）不属于任何平台的必填项，只作分享卡/公众号头图/网页 og:image 备用。

封面由 `scripts/gen_covers.py` 一次出全，**不复用卡片**：卡面有页码、字号偏小，
缩略后看不清，且抖音横版位会空着。文案取 `voice_script.json` 的 `cover` 块，缺省用第一段金句。

同一张竖构图裁横版会同时切掉天空和地面，人物头部顶到画面上沿——所以横版文字默认放下部
（0.74），竖版放上部（0.28）；横版有独立素材时用 `cover.image_landscape` 或 `--image-landscape`。

默认取视频首帧就够用；要自定义封面就用 `gen_covers.py`，别再单独用 `gen_cards.py --cover-h`
（保留兼容，但只出 16:9 一张，抖音 4:3 位用不上）。

## 字段长度

| 字段 | 上限 | 备注 |
|---|---|---|
| 小红书标题 | 20 字 | 超出平台截断，脚本不报错 |
| 抖音标题 | 30 字 | 计数显示在「作品描述」右上角；提交时标题与描述是分开的字段 |
| 抖音描述 | 见编辑器计数 | 标题会作为描述首行显示，但两者独立 |
| 视频号短标题 | 有字符白名单 | 逗号等非法符号会让三个按钮静默禁用，见 pitfalls |

## Qwen TTS 契约

MaaS Token Plan，与 `token-plan` 的 key 同域，不需要单独开百炼账号：

```
POST https://token-plan.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/tts/SpeechSynthesizer
Authorization: Bearer <sk-sp-...>
```

`{WorkspaceId}` 就是 `token-plan`。

**模型只认 `qwen-audio-3.0-tts-plus`。** `/compatible-mode/v1/models` 里还有 `3.0-realtime-plus`（WebSocket）
和 `3.0-asr-flash`（识别）；`3.1-tts-plus` / `3.1-tts-flash` 返回 404 `Model not exist`。
音色必须属于该模型的基础音色，跨模型混用报 `[cosyvoice:]Engine error [411]`。

**入口只有一个。** 这些全试过，全部失败：`/compatible-mode/v1/chat/completions` + `modalities:["audio"]`
（500 `InternalError: UNKNOWN`，加 `stream` / content 数组 / voice 置顶都一样）、
`/audio/speech`、`/audio/tts`、`/audio/generations`（400 `url error`）、
DashScope 原生 `/api/v1/services/aigc/multimodal-generation/...`（400 同上）。

```json
{
  "model": "qwen-audio-3.0-tts-plus",
  "input": {
    "text": "...",
    "voice": "qwen-audio-3.0-tts-plus-longdieshuangluan",
    "format": "mp3",
    "sample_rate": 48000,
    "rate": 1.12,
    "instruction": "用成熟女性的声音朗读…"
  }
}
```

- `rate` 0.5 ~ 2.0（默认 1.0）；`instruction` 控情感/语气/方言，越具体越明显
- 返回 `output.audio.url`，**24 小时有效，立刻下载**
- 单次 `text` 上限 600 字符，`tts.py` 按段落切
- 音色命名 `qwen-audio-3.0-tts-plus-{后缀}`，基础音色 597 个，系统音色只有 25-30 岁两个
- 选型策略与时长控制见 [voice-and-timing.md](voice-and-timing.md)

## ego 环境事实

**nodejs 环境不继承 shell 变量**，也不允许 `fetch('file://...')`。`release.sh` 的做法是把参数拼成
`const PARAMS = {...}` 前置到 mjs 前面再管道输入：

```bash
{ printf 'const PARAMS = %s;\n' "$JSON"; cat script.mjs; } | ego-browser nodejs
```

**每次调用先选空间**，否则报 `Task space not selected`：`await taskSpace(24)`，
或 `useOrCreateTaskSpace()` / `takeOverTaskSpace()`。空间之间存储隔离，登录态不跨空间。

**`js()` 模板里的 `\n` 会变真换行**，正则 `/\n+/g` 因而失效——写 `\\n` 或用 `String.fromCharCode(10)`。

**`js()` 不返回 DOM 元素**，结构化克隆会失败；所有 DOM 操作包在 IIFE 里只返回原始值。

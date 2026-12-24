# video-multi-release

把分段文案与图片／视频素材制成中文配音视频，完成质量检查后交给原有三平台发布流程。

<a id="production"></a>

## 自动素材与混剪入口（v1.4）

需要 ComfyUI 生图、动态视频混剪、逐段缓存或任务恢复时，读取
[references/mixed-production.md](references/mixed-production.md)。唯一输入仍是 `<project>/voice_script.json`，
旧字段保留；新增 `segments[].visual` 描述卡片、图片或视频及生成配方。

```bash
python3 scripts/produce.py --project /path/to/project --preset male-narrative
python3 scripts/produce.py --project /path/to/project --status
```

- ComfyUI 节点、模型、API 工作流必须以本机盘点为准。没有视频模型时可以生图并混入已有视频；
  不把图片运动称为 AI 生成动态镜头，不自动下载模型、更新运行时、切换服务或调用云端 Partner Nodes。
- `produce.py` 只制作和检查，发布继续用 `release.sh`；每阶段实活在独立脚本里，单独排障直接调
  （清单见下方目录）。三平台的登录、人工验证与发布授权边界保留。
- 新制作默认烧录完整旁白字幕。自动时序按字数分配，也支持人工提供相对时间；不声称是逐字强制对齐。
- **平台 UI 安全区是硬约束**：卡片大字中心 `<=0.54`；字幕底边按 `references/platform-ui-anchors.json`
  （档位与质检门槛的唯一真源）分档：小红书 `0.86` / 抖音 `0.85` / 视频号 `0.83`，双向夹在
  `min_bottom`~`max_bottom` 之间，抖音另限宽 `0.72W` 避右侧按钮列。文字按墨迹在底板里**双居中**、
  不透明度 `120`、标点不上行首。**别凭手感往上挪**：小红书 `0.76`/`0.82`、视频号 `0.70` 都会悬在画面中部。
  质检拿锚点表比对，不信回执自己写的档位。
- **三平台字幕位置不同**：主成片 `out/final.mp4` 走小红书档；抖音、视频号用 `subtitle_variants.py` 从 clean 渲染另出 `out/final-douyin.mp4` / `out/final-channels.mp4`，画面与配音不重做，只重烧字幕。
- **卡片标题不许压人脸**：顶部大字落在人物头发、额头、头帕上都算不合格（露出眼睛也不行）。
  生成后跑 `python3 scripts/title_safe_check.py --cards assets --script voice_script.json --sheet /tmp/bands.png`
  拿可疑排序 + 标题带裁图，再逐张过眼。**修复顺序：上移段级 `text_pos`（0.22→0.19→0.15，下限约 0.14）
  → 左右换位 → 重出这张图**（构图里写「人物头顶 ≤50–55%、上方只放天空/墙面」）。
  别用加深遮罩或缩字号硬扛——遮罩会把整张图压暗。判据与实战见
  `references/card-text-safety.md` 第 5.1 节。
<a id="copy-rules"></a>

- **文案红线：不引流、不提其他平台名称。** 标题/正文/话题/署名里都不出现公众号、微信、视频号、
  小红书、抖音、快手、B 站、知乎、微博、淘宝、YouTube、TikTok 等平台名，也不写「关注公众号」
  「移步 XX 看全文」这类引导。**三平台共用一份文案时按最严的小红书口径写**：它把「公众号」直接判成
  「推广其他平台」，笔记会被限制推荐和搜索（实测 2026-12-12）。署名改成「文字改编自「<账号名>」。」
  即可。`release.sh` 会在发布前扫 TITLE/DESC/TOPICS，命中即 `E_COPY_PLATFORM_NAME` 拦下；
  确认是误判（如讲解平台本身）才用 `ALLOW_PLATFORM_MENTION=1` 放行。
- `<project>/out/quality_report.json` 必须通过：时长／目标时长、黑帧、静音、字幕文字与时间覆盖，
  并抽样核对每条字幕是否真正叠加到成片。报告不代替视觉审美或语义复核。
- `VERIFY=0` 仅跳过旧音画联系表，不关闭质量检查。生成检查图不等于人工已审阅。
- 本机路径与工作流参数写在数据目录 `<data>/local-comfy.json`；密钥仍只走既有 `.env`／环境变量。

跟 `xhs-image-note-release` 的关系：那个管**单条**小红书图文/视频笔记，这个管**多平台同发**（视频号 + 抖音，也含小红书）。
两者共用卡片生成器，但发布流程完全不同，不要互相塞；只有一条小红书笔记时走那个，别为了发一条笔记拉起三平台编排。

## 不适用场景

- **小红书图文笔记**（多图 + 文案）→ 用 `xhs-image-note-release`
- **纯图片轮播视频**（不需要配音、不需要卡片）→ ffmpeg 直接拼，没必要走这套
- **要求保证抖音全程无人值守** → 无法保证。触发短信验证时必须停下由本人处理。

<a id="limits"></a>

## 硬边界（先看这条）

先按[内容风险与可见范围](references/release-behavior.md#visibility)判定本版 `CONTENT_RISK`。下文所有上传、草稿、发布、验证、人工接管和续跑示例均受此约束。敏感或风险未排除的作品只能在提交前设置并核实仅自己可见，不支持则停止。确认发布原版不改变权限要求。

**抖音大多能全自动，但短信验证是概率性触发。** 2026-11-07 起实测可直接发布成功；
一旦命中短信二次验证（平台级真人校验，任何自动化都绕不过），会以 exit 75 中止并保留现场。
所以抖音默认 `MODE=stage`：把视频传好、标题描述话题填好停在那里，先人工确认再发。

**视频号和小红书可以全自动**，前提是已扫码登录。

小红书另有一处结构特殊的：发布按钮是 `<xhs-publish-btn>` Web Component，藏在 closed Shadow DOM 里，
常规点击全失效，只能调宿主元素上的 `_onPublish()` / `_onSave()`。脚本已处理。

<a id="platforms"></a>

## 三个平台的核心差异

| | 小红书 | 视频号 | 抖音 |
|---|---|---|---|
| 登录 | 扫码 | **微信扫码** | 扫码 |
| DOM 结构 | 普通 | **wujie 微前端（shadowRoot）** | 普通 |
| JS click 是否有效 | 是（**发布按钮除外，须调 `_onPublish()`**） | **否，必须 CDP 真实鼠标** | 是（但话题除外） |
| 标题上限 | 20 字 | 短标题 **16 字** | **30 字** |
| 描述上限 | 1000 字 | 1000 字 | 1000 字 |
| 话题机制 | 输入 `#` 选词条 | **输入 `#话题名` 自动标签化** | 输入 `#话题名` + **回车** |
| 封面 | 竖 3:4 一张 | 竖 3:4 一张（横版会被忽略） | **竖 3:4 + 横 4:3 双封面**（图层式编辑器，脚本已按步骤处理） |
| 草稿 | `_onSave()` | 「保存草稿」**云端可见** | 「暂存离开」**不可靠，等于没存** |
| 全自动 | 是 | 是 | 多为是；短信验证概率性触发（命中即 exit 75） |

<a id="setup"></a>

## 首次配置（onboard）

本 skill 不含任何密钥。API Key 只落在**数据目录**的 `.env`（skill 目录之外，升级/镜像覆盖不会清掉，多个 agent 共用）：

```bash
bash ~/.workbuddy/skills/video-multi-release/scripts/onboard.sh --verify
# 写入位置：~/space/skills-data/video-multi-release/.env（权限 600）
```

不带 `--key` 会交互输入（不回显）；`--verify` 会真调一次 TTS 验证 key 可用。
**优先用交互输入**——`--key sk-xxx` 会把密钥留在 shell history 和 `ps` 输出里。

Key 在阿里云百炼控制台 → API-KEY 管理创建。读取优先级：
`环境变量 DASHSCOPE_API_KEY` > `~/space/skills-data/video-multi-release/.env` > 旧位置 skill 根目录 `.env`（兼容）。
根目录可用 `WB_SKILLS_DATA` 覆盖。

模型走 MaaS Token Plan 端点，`token-plan` 就是 `{WorkspaceId}`，不需要单独开通百炼账号。

<a id="start"></a>

## 快速开始

**核心输入是 `<project>/voice_script.json`**，先有它再谈后面。以下是兼容的纯卡片流程；混剪读取上面的 reference：

```json
{
  "segments": [
    {"id": "s01", "text": "旁白第一段……", "lines": ["坑儒？", "压根没有"]},
    {"id": "s02", "text": "旁白第二段……", "lines": ["公元前219年", "琅琊遇方士"], "text_pos": "top"}
  ]
}
```

| 键 | 必填 | 作用 |
|---|---|---|
| `segments` | 是 | 段落数组；一段 = 一张卡片 = 一个 mp3 |
| `segments[].id` | 是 | 决定配音文件名（`<id>.mp3`），`build_composition.py` 按它找音频，**必须唯一** |
| `segments[].text` | 是 | 旁白原文，TTS 读它；字数决定该卡时长 |
| `segments[].lines` | 否 | 卡片上的大字（建议手写 2 行）；缺省自动从 `text` 拆 |
| `segments[].quote` | 否 | 备选拆行来源：没写 `lines` 时优先拿它拆行，再退回 `text` |
| `segments[].text_pos` | 否 | 文字位置覆盖，优先级最高（见「文字位置：三级优先」） |
| `segments[].font_main` | 否 | 该卡单独换字体 |
| `segments[].image` | 否 | 单独指定背景图，默认按序号取 `images/img_NN.png` |

```bash
SKILL=~/.workbuddy/skills/video-multi-release

# 0) 批量生成卡片（引用 xhs-image-note-release 的生成器渲染）
#    背景/金句对齐方式三选一：segments[].image 字段 > --mapping JSON > --images 目录按 mtime 排序
python3 $SKILL/scripts/gen_cards.py \
  --script voice_script.json \
  --images images/ \
  --theme journal --tag "古人情话" --account "@雨夜心灯" \
  --out-dir assets

# 1) 生成发布封面（竖 3:4 + 横 4:3 + 备用 16:9，一次出全）
#    封面是「列表门面」，不是视频里的一帧：文案单写、更大、不压脸。
#    文案默认取第一段金句；想在 voice_script.json 里写 cover 块就写：
#      "cover": {"lines": ["上句","下句"], "subtitle": "可选", "image": "...", "image_landscape": "..."}
python3 $SKILL/scripts/gen_covers.py \
  --script voice_script.json --mapping map.json \
  --theme history --tag "历史的另一面" --account "@雨夜心灯" \
  --out-dir covers
#    产出：covers/cover_3x4.png(1080x1440) / cover_4x3.png(1440x1080) / cover_16x9.png
#    发布时不用传 COVER，release.sh 会自动探测；复核图在 covers/_check/covers.png

# 2) 生成配音（分段，按卡片对齐）
python3 $SKILL/scripts/tts.py \
  --script voice_script.json \
  --preset female \
  --out-dir voice

# 3a) 生成音频驱动的时间轴（分步复跑时才需要）
#     默认值与 rebuild.sh 对齐；改这三个值必须同步改 3b 的 PRE/GAP/TAIL，
#     否则分步跑和一键跑会得到不同时长，音画对齐表就对不上。
python3 $SKILL/scripts/build_composition.py \
  --script voice_script.json \
  --voice-dir voice \
  --pre 0.6 --gap 0.45 --tail 1.5

# 3b) 一键重建：时间轴 + 渲染 + 混音 + 完整字幕 + 质量检查 → out/final.mp4
#    （包含下面的 4)、5) 两步；改了卡片或配音后重跑它即可，时间轴自动重算）
bash $SKILL/scripts/rebuild.sh /path/to/project
#    可选：BGM=/path/to.mp3 PRE=0.6 GAP=0.45 TAIL=1.5 bash rebuild.sh ...

# 4)（rebuild.sh 的分解视图）无声画面（HyperFrames 项目里）
#    注意先内联 gsap：build_composition.py 产出的 index.html 引的是外链
#    assets/vendor/gsap.min.js，只有 rebuild.sh 第 2 步会把它内联进 HTML。
#    跳过这步直接 render，会命中 SUB_TIMELINE_SCRIPT_FAILURE。
npx hyperframes@0.9.1 render --output /tmp/silent.mp4

# 5)（rebuild.sh 的分解视图）混音成片
python3 $SKILL/scripts/mix_audio.py \
  --silent /tmp/silent.mp4 \
  --bgm "$HOME/space/skills-data/video-multi-release/music/Frost Waltz.mp3" \
  --out out/final.mp4

# 6) 发布
#    默认 MAX_VIDEO_MB=0 上传原片。1080p 备用副本按 6–8 Mbps 单独制作并验收。
#    仅在明确指定体积限制时启用按大小转码，见 references/release-behavior.md#upload-quality。
#    首帧纯黑且没传 COVER 会强告警。
#    现场已填好被中断：SPACE_ID=<id> FINISH=1 MODE=publish 只补封面+发布+核验，不重传。
PLATFORMS=xhs,channels,douyin \
VIDEO=$PWD/out/final.mp4 \
TITLE="四十岁以后，我不再跑那么快了" \
DESC="$(cat desc.txt)" \
TOPICS="人生感悟,人到中年,独处,读书" \
COVER="$PWD/covers/cover_3x4.png" COVER_HORIZONTAL="$PWD/covers/cover_4x3.png" \
HOT_TOPICS=auto \
MODE=stage \
  bash $SKILL/scripts/release.sh
```

`MODE=stage` 已会上传并填表。仅在用户允许上传后执行，另有明确发布授权才可用 `MODE=publish`。`FINISH=1` 强制进入发布模式，不用于预览。

<a id="accounts"></a>

## 账号锁定（防发错号）

**默认关闭。** 关闭时只在日志里打印「当前读到哪个账号」，不做任何拦截。
开启后，各平台脚本在登录态确认之后、动表单之前核对账号，不符直接失败（`E_ACCOUNT_MISMATCH` / exit 22），
不会上传、不会发布——发错号的代价是「上线一条要手工删的作品」，比多花两秒贵得多。

配置写在数据目录（不是 skill 目录，升级不会被覆盖）：
`~/space/skills-data/video-multi-release/config.json`

```json
{
  "accounts": {
    "enforce": true,
    "expected": {
      "channels": ["雨夜有心灯", "雨夜心灯"],
      "xhs": ["雨夜有心灯", "雨夜心灯"],
      "douyin": ["雨夜有心灯", "雨夜心灯"]
    },
    "ids": {
      "channels": "v2_0600002310...@finder",
      "douyin": "7703537855096013873"
    }
  }
}
```

| 键 | 作用 |
|---|---|
| `enforce` | 总开关。`false`/缺省 = 不拦；`true` = 拦 |
| `expected.<平台>` | 允许的账号名（数组，别名都写进去）。`default` 可作三平台共用兜底 |
| `ids.<平台>` | 账号指纹，可选。视频号填 `localStorage.finder_username`，抖音填 `uid`；填了就按指纹判，比昵称可靠 |

临时覆盖（不用改配置文件）：`ACCOUNT_ENFORCE=1|0`、`ACCOUNT_EXPECT="名1,名2"`（三平台共用）、
`ACCOUNT_ID="-"`（本次不按指纹判，只按昵称判，调试用）。

**各平台怎么读账号**（2026-12-10 实测，改版时改这里）：

| 平台 | 判据 | 说明 |
|---|---|---|
| 视频号 | `localStorage.finder_username` 指纹为主，`.user-nickname` 为辅 | 助手页 DOM 根本不显示昵称，昵称只出现在「切换视频号」弹层里且常常没挂载 |
| 小红书 | `.name-box` 文本 | 页面里另有 `.name` 是「创作服务平台」，别混用 |
| 抖音 | `/web/api/media/user/info/` 的 `user.nickname` / `user.uid` | 创作者中心顶栏只渲染头像图，DOM 里没有昵称文本 |

读不到身份时**不猜**：报 `E_ACCOUNT_UNREADABLE`（同为 exit 22），让你先确认登录态或改选择器，
而不是抱着「大概对」的心态发出去。要放行就 `ACCOUNT_ENFORCE=0`。

多账号用户建议开；只有一个账号、发布前会自己看一眼的，可以不开。

<a id="covers"></a>

## 封面：竖版 + 横版（三平台一次出全）

封面是独立环节，**不是从卡片里挑一张**。卡面有页码、有字幕安全区、字号偏小；拿它当封面，
在列表缩略图里字看不清，抖音的横版封面位还是空的。

```bash
python3 $SKILL/scripts/gen_covers.py --script voice_script.json --mapping map.json \
  --theme history --tag "历史的另一面" --account "@雨夜心灯" --out-dir covers
```

| 文件 | 尺寸 | 谁用 |
|---|---|---|
| `covers/cover_3x4.png` | 1080×1440 | 小红书笔记封面、视频号封面、抖音**竖版**封面 |
| `covers/cover_4x3.png` | 1440×1080 | 抖音**横版**封面（实测 4:3，不是 16:9） |
| `covers/cover_16x9.png` | 1920×1080 | 备用：分享卡预览、公众号头图、网页 og:image |

**文案优先取 `voice_script.json` 的 `cover` 块**，没有就用第一段金句：

```json
"cover": {
  "lines": ["一个男人还没咽气", "另一个住进了他家"],
  "subtitle": "收继婚的故事",          // 可选
  "image": "images_v2/图01.png",       // 可选，默认取 mapping 第一段的图
  "image_landscape": "images_v2/图07.png"  // 可选，横版单独用图
}
```

三件必须知道的事：

1. **竖版和横版的文字位置不一样，脚本按尺寸分别定**。竖版 3:4 放上部（0.28 起，覆盖天空/墙面）；
   横版 4:3 / 16:9 放下部（0.74）——竖构图裁成横版后人物头部会被推到画面上沿，标题放上面必压脸。
   自动留白检测只在竖版的**上半部**范围内采信，检测到中部/下部直接不采信并告警。
2. **横版最好单独给一张图**（`image_landscape`）。竖构图裁 16:9 会同时切掉天空和地面，
   只剩人物胸口，字只能压在身体上。有横构图素材就给它。
3. **发布不用传 COVER**：`release.sh` 自动探测 `covers/cover_3x4.png` 与 `covers/cover_4x3.png`
   （找不到再退回旧的 `assets/card_01.png` / `card_01_h.png`）。项目根是向上找
   `voice_script.json` 定的，`VIDEO` 在 `out/` 还是 `out/pub/xhs/` 都行。
   显式传 `COVER` / `COVER_HORIZONTAL` 仍然优先。

其余边界：**视频号只有一个 3:4 封面**，`COVER_HORIZONTAL` 传了也会被忽略并打提示；
**抖音封面编辑器是图层式**，脚本按「投横图 → 切竖 tab → 投竖图 → 文字定位完成 → 校验面板关闭」处理；
**封面设置失败不中断发布**（降级为平台自动封面），但发布前自检报「封面检测未通过」
会拦下来（`E_PRECHECK_FAILED`），用 `FINISH=1` 补封面再发。

<a id="topics"></a>

## 热点话题：自动关联

`HOT_TOPICS=auto` 拉抖音热榜（公开接口，无需鉴权），按 `DESC`/`TOPICS` 的相关度挑最多
`HOT_TOPICS_MAX`（默认 2）个追加为附加话题；`HOT_TOPICS="立冬吃什么,初雪"` 可手动指定。

相关度用字符 bigram 重合度，**至少命中 2 个描述片段或 1 个关键词**才算数——防止「热点」这类泛词
把全部热榜拉进来（实测历史内容被挂过「S16 淘汰赛」）。无相关热点时静默跳过，不硬凑。
调试匹配效果：`hot_topics.py --desc "…" --keywords "…" --pick 3`。

## 配音：音色与时长

四套内置音色（`tts.py` 的 `PRESETS`）：`female` 40 岁电台 / `female-warm` 42 岁温柔 /
`male` 55 岁浑厚 / `male-narrative` 44 岁叙事。**模型只能用 `qwen-audio-3.0-tts-plus`**，
3.1 系列在 token-plan 端点返回 404，跨模型混用报 `[cosyvoice:]Engine error [411]`。

时长由音频实测时长驱动，不是按字数估。两条硬结论：

- **默认 `rate=1.12`，指令只说语气、不说快慢。** `rate<1.0` 再叠加「语速偏慢」会双重放大
  （实测同一句 30 字：7.68s → 10.34s）。6 段 150 字约 36-40 秒，想进 30 秒只能砍字。
- **配之前先估**：`estimate.py --script voice_script.json --target 180`，按 3.7 字/秒算要砍多少。

音色年龄/特质对照、时间轴公式（`pre/gap/tail`，末卡不收 gap 的原因）、实测对比表：
[references/voice-and-timing.md](references/voice-and-timing.md)。

<a id="verify"></a>

## 发布后必须核验（别只信退出码）

脚本打印 `=== OK (published) ===` 只代表按钮点下去了、URL 变了，**不代表作品真的存在**。
2026-11-09 实测：两个平台都返回 published，后台列表却是空的；还遇到过点发表后页面跳回空白
上传页、内容被清空，脚本却报成功。发完必须回创作后台按标题核验一遍。

**`=== OK (...) ===` 块是唯一的成功标记。** 子进程返回 0 但没打印这个块（stage/draft/卡死），
`release.sh` 一律判 90 未确认，不会汇总成「✅ 成功」。

| 平台 | 核验地址 | 判断方式 |
|---|---|---|
| 小红书 | `creator.xiaohongshu.com/new/note-manager` | `document.body.innerText.includes(标题)` |
| 抖音 | `creator.douyin.com/creator-micro/content/manage` | 标题出现**且作品数 +1**（发布前抓基线；复用现场无基线时降级为标题匹配，OK 块标 `verified: title`） |
| 视频号 | `channels.weixin.qq.com/platform/post/list` | 递归取 `wujie-app.shadowRoot.textContent`，`body.innerText` 只有「视频号 · 助手」6 个字 |

两处误判：`innerText.slice(0, N)` 常只截到导航栏，`includes` 要读全文；视频号后台列表展示的是
**描述开头**不是短标题，搜标题搜不到时改搜描述首句。

<a id="errors"></a>

## 失败时怎么办

失败会打结构化块，照着 `what_now` 做：

```
=== FAILED ===
platform : 视频号
step     : upload
code     : E_UPLOAD_TIMEOUT
exit     : 30
message  : 视频上传超时（240 秒）
what_now :
  1. 检查文件是否可正常播放、体积是否过大
  2. 重跑一次；若反复卡在 0%，刷新页面后重新上传
space    : 12（页面已保留）
takeover : ego-browser nodejs -e "await claimTaskSpace(12)"
cleanup  : ego-browser nodejs -e "await completeTaskSpace(12, { keep: false })"
=== END FAILED ===
```

| exit | 含义 | 下一步 |
|---|---|---|
| 0 | 成功 | — |
| 10 | 参数/文件校验 | 改参数重跑，无副作用 |
| 11 | 依赖缺失（缺 mjs、缺 ffmpeg） | 补依赖 |
| 12 | 任务空间被占用 / SPACE_ID 无效 | 见下方「失败之后怎么重跑」 |
| 20 | 未登录 | 小红书/视频号：扫码后重跑。**抖音：必须带 `SPACE_ID=<id>` 或 `RESUME=1` 重跑**，裸跑会 `Page.reload` 杀掉刚扫的码 |
| 21 | 找不到「上传视频」入口（小红书） | 接管手动点一下 tab，或页面改版需更新选择器 |
| 30 | 上传失败/超时 | 重跑；卡 0% 就刷新 |
| 40 | 填表失败 / 发布前自检未通过（`E_PRECHECK_FAILED`） | 接管看页面尾部红字；封面问题用 `FINISH=1` 补后再发 |
| 50 | 话题没挂上 | 接管手动补 |
| 60 | 封面处理失败（已降级，通常不阻断） | 看 what_now；抖音封面失败只告警 |
| 70 | 提交按钮点不到（视口外 / 被遮挡） | 接管检查按钮位置，别急着当「平台拒发」。**抖音的 `E_PUBLISH_BTN_DISABLED` 走 40 不是 70** |
| 75 | 需要人工验证（抖音短信） | 让用户输验证码 |
| 80 | 发布未确认（点了但列表里没找到） | **不要立即重发**，接管点「内容管理」重拉列表确认 |
| 90 | 未捕获异常 / 输出丢失 | 看日志尾部；通常是页面改版或 ego 交权 |

> code 与 exit 的对应：`E_PUBLISH_BTN_OUT_OF_VIEW`=70，`E_PUBLISH_BTN_DISABLED`=**40**（抖音按表单校验未过处理）。
> 拿不准就看 FAILED 块里的 `code` 去 `references/error-handling.md` 查，别只看数字。

失败默认保留浏览器现场（`KEEP_ON_FAIL=1`）。接管用 `claimTaskSpace`，
**不是** `takeOverTaskSpace`——保留现场后 ownership 变成 user。

多平台一起发时，**默认第一个失败就停**，避免带着问题继续发下一个（否则可能三个平台状态各不相同，
排查成本翻倍）。想「能发的先发、失败的稍后补」，设 `CONTINUE_ON_FAIL=1`，脚本会依次尝试并在末尾汇总结果。

### 失败之后怎么重跑

失败保留的现场会一直占着同名任务空间，直接重跑可能撞 `E_SPACE_OWNED`（exit 12）。两条路：

```bash
# A. 丢弃旧现场，新建空间重跑（最常用）
ego-browser nodejs -e "await completeTaskSpace(66, { keep: false })"
# 然后照原命令重跑

# B. 复用那个空间（省一次弹窗，适用于「空间里还停在登录页」这种空白现场）
SPACE_ID=66 PLATFORMS=channels MODE=stage ... bash release.sh
```

⚠ `SPACE_ID` 是**在旧空间里重跑全流程**，不是「接着填」。如果旧页面里已经上传过视频/填过内容，
再投递文件会撞 `E_UPLOAD_TIMEOUT`（exit 30）——这种情况必须用 A，别用 B。

- **`RESUME=1`** 语义同 `SPACE_ID`，但额外跳过开头的 `Page.reload`（抖音扫码后这一步会杀登录态）。
- **`FINISH=1` + `SPACE_ID=N`**：现场续跑——不重传不重填，只补封面 + 发布 + 核验；三平台都支持，
  强制 `MODE=publish`。适合「stage 填好了、补封面后直接发」或「中断在发布前」。
- **`MODE=publish` 会强制忽略 `SPACE_ID`**（唯一例外是 `FINISH=1`），防止拿旧现场重发造成双发；
  要在旧现场发又不用 FINISH，用 `MODE=stage` 让用户点。

**退出码不可信 `$?`。** `ego-browser nodejs` 会把子进程退出码统一改写成自己进程的 `1`，
真实码只打在 stdout 的一行 `ego's nodejs process exited with code NN.` 里。
`release.sh` 已经改成从 FAILED 块的 `exit : NN` 解析真实码（兜底解析那行日志，再兜底用管道码），
所以**看汇总表的退出码，不要直接看 shell 的 `$?`**。手工调 `ego-browser nodejs` 时同理。


## 必须知道的坑

脚本已经把这些处理掉了，只在排查「点了没反应 / 传完了内容却丢了」时看
[references/platform-pitfalls.md](references/platform-pitfalls.md)（**操作判据的唯一真源**）。
每个平台一条最容易被误判的：

- **视频号**：内容全在 `wujie-app` 的 shadowRoot 里，`el.click()` 不触发事件，必须 CDP 真实鼠标；
  「未登录」必须早于「wujie 缺失」判断。上传完成判据是 `发表`按钮可用**且** `video.duration > 0`，
  单看 duration 会误判——本地解码立刻有值，实测 14% 就已经 `>0`。
- **抖音**：上传完成是「上传中 / 取消上传 / 已上传 xxMB」全部消失且至少过 4 轮，**别匹配 `\d+%`**
  （会命中「发文助手·检测中 95%」）；话题必须回车；「暂存离开」等于没存，所以 `MODE=draft` 退化为 stage。
- **小红书**：发布按钮在 closed Shadow DOM 里，只能调 `host._onPublish()` / `_onSave()`；
  话题必须从下拉点选，直接插 `#话题名` 只是纯文本。
- **ego 通用**：按钮整行禁用 → **先查表单校验红字，别查网络**；重跑失败发布要复用脚本同名空间，
  清掉空间等于把登录态一起清了。

## 目录

```
README.md                  安装、依赖、快速开始、三平台差异
LICENSE                    MIT
scripts/
├── produce.py             制作阶段编排：素材/配音/卡片/混剪/混音/字幕/质检，写状态与缓存回执
├── production_common.py   阶段间共用件：路径解析、JSON 读写、文件指纹、子进程封装
├── comfy_assets.py        ComfyUI 模型与工作流盘点、参数绑定、结果接收、参考图上传
├── render_mixed.py        卡片/图片/视频混剪：循环、冻结末帧、长度不足报错、cover/contain
├── subtitle_track.py      旁白字幕：Pillow 光栅化 + FFmpeg 叠加，无需 libass
├── subtitle_variants.py   从 clean 渲染另出抖音/视频号字幕版，可选 --qa 逐版质检
├── quality_check.py       成片质检 → <project>/out/quality_report.json
├── release_receipt.py     发布前回执：记录已完成阶段与产物指纹，支持中断续跑
├── gen_cards.py           批量生成卡片（古风主题/字体透传/自动留白定位）
├── gen_covers.py          发布封面一步出全：竖 3:4 + 横 4:3 + 备用 16:9，含复核图
├── find_safe_area.py      自动留白检测（ffmpeg 灰度滑窗 + 置信度，找适合叠字的暗部）
├── cards_contact_sheet.py 卡片全检联系表（强制逐张目视复核，禁止抽样）
├── title_safe_check.py    标题带预检：细节密度/肤色代理信号排可疑卡片，拼标题带复核图
├── estimate.py            TTS 前时长预估（字/秒 → 需砍多少字）
├── verify_sync.py         按时间轴抽帧，生成音画同步联系表
├── hot_topics.py          抖音热榜拉取 + 描述相关度筛选（HOT_TOPICS=auto）
├── rebuild.sh             一键重建：时间轴 + 内联 gsap + 渲染 + 混音（改素材后重跑即可）
├── tts.py                 分段配音（Qwen TTS + 音色预设）
├── build_composition.py   音频驱动时间轴 → 产出 index.html 与时间轴数据
├── mix_audio.py           人声铺设 + BGM 垫底 + limiter
├── release.sh             发布入口（参数校验/编排/日志/退出码）
├── onboard.sh             首次配置：写 .env（权限 600）+ --verify 真调一次 TTS
├── xhs.mjs                小红书流程
├── channels.mjs           视频号流程
└── douyin.mjs             抖音流程
references/
├── release-behavior.md    发布链路实际行为（体积转码/上传判据/现场复用/汇总/配置键）
├── error-handling.md      完整 code↔exit↔step 对照 + 常见故障判断顺序
├── platform-pitfalls.md   平台踩坑现行结论：wujie/CDP、上传判据、删除重传、ego 交权
├── platform-ui-anchors.json  平台画面内 UI 锚点实测表：字幕档位/限宽/上下界的唯一真源
├── card-text-safety.md    卡片叠字定位：全检铁律、confidence 判据、算法根因
├── card-production.md     卡片编号规格、古风字体、历史题材画布、文字位置与配色边界
├── voice-and-timing.md    音色选型、时间轴公式、rate 与时长失控
├── mixed-production.md    ComfyUI 生图、动态混剪、逐段缓存、任务恢复
├── subtitle-prompt.md     指针：正文已迁到独立 skill `subtitle-safe-area`
├── platform-specs.md      硬参数：视频/封面规格、字段长度、Qwen TTS 契约、ego 环境事实
└── replace-published-video.md  三平台删旧发新的入口与实测坑（只在替换线上内容时读）
assets/music/
├── README.md              曲目清单 + CC-BY 署名要求
└── download.sh            曲库下载脚本（87MB，不入 git）
```

**专项说明按任务读取，以下文件位于 `references/`**：

| 什么时候读 | 读哪个 |
|---|---|
| 脚本返回非零、FAILED 块看不懂 | `error-handling.md` |
| 「点了没反应 / 传完了内容却丢了 / 上传看着完成其实没有」 | `platform-pitfalls.md` |
| 想确认「脚本到底做不做某件事」（会不会自动转码、draft 怎么走、汇总怎么判） | `release-behavior.md` |
| 卡片文字压住人物 / `find_safe_area.py` 报 low | `card-text-safety.md` |
| 换字体、做历史题材、调画布底色、改文字位置 | `card-production.md` |
| 配音超时、成片比预期长、选音色 | `voice-and-timing.md` |
| 用 ComfyUI 生图或做混剪 | `mixed-production.md` |
| 查尺寸/时长/体积/编码/封面比例、TTS 端点参数、ego 环境事实 | `platform-specs.md` |
| 要换掉线上视频 | `replace-published-video.md` |

选择器不在文档里，**直接读 `scripts/xhs.mjs` 的 `SEL`、`douyin.mjs` 的 `TITLE_SEL`/`EDITOR_SEL`、
`channels.mjs` 的查询**——页面一改，代码先改，文档抄一遍只会过期。

<a id="deps"></a>

## 依赖

> **曲库全部是 CC-BY 4.0**（`assets/music/README.md`）。用了曲库 BGM 的成片，对外发布时
> **简介里必须署上原作者**（如 `Music: Kevin MacLeod (CC-BY 4.0)`）。`release.sh` 运行时会打印提醒，
> 但那时 `DESC` 往往已经写好了——**写 DESC 的当下就要带上**，别等警告。
> 项目自带配乐时用 `BGM_NOTICE=0` 关掉这条误报（只影响提醒，不改音频和 DESC）。

- `ego-browser`（浏览器自动化，目标平台需已登录）
- `ffmpeg` / `ffprobe`（混音、探时长）
- `hyperframes`（渲染卡片视频，仅做视频时需要）
- Python 3；核心编排使用标准库。烧录中文字幕另需一个可用 Pillow 环境，
  用 `VIDEO_RASTER_PYTHON` 或数据目录 `<data>/local-comfy.json` 的 `raster_python` 指定；不自动安装依赖。
- 卡片生成（gen_cards.py）：依赖 `xhs-image-note-release` skill 的 `<xhs-skill>/references/card-generator/card_generator.py` 与 Google Chrome headless；缺失时启动即报错，可用 `--generator` 指定其他路径

## 卡片生成与文字位置

- 输出 `card_01.png ~ card_NN.png`，按 segments 顺序，**段数与背景图数必须一致**（不一致直接报错退出）。
- 金句分行：优先 `"lines": ["上句","下句"]`，没写就按第一个逗号拆两行，整句无逗号则单行。
- 规格默认 1080x1440（3:4），一般不用动。

文字位置**四级优先**，防止压住人物头部：

| 级别 | 来源 | 用法 |
|---|---|---|
| 1（最高） | `segments[i].text_pos` | 枚举或坐标对象，个别卡片人工覆盖 |
| 2 | 自动留白检测 | 默认开启，`find_safe_area.py` 找「暗 + 平 + 无轮廓」的区带 |
| 3 | 全局 `--text-y-ratio` | `--no-auto-safe-area` 关闭自动后生效 |
| 4 | 居中 0.5 | 以上都没给 |

枚举 `top/center/bottom/left/right/top-left/...`，也可写 `{"y":0.28,"x":0.08,"anchor":"start"}`。
**平台安全区再压一层上限**：自动检测、`--text-y-ratio`、段内坐标、`bottom` 一律 clamp 到 `y<=0.54`，
别把大字送进平台的标题与作者区。自动检测只给 `y`（`x` 恒 0.5），要改水平位置先关自动。

历史题材另加两件事：`--content-type history` 套古风主题（默认报隶字体），
`CANVAS_BG=#0a0806 CANVAS_STOPS='...'` 换深色画布（不传会在卡片外圈出一圈白框）。

字体表与优先级、文字压人物时的处置、算法局限、几条**有意保留**的行为边界（别当 bug 重复报）：
[references/card-production.md](references/card-production.md)。

---

## 替换已发布的视频（删旧发新）

仅当用户明确授权删除并重发指定作品时，才处理相应账号和平台。先读取并保存旧稿的标题、正文、话题、全部封面及其他参数，确认新版成片与重发材料齐全，再删除原稿并核验。按确认的参数运行 `release.sh`，逐平台回查。
完整入口与实测坑见 [references/replace-published-video.md](references/replace-published-video.md)，
**只在真的要替换线上内容时加载**。

三条最容易翻车的：视频号删除要点**图标** `.opr-item`，且弹窗要按「删除视频」文本挑
（页面里有多个同类 `.weui-desktop-dialog`，第一个可能是「切换视频号」）；抖音删除用 DOM
`el.click()`，作品数标签有缓存、以标题消失为准；`release.sh` 报 `E_PUBLISH_UNCONFIRMED`
时必须接管、点「内容管理」重拉列表再决定是否重发。

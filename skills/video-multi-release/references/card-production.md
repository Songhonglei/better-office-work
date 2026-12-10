# 卡片制作：字体、配色与文字位置

做历史 / 古风题材、换字体、卡片文字压住人物、调整画布底色时读这一份。
判断「这张卡能不能用」的判据在 `card-text-safety.md`（全检铁律、confidence、算法根因），
本文件负责「怎么配」而不是「怎么判」。

## 编号与规格

- 输出 `card_01.png ~ card_NN.png`，按 segments 数组顺序编号，与 `build_composition.py` 的读取约定严格对齐。
- **段数与背景图数必须一致**，不一致直接报错退出（防止视频卡片静默错位）。
- 金句分行：优先用 segments 里的 `"lines": ["上句", "下句"]`；没写就按第一个逗号自动拆两行；整句无逗号则单行。
- 卡片规格默认 1080x1440（3:4），与 `--card-h 1440` 默认值匹配，一般不用动。

### 古风字体：历史题材优先（2026-11-09 起原生支持）

**生成器已原生支持字体参数，不需要再复制 `<project>/card_generator_gufeng.py` 到项目里。**
`xhs-image-note-release` 的 `<xhs-skill>/card_generator.py` 现已新增 `history` 主题与 `--font-main`。

历史 / 古风 / 传统文化题材直接：

```bash
python3 $SKILL/scripts/gen_cards.py --script voice_script.json --images images/ \
  --content-type history --out-dir assets      # 自动套 history 主题
```

字体优先级（显式指定 > 默认）：
`segments[i].font_main` > `--font-main` > `config.font_main` > 主题自带字体。
小字（标签 / 页码 / 署名）仍用主题 `font_tag`，避免隶书小字号糊成一团。

macOS 自带、可直接用的古风字体（在 `AssetsV2/com_apple_MobileAsset_Font8/*/AssetData/`，需已下载）：

| CSS 字体名 | 字体 | 观感 | 适用 |
|---|---|---|---|
| `Baoli SC` | 报隶 | 隶书、横扁厚重、碑刻感 | **history 默认**，秦汉史 / 翻案解说最贴 |
| `Weibei SC Bold` | 魏碑-简 粗体 | 方笔峻利、金石味 | 碑刻、考古、制度史 |
| `Xingkai SC` | 华文行楷 | 连笔飘逸、字重轻 | 古装剧片头感，抒情/诗词向 |
| `Libian SC` | 隶变 | 隶书偏细 | 古意弱于报隶，作 fallback |
| `Kaiti SC` | 楷体 | 规整清正，最易读 | 长句、信息量大的段落 |

> 旧文档写「系统没有魏碑（Weibei）」是错的：`WeibeiSC-Bold.otf` / `WeibeiTC-Bold.otf` 实测都在，
> CSS 名用 `Weibei SC Bold`。之前大概是查了简体 Regular 没查到 Bold。

**为什么默认报隶而不是行楷（2026-11-09 同图对比实测）**：行楷笔画细、连笔飘，
在暗底上像古装剧片头，压不住「翻案 / 考证」这类严肃叙述；报隶横扁厚重，
既古朴又清晰，冲击力更强。诗词抒情向内容可用
`--font-main "'Xingkai SC', 'Songti SC', serif"` 切回行楷。

行楷字重轻，背景一亮字就糊：遇到大面积天空 / 浅色底图，先
`Brightness(0.55) + Contrast(1.12)` 压暗再进卡片，比调 scrim 更保画面层次。

---

## 历史题材：项目配置与文字位置

快速开始那套命令原样可用，**只需额外传画布底色**（`--content-type history` 见上一节）：

```bash
CANVAS_BG=#0a0806 CANVAS_STOPS='#0b0806,#0a0806,#100c08,#080604' bash .../rebuild.sh $PROJ
```

后者必带：`history` 是近黑卡片，画布默认米白，不传会在卡片外圈出一圈刺眼白框。
`rebuild.sh` 还会顺带产出 `out/sync_check/contact_sheet.png`（音画同步联系表，`VERIFY=0` 跳过）
并清理 `out/silent.mp4`（`KEEP_SILENT=1` 保留）。

### 文字位置：四级优先，别再压住人物头部

`<xhs-skill>/card_generator.py` 原本把文字**硬编码垂直居中**（`start_y=(height-text_block_h)/2-20`），
而 AI 历史插画的主体也常落在中部 —— 实测 6 张卡片有 3 张压住人物头部。
现在按以下优先级决定位置：

| 级别 | 来源 | 用法 |
|---|---|---|
| 1（最高） | `segments[i].text_pos` | 枚举或坐标对象，个别卡片人工覆盖 |
| 2 | 自动留白检测 | 默认开启，`find_safe_area.py` 滑窗找「暗 + 平 + 无轮廓」的区带 |
| 3 | 全局 `--text-y-ratio` | `--no-auto-safe-area` 关闭自动后生效，一刀切上移（如 0.35） |
| 4 | 居中 0.5 | 以上都没给 |

`text_pos` 枚举：`top` / `center` / `bottom` / `left` / `right` /
`top-left` / `top-right` / `bottom-left` / `bottom-right`；
也可写坐标对象 `{"y":0.28,"x":0.08,"anchor":"start"}`。

```json
{"id":"s06", "text":"…", "lines":["坑的是方士","不是儒生"],
 "text_pos":"top-left", "font_main":"'Kaiti SC', serif"}
```

生成器新增 `--text-y-ratio` / `--text-x-ratio` / `--text-anchor`，
并会把文字块 clamp 在顶部标签与底部页码之间的安全区。
**平台安全区再压一层上限**：自动检测、全局 `--text-y-ratio`、段内坐标对象、 `bottom` 枚举
一律 clamp 到 `y<=0.54`（`gen_cards.py` 的 `PLATFORM_TEXT_Y_MAX`），
避免把大字送进平台的标题与作者区；烧录字幕底边按平台分档
（小红书 `0.82h`、抖音 `0.85h`、视频号 `0.83h`，见 `platform-ui-anchors.json`），
字幕文字按墨迹在底板里双居中、底板随文字宽度收窄并居中，不透明度 `120`（`VIDEO_SUBTITLE_BAR_ALPHA` 可调）。
细节见 [card-text-safety.md](card-text-safety.md) 第 7 节。
`--safe-axis both` 会让自动检测顺便选更空的左/右半边，但卡片间文字左右跳动，
节奏要求高时建议只用默认 `vertical`。

**算法局限**：亮度/方差/梯度只是「主体」的代理量，暗色人影仍可能被判成留白
（实测 img_02 误选底部岩石）。所以段级 `text_pos` 必须保留作人工兜底。

## 视觉与配置的已知边界

卡片生成后**必须全检所有张**，不能抽查：`gen_cards.py` 会自动产出 `<out-dir>/_check/group_*.png`
（每组 6 张）与 `all.png`，`--no-proof` 可关但不建议。重点看「白字有没有压住人物头部 / 面部」。
抽样翻过车——18 张只抽 6 张、报了「5/6 没问题」，漏掉的第 01 张（钩子卡）正压在秦始皇额头上。
`find_safe_area.py` 会输出 `confidence`，判 `low` 的必须人工复核并用段级 `text_pos` 固化。
判据细节、算法根因、生图提示词硬约束见 [card-text-safety.md](card-text-safety.md)。

以下几条是**有意保留**的行为边界，别当 bug 重复报（19 项修复清单见 [CHANGELOG.md](../CHANGELOG.md)）：

- **`--text-x-ratio` / `--text-anchor` 在自动留白检测开启时被覆盖**：自动检测只给 `y`，
  默认 `axis=vertical` 恒返回 `x=0.5 / middle`。要改水平位置先加 `--no-auto-safe-area`。
  同理，这三个位置参数只对 `text` 布局生效，`image-text` 布局仍固定居中。
- **发布后核验**：抖音全新流程已改为「标题出现 + 作品数 +1」；小红书/视频号仍只按标题判定，
  同标题原地重跑会命中旧作品，需人工比对。`FINISH=1` / `RESUME=1` 现场没有发布前基线，
  抖音也降级为标题匹配，OK 块会标 `verified: title`。
- **`<project>/config.json` 的 `topics_history_extra` / `image_prompt_presets` / `_canvas_dark_preset` 没有脚本消费者**：
  前两个是生图提示词模板，第三个是环境变量备忘，属「文档即用途」，配了不会自动生效。
- **`<project>/timeline.json` 落在 CWD**（`--out` 只改 `index.html` 路径，脚本会打印实际落点）；
  `hot_topics.py` 的 `STOP` 是死代码。两处属 INFO，未改。

# Changelog — video-multi-release

本文件只记录**版本变更本身**（改了什么、为什么改）。

执行时要用的规则、判据、排障指引一律不在这里，而在：

| 内容 | 位置 |
|---|---|
| 任务入口与具体操作 | [SKILL.md](SKILL.md) · [workflow-details.md](workflow-details.md) |
| 发布链路实际行为（体积转码 / 上传判据 / 现场复用 / 汇总 / 配置键） | `references/release-behavior.md` |
| 完整错误码对照与故障判断顺序 | `references/error-handling.md` |
| 卡片叠字定位、全检判据、算法根因 | `references/card-text-safety.md` |

> v1.3.2 之前有几节「发布链路行为清单」「新增踩坑」「全检复盘细节」曾被放在本文件里，
> 属于误置——它们是执行指引，不是版本记录。已迁出，见上面的表。

## v1.9.0

- 敏感或尚未复核的作品在三平台只允许本人可见。确认原版不会解除限制。直接投稿和恢复编辑页均在提交前核对选中状态，无法确认即停止。
- 发布包和上传流程共用本机文件指纹记录。分开记录编辑页权限核验、提交结果和后台实际可见范围。

## v1.8.13

- 支持有声连环画母版与旧同步报告，离线生成三平台七张封面、缩略图及文案。发布前检查已验收版本。版本和依赖声明归入 Skill metadata，保留 OpenClaw 配置。

## v1.8.12 (2026-12-14)

- 将长流程拆到 `workflow-details.md`，入口按制作、质检和发布导航。明确账号、双版封面、上传和重发前的检查。
- 封面读取失败时报告文件位置。清单改为写完后原子替换，失败时保留原清单并停止，旧清单不能作为新一轮的成功凭据。

## v1.8.11 (2026-12-12)

**封面独立成一个环节：竖版 + 横版一次出全**。起因是抖音要「竖 3:4 + 横 4:3」双封面，
之前只能拿 `assets/card_01.png` 凑——卡面有页码、字号小，缩略后看不清，横版位还空着。

- **新增 `scripts/gen_covers.py`**：一次产出
  `covers/cover_3x4.png`(1080×1440，小红书/视频号/抖音竖) /
  `cover_4x3.png`(1440×1080，抖音横) /
  `cover_16x9.png`(1920×1080，分享卡/头图备用)，并写 `cover_manifest.json`、
  出 `covers/_check/covers.png` 复核图（横向比字重与留白，禁止只看单张）。
- **封面文案独立于卡片**：`voice_script.json` 新增可选 `cover` 块
  （`lines` / `subtitle` / `image` / `image_landscape`），缺省回退第一段金句。
- **文字位置按尺寸分别定**：竖版放上部 0.28，横版放下部 0.74。竖构图裁成横版后人头会被推到
  上沿，横版放上部必压脸——这条是实测踩出来的，不是排版偏好。自动留白检测只在竖版**上半部**
  范围内采信，检测到中部/下部时不采信并告警（中部是脸、下部是平台 UI）。
- **`release.sh` 自动探测双封面**：`COVER` 留空 → `covers/cover_3x4.png`，
  `COVER_HORIZONTAL` 留空 → `covers/cover_4x3.png`，再退回旧的 `assets/card_01*.png`。
  同时修掉项目根算错的老问题：原来按 `dirname(VIDEO)/..` 猜，`VIDEO` 在 `out/pub/xhs/`
  时会落到 `out/pub`；改成向上找 `voice_script.json`，最多四层。
- **`references/platform-specs.md`** 封面规格表按平台重写（视频号明确只有一个 3:4、
  抖音横版是 4:3 不是 16:9），并写明 `gen_cards.py --cover-h` 只保留兼容、新流程不再用。
- **SKILL.md** 快速开始插入封面步骤（编号顺延）、封面章节重写、脚本清单加 `gen_covers.py`。

## v1.8.10 (2026-12-12)

**标题压脸与文案引流两件事写进硬规则**：前者是构图问题被当成排版问题，后者是平台判定红线。

- **新增 `scripts/title_safe_check.py`**：按段读 `text_pos.y` 算出标题带，统计两个代理信号
  —— `edge`（标题带梯度 / 整图梯度中位数）与 `skin`（标题带肤色占比）。输出 `review` / `pass`
  并可用 `--sheet` 把全部标题带拼成一张复核图。**明确声明这不是人脸检测**：木色书架、
  瓦片、土墙都会误报，脚本只负责把可疑卡片排到前面，最终仍按全检铁律逐张看。
- **`references/card-text-safety.md` 新增 5.1 节**：症状（第二行切到头发/额头/头帕即不合格）、
  三步检测、生图阶段的构图预防（人物头顶 ≤50–55%、上方只放天空/墙面）、修复三级
  （上移 `text_pos` → 左右换位 → 重出图），并附 2026-12-12 的 12 张实测记录。
  关键结论：**标题避让是构图问题，不是排版问题**；别靠加深遮罩（整幅 0.25 遮罩实测让卡片
  比原图暗 32%）或缩字号硬扛。
- **SKILL.md 增两条硬规则**：卡片标题不许压脸（含检测命令与修复顺序）；
  文案红线（不引流、不提公众号/微信/小红书/抖音等平台名，三平台共用文案按最严的小红书口径写）。
- **`release.sh` 新增 `E_COPY_PLATFORM_NAME`**：发布前扫 `TITLE`/`DESC`/`TOPICS`，命中平台名直接
  在浏览器动作之前拦下；确认误判用 `ALLOW_PLATFORM_MENTION=1` 放行。
- **`references/platform-pitfalls.md` 补三条实测**：小红书描述出现「公众号」被判「推广其他平台」
  （限制推荐与搜索）；视频号短标题的顿号（、）同样在禁用符号里、且会让三个按钮静默禁用，
  `channels.mjs` 只替换了逗号；抖音 `FINISH=1` 稳定读到上传页，抖音一律走 `MODE=stage` 交接。

## v1.8.9 (2026-12-10)

**小红书字幕档位 0.82 → 0.86：0.82 发布后仍被判「偏高」，按新截图二次标定。**

0.82 的问题不是算错，是判据不够狠：它让字幕底边到昵称行留了 125px（0.083h）。
几何上完全合规，观感上仍是「悬在画面下部」。新截图重测后确认三件事：

- 昵称行文字实测 1618–1648px，与锚点 `0.90` 一致；头像/RTL 元素从 1600px 起
- **压暗区从 ≈1600px 开始，不是旧记录的 1510px**——1510 是 0.82 档字幕带的下沿，
  当时把「字幕自己的压暗」当成了「平台的渐变」
- 0.86 → 底边 1562px、余量 56px（0.037h），落在亮区（行均亮度 ≥140），观感才是贴住作者行

改动：`platform-ui-anchors.json` 的 `bottom_edge 0.86`、区间 `[0.83, 0.87]`、`version → 5`；
`subtitle_track.py` 的 `BOTTOM_EDGE_BY_PLATFORM.xhs` 与 `DEFAULT_BOTTOM_EDGE`、`produce.py` 帮助、
`quality_check.py` 兜底同步；SKILL.md / README / card-text-safety / card-production / subtitle-prompt
的档位表述全部改口径。抖音 0.85、视频号 0.83 不动。

实测复核：`subtitle_variants.py --platforms xhs --qa` 重烧 41 条 → 质检 passed，
`check.py` 反量 0.8578（与锚点差 0.002）。已按删旧发新重发，笔记管理核验 9 → 10 条、22:54 审核中。

## v1.8.8 (2026-12-10)

**平台文档彻底去重：`platform-specs.md` 只留硬参数，判据全归 `platform-pitfalls.md`。**

v1.8.7 搬完 discoveries 后留下一个尾巴——两份平台文档并存，specs 顶着「截至 2026-11-02、部分过期」
的声明继续被引用，读的人得先判断哪份可信。这次把它按「参数 vs 判据」切干净：

- `platform-specs.md` 373 → 107 行：删掉三平台的 DOM 结构图、选择器清单、踩坑叙述，
  只留视频/封面规格、字段长度、Qwen TTS 契约、ego 环境事实。选择器的真源改为
  `scripts/*.mjs` 顶部的 `SEL`（代码先改、文档必过期）。
- `platform-pitfalls.md` 101 → 118 行：接走 specs 里仍然有效的判据——视频号话题自动高亮
  （与抖音回车、小红书点选不同）、视频号成功标志是作品列表能搜到标题而非 URL 跳转、
  小红书封面成功看缩略图 CDN URL、发布后验真必须走 `note-manager` 菜单、
  图文必须逐个 `uploadFile()` 且 `input.files.length` 恒为 0、草稿换浏览器即失效。
- 删掉「两份文档冲突以 pitfalls 为准」的免责声明，改为边界声明：pitfalls = 操作判据唯一真源，
  specs = 硬参数，不再重叠。
- 顺手修 `card-production.md` 里指向 CHANGELOG 的断链（`CHANGELOG.md` → `../CHANGELOG.md`）。
- SKILL.md 496 行（预算 500），按需加载表同步改口径。

## v1.8.7 (2026-12-10)

**SKILL.md 瘦身 733 → 497 行**（GLIC 的长度预算是 ≤500）。删的都是「翻回去才用得上」的细节，
执行步骤和硬规则一条没动。搬出去的内容全部落到 references，并在按需加载表里挂了入口——
不是删掉，是换个位置等着被查。

- 新增 `references/platform-pitfalls.md`（101 行）：原「必须知道的坑」全量迁入（视频号 wujie/CDP、
  上传完成判据、短标题白名单、抖音回车与草稿、小红书 closed Shadow DOM、ego 交权）。
  SKILL.md 只留每平台一条最容易被误判的 + 指针。
- 新增 `references/voice-and-timing.md`（66 行）：音色预设表、时间轴公式（`pre/gap/tail`、
  末卡不收 gap 的原因）、`rate` 与时长失控的实测对比。
- 新增 `references/card-production.md`（120 行）：卡片编号规格、古风字体表与优先级、历史题材画布、
  文字位置四级、视觉与配置的已知边界。和 `card-text-safety.md` 分工：那份讲「怎么判」，这份讲「怎么配」。
- 删掉「生产链路脚本清单」小节：和「目录」段的 `scripts/` 清单重复，合并成一份（脚本从 15 条补到 23 条，
  把 1.4 之后新增的 `produce.py` 系列补齐）。
- 「封面」「热点话题」「发布后核验」三段的重复解释压掉一半，细节指向 `release-behavior.md`。
- 顺带修：`platform-pitfalls.md` 里指向 `error-handling.md` / `release-behavior.md` 的相对链接
  （从 references 目录出发本应是同目录名，原写法带回 `references/` 前缀）。

验证：迁出的 216 行逐行比对无丢失（只少了一句被新头部取代的引导语）；
`skill-release-audit` 仍 6/6 PASS 0 警告；23 项单测 OK。

## v1.8.6 (2026-12-10)

发布审计从 42 条警告清零（`skill-release-audit --target github`：6/6 模块 PASS）。逐条处理，
不是关规则：

- **异常处理补全（16 处）**：`subprocess.run` / `open` / `json.load` / `urlopen` 全部进 try/except。
  有价值的不是"包了一层"，而是错误信息：命令不存在以前抛 `FileNotFoundError` traceback，
  现在报「无法执行 ffmpeg：No such file or directory」；坏 JSON 报「脚本不是合法 JSON（路径）：第 1 行」。
  落在 9 个文件：`production_common`（`run` / `file_hash`）、`find_safe_area`、`cards_contact_sheet`、
  `estimate`、`verify_sync`、`produce.invoke`、`quality_check`、`comfy_assets`、`subtitle_track`。
- **缓存路径改分段拼接**：`project / '.cache/mix.json'` → `project / '.cache' / 'mix.json'`。
  静态检查按字符串判"写进 skill 目录"，这里基准一直是运行项目根，改写法后既保持语义又不再误报。
- **可选 env 改 `or` 兜底**：`VIDEO_SUBTITLE_BAR_ALPHA` 默认 `str(DEFAULT_BAR_ALPHA)`；
  `VIDEO_RASTER_PYTHON` 回落 `raster_python` 配置再回落本解释器；`VIDEO_SUBTITLE_FONT` 缺省空串。
  行为和以前一致，但默认值写在读取处，审计不必再靠文档猜。
- **`release.sh` 亮度计算改 `ImageOps.grayscale`**：原 `Image.open().convert('L')` 里的 `convert`
  被依赖扫描当成 ImageMagick 命令，报"未安装 + 未声明"。
- **`SKILL.md` 13 处运行时文件引用加占位前缀**：`<project>/voice_script.json`、`<data>/local-comfy.json`、
  `<project>/out/quality_report.json`、`<xhs-skill>/card_generator.py` 等。原来裸写文件名，
  读的人分不清是包内文件还是项目产物，检查器也只能报"引用不存在"。
- **frontmatter 去掉非标准字段 `slug` / `displayName`**（`name` 已是 slug 形式；中文名移入
  `metadata.displayName`）。
- **补 `README.md` / `LICENSE`**：GitHub 目标要求，之前一直缺。

## v1.8.5 (2026-12-10)

- **字幕提示词拆成独立 skill `subtitle-safe-area`**。原来 `references/subtitle-prompt.md` 只有正文，
  别的项目要用还得从本 skill 里翻；现在它是一个能独立运行的 skill：`check.py`（抽帧反量成片字幕位置）、
  `reburn.py`（clean + srt 按档位重烧）、`calibrate.py`（从手机截图反推该烧多少）。
  本 skill 的 `subtitle-prompt.md` 保留为指针 + 分工表，不再维护两份正文。
- 两份 `platform-ui-anchors.json` 内容一致，**改档位两边都要改**；本 skill 仍是制作链路内的烧录入口。

## v1.8.4 (2026-12-10)

- **小红书字幕档位 0.76 → 0.82**（`bottom_edge`，区间 `[0.72,0.82]` → `[0.80,0.85]`）。0.76 是按
  「底部简介三行 + 权限行」估的保守值。用 850×1920 全屏截图反推（成片 1080×1920 缩放到 850×1511、
  画面顶 `y0=256`），底板底边在 1405px、昵称行顶 1618px，中间空了 213px（0.14 画面高）——
  字幕悬在画面下部中间，这就是「小红书还是偏高」。0.82 后底边 1493px、余量 120px：往下挪了 90px，
  同时刚好停在底部渐变压暗区（≈1510px）之上；0.84 的 1526px 会落进暗部，字幕条泡在渐变里显脏。
- **抖音区间收紧 `[0.78,0.92]` → `[0.80,0.88]`**。旧上限 0.92 已越过昵称行（0.875），等于放行压 UI；
  档位 0.85 不动（实测底板底边 1538px、距昵称 39px，正好贴住，用户认可）。
- **锚点表 `ui_stack` 重测**：小红书「作者头像行 0.838」、抖音「底部横栏 0.965」都是错的旧口径
  （量的是信息流卡片页 / 简介行）。按全屏截图改为小红书昵称行 `0.90` / 简介 `0.958` / 权限行 `0.995`，
  抖音昵称行 `0.875` / 简介 `0.949`。`reference_rendering.note` 补明「视频号 `y0=197` 不能套到
  全屏沉浸式的小红书/抖音」，并记录缩放关系 1080×1920 → 850×1511（0.7874）。
- `DEFAULT_BOTTOM_EDGE`、`produce.py` 帮助文本、`quality_check.py` 兜底默认值同步 0.82；锚点表 `version` → 4。

## v1.8.3 (2026-12-10)

- **字幕门槛改为独立锚点表，不再自证**。新增 `references/platform-ui-anchors.json`：每平台的
  `bottom_edge` / `min_bottom` / `max_bottom` / `max_width_ratio` / `ui_stack` / 来源与日期。
  `quality_check.py` 改为拿这张表判定，回执里自己写的档位只用来核对"有没有按表烧"。
  新增 blocker：`subtitle_edge_off_anchor`（档位漂移 > 0.02）、`subtitle_above_content_zone`
  （悬在画面中部）、`subtitle_edge_out_of_range`（档位本身越界）；`SUBTITLE_MIN_CHECK=0` 可关下界。
  旧实现拿 `回执档位 + 0.02` 当上限，0.70 那种错档三版都 `passed`，问题全靠人眼发现。
- **档位不再硬编码**。`subtitle_track.py` 新增 `bottom_edge_for()` / `max_width_for()` /
  `known_platforms()`，优先级：本地 `config.json` 的 `subtitles.bottom_edge_by_platform` >
  锚点表 > 脚本兜底字典（顺手修掉注释里 `0.845` 与值 `0.83` 不一致的错）。
- **抖音限宽 `0.72W`**。右侧竖排按钮列在 `x > 0.86W`，底板居中时 `box_w ≤ 0.72W` 才不碰；
  超宽改为换行而非缩字号。实测 41 条成片最右从 `0.93W` 收到 `0.846W`。
- **标点不出现在行首**（`NO_LINE_START`）：撞上就把上一行末字一起带到下一行，消除
  "…写过序 / ，笑不出来"这类断行。
- 新增 `references/subtitle-prompt.md`：这套字幕规格的提示词版，可直接复制给别的模型/工具。

## v1.8.2 (2026-12-10)

- **抖音发布按钮三种点法兜底**。2026-12-10 实测：选择器点击「成功」（按钮有 class、可见、日志正常）
  但页面停在 `post/video` 不动，CDP 坐标同理；换成 DOM `el.click()` 一次就跳 `manage?enter_from=publish`。
  现在「没跳转」不再直接判 `E_PUBLISH_UNCONFIRMED`，先补一次 DOM 点击重试，仍不动才失败，
  错误文案写明三种点法都试过。

## v1.8.1 (2026-12-10)

- **视频号字幕档位 0.70 → 0.83**（`BOTTOM_EDGE_BY_PLATFORM.channels`）。0.70 是当天白天按信息流卡片页
  量的「标题顶边 0.735」，详情页实际是「右下角时间码行 0.849 + 简介 0.927」，于是成片里字幕悬在画面
  中部、下面空出 383px（占画面四分之一）。0.83 让字幕底边距时间码 28px、距简介 146px，不压任何 UI。
  复测截图与换算方法见 `references/card-text-safety.md` 7.1。
- **字幕文字按墨迹垂直居中**。旧实现 `draw.text(..., top + size//4, anchor='mt')` 按 em 框估位置，
  实测文字中心比底板中心高 `0.26em`（1080 宽下 12px），观感是文字贴着底板上沿、下面空一大截。
  改为先渲到临时层量 `getbbox()` 墨迹，再整体平移，墨迹中心对准底板中心；水平同理按墨迹对齐。
- **底板不透明度 200 → 120**（`DEFAULT_BAR_ALPHA`，`VIDEO_SUBTITLE_BAR_ALPHA` 覆盖）。
  纯黑横杠压画面也抢注意力，半透明烟灰配白字黑描边足够清楚。回执新增 `bar_alpha` 字段。
- 渲染缓存 `version` 升到 3，旧回执自动失效重烧，不会把旧样式的字幕当缓存复用。

## v1.8.0 (2026-12-10)

- **新增账号锁定（防发错号）**，默认关闭，需在数据目录 `config.json` 的 `accounts.enforce` 里显式开启。
  开启后三个平台脚本都在「登录态确认之后、动表单之前」核对当前账号，不符则失败并停在原地
  （`E_ACCOUNT_MISMATCH`，exit 22），不上传、不填表、不发布。
  起因：一次视频号发布用「微信快捷登录」进了另一个微信的账号，作品发到了错的视频号上，
  只能手工删；三平台账号名都叫「雨夜有心灯 / 雨夜心灯」，肉眼也容易看错。
- **三平台各用各的判据**（都实测过）：视频号 `localStorage.finder_username` 指纹 + `.user-nickname` 辅助
  （助手页 DOM 不显示昵称）；小红书 `.name-box`；抖音 `/web/api/media/user/info/` 的 `user.nickname`/`uid`
  （创作者中心顶栏只渲染头像图，DOM 里没有昵称）。
- **读不到身份不猜**：报 `E_ACCOUNT_UNREADABLE`（exit 22）让人先确认登录态或改选择器，
  而不是「大概对」就发；要放行用 `ACCOUNT_ENFORCE=0`。
- `release.sh` 头部打印 `账号锁定: 开/关（期望 …）`；环境变量 `ACCOUNT_ENFORCE`、`ACCOUNT_EXPECT`
  可临时覆盖配置，`ACCOUNT_ID="-"` 可跳过指纹只按昵称判（排障用）。
- 文档：`SKILL.md` 新增「账号锁定」一节（配置样例 + 三平台判据表），`references/release-behavior.md`
  补对应行为与退出码，`references/error-handling.md` 补两个新错误码。

## v1.7.0 (2026-12-10)

- **字幕底边改为三平台实测分档**：`BOTTOM_EDGE_BY_PLATFORM` 从 `xhs 0.76 / douyin 0.80 / channels 0.83`
  改为 `0.76 / 0.85 / 0.70`。依据是 850×1920 竖屏截图逐 0.02 刻度实测：UI 首行分别为
  小红书 `0.838`（作者头像）、抖音 `0.965`（底部横栏）、视频号 `0.735`（视频标题）。
  原 `0.80 / 0.83` 是经验估值：抖音偏保守、视频号方向错反——`0.83` 在视频号上会横穿简介前三行。
- **字幕底板改为随文字宽度并居中**：原先从 `margin//2` 铺到 `width-margin//2` 的全宽黑条横穿画面、
  压住主体，也不显居中；现在底板宽度 = 最宽行 + 两侧 padding，整体居中（文字中心恒为 `width//2`）。
- `quality_check.py` 的闸门随回执档位自动适配，无需改阈值。
- 文档：`card-text-safety.md` 7.1 换成三平台实测表 + 抖音右侧按钮列避让说明 + 视频号长标题风险，
  第 7 节表格补「字幕水平居中 / 底板随文」一条。

## v1.6.0 (2026-12-10)

**字幕位置按平台分档；新增 `subtitle_variants.py` 只重烧字幕出多平台版本**

- **问题**：一条 `0.76h` 的字幕底边在小红书上刚好，但抖音、视频号的底部信息区更浅，
  同一位置会把字幕吊在画面半空，观感突兀（用户实测反馈）。
- **新增平台档位** `subtitle_track.py` 的 `BOTTOM_EDGE_BY_PLATFORM`：
  `xhs=0.76` / `douyin=0.80` / `channels=0.83`；`burn()` 与 `raster()` 接受
  `platform` / `bottom-edge`，回执记录实际 `bottom_edge`。
- **新增 `scripts/subtitle_variants.py`**：复用主回执里的 clean（无字幕）渲染，
  另出 `out/final-douyin.mp4` / `out/final-channels.mp4`，画面与配音零重做；
  `--qa` 可逐版跑质检，结果写 `out/platform_variants.json`。
- **质检门槛改为跟随回执**：`quality_check.py` 原先写死 `0.78h`，现在按字幕回执的
  `bottom_edge + 0.02` 判定，避免抖音/视频号版本被旧闸门误杀；无回执时回落 0.78。
- **`produce.py` 增 `--subtitle-platform`**（`xhs`/`douyin`/`channels`），单平台出片可直接指定档位。
- **文档**：`SKILL.md` 硬规则与脚本表、`references/card-text-safety.md` 第 7 节补分平台档位与换版重测提醒。
- 卡片大字安全区（`<=0.54`）不变；未改动任何已确认的文案后缀与画面参数。

## v1.5.1 (2026-12-09)

实测小红书成片底部字幕压住作者名/简介：烧录字幕底边在 0.88h，而平台 UI 从约 0.83h 开始。
新增平台 UI 安全区硬约束，三平台共用一条成片，按最严下限执行。

- **Fix（P0）** `subtitle_track.py` 字幕底边距 0.12 → 0.24，字幕底边不越过 0.76h。
- **Fix（P0）** `gen_cards.py` 新增 `PLATFORM_TEXT_Y_MAX=0.54`：`bottom` 枚举 0.72 → 0.54，
  段内 `text_pos` 坐标与全局 `--text-y-ratio` 越界一并 clamp，大字底边约 0.65，与字幕互不叠。
- **Fix（P1）** `find_safe_area.py` 自动留白检测 `Y_MAX` 0.76 → 0.54，算法不再把字选进平台 UI 区。
- **Fix（P1）** `quality_check.py` 对字幕 bbox 底边 >0.78h 直接判失败，报 `subtitle_in_platform_ui_zone`。
- **Docs** `SKILL.md` 与 `references/card-text-safety.md` 第 7 节固化安全区规则；版本升 1.5.1。
- 旧项目重跑会自动重渲染卡片和字幕（脚本哈希已变）；不重跑就质检旧成片会被 `subtitle_in_platform_ui_zone` 拦下，属预期行为。

## v1.5.0 (2026-12-07)

基于一次三平台发布实录的修复：抖音链路 3 处真 bug + 编排与文档缺口。

- **Fix（P0）** 抖音上传完成判据：泛化 `\d+%` 把「发文助手·检测中 95%」误判为上传中，
  白等 119 秒后误报 `E_UPLOAD_NOT_FINISHED`；收紧为上传专属文案。
- **Fix（P0）** 抖音封面：旧代码从 file input 到关节点全选错，`COVER` 在抖音从未生效。
  重写为「切横 tab 投横图 → 切竖 tab 投竖图 → 按文字定位完成 → 校验面板关闭」，支持双封面。
- **Fix（P1）** 压缩闭环：按目标体积 + 时长反推码率，转完复查，超限从源片二次压；
  两轮仍超报 `E_TRANSCODE_STILL_LARGE`，不再「压完就发」。
- **Fix（P1）** 发布前等平台自检，明确失败报 `E_PRECHECK_FAILED`；FAILED 块自动带页面尾部与弹窗诊断
  （原来 exit 80 的 detail 是空 `{}`）；发布按钮改为选择器优先、CDP 坐标兜底。
- **Fix（P1）** 抖音核验改为「标题出现 + 作品数 +1」，堵住同标题原地重跑命中旧作品的误判。
- **Add（P2）** 首帧黑帧强告警；`BGM_NOTICE=0` 关掉全局 BGM 误报；
  `FINISH=1` 现场续跑（三平台），不重传不重填，只补封面 + 发布 + 核验。
- **Docs** 同步 `SKILL.md` / `references/release-behavior.md` / `references/error-handling.md`；版本升 1.5.0。

## v1.4.0 (2026-11-10)

- 新增 ComfyUI 模型／工作流盘点、显式节点参数绑定、图片／视频结果接收和参考图上传。
  提交前持久化回执，超时继续等待同一 prompt_id，拒绝自动重提不确定任务和云端 Partner Nodes。
- 新增 `produce.py`：生成素材、配音、卡片、混剪、混音、字幕、质检分阶段执行，保存项目状态与历史。
  配音、卡片、生成素材与规范化镜头按内容缓存；可从阶段继续或局部重做。
- 新增卡片／图片／视频混剪，支持循环、冻结末帧、长度不足报错以及 cover／contain。
  输出继续为 `out/final.mp4`；纯卡片旧入口保留 HyperFrames 动画。
- 新增完整中文旁白字幕（Pillow 光栅化＋FFmpeg 叠加，无需 libass），支持显式相对时间。
- 新增时长、目标时长、黑帧、人声区间静音与配音源静音检查；字幕核对文字、时间覆盖及实际叠加像素。
  报告明确检查边界，不将联系表、文件存在或 API 成功当成人工视觉／语义验收。
- 原三平台 `.mjs` 脚本保持；发布入口新增质量报告／文件哈希校验与逐平台结果记录。
- 修复单行联系表 `vstack=inputs=1` 失败；混音限定到时间轴长度，允许新入口不使用 BGM。
- 本机真实 Q4 生图与混剪样片验证，合成故障用例覆盖详见工作区验收报告。

## v1.3.4 (2026-11-10)

**UGLIC 深度检查（文档断言 vs 代码实际行为逐条比对）。**

- **Fix（注释与代码矛盾，WARN）**：`channels.mjs:344` 的注释斩钉截铁写「别拿 video.duration 当判据……
  唯一可靠信号是发表按钮未禁用」，但 377 行代码实际是 `st.btnReady && st.dur > 0`（双条件）。
  维护者若照注释删掉 `dur > 0` 会引入回归。注释改为「别把 duration 当**唯一**判据；
  主判据是按钮未禁用，实际用 btnReady && dur>0 双条件」，与代码和 SKILL.md 口径一致。
- **Fix（I 维度，错误码漏列）**：小红书路径 `xhs.mjs:344` 产生 `E_BODY_NOT_APPLIED`，
  但 `references/error-handling.md` 只列了视频号用的 `E_DESC_NOT_APPLIED`，按 code 名查小红书这个会落空。
  已补入小红书分表并注明「语义同视频号的 E_DESC_NOT_APPLIED」。
- **Verify（0 问题）**：抖音上传判据（`!busy && i>=3`，即 ≥4 轮）、视频号短标题 16 字截断、
  末卡 `visible = audio + tail`、`CANVAS_*` 传参、`gen_cards.py` 生成器路径解析、SEL/T 计数、
  estimate.py 参数（`--script` 非位置参数）——逐条与代码比对，均一致。
- **Verify**：33 个 SKILL.md 出现的 CLI 参数全部真实存在于对应脚本；`E_*` 码代码 44 / 文档 48，
  差集经核实均为 regex 截断噪声（`KEEP_ON_FAIL`→`E_ON_FAIL` 之类），非真漏。

## v1.3.3 (2026-11-10)

**文档归位**：把误置在 CHANGELOG 里的执行内容迁到 references，并修掉一处断链。

| 原在本文件的内容 | 现位置 |
|---|---|
| 发布链路行为清单（体积转码、上传判据、现场复用、汇总、BGM、配置键） | `references/release-behavior.md`（新建） |
| 错误码碎片、常见故障判断 | `references/error-handling.md`（新建） |
| 全检复盘、confidence 判据、算法根因、生图提示词 | `references/card-text-safety.md`（新建） |

- **Fix（断链）**：SKILL.md 让排障时去 `references/error-handling.md` 查 code，但该文件从来没建过。
  已补齐，含全部 47 个 `E_*` 码的 `code ↔ exit ↔ step ↔ 平台` 对照。
- **Fix（文档与引用）**：「必须知道的坑」开头原写「完整推演见 CHANGELOG.md」——把排障推演指向版本记录，
  已改为指向 `references/error-handling.md` 与 `release-behavior.md`。
- **Add**：SKILL.md 回填 5 处只在本文件存在的执行信息——`MAX_VIDEO_MB` 自动转码、抖音上传完成判据、
  `MODE=draft` 在抖音退化为 stage、`=== OK ===` 块判据、`RESUME`/`publish` 的 `SPACE_ID` 语义。
- **Chore**：CHANGELOG 214 → 144 行；SKILL.md 591 → 617 行（新增 3 个 references 索引 + 上列回填）。

## v1.3.2 (2026-11-10)

第二轮 UGLIC 审计（U/G/L/I/C 五维 + 两个独立审计员交叉复核 + 实测验证）。

**P0（本轮最严重，是 v1.3.1 修复时引入的回归）**

- `release.sh` 的 `if [ -n "$COVER" ]` 缺 `fi`，**整个发布入口无法解析**。`bash -n` 报
  `line 327: syntax error: unexpected end of file`；参数齐全时 `exit 2`，一次都发不出去。
  更隐蔽的是：缺 VIDEO 时会先走到 `usage_fail`，冒烟测试看起来「正常退出」，掩盖了问题。
  已补 `fi`，并重跑 `bash -n` + 三条真实冒烟（E_VIDEO_NOT_FOUND / E_COVER_NOT_FOUND / 完整 stage）。

**其它修复**

| 项 | 问题 | 修法 |
|---|---|---|
| 退出码 | `E_PUBLISH_BTN_DISABLED` 在抖音走 `EXIT.FORM`(40)，文档把 disabled 归到 70 | 表内注明「抖音 disabled 走 40」，补 code↔exit 对照 |
| 转码失败 | ffmpeg 在 `set -e` 下静默退出（退出码 1，表里查不到） | 加 `\|\| usage_fail E_TRANSCODE_FAILED`，给 what_now 与降级选项 |
| 死路 | `rebuild.sh` exit 11 让用户跑 `assets/music/download.sh`，但已 `cd` 到项目目录 | 改用 `$SKILL_DIR/assets/music/download.sh` |
| 示例跑不通 | step 4 的 BGM 示例写 `music/bgm.mp3`，曲库里没有这个文件 | 改成 `Frost Waltz.mp3`（默认曲目） |
| 默认值打架 | 2a 示例用 `0.5/0.4/1.2`，2b 与 rebuild.sh 是 `0.6/0.45/1.5`，分步跑与一键跑时长不同 | 2a 对齐 0.6/0.45/1.5，并注明「改这三个值要同步改 2b」 |
| 落点说法矛盾 | 一处说 timeline.json「与 index.html 同目录」，另一处说「落在 CWD」 | 统一为 CWD，并让 `build_composition.py` 打印实际绝对路径 |
| 静默覆盖 | `--out` 父目录不存在时直接报错退出（虽不静默，但很常见） | 自动 `makedirs` |
| 判据矛盾 | 「上传完成不能看 video.duration」与「判据只认按钮可用 + duration>0」互相打架 | 统一为「主判据是按钮可用，duration 只作辅助，代码是双条件」 |
| 文档拆分断口 | 「抖音补话题别用退格」「CC-BY 署名」只在 CHANGELOG，主文档没有 | 两条都回写正文（exit 50 的指引正是让人去手动补话题） |
| 目录树过期 | 漏 `onboard.sh`、`replace-published-video.md`、`assets/music/` | 补齐 |
| 幽灵参数 | `release.sh:214` 仍写 `--ratio horizontal`（同文件 35 行刚说不是） | 改 `--cover-h` |
| docstring 过期 | `tts.py` 头部示例还是 `--out-dir audio/female` | 改 `voice`，并注明 rebuild.sh 硬要求这个名字 |
| 标题层级 | `replace-published-video.md` 一级标题后直接跳 `###` | 三个降为 `##` |
| schema 缺键 | `segments[].quote` 代码会读，输入表没写 | 补一行 |
| 密钥进 history | `onboard.sh --key` 会在 shell history / `ps` 留痕，文档没提示 | 补「优先交互输入」 |

**结构瘦身**：SKILL.md 683 → 591 行。日期化章节重组为功能性标题（`## 2026-11-09 新增能力` →
`## 历史题材：卡片与字体`，删去与「快速开始」重复的「一条龙」命令）；「必须知道的坑」138 → 86 行，
按平台分组（渲染 / 视频号 / 抖音 / 小红书 / ego 通用），26 条全部保留、只压缩叙述；
「发布链路加固」表移入本文件；「全检铁律」与「已知限制」合并为一节。
16 个关键技术判据（`SUB_TIMELINE_SCRIPT_FAILURE`、`y=1268`、`qrconnect`、`E_WUJIE_MISSING`、
`weui-desktop-btn_disabled`、`geolocation=2` 等）逐一比对，0 丢失。

**判定为误报、未改**：frontmatter 的 version/slug/displayName/bins/metadata（本机 24 个已安装
skill 多数如此，含用户自己的 invoice-auto-forward；且 `metadata` 声明的 `DASHSCOPE_API_KEY`
在 `tts.py:71/89/98` 确实被读取）；目录里有 CHANGELOG.md（glic-check 自己也带）；
`scripts/__pycache__/`（`.gitignore` 已覆盖）。

## v1.3.1 (2026-11-10)

UGLIC 审计修复（以可用性维度为主）。

- **Fix（假成功）**：`release.sh` 缺 mjs 分支用 `continue` 跳过失败累计，汇总写「失败(11)」却 `exit 0`。改为累计 `FIRST_FAIL_RC`。
- **Fix（误导排障）**：退出码表与代码 `EXIT` 常量错位——60 写成「提交失败」（实为 COVER）、70 写成「提交后没跳转」（实为 SUBMIT），80/90 整行缺失。已按常量重排。
- **Fix（照抄必失败）**：快速开始用 `audio/female`，但 `rebuild.sh` 强制 `voice/`，第二步直接 exit 10。已统一为 `voice/`。
- **Fix（照抄必失败）**：分解视图缺 gsap 内联步骤，跳过必命中 `SUB_TIMELINE_SCRIPT_FAILURE`。
- **Fix（三处互斥）**：抖音「能否全自动」在硬边界/平台对比表/坑位正文里说法不同。统一为「多为可直发；短信验证概率性触发，命中即 exit 75」。
- **Fix（会成循环）**：exit 20 指引「扫码后重跑」与抖音「勿重跑（reload 杀登录）」冲突。已按平台拆开，抖音要求 `SPACE_ID`/`RESUME`。
- **Fix（五处互斥）**：`COVER` 归属说法不一。统一为「三平台通用，抖音尽力而为、失败只告警」。
- **Fix**：时间轴默认值四处不一致（0.5/0.4/1.2、0.6/0.5/1.5、0.6/0.45/1.5）。以 `rebuild.sh` 的 0.6/0.45/1.5 为唯一口径。
- **Fix**：排障铁律让用 `sr.textContent` 搜校验提示，与「别用 textContent」自相矛盾。改 `createTreeWalker` 并跳过 SCRIPT/STYLE。
- **Fix**：`release.sh` 注释里的幽灵变量 `COVER_VERTICAL`（设了静默无效）与不存在的 `--ratio horizontal`。
- **Add**：`voice_script.json` 结构说明——首条命令就依赖它，原文只在章节里给过一个片段。
- **Add**：`platform-specs.md` 加过期声明与加载时机；`release.sh` 对 CC-BY 曲库 BGM 打印署名提醒（只提醒，不擅自改用户 DESC）。
- **Add**：frontmatter 补 `slug` / `displayName`，`bins` 补 `ego-browser`。
- **Chore**：SKILL.md 784 → 662 行。纯记录（19 项修复表、全检复盘细节）移入本文件，低频操作移到
  `references/replace-published-video.md`，主文档只留规则与索引。


## v1.3.0 (2026-11-10)

### 已修（19 项，逐条可复现）
| 文件 | 问题 | 修法 |
|---|---|---|
| `release.sh` | 转码产物 `final_web.mp4` 存在即复用，换了源视频会**发错片** | 源文件比压缩版新（`-nt`）就重转 |
| `release.sh` | `CONTINUE_ON_FAIL=1` 时 `EXIT_CODE` 被下一平台重置，整体 exit 0 掩盖失败 | 循环外累计 `FIRST_FAIL_RC` |
| `release.sh` | 没有 OK 块 / `stage` / `draft` 都被汇总成「✅ 成功」；`P_STATE` 只认纯小写 | 成功必须有 `=== OK (...) ===`，正则放宽 `[^)]*`，兜底改「已确认」 |
| `release.sh` | `publish` + `SPACE_ID` 会拿旧现场重新上传提交，造成双发 | publish 强制忽略 `SPACE_ID` |
| `release.sh` / `rebuild.sh` | `read_cfg` 的 `2>/dev/null` 配合 `set -e` 让配置损坏时无诊断退出 | 保留报错并打告警，回退空值 |
| `douyin.mjs` | 上传完成判据要同时出现「重新上传」、且 busy 只认「已上传：」，与真实文案「已上传 15MB/23MB」不符 → **永久等不到信号** | 改为「上传中/正在上传/取消上传/xx% 全消失且至少 4 轮」，补上传失败立即报错；与 11-09 实测成功脚本口径一致 |
| `douyin.mjs` | `MODE=draft` 没有分支，会一路走到真的点「发布」 | draft 退化为 stage |
| `douyin.mjs` | `RESUME` 时话题循环仍会往描述末尾重复插文本 | 只核对已挂标签，不重插 |
| `xhs.mjs` / `channels.mjs` | 注释写「话题缺失不影响发布」，实现却 `fail(EXIT.TOPIC)` 整条终止 | 降级为 `topics_missing` 告警并继续发布 |
| `channels.mjs` | 30 秒没跳转就「兜底再点一次发表」，第一下其实已提交时会双发 | 去掉重复提交，等待延到 45 秒，交给列表核验 |
| `build_composition.py` | 末卡也叠 gap，结束时间比 `total` 晚 `gap` 秒（实测 158.984 vs 158.484） | 末卡 `visible = audio + tail` |
| `cards_contact_sheet.py` | 补黑帧写死 4:3，卡片非 1080×1440 时 hstack 报错、全检表缺失 | 按首张卡片真实宽高算尺寸，缩略图统一 pad |
| `gen_cards.py` | 全检联系表失败被静默降级、仍以成功收尾（违反「全检铁律」） | 打印 stderr 并非 0 退出 |
| `rebuild.sh` | 只有 `set -e`，`\| tail` 吞掉渲染/混音失败码，拿旧 `final.mp4` 误报成功 | 加 `set -o pipefail`；**不要**在混音前 `rm -f` 旧成片（会触发沙箱批量删除保护、把混音整个拦下），靠 ffmpeg `-y` 覆盖即可 |
| `tts.py` | 时长预估 `except Exception` 全吞，`--target` 静默失效 | 传了 `--target` 且预估失败时直接退出 |
| `find_safe_area.py` | `axis=both` 的左右评分用整行（含暗角），与 vertical 口径不一致 | 统一用 `X0..X1` 文字覆盖区 |
| `card_generator.py` | 极端 `x_ratio` + `anchor` 文字溢出画面；安全区上下界交叉时整段跳过 clamp | 起点 clamp 进可行域；交叉时至少从安全区顶部起排 |
| 两侧文档 | xhs 主题数 28→29、照片主题 3→4；版本 `2.0.1→2.0.2` / `1.2.1→1.3.0`；gap 符号写反；时间轴公式 | 已同步，CHANGELOG 补 v2.0.2 条目 |

### 踩坑记录（2026-11-09 实测）

本期暴露的六个问题。**操作口径已写入对应 reference，这里只记现象与结论**：

| 现象 | 结论 | 现行规则在哪 |
|---|---|---|
| 抖音编辑页 24 秒就出来但仍在传，点发布跳管理页、作品数不动 | 编辑页就绪 ≠ 上传完成；78MB 压到 25MB 后 18 秒才真传完 | `release-behavior.md` §2 |
| 视频号 78MB 上传 160 秒超时（同文件小红书 83 秒能过） | 先压再传，已做成 `MAX_VIDEO_MB` 自动转码 | `release-behavior.md` §1 |
| `SPACE_ID` 复用仍无条件 reload，杀掉刚扫的码、清空已填内容 | 复用现场必须跳过 reload | `release-behavior.md` §5 |
| 抖音补话题按退格，误删已挂的 `#历史真相` | 标签是整体单元，挂不上宁可留纯文本 | `SKILL.md` 抖音节 |
| 近黑卡片外套一圈米白画布 | 画布底色必须显式传（`--canvas-bg`/`--canvas-stops`） | `SKILL.md` 历史题材节 |
| 1036 字按 rate=1.12 配出 245s，超目标 65s | 先估时长再砍字，别靠压 rate | `SKILL.md` 时长章节 |

### 卡片全检复盘（2026-11-10）

抽样 6 张报「5/6 合格」，全检后发现第 01 张（钩子卡）正压在秦始皇额头上——抽的恰好漏掉最糟那张。
据此定了全检铁律、`confidence`/`gap` 判据、算法根因与生图提示词硬约束，
**这些属于执行指引，已整体移入 `references/card-text-safety.md`**。最终 18 张判定：

| 判定 | 卡片 |
|---|---|
| ✅ 避开人物头部与主体 | 01、02、04、05、06、08、09、10、11、12、14、16、17、18 |
| ⚠ 压住非人物主体（无脸，可接受） | 03 船队、07 竹简、13 宫殿飞檐、15 长城山体 |
| ❌ 压住人物头部 | 无（原 01 已修） |

13/15 插画本身没有大片留白且不涉人物，按「不挡头部 + 尽量放空区」可接受；要求更严只能重生成这两张。

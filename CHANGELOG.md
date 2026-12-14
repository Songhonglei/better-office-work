# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed — 三个内容工作流（2026-12-14）

- `mp-article-to-xhs`、`video-multi-release` 和 `zhihu-yanghao` 的入口改为按任务查阅，完整流程保留在各自的 `workflow-details.md`。安装时请复制整个 Skill 目录。
- 核对图文字体、视频重发与知乎任务空间的操作顺序。视频封面清单改为原子写入，详见 [v1.8.12](skills/video-multi-release/CHANGELOG.md)。

### Added — 文章写作技能（2026-12-08）

从 `Songhonglei/better-article-writing` 迁入历史故事写作、社会评论写作和公众号文章检查三个技能，并更新安装来源。

### Added — weibo-chaohua-signin v1.0.0（2026-11-28）

由独立 repo `Songhonglei/weibo-chaohua-signin` 迁入本仓库，原仓库已删除。

- 用 ego-browser 已登录微博的 profile 调用官方超话签到接口，幂等处理「今天已签到」，登录失效时退出码 2 并提示重新扫码。
- 新增连续签到天数统计：页面文案优先，页面缺失时按外置日志逐日回溯，下限用 `+` 标注；日志从 skill 目录迁到 `~/.skill-data/weibo-chaohua-signin/logs/`，更新重装不丢历史。
- 新增 `scripts/run-daily.sh` launchd 包装器：签到成功弹桌面通知，已签到静默。
- 安装来源改为从本仓库 `skills/weibo-chaohua-signin` 复制。

### Added — workbuddy-checkin-daemon（2026-11-25）

新增 skill：WorkBuddy「Buddy 加油站」每日签到 + 派猫猫旅行，v1.0.2。

- **零凭据方案**：不读取、不解密、不传输任何 token，改走客户端 wbipc 本地通道（HMAC 挑战-应答握手），由守护进程代为携带登录态发请求；因此兼容新版 `$wbEncrypted` 加密登录态，也天然适合分发给不同用户各自使用。
- **完整闭环**：查签到状态 → 未签则领取（接口幂等）→ 旅行 `arrived` 自动领积分 → `idle` 自动取 `travel/config` 选地点派遣 `{"location_id": N}`（v1.0.1 修复了空 body 一律 400 的问题）。
- **跨平台**：Windows 命名管道 / macOS / Linux Unix socket 同一份代码，纯 Python 标准库零依赖（3.8+），无需 pip。
- **文档对齐实现**：修正 `references/wbipc-protocol.md` 里 `travel/depart` body 写成 `{}` 的错误；地点 id 取消硬编码（实测已新增第 5 个地点），运行期从配置现取。
- **可分发**：新增三种安装路径与 `wbipc/endpoint.json` 环境自检；明确"每台机器各自运行、凭据不可共享"。

### Added — doubao-newmedia-writing（2026-11-24）

新增 skill：中文新媒体写作，覆盖小红书图文笔记、微信公众号文章、3 分钟以内短视频分镜脚本，以及上述类型的复合创作方案。

- **先定类型再动手**：明确命中创作类型后，创建输出目录与 Markdown 文件是第一执行动作，不做无文件的纯文本回复。
- **本地文件是唯一交付通道**：交付 Markdown 源文件 + HTML 排版页，写入当前工作区 `output/`，不污染工作区根目录。
- **按类型挂参考**：`references/` 下分包存放公众号写作风格（叙事非虚构 / 新闻热点 / 专业解读 / 认知观点 / 情感治愈）、小红书提案、短视频分镜与配图规范。

### Fixed — oss-pages-sync v2.0.1（2026-11-10，UGLIC 复核后修复）

- `--json` 失败时 stdout 恒为一个 JSON 对象（`ok=false` + `error` + `log`），不再只剩退出码与空输出；所有提示性文字改走 stderr，`die()` 与 `ci_sync.py` 退出码非 0 两条失败路径都覆盖。
- `ci run` 记录触发前最新 run id，只认新出现的 run 并等它的结论，避免 watch 到上一次的旧 run 把本次误判为成功（静默失败）。
- `ci status` 查询失败时打印 `gh` 报错原因，三项全失败才报红；`GITHUB_OUTPUT` 改成按 pid 隔离的 runtime 文件，并发实例不再互相覆盖。
- 文档与代码对齐：日志只在 `--json` 模式落盘、清单比对标题不再写死 L2、`sync.py` 旧注释更正为 oss2 正式上传路径；消除 `README.md` 反引号被审计器判断链。
- 检查与实测：完整 UGLIC 5 维复核（U/G/L/I/C）+ `skill-release-audit` 复跑，0 ERROR、5/6 模块 PASS，剩余 3 条 WARN 均为已复核的上层 `try/except` 误报；`--json` 成功/失败均可 `json.loads`，全量 L2 PASS、6 个首页 206、warnings 0。

### Changed — oss-pages-sync v2.0.0（2026-11-10，单一配置 + CI 全托管）

- 目标从「本机手动入口」升级为**单一控制面**：外置 `config.json` 收齐 OSS AK/SK、域名、bucket、endpoint、GitHub Pages/Vercel 源站清单、验真层级、CI 目标 repo 与 cron；Skill 包 `scripts/` 成为唯一代码真源。本地与 CI 共用同一份脚本、同一份由 config 渲染的 `sites.conf`。
- 本地 `run.py` 新增 `--json`：输出纯 JSON（逐站镜像 URL、真实首页状态码、`changed/uploaded/crawl_errors/verify/warnings`），日志另写 `runtime/last-run.log`，不污染 stdout；`--apply` 才写入 OSS。
- 新增 `ci_manage.py` 与 `ci/*.tpl`，`run.py ci setup/update/status/run/enable/disable` 可把 3 个脚本 + `sites.conf` + 2 个 workflow 部署到**指定 repo**，`gh secret set` 经 stdin 写入 AK/SK；内容一致时不产生空提交。
- 验真加强：`ci setup` 回查远端 commit 与 7 个文件字节内容；`ci run` 解析远端 run 的 `conclusion` 与步骤结论，不以 CLI 退出码判成败；workflow 注入 `OSS_TARGET_DOMAIN/OSS_BUCKET/OSS_ENDPOINT`，脚本默认值全面占位化。
- 安全：含 AK/SK 的配置放 skill 目录外、`chmod 600`、绝不入库；自动收紧过宽权限；模板与包内文件零密钥、零个人 bucket 名。
- 实测：本地 dry-run 与 `--apply` 均 `exit 0`，132 文件 / 130 引用全 200 / 6 个线上首页 206；`ci setup` 部署 8 个文件后远端逐字节一致，CI run `42818794334` success（`Sync to OSS` + `Verify (L2)` 均 success，业务日志连真实 bucket、占位值 0 命中）；`ci update` 幂等无空提交。
- 本次仅同步 GitHub，不发布到 skillhub.cn 或 clawhub.ai。

### Added — oss-pages-sync v1.0.0（2026-11-10）

- 新增静态站镜像 Skill：抓取 GitHub Pages / Vercel 成品 → 改写绝对链接 → 按 MD5/ETag 增量上传到阿里云 OSS 子目录 → 自动验真漏文件；对应已备案域名的国内直连场景，不依赖 CDN。
- 统一入口 `run.py` 支持 `--domain` / `--level 1|2|3` / `--site` / `--depth` / `--apply`，默认 dry-run，跑完逐个 GET 线上首页打印真实状态码；L3 用无头 Chrome 录同源 404 并比对源站/镜像 DOM。
- 配置与依赖外置（`~/.workbuddy/oss-pages-sync/`），凭据只读环境变量或 `~/.ossutilconfig`；归档版把 bucket 名与默认域名占位化，不含个人资源标识与密钥。
- 通过 `glic-check` 与 `skill-release-audit` 检查，非误报项已修复；定时任务真源仍在私有仓库 `Songhonglei/evan-file-syn`，本仓库只归档 Skill 本体。
- 本次仅同步 GitHub，不发布到 skillhub.cn 或 clawhub.ai。

### Fixed — xhs-image-note-release v2.0.1（2026-11-09，图片上传判定误报）

- 图文上传连续三次误报 `E_IMAGE_UPLOAD_TIMEOUT`（明细 `cdnImages:6 / editCount:"" / expected:8`），而页面上 8 张图早已全部上传成功。
- 根因一：`editCount` 按行解析「图片编辑」再 `split('/')[0]`，但小红书把标签与数字渲染成两行，取值恒为空串，`parseInt("") = NaN`，主判据从 v2.0.0 起即未生效。
- 根因二：兜底的 CDN 计数扫全页 `img[src*=xhscdn.com]`，把用户头像与 UI 图计入，数字不可信（8 张数到 6，3 张数到 2）。
- 改为三信号任一命中即通过：跨行正则解析 `N/18`、结构判据数「编辑」入口、CDN 计数排除 `avatar`；失败块回显三个数值，便于区分「真没传上」与「判定过时」。
- 实测（stage 模式，3 张图，不发布）：`{"done":true,"editCount":"3/18","editEntries":3,"cdnImages":2}`，`exit 0`，整轮 43s（修复前同一步 2m41s 后失败）。

### Added — local-music-creation（2026-11-03）

- 同步已验证的 Apple Silicon YuE2 MLX 本地音乐 Skill，支持歌词生成、ABC plan/render、精度切换、回放、批量、转写、cover 和 RealAudio 对照。
- 提供可迁移 JSON 配置、冻结核心依赖、固定模型版本及哈希清单；模型、虚拟环境和本机设置不入库。
- 保留历史验收范围及未验证项，区分技术校验与主观音质；现有部署更新仍需用户明确确认。
- 本次仅同步 GitHub，不发布到 skillhub.cn 或 clawhub.ai，不新增跨平台发布流程。

### Fixed — sms-agent-mail v1.5.3（2026-11-02，webmail 接入完整校验门）

- webmail 源此前只能做「行作用域部分校验」，发件人与收件人取不到，回执标注 `sender_unverified` / `recipient_unverified`。复查发现详情头 `.botmail-mail-reader-body-basic` 的 `basic-item` 里同时有发件人、收件人与时间，于是改为归一化成完整消息并交给 `check_message.py`。
- webmail 与 IMAP 现在走同一个校验门，`code_source` 只剩 `verified` 与 `regex_unverified`；后者仅在未配 `row_selector` 时出现。
- 头字段解析失败返回 `header_incomplete` 继续轮询，不退化为只看正文的部分校验。
- 实测真实运行阻断理由：`created_at_outside_window`、`login_purpose_not_confirmed`、`service_target_mismatch`；同一次运行中 `sender_trusted` 与 `recipient_matched` 通过，证明这两个字段确实取到并参与判定。
- 新增配置 `webmail.header_selector`（默认 `.botmail-mail-reader-body-basic`）。

### Changed — sms-agent-mail v1.5.2（2026-11-02，webmail 接入真实 DOM）

- webmail 源接入 agent.qq.com 实测选择器：行 `.botmail-mail-list-item`、主题 `.mail-item-subject`、正文 `.botmail-mail-reader-body-content`；只在前 5 行中挑主题路由匹配的一条，不再扫全页文本（此前会把页面文案里的「验证码」当候选）。
- 新增行作用域确定性校验：主题路由、正文路由、品牌标签、非登录用途词、单码唯一、正文原始时间落在窗口内且未过期；通过后记 `code_source: webmail_dom_checked`。
- 该路径必然标注 `sender_unverified` / `recipient_unverified`——列表行不含发件人地址，详情无法把 from/to 与侧栏账号信息可靠隔离。**要完整校验请用 IMAP 源**，不要用 webmail 路径做无人值守登录。
- 实测两条失败路径均 fail closed：路由不符 → `subject_route_mismatch`；品牌不符（抖音 vs 今日头条）→ `body_service_missing`。
- 新增配置 `webmail.subject_selector` / `webmail.body_selector` / `body_offset_hours`。

### Fixed — sms-agent-mail v1.5.1（2026-11-02，Codex review 修复）

- **校验门**（P1）：host bridge 的每条候选消息先交给 `check_message.py`，参数为本次 `--after/--before`、`--service`、`--route`、`--purpose login`；只有 `verdict=pass` 才取码填入。此前 webmail 扫全页文本、IMAP 取最后 N 条后直接正则取数，绕过了发件人白名单、收件人、品牌、路由、用途、原短信/收信时间与正文完整性判定；`has_body_time` 只判断「有没有时间串」。回执新增 `code_source`（`verified` / `regex_unverified`）与 `message_verified`。
- **回执脱敏**（P1）：错误只输出白名单内的固定错误码，`stderr` 直接丢弃。此前 `String(err.message).slice(0, 100)` 可能把 `page.fill` 的填入值或子进程 stdout 里的验证码写进 `blocker`。新增静态守卫测试，禁止 `err.message` / `err.stack` / `stderr` 出现在回执路径。
- **路径去作者化**（P2）：入口从 `os.homedir()` 推导，配置可用 `skill_dir` 覆盖；此前写死 `/Users/songhonglei/...`。
- **手机号**（P2）：`target.phone` 必须是完整 11 位号码，`phone_routes` 只用于校验尾号，尾号不一致报 `target_phone_tail_mismatch`。此前 `phone=auto` 会把四位尾号当完整号码填入，旧测试还断言了这个错误行为。
- **frontmatter**（P2）：只保留 `name / description / license / metadata`，`version` 回 `metadata.version`、移除 `python_optional`，通过 Codex `quick_validate.py`；`playwright` 依赖改在正文声明（`skill-release-audit` 模块5 因此保留一条 WARN，属刻意取舍）。
- 测试 107 → 116。

### Added — sms-agent-mail v1.5.0（2026-11-02）

- 新增 host bridge（`skills/sms-agent-mail/scripts/host_bridge/`）：面向**只有宿主原生邮箱连接器、拿不到 CLI 凭据**的 Agent。原生连接器的正文与摘要必然进工具结果，不能用于取码；host bridge 把取码与填码放进同一个 ego-browser Node 进程，回执记 `code_handoff: host-memory`（`end-to-end.md` 认可的第三档，不等同 `manual`）。
- 两条邮箱源：`webmail`（宿主浏览器已登录网页版收件箱）与 `imap`（`imap.qq.com` 可用；`agent.qq.com` 无 IMAP/POP，已实测 DNS 无记录）。
- `config_check.py`：目标必须 https、五个选择器必填、等待窗口 30–300 秒、IMAP 密码只给文件路径并校验 0600 与非符号链接；校验器不读取密码内容。
- `run.mjs`：`self_test`（合成页面验整链）与 `mail_only`（只验取码）两种自检，对外只输出一行脱敏 RESULT，验证码不落 stdout/文件/工具参数。

### Changed — sms-agent-mail v1.5.0（2026-11-02）

- `SKILL.md` 增「原生连接器宿主（host-memory）」入口，并在登录约束里明确该路径不是「先读正文再填表」的降级；frontmatter 补顶层 `version` 与 `python_optional: [playwright]`。
- `references/storage.md` 增补 host bridge 配置位置与权限；`references/end-to-end.md` §4 补充 `host-memory` 与 `manual` 的区别。
- `install.py` 固定清单登记 6 个新文件，并加打包清单守卫测试，防止升级时静默丢文件。
- 测试 92 → 107 条；`glic-check` 与 `skill-release-audit` 均通过（6/6 模块 PASS）。

### Added — Small Joys（2026-10-30）

- 新增 `smalljoys/` 工作小乐趣栏目，涵盖皮肤、虚拟宠物、放松小游戏和趣味插件。
- 首批收录自制宠物素材，附动画预览、完整 v2 精灵图、配置、独立 ZIP 和使用说明。
### Changed — xhs-image-note-release v1.7.2（2026-10-27）

- **发布铁律**：卡片图片、标题、正文、话题里严禁出现「微信搜索」「公众号」「加微信」「扫码」等引流文案，也不得放二维码——小红书对此判得最重，已有笔记被删。只允许 `@账号名` 软性署名，靠内容和评论区自然导流。
- **frontmatter**：补 `slug` 与 `displayName`（skillhub.cn 发布的硬性要求，只有 `name` 会报「缺少 slug」）。
- **Docs**：SKILL.md 里 `card_generator.py` 的裸文件名引用改为完整路径 `references/card-generator/card_generator.py`，避免读者按裸名找不到脚本。

### Added — mp-article-to-xhs v1.3.0（2026-10-27）

新增 skill：公众号长文 → 小红书图文笔记的完整流水线。

- **三条选题路径**：`--mode url` 指定链接 / `--mode title` 标题关键词模糊匹配 / `--mode hot` 按公众号后台阅读数出热度候选池
- **配图一张不漏**：`fetch_article.js` 反复滚动触发懒加载后枚举 `#js_content img`，`check` 子命令做集合比对，退出码 2 = 下载不全、3 = 校验失败；唯一豁免是合规风险图需显式 `--exclude` 声明
- **公众号水印自动裁**：右下角「公众号 · 账号名」属小红书站外引流违禁词，按图高 20%（下限 200px、上限 30%）裁底
- **8 套字体方案**：宋体文气 / 黑体标题 / 柔和文艺 / 站酷小薇古风 / 庆科黄油粗圆 / 马善政毛笔行楷 / Playfair 杂志编辑 / 思源宋卷宗；颜色主题与字体方案正交
- **字体本地缓存**：三套中文字体首次使用下载到 `~/.cache/mp2xhs/fonts/`（jsDelivr、OFL 授权），之后内嵌 `@font-face` 引本机文件，离线可渲染；下载失败自动回落 CDN，再回落系统字体，不中断出图
- **默认只推草稿**：`publish.sh` 把 `MODE="draft"` 写死为代码默认，直接发布必须显式 `--publish`；发布前预检标题单引号 / 正文反引号 / 超 18 张图，避免传完图才失败
- **防重发台账**：`state/published.json` 按 URL + 规范化标题双重排除
- 附 `doctor.py` 依赖自检（Python/Pillow/Chrome/ego-browser/发布底座/中文字体/字体 CDN/字体缓存），缺项直接打印对应系统安装命令

### Fixed — invoice-auto-forward v1.0.10（2026-10-20）

- 修复**静默漏发**：`detect_fmt_from_magic` 原判定为「首字符是 `<` 即视为 XML」，而邮件正文 HTML 同样以 `<` 开头且 MIME 树中排在附件之前，导致正文被当发票 → 六要素全空 → 抬头比对失败 → 记为 `skipped`。实测近 7 天 4 张抬头全部命中的发票被整体漏转，报告却显示为「跳过 4」，看似正常过滤。
- 现改为识别 HTML 头（`<!DOCTYPE`/`<html`/`<head`/`<body`）直接排除；XML 需通过 `ElementTree` 解析且根标签含 `Invoice`/`EInvoice`/`发票`。
- `find_invoice_attachment` 只认真附件分区（有文件名或 `Content-Disposition: attachment`），候选按 **PDF > OFD > XML** 取最优；名为 `.xml` 实为 HTML 的附件丢弃。
- 开启抬头白名单却提取不到购买方时，新增状态 `parse_failed` 并计入「无发票待人工」，**绝不再写入 `skipped`**——这是防止同类事故再次静默的关键闸门。
- 销售方提取补兜底：数电票把购销双方排在同一行（`购 名称:A 售 名称:B`），原正则失配导致 `seller` 恒空。
- 新增 `tests/test_attachment.py`（9 条纯标准库用例）并补充「回归测试」文档章节。

### Changed — text-humanize v1.5.0（2026-10-17）

- 定位改为中英文清晰表达与风格润色，保留诊断、对照改写、体裁适配、修辞和排版；保留事实、引用、链接和必要披露。
- 移除来源评分、审核预测、伪装真人、故意错字、假犹豫、强制站队、虚构亲历及模糊日期/编造出处规则。下方 v1.4.0 及更早的 text-humanize 记录仅为历史，旧行为与阈值已废弃，不能作为当前指令。
- 三份参考改名并同步四份参考内容；脚本支持保护代码、URL、引用与英文片段，段落按空行解析，统一语言边界为 CJK >50%。
- 默认仅提示；严格模式只约束显式 `--check` 的格式项，R 类、SS-CN8、词频和句长不决定退出码。新增自动化回归测试与单独登记的模型行为验收用例。
- 发布范围为 GitHub 仓库更新，不包含 ClawHub 发布或平台申诉；不代表账号恢复或审核通过。

### Added
- **qq-mail-manage** v1.5.1 — 显式 QQ 样式/Gmail MIME 兼容、保留原文与摘要证据、初次回执中断恢复、结构化失败和用户候选选择；不重新发送。
- **qq-mail-manage** v1.5.0 — 持久 operation_id 防重复、原子回执、三阶段核验状态、固定分页窗口与安全诊断。
- **qq-mail-manage** v1.4.2 — 修复附件下载实际只返回 Base64 的兼容问题，按 GetMessage 元数据绑定 ID/大小，验证可选服务端摘要并明确本地 SHA-1 来源；210 项离线回归，保留严格大小、路径、原子不覆盖及未知结果不重发保障。
- **qq-mail-manage** v1.4.1 — 合并现代无状态 MCP 与通用性修复：保留协议发现/schema 校验，补齐确认令牌处理、未知结果屏障、附件 CLI/stdin/回执查询；192 项离线回归与跨平台 CI 配置。
- **qq-mail-manage** v1.4.0 — 原生2026-07-28无initialize HTTP后端，自动发现与显式协议选择、完整元数据/请求头、schema及参数头校验，保留Codex/legacy兼容与未知结果不重发；179项离线回归，真实发布版验收待云端执行。
- **qq-mail-manage** v1.3.1 — 根据 QQ 官方真实公开协议声明优先使用已实现的 2025-03-26，补齐入站批响应并严格拒绝空壳/未实现新版；Codex 路径保留，区分执行环境阻断与QQ账号验收，159项离线回归。
- **qq-mail-manage** v1.3.0 — 显式直接 HTTP MCP 后端，无需嵌套 Codex，保留凭据刷新与完整读发保障；协议/会话/分页/有界 JSON+SSE、持久脱敏错误回执及并发认证停止，154 项离线测试，真实云端验收待执行。
- **qq-mail-manage** v1.2.3 — 显式独立私有状态目录，核实沙箱空 .git 占位，保持实际仓库与路径安全保护；状态不随代码升级覆盖，126 项离线测试。
- **qq-mail-manage** v1.2.2 — 显式兼容 read_send 复用含额外 mail:delete 的已有凭据，默认仍拒绝；请求范围不变、删除工具始终禁止、原始 scopes 如实保留，111 项离线测试。
- **qq-mail-manage** v1.2.1 — 修复宿主代理/CA 兼容性及最终保存 fsync 失败误判；持久非秘密提交标记保护轮换中断，102 项离线测试。
- **qq-mail-manage** v1.2.0 — 完整凭据注入与独立刷新策略，宿主 CAS/显式私有文件存储、固定官方端点单次刷新、轮换原子保存及中断屏障；91 项离线测试，真实云端验收待用户确认。
- **qq-mail-manage** v1.1.1 — GLIC 复核修复 RUST_LOG 作为认证变量时被运行时覆盖的问题，增加初始化及配置加载拒绝测试；58 项离线回归。
- **qq-mail-manage** v1.1.0 — 新增 env_token 临时云端认证与 read_send 权限模式；保留 OAuth/keyring，增加令牌隔离脱敏、固定范围完整分页和 Ela 发票转发验收交接协议，57 项假令牌/模拟服务回归。真实云端授权和送达验收待注入后执行。
- **qq-mail-manage** v1.0.1 — QQ 邮箱管理：真实 Codex + 腾讯官方 MCP，可配置账号与多 profile，OAuth 初始化、邮件及附件读写、确认后移至垃圾箱；包含写入状态持久化、结果未知不重试、删除续期与 29 项离线回归测试。首版加入本仓库（2026-10-20）。
- **macos-power-control** v1.0.0 — macOS 合盖与电源设置：一句话需求解析、执行前确认、目标 Mac 环境检查、临时防休眠电源范围匹配、管理员密码交接、验证和恢复流程。首版公开发布（2026-10-13）。
- **text-humanize** v1.4.0 — 新增 **SS-CN8「节拍化人味」**（目录里唯一的**反向**信号：其余各条抓「太机器」，这条抓**「太像人」**），并为 **SS-CN7 补录「基线方向核对」**。
  - SS-CN8 五条子信号：8a 段尾俏皮句节拍化 / 8b 每节必收束 / 8c 招呼式称谓过载 / 8d 同构三连排比 / 8e 模糊限定词过载；**仅长文与文学档生效**（短文本本来就该塞语气词）。
  - `preflight-check.py` 新增 `[SS-CN8]` 区块（`long` / `literary` 自动输出）；新增 `全角引号 “ ”` 计数行与 `baseline_note()` —— 命中「全角 0 且半角非 0」时提示**转录污染**，避免把 0 缺陷原文报成 N 处 FAIL。
  - 8a **故意不设阈值**（标定发现阈值造出来的只是假精确：改得更好的稿子占比反而从 24% 涨到 35%），8b 不做机械计数；8c/8d/8e 限 5/8/8。
  - 来源：两篇同作者公众号历史科普长文（《拿破仑帽子》《佛像》）复盘 —— 共同症候是「人味太规律」，v1.3.1 五类全部漏判。
- **imagegen-batch** v1.3.3 — 批量生图 skill：三道防覆盖机制（唯一前缀 + 默认顺序发 + 生成后立刻改名）、量水印而非猜、相框感靠 `add_frame.py` 后期加白边、人物「标识包」防塌脸，附 `白纸速写`/`水墨文艺风` 两套命名风格配方。首版公开发布。
  - 本版新增「想把某物画小 / 画远，要改**形状**而不是给**数值**」——连写三版尺度数值模型照画竖长石板，改成「矮胖方块墩子 + 底盘 + 负面排除」才生效；同条规则也适用于材质（只写「夯土」仍画砖缝）。
  - 同版修正 `paper-sketch` 里一条被证伪的结论：原文称「素白无字的空白物件是好材料」，实际反馈是「像无字碑」，已改写为「竖长物件慎用素白无字，形状定调」。
  - v1.3.2 起批量策略由「并行」改为**默认顺序发**（并行撞 `read ECONNRESET`，实测 4 张挂 1、3 张全挂）。
- **zhihu-yanghao** v1.0.0 — 知乎养号 skill：三线选题模型 + 每日1回答（写→发布→折叠验证）+ 点赞互动（计数差值自校正防误 toggle），依赖 ego-browser
- **invoice-auto-forward** v1.0.1 → v1.0.8 补登（此前仓库只登记了初始的 v1.0.0，中间 7 个版本的演进一直没记录）：
  - v1.0.1 修复销售方（seller）提取为空（正则 `销\s*名称` → `销售方\s*名称`）。
  - v1.0.2 修复 `scan` 干跑预览漏报发票号重复（`_nos` 去重集合被关在 `do_send` 分支内，预览与实跑不一致）。
  - v1.0.3 多邮箱 provider 预设（qq/163/126/yeah）+ 发送节奏参数（防反垃圾风控）；修 `__version__` 与包版本不一致。
  - v1.0.4 修复 163/126 `Unsafe Login`（登录后发 IMAP `ID` 自报身份）；凭证支持 `MAIL_USER`/`MAIL_AUTH_CODE` 环境变量回退。
  - v1.0.5 新增 `setup` 一键配置子命令（验证通过才写 secrets，chmod 600 原子创建）。
  - v1.0.6 链接型发票自动下载（如腾讯云 COS 预签名 URL）；新增 `fetch_links`/`link_domains` 等配置与安全闸门。
  - v1.0.7 发票格式从 PDF 扩展到 **PDF / OFD / XML** 三种（OFD/XML 用 Python 标准库，零额外依赖）；链接下载同步泛化。
  - v1.0.8 转发抄送（CC）支持，默认关闭。

### Changed
- **zhihu-yanghao** v1.2.0 — 基于 2026-08-04~08-12 实战校验的重大修正：
  - 🐛 **点赞 selector 死路径修复**：旧 `button.VoteButton:not(.VoteButton--down)` / `button.VoteButton--up` 在新版知乎已失效，改为 `button[aria-label*="赞同"]`（aria-label 形如 `"已赞同 1020 "`，含尾空格必须 trim）。
  - 🐛 **已赞判定修正**：由 innerText 含「已赞同」改为 `classList.contains('is-active')`（class 含 `VoteButton is-active`），避免重复点赞取消。
  - ⚠️ **innerText 零宽字符坑**：实测点赞按钮 innerText 为 `"\u200b 已赞同 87"`（前导零宽字符），不能用 `===`/`startsWith` 精确匹配，一律走 aria-label + trim。
  - ✅ **发布验证强化**：`run_shift.js` 验证步骤加 `updated_time` + content 乱码检测，对应「发布中…」卡 UI 假象（8/5 验证）。
  - ✅ **连续发文错峰**：补充「同主线不同子方向也要错峰」（8/11 父子→8/12 中年女性实证），写入风控与选题策略。
- **invoice-auto-forward** v1.0.9 — 文档增强与勘误（无功能变更，脚本行为与 v1.0.8 一致）：
  - 新增「输出解读」章节：明确「跳过」= 抬头白名单不命中（正确过滤，**不是漏发**），与「无发票」（解析/下载失败）是两条独立分支；排查漏发应看后者。此前该语义只存在于源码中。
  - 新增「定时任务（无人值守）」章节：⚠️ 脚本与配置必须落在持久目录（记录了自制脚本放 `output/` 被清理、导致定时任务连续静默失败 25 天的事故）；提供 WorkBuddy automation prompt 参考模板与 crontab 行。
  - 补充每日报告文件说明（`~/.workbuddy/invoice-forward/报告_YYYYMMDD.md`，此前文档未提）。
  - 术语修正：「无PDF」→「无发票待人工」（脚本自 v1.0.7 起已支持 OFD/XML）。
  - 修正 v1.0.7 条目中「GitHub/clawhub 仍停 v1.0.3（待发布）」的过时陈述。

## [1.0.0] - 2026-07-22

### Added
- **invoice-auto-forward** v1.0.0 — 邮箱发票自动转发 skill（IMAP 扫描 + PDF 解析 + SMTP 转发）

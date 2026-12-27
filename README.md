# Better Office Work

> AI 驱动的办公提效仓库 —— **Skills** 让你的 Agent 会干活，**Tools** 让你自己用得爽，**Small Joys** 给工作添点小乐趣。
>
> 覆盖发票处理、Token 用量分析、小红书发布、新媒体写作、文本润色等高频办公场景，也收集皮肤、虚拟宠物、放松小游戏和趣味插件。

## Small Joys · 工作小乐趣

[smalljoys](./smalljoys/) 收集工作间隙的小乐趣：换个皮肤、养只宠物、玩一局小游戏，或装个好玩的小插件。

首批收录自制虚拟宠物，提供动画预览、完整精灵图和独立素材包。前往 [宠物小窝](./smalljoys/pets/) 挑一只。

## Tools

| Tool | Description |
|---|---|
| [Pomodoro Timer](./tools/Pomodoro%20Timer/) | 星环番茄钟：星空/破晓双主题、艺术椭圆进度环、瀑布背景、打断追踪、完成彩蛋；提供 [GitHub Pages 在线版](https://songhonglei.github.io/better-office-work/)、macOS 原生 App 与单文件 HTML 三种形态 |
| [HTML 转 macOS 屏保和壁纸](./tools/html-to-macos-screensaver/) | 将 HTML 页面打包为 macOS 屏保，或生成静态和动态壁纸 |
| [本地日记](./tools/local-diary/) | 在浏览器里编辑、搜索和保存本地 Markdown 日记 |
| [微信公众号每日汇总](./tools/wechat-daily-read/) | 管理公众号并查看已导入文章的每日汇总 |
| [微信公众号链接提取](./tools/wechat-link-grabber/) | 从文本或剪贴板提取公众号文章链接并去重 |

## Better Open Montage · 本地视频工作流

[better-open-montage](./better-open-montage/) 维护本地修正后的 OpenMontage：
Token Plan 视频、情感旁白、实测字幕对齐、本机混音渲染与音画字幕验收。
保留依赖说明、本地同步和受保护的上游升级流程，过滤宣传及无关示例资源；
原项目 [AGPLv3 许可证](./better-open-montage/LICENSE) 保留。

## Skills

| Skill | Description |
|---|---|
| [oss-pages-sync](./skills/oss-pages-sync/) | 一份 config.json 收齐 OSS 凭据、域名、GitHub Pages/Vercel 源站与 CI 目标：本地增量镜像到已备案域名下并返回逐站 URL 与结构化结果，L1/L2/L3 验真漏文件；`ci setup/update/status/run` 一键部署并维护指定 repo 的自动同步（v2.0.1） |
| [ai-model-weekly](./skills/ai-model-weekly/) | 全球 AI / LLM 模型发布周报：核实官方日期、规格、访问与权重状态，生成配图内嵌的中文 HTML 单文件；支持区间调整、图片替换、折叠与回退（v1.0.0） |
| [local-music-creation](./skills/local-music-creation/) | Apple Silicon 本地音乐创作：YuE2 MLX 歌词生成、ABC 制谱/渲染、8bit/BF16 对照、转写与 cover；配置驱动迁移、冻结依赖与结果校验；仅通过 GitHub 提供 |
| [sms-agent-mail](./skills/sms-agent-mail/) | 手机短信邮件读取：原生邮箱工具或 Agently CLI，支持一键读信与同进程浏览器登录；核对服务、SIM/尾号和有效期，保留外置配置与授权（v1.4.0） |
| [qq-mail-manage](./skills/qq-mail-manage/) | QQ 邮箱管理：Python HTTP 直连无需 Codex，兼容 Codex OAuth；支持现代无初始化 MCP、账号与权限隔离、附件 CLI、发送及确认后移至垃圾箱；可审计核验兼容及中断恢复（v1.5.1） |
| [macos-power-control](./skills/macos-power-control/) | macOS 合盖与电源设置：一句话需求解析，设置前确认，区分电池/接电、临时防休眠与持久策略，附验证和恢复流程 |
| [invoice-auto-forward](./skills/invoice-auto-forward/) | 邮箱发票自动转发：IMAP 扫描 + 发票解析（PDF/OFD/XML）+ SMTP 转发，支持 QQ/163/126 多邮箱、链接型发票下载、抬头白名单与定时无人值守 |
| [wb-token-analyzer](./skills/wb-token-analyzer/) | WorkBuddy Token/Credit 使用量分析：按天/模型汇总、Top N 消耗任务排名、6 类优化建议、自定义模型支持、Neon Dashboard 可视化报告 |
| [workbuddy-checkin-daemon](./skills/workbuddy-checkin-daemon/) | WorkBuddy「Buddy 加油站」每日签到 + 派猫猫旅行：走客户端 wbipc 通道由守护进程代发请求，不读不传任何 token，兼容新版加密登录态；纯标准库跨平台，可配每日定时无人值守（v1.0.2） |
| [xhs-image-note-release](./skills/xhs-image-note-release/) | 小红书笔记自动发布（图文/视频按扩展名自动判断）：ego-browser 驱动全流程，逐文件上传 + 视频转码轮询，穿透 closed Shadow DOM 调用 `_onPublish()` / `_onSave()` |
| [video-multi-release](./skills/video-multi-release/) | 中文口播、混剪、配音字幕、独立横竖封面与质检，支持连环画三平台封面和文案（v1.8.13）。按授权上传至小红书、视频号或抖音，遇到短信验证由本人处理。 |
| [subtitle-safe-area](./skills/subtitle-safe-area/) | 竖屏字幕安全区检查/修复/标定：抽帧反量字幕黑底条位置，按小红书/抖音/视频号的平台 UI 判过高、压 UI、超宽，可从 clean + srt 按档位重烧，也能从手机截图反推该烧多少（v1.1.0） |
| [text-humanize](./skills/text-humanize/) | 中英文清晰表达与风格润色：改善冗余、结构、语气、节奏与排版，保留事实、引用及必要披露；不判断作者来源或以规避检测为目标（v1.5.0） |
| [zhihu-yanghao](./skills/zhihu-yanghao/) | 知乎选题、回答、想法与折叠巡检。按账号状态、写作门禁和当次授权执行。 |
| [imagegen-batch](./skills/imagegen-batch/) | 批量生图：防同名覆盖 + 量水印而非猜 + 相框感后期加白边 + 人物「标识包」防塌脸；附 `白纸速写`/`水墨文艺风` 两套命名风格配方 |
| [lianhuanhua-book](./skills/lianhuanhua-book/) | 连环画制作与审图：原生横版、角色和道具连续性、本机 ComfyUI 逐页出图、批注、返工影响预览与单页续跑、静态阅读器、导出已审选稿与逐页审图规则（v1.6.3） |
| [illustrated-film](./skills/illustrated-film/) | 将已审连环画交给 Better Open Montage，可选多角色配音（多人配音），支持独立音色预检、实测字幕、分场渲染、自动修复同图重影和跨场跳位，保护人物特写并导出运镜对照图，支持分场表演、动作复核及按音量和情绪检查口型节奏与开度，支持同景抖动修复、[裁切人脸清晰度检查与修复](./skills/illustrated-film/references/face-detail.md)，复核听者误开口及出场时机，支持[跨镜连续性、混音复核与分层回退](./skills/illustrated-film/references/continuity.md)，提供[已确认帧段合入、切点复核与过期试片清理](./skills/illustrated-film/references/approved-merge.md)（v1.17.1） |
| [mp-article-to-xhs](./skills/mp-article-to-xhs/) | 公众号文章转小红书图文，支持链接、标题和热度选题，校验配图与风格字体，默认存草稿。 |
| [doubao-newmedia-writing](./skills/doubao-newmedia-writing/) | 中文新媒体写作：先定创作类型（小红书图文 / 公众号文章 / 3 分钟短视频分镜 / 复合方案），再交付可编辑的本地 Markdown + HTML，含配图落位与发布前检查 |
| [history-short-video](./skills/history-short-video/) | 把历史话题写成 60 秒或 3 分钟短视频脚本，附事实核查、史料出处和画面建议（v1.0.0）。 |
| [casual-history-article](./skills/casual-history-article/) | 用家常话写历史、文化和人物故事，兼顾轻松表达、史实核查与出处。 |
| [middle-aged-social-comment](./skills/middle-aged-social-comment/) | 面向中年读者的微信公众号社会评论，涵盖热点选题、素材分析和成稿。 |
| [wechat-article-ai-check](./skills/wechat-article-ai-check/) | 检查公众号文章的原创增量、同质化、信息量和低价值 AIGC 风险，按需提供改写。 |
| [weibo-chaohua-signin](./skills/weibo-chaohua-signin/) | 微博超话自动签到（默认张韶涵）：复用 ego-browser 已登录会话调用官方签到接口，幂等防重复打卡，日志外置并报告连续签到天数（v1.0.0） |

## Quick Start

每个 skill 独立可用，详见各自目录下的 `SKILL.md`。

```bash
# 克隆本仓库
git clone https://github.com/Songhonglei/better-office-work.git

# 将需要的 skill 复制到你的 agent skills 目录
cp -r skills/invoice-auto-forward ~/.workbuddy/skills/
cp -r skills/wb-token-analyzer ~/.workbuddy/skills/
cp -r skills/workbuddy-checkin-daemon ~/.workbuddy/skills/
cp -r skills/xhs-image-note-release ~/.workbuddy/skills/
cp -r skills/text-humanize ~/.workbuddy/skills/
cp -r skills/zhihu-yanghao ~/.workbuddy/skills/
cp -r skills/imagegen-batch ~/.workbuddy/skills/
cp -r skills/macos-power-control ~/.workbuddy/skills/
cp -r skills/mp-article-to-xhs ~/.workbuddy/skills/
cp -r skills/weibo-chaohua-signin ~/.workbuddy/skills/
cp -r skills/oss-pages-sync ~/.workbuddy/skills/
# 静态站镜像的唯一配置在 ~/.workbuddy/oss-pages-sync/config.json（含 AK/SK，chmod 600），模板见 config.example.json
# 公众号转小红书依赖 ego-browser 与 xhs-image-note-release，装完跑自检：
python3 ~/.workbuddy/skills/mp-article-to-xhs/scripts/doctor.py
# 短信邮件助手用受限安装器保护外置设置，首次使用按 README 完成 onboarding
python3 skills/sms-agent-mail/scripts/install.py --host codex
# WorkBuddy 使用 --host workbuddy；其他 Agent 使用 --host custom --skills-dir <已确认的技能目录>
# 或 ~/.claude/skills/ / ~/.cursor/skills/ 等

# QQ 邮箱管理依赖真实 Codex CLI，复制完整技能目录
mkdir -p ~/.agents/skills
cp -r skills/qq-mail-manage ~/.agents/skills/
```

Tools 无需安装，直接使用：

- **Pomodoro Timer**：浏览器打开 [在线版](https://songhonglei.github.io/better-office-work/)，或把 `tools/Pomodoro Timer/dist/番茄钟.app` 拷贝到「应用程序」；也可在仓库内 `./tools/Pomodoro\ Timer/build.sh` 重新构建。

## Install via Agent Platforms

`local-music-creation` 仅同步到本 GitHub 仓库，未发布到 skillhub.cn 或 clawhub.ai；请按其 [README](./skills/local-music-creation/README.md) 手动安装。

| Platform | Install |
|---|---|
| Codex | Manual: copy to `~/.agents/skills/`；QQ 邮箱首次使用需运行 onboard |
| OpenClaw | `clawhub install <skill-name>` |
| Claude Code | Manual: copy to `~/.claude/skills/` |
| Cursor | Manual: copy to `.cursor/skills/` |
| WorkBuddy | Manual: copy to `~/.workbuddy/skills/` |

## License

仓库自有内容使用 MIT（见 [LICENSE](./LICENSE)）；独立目录保留各自许可证。
其中 [better-open-montage](./better-open-montage/) 源自 OpenMontage，适用其
[AGPLv3 许可证](./better-open-montage/LICENSE)；上层 MIT 声明不替代该许可证。

## Author

Evan Song · [github.com/Songhonglei](https://github.com/Songhonglei)

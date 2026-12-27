# 从选稿到成片

新建系列、单集或整理成片时先读[项目目录与归档](project.md)。制作工程与交付目录分别指定，已有工程不重复初始化。

[返修决策与前后对照](revision-policy.md)　已有成片先做修订计划和试片，包括没有 plan.json 的旧工程。独立脚本与正式管线采用同样标准。

安装时保留仓库结构，可将 `skills/illustrated-film` 链接到本机 Skills 目录。下例在仓库根目录运行，按用户指定目录设置 FILM_PROJECT，续作先核对已有计划与选稿，不重复初始化。需要 Python 3.10+、FFmpeg（含 libx264）、ffprobe 和中文字体。首次创建独立环境并安装 `better-open-montage/requirements-illustrated.txt`，已有环境可直接复用。

```bash
PY="${FILM_PYTHON:-$HOME/.local/share/illustrated-film/venv/bin/python}"
M="$PWD/better-open-montage"
F="$M/scripts/illustrated_film.py"
P="${FILM_PROJECT:?}"
"$PY" skills/lianhuanhua-book/pipeline/export_film.py \
  --book "$BOOK_PROJECT" --slug "$SLUG" --out "$P/edition"
"$PY" "$F" --work "$P/edit" init --book "$P/edition" --narration "$P/narration.txt"
```

`BOOK_PROJECT` 为书的项目根目录，含 stories、styles、assets/images。`SLUG` 精确到版次。无旧稿省略 `--narration`，从页注起草，逐页改成口语。封面常无页注，先补开场旁白，检查所有空行。支持两部片的 UTF-8 稿式，一行一条录音。页号从 0 开始，须逐页，字母后缀区分同页多条。可加页数对应的尾声编号，例如 36 页的 `36A`。导入后可在计划里自由拆并场景。

```text
00A N 荒寺里，门响了两声。
00B N 门外站着的，｜正是前晚来过的姑娘。
01 L 快走，天一黑就迟了。
```

含图生视频时，先读[模型分工与原生分辨率试镜](production.md)。已有连续视频镜头用[人脸跟踪、口型驱动和局部增强](face-performance.md)处理。下文的标准渲染示例用于原画运镜。情绪试听和分批录音核对见[分场表演](scene-performance.md)。

## 只编辑数据

`edit/plan.json` 的 `title` 为片名，`font` 指向中文字体文件，`score` 控制本地生成的轻音乐，`tail` 是尾留白秒数，默认 2.5。`voices` 保留初始化的 N 旁白、L 女声、Z 男角色，可扩展。每个角色有 `voice/rate/pitch/instruction`，可补 `reason`。

普通模式沿用《鲁公女》男旁白和《牛郎织女》牛郎的录音参数。N 和 Z 均用 `qwen-audio-3.0-tts-plus` 的 `longanlufeng`，rate 0.91、pitch 0.92。N 沉静讲述，Z 自然对话。普通模式新增男角色可复制 Z，再按人物调整演绎提示。用户指定其他声线时只改对应角色。既有项目继续读取原 `plan.json`。

需要听出不同人物时，按[多角色配音](multi-voice.md)分配独立音色。该模式允许在导入稿中直接用人物名作角色 ID。对峙、亲密和余韵等跨场演法用[分场表演](scene-performance.md)配置，场与角色可分别给提示，也可再给单句补充演法。

以下是一场戏的示例。

```json
{
  "chapter":"片头", "heading":"聂小倩", "caption":"据原著改编", "credit":"蒲松龄原著",
  "shots":[{"page":0},{"page":4,"cue":2,"focus":[0.75,0.42],"zoom":[1.06,1.19]}],
  "lines":[
    {"role":"N","text":"金华城北，有座荒寺。｜夜半，房门响了两下。","pause":1.15},
    {"role":"N","text":"门外又是那个姑娘。","direction":"停一下，语气转轻。"}
  ],
  "sounds":[{"kind":"knock","cue":2,"after":true,"offset":0.08}]
}
```

- 同章相邻场景共用一个 MP4 章节。右侧短题签，左侧 3:2 插图，底部单行字幕。先检查书页和裁切，必要时另选构图。`shots` 第一张从场首开始，后续用递增的 `cue`，从本场第 1 条字幕起跨行计数。`after` 改用字幕结束时刻，`offset` 是秒差。`focus` 是水平和垂直裁切比例，0 靠左或上，1 靠右或下。`zoom` 起止为 1–4。可关 `dissolve`。`effect` 可用 rain、lamp（需原图比例坐标 point）、sword（需 point 和 to）。`sounds` 支持雨声 rain、剑声 sword、两声敲门 knock。对照画面定位，不必每场都用。
- `before` 场首停顿默认 0.32 秒，首场 0.7。`pause` 句后默认 0.26。用全角 `｜` 划分字幕，每段含标点至多 25 字，保持完整语意。`tempo` 是后期速度，N 默认 1.18，其他 1.08，程序会按实测字速限制提速。情绪段先留气口。`direction` 追加演绎提示。只有文案、声线、语速、音高、演绎、seed 等合成请求变化才换录音。移动字幕分隔线、换画面和改停顿可复用原音。

同页连续对白按说话人和动作设计不同的取景。查原图，在特写的 `keep_in_frame` 内标出要同时保留的主体范围，使用原图左、上、右、下四个比例坐标，给发髻、下巴或指尖留边。默认渲染会把同页叠化改成连续运镜，保留原有的全景、特写和回景。使用 `end_focus` 指定结束焦点，`move_seconds` 调整入镜时长。需要保持原分镜时用 `--motion-mode check`。按[抖动检查与修复](../../../better-open-montage/skills/core/illustrated-motion.md)复核最终画面的 `motion.json`、同页跨场衔接和 `motion-frames/` 里的四帧对照图，需要时按时间码局部重渲染，分别记录选中场景与全片的复核结果。

## 片尾关注引导

本机 `~/.config/illustrated-film/preferences.json` 的 `follow_cta` 是完整引导词字符串。修改时保留其他偏好，账号名和个人文案留在本机。缺省或空字符串表示不添加。用户本次指定的文案或关闭要求优先，不因此修改长期配置。引导词不授予云端调用权限。

新作定稿时先检查末场有无同类引导。已有相同内容直接保留，已有不同引导只在用户要求时替换。需要新增时在仓库根目录运行以下离线命令。

```bash
"$PY" skills/illustrated-film/scripts/follow_cta.py "$P/edit/plan.json" "$P/edit/plan-follow.json"
```

脚本只另存候选计划。新增引导词沿用旁白基础声线和最近一次旁白的片速，不继承末场的哭喊等表演指令。缺失配置或已有相同引导时返回 0 且不写文件。计划无效或目标已存在时返回 2，检查末场台词及输出路径。核对后将候选作为本版录音和渲染计划，按原流程预检。无计划的旧片按同一规则另存修订版。正文点评后留约一秒，使用原旁白 N 的声线、音高与语速，保留自然收尾。字幕按中文标点或 `｜` 分句，逐字核对账号名。画面延续尾镜，需要题签时采用原画风。复听点评与引导的衔接，检查尾字、字幕、片长和生成占比。单纯重剪或局部返修不追加引导。

## 跨镜连续性

多人多镜、角色跨页或局部返修时，按[镜头连续性与分层返修](continuity.md)先建表，已有采用表时续填。补记无台词角色和前后镜末态，检查承重、衣物、道具及视线。

```bash
C="$PWD/skills/illustrated-film/scripts/film_continuity.py"
"$PY" "$C" prepare "$P/edit/plan.json" "$P/review/draft-01"
```

## 口型设计与复测

有可见对白时，按[对白口型与配音检查](dialogue-rhythm.md)把分场演法、听到的重音和气口写入口型清单。以实际语速定张合次数，以角色相对音量与情绪定峰值幅度。先用驱动轨预检，调整后再从导出视频重测。两次都检查标注覆盖范围。自定义口型渲染需独立执行该检查。

## 试音范围

先核对本次要求和本机用户的 `~/.config/illustrated-film/preferences.json`。其中 `"token_plan_audition": true` 表示已获跨项目试音授权。任务需要试听时，直接使用已配置的千问 Token Plan 套餐，不再询问是否允许云端试音。明确要求仅本地、仅预检或暂停时照办。设置缺失或未开启时沿用已有明确授权，确实缺少授权才询问。

- 范围包括代表句、声线比选、必要的局部补试和同一套餐的 ASR 核词。只提交样句、演绎提示、合成参数和核词所需样音。原书、插图和密钥留在本机。
- 先做离线预检，复用已核验的录音。若一场中还有非试听台词，按[分场表演](scene-performance.md#原声和片速连听)另存仅含样句的计划。套餐不可用时报告原因，不自动转按量付费或换服务。
- 这项偏好仅覆盖试音。用户要求先听后配时，交付样音后等选声确认。全片录音、视频生成和发布仍按各自的授权范围执行。

## 录音、验收和修订

```bash
"$PY" "$F" --work "$P/edit" speech
# 按上方试音范围执行。每个 --scene 会处理该场全部台词
"$PY" "$F" --work "$P/edit" speech --online --scene 1
```

如果只获准试音或用户要先听后配，到此交付样音。仅在已有全片授权且指定的选声确认已完成后继续。已有配音齐全时跳过在线命令。

```bash
"$PY" "$F" --work "$P/edit" speech --online
"$PY" "$F" --work "$P/edit" render --revision v1
```

渲染后，按实际镜序和录音范围生成审片表。旧档、抽帧、独立声效、重混试听及保留层比对见[连续性检查](continuity.md)。检查表不替代交付复核。

```bash
"$PY" skills/illustrated-film/scripts/film_continuity.py check "$P/edit/renders/v1" "$P/review/v1"
```

`speech` 默认离线列出请求指纹与缺口，`--scene` 从 1 起可重复指定。用本机 `TOKEN_PLAN_API_KEY` 或 `--env-file`，不把密钥写入项目。离线迁移可用 `speech --import-dir 旧项目/speech`，在各请求指纹目录下读取 request.json、tts.json、asr.json、voice.wav。可只迁移与当前稿件相符的部分，其余列为缺口。只导入来源可靠、文案参数完全相同的录音。已有目录缺回执、已变动或调用中断时，先检查请求结果、账单和已存音频，保留原件，恢复完整证据后再继续。禁止盲目重试。

对照原音、合成时间戳和独立 ASR。发音错则修稿重录。确属识别同音字且已听清，才在对应行写 `checked_asr`（识别全文）或 `checked_tts`（等长的规范化实测全文）。不得批量放行。`render` 全程离线，以解码采样数、词时间和后期变速重算时间线，在 30 fps 对齐场界，复用未改的场景，混音与字幕重新验收。任何修订另取 `--revision v2` 等新名字。

`edit/renders/v1/` 内检查 film.mp4、film.srt、sync.json、quality_report.json，与 plan.json、book.json、timeline.json 对照。缺报告即未通过。按[对白口型与配音检查](dialogue-rhythm.md)把 dialogue-template.json 另存并补齐，用[成片复核](delivery-review.md)同时生成 review.json 和 dialogue-review.json，核对各段实测起止和异常。目视确认字幕语意、画面动作、人物一致、情节完整和尾音，再按需用 [发布层](../../video-multi-release/references/illustrated.md)。仅在本机保存音频、原图和请求记录。

## 干声对白与分轨混音

1. **人声只混入一次。** 旁白和角色对白默认用干声。按需剪辑、调速、调响度，关闭人声轨、发送通道和总线上的多重延迟、回声与混响。复用旧工程或自定义混音脚本时，检查是否叠加了延迟副本、带人声的底混或视频原声。局部返修只处理指定范围。
2. **环境音独立混合。** 寺庙、山谷等场景用独立环境声表现空间。环境音与拟音、配乐分开控制，避免盖住轻声和尾字。静音人声轨后应听不到对白。用户明确要求人声空间效果时，只在指定片段用独立效果轨，保留无效果版本。
3. **按角色和台词归档。** 保留旁白及每个角色的全部原始录音、角色与场句对应关系、起止时间、最终调速干声和独立环境音。标准工程保留 `takes/` 下的逐句 `voice.wav` 及请求和回执、`timeline.json`、`dry.wav` 和 `score.wav`。其中 `dry.wav` 是整片干声，`score.wav` 是背景底混。另加环境音时单存其源轨。自定义工程按同等信息留存，保证能单独替换一句或重混环境音。
4. **导出后复听。** 按[对白与环境音复听](delivery-review.md#对白与环境音复听)核对干声、背景底混和成片。遇到旧工程缺轨时记录缺失项和实际修复方式，不能把成片提取的人声标为原始录音。
5. **清理工程。** 按[清理与原始干声保护](project.md#清理与原始干声保护)预览并核对。已备份、已交付或只留成片的要求都不解除原始干声保护。

## 书稿检查项与成片

起稿自动继承逐页 review_rules，旧包回退到 checks。镜头里的 checks 为派生字段，编辑分镜时在书稿维护原规则，另用事件文件补充动态要求。渲染按最终镜头页码重新绑定，保存 visual_review.json，含图像指纹、版次、帧区间、覆盖范围和待审项。quality_report.json 的 passed 仅表示技术验收。参照[成片动作与时间复核](delivery-review.md)补充人工验收记录。

# 已有成片的返修决策与采用

适用于已有成片、局部补镜和同时间线试片。只审片时不写原工程。新作先按[生产分工](production.md)制作，首版也要保存实际来源。只做结构研究、改稿或单张试画不用伪造视频证据。

用户已确认候选帧段时走[旁白对动作、无损合入与切点复核](approved-merge.md)，按确认过的源与帧映射合入。

## 五条原则

1. **人物结构错，优先重画关键姿态。** 以获准的同角色参考锁定脸型、体态、衣物、光向、机位，连同受力关节一起重画。不要盖脸、拉长肢体或把错处裁出画面。
2. **缺动作，优先重新生成。** 先确认起势、支撑脚、触点、承重变化、松手和落点。若原生素材已有完整动作可先重选，登记为剪辑并逐帧举证，不能声称重新生成。不得用定格推拉、二维平移、重复循环替代缺失的表演。
3. **保留原片的优点。** 锁定身份、表情、视线、人物运动、构图、景别和说话人可见度。列出允许改变的项目及原因。仅改声音时锁画面和字幕，仅改服装时保留机位、脸、手与动作。不同地点不随意拼用环境底声。
4. **原版和候选一起审。** 连前后镜，静音看动作、原速看表演并试听、半速看触点与口型。用同一句对白或同一动作对照。每个问题须写清修复目标和实际变化。退化的镜头保留原版，记录拒绝原因，其他通过的镜头独立保留。
5. **失败禁止降级。** 显存不足、任务未知、模型不可用、身份漂移和输出不合格均须如实登记。先核实真实任务，复用可恢复的任务与同一授权模型。未得到允许不能换模型、换供应商、降档、改台词绕开动作，或用旧静帧和程序贴片交差。若指定方法未完成，保留原片，报告失败和未达目标，继续独立可做的部分。

## 一、按问题选择修复手段

命令沿用[工作目录](workflow.md)的 PY、M、P。先核实最后明确采用的版本、原始素材与拒绝记录。保护原工程，在新的目录中做候选。用户指定方法和试片确认点优先。审片表中的建议不能自动授权删除角色动作、改剧情或改台词。

| issue | 必须包含的 methods | 看什么 |
|---|---|---|
| identity、structure | repaint | 头颈、发缘、四肢、承重。动态镜头需继续生成时另加 generate |
| costume、prop | repaint | 衣物层次、道具轮廓、落点、遮挡和光影。纯色差可用 color |
| action、contact、loop | generate | 动作起止和中间姿势。原画有错时同时加 repaint |
| lip | lip | 可见发声者局部驱动，保留原表演。遮挡或画外单列，不能切走脸部消除错误 |
| color、jitter、framing | grade、stabilize、reframe，分别对应 | 色差、同镜抖动、原始构图。避免过度放大 |
| timing、sound、subtitle | timing、audio、subtitle，分别对应 | 已有完整动作的剪辑节奏、声音、外置字幕。改烧录字需同时申明画面变动 |

cut、composite、reuse、pan、still 是额外手段，必须如实列出。仅用脚本做调色、口型、合成时不报新生成。需要重新生成的段落不能靠额外手段免除回执。现有动作完整且仅调时序用 timing，勿把缺失动作改名绕过检查。

## 二、开工前锁定范围并试镜

在仓库根示例。以下命令都离线，不会调用模型、写回原片或自动批准。

```bash
C="$PWD/skills/illustrated-film/scripts/film_continuity.py"
SRC="$PWD/skills/illustrated-film/scripts/source_report.py"
R="$P/revisions/r01"
mkdir -p "$R"
"$PY" "$C" revision plan "$BASE" "$R/spec.json" \
  --shot doorway 48 120 prop --shot landing 216 312 action
# 填好下面的修复目标、方法、模型、试镜与保护例外，再检查
"$PY" "$C" revision preflight "$R/spec.json"
```

BASE 指向已核对的成片。路径相对所属 JSON 文件解析。使用完整同时间线候选、零起点恒帧率、一个视频轨、零或一个音轨，输入和输出画幅、帧率、总帧数、采样率及声道布局相同。按显示帧从 0 开始，结束帧不含。每段至少两帧，顺序排列、不重叠。一个镜头含不同来源或修法时按段拆开。变帧率、改时长、改画幅或多音轨版本先独立对齐再评审，不能直接套这套帧差结论。

- 填写每段 goal，写成观众能看见或听见的结果。panel 是成片插画范围 [x,y,宽,高]，排除边框和字幕。native_crop 为实际送入放大的最小裁框 [宽,高]，禁止使用放大后的宽高。
- methods 逐项填写手段。models.image 和 models.video 仅填指定或已选的准确模型标识，不能在失败后改成其他名称。脚本文件列入 scripts，非脚本编辑注明 editor。跨页 reuse 指定 from_shot，时长以本段为准。例外写在 exceptions，例如 {"camera_scale":"用户要求从双人中景改为近景"}。例外仍须专项审看。
- 多段或含重画、生成、口型、合成、换景别、跨页复用等风险时，每组问题、方法与模型至少选一个最难的 pilot。先试脸、手和重心最难的镜头，同次试镜只改变必要变量。选典型镜头，不照搬其他作品页码或固定修改张数。
- preflight 输出 pilot_only、退出 3 时只能做代表镜。按[生产分工](production.md)走项目已选管线，试片候选在原时间线内只替换 pilot 段，给用户可定位的短片对照。用户要求先确认时必须等其确认。其他情况按实际审看权限记录，不冒充用户签字。若其他段无法安全保留，先分段验证，不能报整片通过。

试片审批同时绑定全局 panel 和各试片段的 native_crop、has_face、faces、dialogue、speakers。变更这些字段须重新试片并审核。旧审批缺少这些依据时同样失效，原报告仍保留。补录其他段的生产回执或更新全片复核路径可继续沿用未变的试片结论。

单段填写示意，数值需要实际测量。

```json
{
  "id":"landing", "frames":[216,312], "issue":"action",
  "goal":"前脚着地后重心下移，后脚离阶，保持双人牵手",
  "methods":["generate"], "models":{"video":"MiniMax-H3-Metal"},
  "pilot":true, "exceptions":{}, "native_crop":[960,640],
  "has_face":true, "faces":[[120,84,96,116],[118,82,95,117]],
  "dialogue":true, "speakers":{"甲":[[[223,251]],[[224,252]]]},
  "scripts":[], "failures":[], "takes":[]
}
```

## 三、只从任务与实际文件取来源

计划、提示词和调用意图都不算生成证据。把完整回执放本地受保护位置，勿向外发送密钥、历史队列、隐私路径或原始提示词。每条素材先建一个小 JSON，执行以下命令检查。批次仍在增长时，先在原目录留一份不可变的 batch 快照，避免后续更新使摘要失效。

```bash
"$PY" "$SRC" "$R/take.json"
```

- MacH3 示例为 `{"provider":"mach3","receipt":"../../artifacts/mach3-batches/main/batch.json","shot":"landing","take":1,"used_frames":[0,96]}`。检查同目录 shot/attempt-NN/job.json、任务 ID、工作流摘要、种子、首帧和回收视频摘要。保留项目标准目录。需经过原批次 review approved，collected 本身不足以采用。报告包含该镜尝试、拒绝与失败记录。
- ComfyUI 示例为 `{"provider":"comfy","receipt":"history-one.json","job":"真实任务ID","node":"8","output":"out/scene/key.png","inputs":{"ref.png":"uploaded/ref.png"}}`。保存单任务 history 响应及未改名的上传文件、输出文件和子目录结构。支持直接 LoadImage、KSampler 或 KSamplerAdvanced、单一模型加载器与 SaveImage，以及 H3cGenerate 和 SaveVideo。模型从实际输出节点的上游读取。若 ComfyUI 没有给出文件摘要，应在首次回收时固定本地摘要，此后才能检出变更。其他提供方先保留回执，未适配前只能待核。
- 将返回的 pins 三个字段平铺合入对应的 take 对象，再放进 spec 的 takes。每个来源段至多一条新图、一条新视频。视频必须有 used_frames，按原生视频帧号填写。图生视频同时采用新画时，重绘图摘要须与视频首帧输入一致。模型标识与实际工作流一致，运行端没给权重版本的标未知，不能猜。
- 原始视频由 before_sha256 锁定。已知原素材可填 original_asset 标识及 original_take 对象（含 models、methods、takes）。不能核实时原画模型为 unknown。失败尝试写 failures，逐条记录 job、model、reason。未提交则 job 写本地尝试编号，注明无服务端任务。ComfyUI 单次回执不推断总失败次数。没有合格输出时写明 result 为 failed，保留原镜，不得造空回执凑数。
- 输出中 sources.json 分列原片、重绘、视频、脚本及采用段证据。直接采用会取最多九个时间点比对候选与来源的灰度缩略图。复杂合成须列 composite、实际脚本和遮罩依据，逐帧人工核对。图像近似只作交叉检查，无法证明作者身份、物理动作或每个像素的来源。

## 四、复测候选并决定是否采用

填 has_face、dialogue 布尔值。faces 为两版绝对坐标脸框，格式同 panel，两版选同一角色。运动明显时拆段，额外按[人脸细节](face-detail.md)复核所有其他人。speakers 按发声角色登记两版可见嘴部区间，区间取实际干声与可见帧交集，单位是全片帧号。画外可填空数组，不能拿字幕代替。可见发声区间须与本版严格复核清单逐角色、逐帧相符，保留严格报告引用的干声与口型清单原文件。带音轨时先按[严格复核](delivery-review.md)检查本轮候选，将顶层 delivery_review 指到对应 review.json，旁边保留 dialogue-review.json。缺干声或未测口型只能待核。外置字幕填顶层 srt 两个路径，分别对应原版和候选。

```bash
"$PY" "$C" revision check "$R/spec.json" "$PILOT" "$R/pilot-ab" --pilot --context 2
# 审看 compare.html，复制并据实填写 decisions.template.json 为 pilot-notes.json
"$PY" "$C" revision check "$R/spec.json" "$PILOT" "$R/pilot-reviewed" --pilot --context 2 --decisions "$R/pilot-notes.json"
PASS="$R/pilot-reviewed/revision.json"
"$PY" "$C" revision preflight "$R/spec.json" --pilot-report "$PASS"
# 仅试片获准后做剩余镜头，更新各段回执和全片严格复核路径
"$PY" "$C" revision check "$R/spec.json" "$FINAL" "$R/full-ab" --pilot-report "$PASS"
"$PY" "$C" revision check "$R/spec.json" "$FINAL" "$R/full-reviewed" --pilot-report "$PASS" --decisions "$R/full-notes.json"
```

PILOT、FINAL 分别指本轮试片候选与全片候选。低风险单段可省去试片和 --pilot-report。每次用新目录。compare.html 原速同步查看两版，可切换单边监听、暂停和半速。前后各保留默认 1.5 秒，按相邻镜头长度调大 context。页面引用原文件，移动时保持目录关系。单独的 SRT 另行比对，播放器按视频内画面播放。

| 结果 | 处理 |
|---|---|
| 1 blocked | 明确退化、保护层变化、缺指定模型或审核拒绝。保留原片，查 revision.json 中 blocked 和各镜详情 |
| 2 输入错误 | 证据不匹配、资料损坏、时间线不适用等。停止采用，核实真实文件和回执后另测 |
| 3 pending | 缺证据、未审、未获试片结论。只能标待核，不能发布或替换 |
| 0 pilot_approved / eligible | 前者只允许扩批，后者仅表示具备推荐条件。实际采用另记 revision.csv，保留原版 |

逐个检查下列项目，并在决策副本中注明真实 reviewer、每镜 note（时间点、前后变化和依据）、goal、preserved、sources 及每个 alerts 的处理理由。五个 axes 分为技术完整性、连续性、动作表演、对白混音、整体收益。结论仅用 pass、reject、pending。禁止自动全填 pass。保留 binding；文件、计划、回执或证据变更后须重审。

- 保护层比对解码帧、采样与提供的 SRT。非目标帧须相同。音频仅允许 audio 指定区间变化。外置字幕变化仅允许完全落入 subtitle 区间。整片重新压缩导致保护层变化时不能声明相同。
- 运动量按估计相机运动后的帧差初筛。下降超过 30%、约 1.5 秒低运动、脸部细节下降超过 30%、说话人可见时长减少超过 20%、裁框放大超过 1.5 倍须复核，超过 2 倍单独检查。已知动态被长静帧替代、说话人完全消失或动作镜退化为静帧时拦截。相机估计不足、胡须、光影、原本静默都可能误报，需检查原生像素和原速片段。数值不能自动认定表演更好。
- 最后逐镜检查起势、最大位移、接触、停顿、收口和切点。原版更自然时拒绝候选并记录理由。仅保留通过的段落，重新输出、重测。任何报告都不能绕过用户指定的确认点。

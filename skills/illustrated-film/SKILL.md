---
name: illustrated-film
description: "把已审连环画制作成有声视频，新建或整理单集和系列工程目录、归档素材、生成离线剧集目录、清理缓存时保护原始干声，支持同声线续作、多角色与情绪配音、MacH3 首帧图生视频和分辨率试镜、人脸跟踪与口型驱动、运镜修复、跨镜人物与动作连续性、口型同步、混音复核、返修防降级、原片与候选片对照、生成来源追踪和分层回退。"
metadata:
  version: "1.17.1"
---

# 有声连环画

**清理缓存、精简工程、删除旧版或只留成片时，先看[清理与原始干声保护](references/project.md#清理与原始干声保护)。** 统一用 `film_project.py cleanup` 预览。所有版本、试音及缓存中的原始干声、逐句录音和配套记录都默认保留。只有用户明确要求强制清理指定干声时，才可逐文件使用 `--force-dry-audio`。禁止用旧清理脚本、临时脚本或整目录删除绕过保护。

**修改已有作品先读[返修决策、试片与验收](references/revision-policy.md)，包括临时脚本、旧档重剪和局部补镜。** 仅分析时保持只读。锁定最后采用版，候选另存。人物结构错误优先重画关键姿态，动作缺失优先重新生成，保护原有表情、视线、动作和镜头语言。修前修后连同前后镜一起比较，退化就保留原镜。模型失败、缺证据或未通过试片时，禁止擅自改用静帧推拉、裁掉人物、二维贴片或其他低质量替代。

**合入已确认试片时，按[对齐、合入与切点复核](references/approved-merge.md)用实际发音定位动作，锁定逐帧映射和可独立解码的片段。用 `revision verify-merge` 复验确认帧段与原音字幕。只在用户授权清理时通过 `film_project.py retire-previews` 逐文件移走过期试片。**

用 `film_continuity.py revision` 的 `plan`、`preflight`、`check` 记录目标和实际来源，分开审核技术、连续性、表演、音画和整体收益。高风险或多镜修订先试代表镜。用 `source_report.py` 核验任务回执与素材摘要，结合采用帧段交出来源表，脚本合成与模型生成分列。只有全范围 `eligible` 且满足用户约定才能推荐采用，任何状态都不自动覆盖原稿。

## 依赖与入口

保留同仓库的 [better-open-montage](../../better-open-montage/) 目录。制作环境用 Python 3.10+、FFmpeg（含 libx264）、ffprobe 和中文字体。在仓库根目录用选定的虚拟环境运行 `python3 -m pip install -r better-open-montage/requirements-illustrated.txt` 安装 NumPy、OpenCV 等依赖，已有可用环境直接复用。`lib` 和 `scripts` 是仓库内的模块，不要从 PyPI 安装同名包。只建目录或预览普通缓存清理可用标准库，核查视频缓存需要 ffprobe。

连续性入口内部调用 `film_timing.py` 核对时间线、`film_layers.py` 核对分轨，返修子命令由 `revision_quality.py` 和 `revision_compare.py` 生成验收结论与对照。`film_recordings.py` 由归档、目录验证和录音核对共用。`revision_merge.py` 核验已确认试片的合入范围，`film_retire.py` 处理获准移走的过期试片。无需单独执行这些模块。

## 制作流程

1. 找到本 Skill 的真实目录，向上两级定位 better-office-work 仓库。按当前阶段查[操作与数据示例](references/workflow.md)。用同一检出的 `better-open-montage`，按其 [AGENTS.md](../../better-open-montage/AGENTS.md)、[本地流程](../../better-open-montage/docs/local-workflow.md) 对应章节与 cinematic 的研究、方案、费用、分镜及验收流程工作，采用 `extensions.custom_scripts`。独立 CLI 不会自动写入导演工作台的阶段状态。
2. 新建项目或整理旧工程时，先按[项目目录、素材归档与离线浏览](references/project.md)运行 `film_project.py`。新作创建共用资源和分集目录，整理时先预览清单，保留原始路径、已采用版本与分轨。仅做整理时完成目录校验和浏览器复核即可。
   - 先复用已有项目。只有故事时，用 `lianhuanhua-book` 制作并审核。已有书时，确认书名、版次、页数、关键情节和改编声明，导出已审包。已有 `<工作目录>/plan.json` 时从该工作目录续做。已有成片只要封面时，直接交给 `video-multi-release`。
   - 先分清原画运镜、图生动作和已有成片复核。含生成动作或指定生成占比时，按[工程分工与分辨率试镜](references/production.md)用 `film_trials.py` 准备试镜，先试关键镜头，再按镜头选档。
   - 同角色跨页、多镜头、补镜、换声或局部回退时，先按[镜头连续性与分层返修](references/continuity.md)核对最后采用版。有计划时用 `film_continuity.py prepare` 建角色、镜头交接和修订表。区分脸糊和身份走样，按前后镜核对支点、遮挡及衣物道具。
3. 选配音模式。用户明确说“多角色配音”“多人配音”“不同人物的声音要能区分”“按角色分别试听”等时，按[多角色配音](references/multi-voice.md)执行，新建项目用 `init --multi-voice`。旁白和男女角色分别选声。新增男反派优先试用[男反派默认候选库](references/multi-voice.md#男反派默认候选库)，内含四个音色和六条已确认的原速样音。要求自然口语、年龄变化、情绪转折或同一角色跨场改变演法时，按[分场表演](references/scene-performance.md)配置 `performances`，并在场或单句指定 `performance`。普通配音、故事里有多人或明确说“不要多人配音”都不触发多角色模式。普通模式新项目男旁白和男角色沿用《鲁公女》男旁白、牛郎同款 `longanlufeng`。续作保留已有模式和选声，用户本次明确要求的调整优先。
4. 新项目用 `illustrated_film.py init` 起稿，可直接读旧旁白文本。逐场改 `<工作目录>/plan.json`，沿用通用程序。开头让人听见一件反常的事，关键处留动作和反应，收尾从一个具体的选择谈人情。按 [剪辑与构图经验](references/story.md) 核对。时长随叙事调整。
   - 新作定稿或用户要求改片尾时，按[片尾关注引导](references/workflow.md#片尾关注引导)用 `follow_cta.py` 读取本机 `follow_cta`。有引导词时在点评之后沿用原旁白声线读一次，同步字幕。未配置、留空或用户要求省略时不添加。其他局部返修保持原片尾。
5. 用 `speech` 离线预检。试音前读取 `~/.config/illustrated-film/preferences.json`。若 `token_plan_audition` 为 `true`，用户已长期授权新项目和续作使用现有千问 Token Plan 套餐试音、补试和核词，按[试音范围](references/workflow.md#试音范围)直接用 `--online`，无需逐次询问。用户本次的限制优先。首次试音含开头、转折、结尾。多角色覆盖所有出声者，重点句连听原音和片速。用户要求先听后配时，按已确认范围继续，未确认前停在样音。听查识别差异，尤其是人名和否定词。改一处只补相应录音。
   - 新作、续作和返修默认使用[干声对白与分轨混音](references/workflow.md#干声对白与分轨混音)。旁白和角色对白保持干声，环境音独立混合，关闭人声多重延迟、回声和混响。保留所有原始配音，按场句归档采用版及最终干声。按[录音完整性](references/project.md#录音完整性)复验回执、解码和场句，恢复人声单独标明来源。
6. 分镜先标全景、说话人特写、反应和回景。查看原图，为容易被裁掉的脸、手和道具填写 `keep_in_frame`。原画运镜用 `render --revision` 保存新版，默认把同页叠化转为连续运镜，保留每个特写。生成视频按项目原剪辑另存，保留镜头来源。按[抖动检查与修复](../../better-open-montage/skills/core/illustrated-motion.md)复核 `<渲染目录>/motion.json` 和 `motion-frames/` 的取景对照图，确认说话人的脸、动作及停留时间。仅同版标准 30 fps 快照可用 motion-check 和 motion-fix 另存，适用于同图重影、跳位及主体越界。用户反馈硬抖、回弹、突然变焦或背景晃动时，先按[硬抖动检查与局部修复](references/hard-jitter.md)核对成片时间和整段运镜。
   - 首帧图生视频优先用项目已选的本地 MacH3 批次入口。连环画视频的可见对白默认用[人脸跟踪、口型驱动和局部增强](references/face-performance.md)中的本地局部唇形方案。先看跟踪图，再按定稿干声逐镜输出并复测。LatentSync 等替代模型单独试镜，测试结果不自动替换默认方案。
   - 裁切人脸、放大特写或反馈脸糊时，按[原尺寸人脸检查及局部修复](references/face-detail.md)标注实际取景像素，检查整段持续模糊与瞬间失焦，按需另存修复并复测。
7. 对标准渲染和有时间线的旧档，先用[连续性检查](references/continuity.md)的 `check` 生成逐镜、逐句和跨镜口型表。每版成片都做[对白口型与配音检查](references/dialogue-rhythm.md)。按最终取景登记整片可见嘴部，包括旁白、静默和听者。按实际干声逐句核对发声人、开口、换气、停顿、收口、切镜和人物出场。预检启用 `--require-expression`，按同角色音量、情绪、重音和侧脸可见性设计张合和下颌运动。用导出画面重测。看不到、听不到或缺轨的部分单列，禁止用字幕、驱动数据或技术验收代替口型复核。
8. 按[成片动作与时间复核](references/delivery-review.md)读取 visual_review.json。最终运行 `illustrated_review.py --delivery`，同时提供成片、干声和实测口型清单。缺证据、未通过或只查画面时保留待复核状态，定位返修后另存复测。外部剪辑、提速版、可变帧率或自定义画幅直接用 illustrated_review.py 读取实际显示时间。必查 hard_jitter 和切点两侧。窗格等静物单独标 static_background。变速、重剪后重新核对，逐项记录人工判定。
   - 局部修改用 `frames` 抽取动作与切点两侧的源帧，用 `compare` 核对保留层。仅在用户要求独立人物声效时按[录音空档](references/continuity.md#独立人物声效与重混)核对或重混试听。更换画面、对白或时间线后重测受影响的层。
9. 新作交付或整理已有版本时，按[项目目录](references/project.md)登记最终使用的正片、字幕、图稿、声线和审片资料，复验目录和预览。分批配音、跨年龄换声或合并项目时，按[录音请求核对](references/scene-performance.md#录音请求核对)比对定稿与实际录音。检查同步报告和逐帧字幕，抽看片头、转折、动作、尾声和章节边界，听人声、换气、音乐及余音。保留旧版。返修同时交付原片与候选对照入口、逐镜结论、来源和回退依据。未过复核只能标试片或待核，不能宣称修完。交付 MP4、SRT、验收结果和未完成的复核项。需要封面或发布材料时交出该版整个目录。上传、存草稿、发布各按用户授权范围执行。
10. 发布交接前逐版检查原画、动作中间帧、片尾、封面、配音、字幕、文案及历史审核记录。涉及裸露、性暗示较强的亲密动作、血腥暴力或其他可能违反平台规则的内容，在发布配置写 `content_risk: sensitive`。风险待核实写 `uncertain`。两者均只允许本人可见。不能凭文件名「公开版」、用户确认发布原版或其他平台通过就降低风险。只有复核为普通内容才写 `standard`。按 [video-multi-release 的可见范围规则](../video-multi-release/references/release-behavior.md#visibility) 在提交前设置并回读「仅自己可见」，不支持或无法核实就停止，禁止先公开后修改。私密仍可能被审核。
11. 发布时遵循 [原创声明要求](../video-multi-release/SKILL.md#上传与发布)。符合条件的原创作品，有入口必须勾选并回读。加入合集、换片、换封面或恢复草稿后再次核实。有可用入口却无法确认选中时，暂停该平台提交。逐平台报告原创声明和 AI 标注状态。

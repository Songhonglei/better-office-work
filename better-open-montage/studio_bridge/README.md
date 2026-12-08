# OpenMontage 片场

片场把 Backlot 项目库、制作记录和 ai-video-gen 审片界面放在同一个本机入口。OpenMontage 的项目目录保存制作文件、草稿和审稿记录。独立创作入口沿用 ai-video-gen 的 MySQL。

## 源码和项目目录

| 位置 | 内容 |
| --- | --- |
| [ai-video-gen 工作台分支](https://github.com/Songhonglei/ai-video-gen/tree/codex/usable-video-studio) | 独立创作页和审片台。审片路由、编辑与生成面板在 `src/app/openmontage/[projectId]/` |
| `better-open-montage/studio_bridge/` | 本机 HTTP 入口、项目文件适配、草稿和审核、可恢复单镜任务 |
| `better-open-montage/studio_bridge/ui/` | 项目库、Backlot 主题与静态资源 |
| `better-open-montage/backlot/`、`lib/`、`scripts/mach3_batch.py` | 原制作看板、制作检查点和本机生成批次 |
| `OPENMONTAGE_PROJECTS_DIR` | 正式项目数据。默认是当前 OpenMontage 检出下的 `projects/`，也可以指向原有项目目录 |

源码仓库各自独立。项目目录、素材、生成回执、成片、数据库、模型和凭据保存在本机。

## 启动

在两个源码仓库分别检出工作台分支。

```bash
git clone --branch codex/usable-video-studio https://github.com/Songhonglei/ai-video-gen.git
git clone --branch codex/openmontage-local-workbench https://github.com/Songhonglei/better-office-work.git
```

**终端一 · 前端**。在 `ai-video-gen` 下安装 Node 依赖。如果也使用图片轮播与 HTML 动画，按 [前端 README](https://github.com/Songhonglei/ai-video-gen/blob/codex/usable-video-studio/README.md) 配置 MySQL 与生成服务。

```bash
npm ci
export NEXT_PUBLIC_STUDIO_BASE=/studio
export STUDIO_DIST_DIR=.next-workbench
npm run build
npm run start -- --hostname 127.0.0.1 --port 33322
```

**终端二 · OpenMontage**。在 `better-office-work/better-open-montage` 下安装后端依赖并启动网关。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r studio_bridge/requirements.txt
# 使用已有项目时，将下面的示例值改为现有 projects 的绝对路径。
# export OPENMONTAGE_PROJECTS_DIR="/absolute/path/to/OpenMontage/projects"
.venv/bin/python -m studio_bridge --port 4750
```

用 [127.0.0.1:4750](http://127.0.0.1:4750/) 打开项目库。若前端使用其他本机端口，设置 `OPENMONTAGE_STUDIO_UPSTREAM`，默认是 `http://127.0.0.1:33322`。两项服务均监听本机回环地址。

| 地址 | 用途 |
| --- | --- |
| `/` | 项目库 |
| `/?view=legacy`、`/?view=series` | 原项目库、系列 |
| `/p/<项目>` | 原 Backlot 制作看板 |
| `/studio/openmontage/<项目>` | 审片、改稿和单镜生成 |
| `/studio` | ai-video-gen 独立创作 |
| `/api/health`、`/api/openmontage/health` | 项目根目录及网关目标 |
| `/api/openmontage/generation` | 本机 MacH3 节点状态 |

## 续做与恢复

- 标准管线使用已有检查点写入逻辑，审片台记录需要重做的下游检查点及其旧哈希。重新完成阶段后，新检查点会取代旧记录。
- 分章项目可对选定的帧计划保存一份新版本。应用后的 `studio-review/latest.json` 记录 `newPlan`、涉及镜头和待做的工作，制作时以该份计划和项目的审核记录为准。已完成的过往成片可在预览菜单查看。
- 新样音按钮取用项目已有的正式样音请求配置，同一请求有运行回执，密钥由 OpenMontage 原有语音工具加载。
- 修改前的 JSON 快照位于 `studio-review/revisions/<修订>/previous`。如果系统突然退出留下 `studio-review/pending.json`，先从其中确认涉及文件和备份，核对修改期间是否有外部写入，再恢复或确认已写入的文件。检查无误后清除该回执，即可继续写入。
- 入口故障时，分别打开 Backlot 的直接端口和现有独立创作入口。此时本地制作脚本继续读取合并后的项目目录。

## 片场日常操作

- 项目库可以筛选待审与待制作项目，并从新建菜单创建 OpenMontage 项目、图片轮播或 HTML 动画。OpenMontage 工作区的项目标识由本机服务分配。
- 审片区按项目、剪辑计划和镜头保存浏览器草稿。版本变动后比较原文、目前原文和改稿，确认后再保存；后端通过 If-Match 校验。待应用草稿需要逐条应用或归档，才可通过分镜阶段。
- 打开「生成这一镜」检查本机 MacH3 节点、生成提示词和模式，再手动加入队列。项目里已保存的原镜头提示词会优先载入，也可在发送前编辑。任务记录在 `studio-review/shot-jobs/`，实际批次和 ComfyUI 回执仍在 `artifacts/mach3-batches/`。刷新或重启服务后，回到原镜头可继续查询。
- 候选需在工作台预览并确认采用。标准项目更新素材清单，素材检查点待复核，剪辑与合成按原管线继续。分章项目保存一份新帧计划，旧成片随时可看。收取未完成、文件有变或时长不足时，工作台会阻止采用。

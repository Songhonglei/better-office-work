# 本地工作流维护与上游升级

本地修正过的 OpenMontage 是工作流源；`better-office-work/better-open-montage`
保存经过资源过滤的可维护副本。上游只作为依赖来源，不用上游宣传页或原目录覆盖本地修复。
本目录内的 `.cursor` 和 `.github`（含所有新增子文件）同时从本地导出及上游补丁排除；
该规则只作用于 `better-open-montage`，不处理外层仓库根目录的 `.github`。
公共 Skills 仅在 `.agents/skills` 维护；`.claude/skills` 是指向它的相对目录链接。
本地同步保留链接，上游更新排除旧的 Claude 技能副本，避免去重后再次长回两份。

已确认裁剪的 Manim / HyperFrames 示例及转换测试语料由 `excluded_path_globs` 排除。
18 组 HeyGen 参考文档的正文统一保存在 `.agents/skills/heygen/references/`；
`reference_redirects` 声明的 23 个旧路径由同步脚本生成轻量入口，上游补丁跳过这些旧副本。
公共正文仍可正常合并更新，不冻结整套供应商指南；原有引用入口继续可读。

原 [AGPLv3 许可证](../LICENSE) 保留；源版本和资源规则见 [UPSTREAM.json](../UPSTREAM.json)。

## 先修本地，再同步

本地完成代码、Skill 和制作步骤的修正并验证后，从 better-office-work 根目录运行：

```bash
python3 better-open-montage/scripts/sync_local_workflow.py --source <本地OpenMontage目录>
python3 better-open-montage/scripts/sync_local_workflow.py --source <本地OpenMontage目录> --apply
```

依赖只有 Python 3.10+ 标准库和 Git。默认只预览；`--apply` 同步源码、配置样例和测试，
删除目标中已跟踪但不再属于导出范围的旧文件，不改源目录、不自动提交或推送。
Key、projects、虚拟环境、模型、node_modules 和缓存不会导出；目标有未提交的已跟踪
修改时停止，避免覆盖直接在目标上做的修复。目标之外的文件不作处理。

资源规则明确排除上游视频、宣传截图、外部 Skill 附带的示例图片/音效及重复的
Ink Theater 示例包；保留程序、管线、字体和运行时代码。裁掉的示例不承诺可直接播放，
资源清单见 [pruned-resources.json](pruned-resources.json)，需要时在独立上游 checkout 取用。

验证同步目录后，只提交本次目录变更：

```bash
cd better-open-montage
.venv/bin/python -m unittest tests.tools.test_media_sync tests.tools.test_upstream_update tests.tools.test_local_workflow -v
cd ..
git diff --check
git add -A -- better-open-montage
# 检查暂存差异后再提交、推送；不会携带其他目录未提交的修改。
```

## 上游补丁升级

固定 `UPSTREAM.json.imported_commit` 为基线，以完整 blob SHA 的 Git 三方补丁合并更新。
过滤规则同时用于本地导出和上游更新；本地 README / 工作流入口属于 local-owned 文件，
上游的宣传案例和示例素材不会因更新重新进入本目录。

从 better-office-work 根目录的干净工作区创建升级分支；上游 checkout 应是另一份
官方仓库。获取新版本需要网络，准备补丁本身不联网，也不自动应用：

```bash
git switch -c upgrade/openmontage-YYYYMMDD
git -C "$UPSTREAM_CHECKOUT" fetch origin main
python3 better-open-montage/scripts/prepare_upstream_update.py \
  --upstream-checkout "$UPSTREAM_CHECKOUT" --target-ref origin/main \
  --output /tmp/openmontage-upgrade.patch
# 核对补丁及其 .json 中的版本、排除资源和变更清单后：
git apply --3way --directory=better-open-montage /tmp/openmontage-upgrade.patch
```

补丁输出已存在时拒绝覆盖；空补丁无需应用。冲突按文件处理，保留本地同步规范、
Token Plan 路径、旁白对齐和 CaptionOverlay 修复，不用整个上游目录替换。

运行上述回归并检查当前工作流的真实渲染。验证后才更新 `imported_commit` 为补丁清单的
`target_commit`，并更新资源清单；`import_date` 保持首次导入日期。核心代码保留不等于
所有可选提供商或被裁掉素材的演示均已经验收。

后续仍以本地工作流为源维护：将验证通过的升级及修复回到本地源目录，再按同一规则导出。
不要让两份目录长期各自修改而未对齐。

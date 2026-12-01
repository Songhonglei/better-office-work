# 上游来源与精简升级

上游：https://github.com/OpenMontageInc/OpenMontage （分支 `main`）。
首次导入基线：`fecb9a1e3cc23ef84de30b272059457a427f16f8`。
来源、导入日期、当前基线及省略的视频清单见 [UPSTREAM.json](../UPSTREAM.json)。

## 为什么使用过滤源码快照

用户要求省略上游示例视频并精简 Git 历史，因此不导入携带这些大文件的上游父提交。
本目录保留程序源码、Skills、测试和必要的小型资源；省略视频，不是子模块，也不是
GitHub 原生 Fork 仓库。原 [LICENSE](../LICENSE)、版权和第三方声明保留，上层仓库
的 MIT 声明不覆盖这里的原许可证。

固定 `imported_commit` 作为原始基线，以完整 blob SHA 的 Git 三方补丁合并上游更新，
保留本地增强。不要直接导入完整上游历史或用完整目录覆盖，否则会重新引入大视频或
覆盖同步修复。升级时同时检查依赖和被过滤资源，不能仅凭补丁应用成功宣称兼容。

## 依赖

更新准备脚本仅需 **Python 3.10+ 标准库、Git、一个官方上游 Git checkout**。
准备补丁本身不联网；获取新上游版本需要网络。视频同步回归的独立依赖见
[最小安装说明](../BETTER_OPEN_MONTAGE.md#依赖与安装)。

## 准备并应用更新

先保存并提交工作区修改，在 `better-office-work` 根目录创建升级分支：

```bash
git status --short
git switch -c upgrade/openmontage-YYYYMMDD
# UPSTREAM_CHECKOUT 为另一份官方上游 clone；可复用原有 OpenMontage 目录。
# 首次没有时，在 better-office-work 之外 clone 官方仓库。
git -C "$UPSTREAM_CHECKOUT" fetch origin main
python3 better-open-montage/scripts/prepare_upstream_update.py \
  --upstream-checkout "$UPSTREAM_CHECKOUT" \
  --target-ref origin/main \
  --output /tmp/openmontage-upgrade.patch
# 先看补丁及 /tmp/openmontage-upgrade.patch.json 的基线、目标、变更/排除清单。
git apply --3way --directory=better-open-montage /tmp/openmontage-upgrade.patch
```

脚本自动读取 `UPSTREAM.json.imported_commit`，不硬编码永远不变的旧版本，按扩展名
排除视频（包含大小写变体）。它不修改工作区、不更新基线、不自动 commit/push；
输出已存在时拒绝覆盖，避免误用旧补丁。没有变动时输出空补丁，不必应用。

若出现冲突，逐项处理并保留本地同步规范、验证脚本和 CaptionOverlay 控制；检查
`git status`、解决冲突后 `git add` 对应文件。不要用上游整目录覆盖。正式应用前应有
干净工作区和升级分支，便于检查/放弃升级，不在脏工作区执行宽泛的恢复命令。

## 验证后记录新基线

运行最小回归：

```bash
cd better-open-montage
.venv/bin/python -m unittest tests.tools.test_media_sync tests.tools.test_upstream_update -v
cd ..
git diff --cached --check
```

Remotion 路线还需实际渲染字幕样片，按同步 Skill 检查最终音轨、字幕边界和画面语义。
确认上游变更和本地增强均正确后，将补丁 JSON 中的 `target_commit` 写入
`UPSTREAM.json.imported_commit`，同时更新 `excluded_videos` 为补丁 JSON 的清单；
`import_date` 保持首次导入日期。再将代码、元数据和验证结果一起提交并评审升级分支。
未验证或回归失败时不要把基线更新记录写成“升级验收通过”。

## 按需恢复示例视频

在记录的上游提交中按 `excluded_videos[].path` 找到原文件，或从独立上游 checkout
取出相应 Git blob 后放回原位置。这些文件已被 `.gitignore` 排除，仅用于本地示例。
恢复时核对清单中的 Git blob SHA；默认不通过 `git add -f` 将其重新带回公共仓库。

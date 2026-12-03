# 从项目初始化到交付

## 目录

```text
stories/<slug>.json
styles/<style>.txt
assets/images/<slug>/
  cast/                        人物定妆照
  _raw/                        旧编号输入（00-封面.png 等）
  prompts/NN.txt               当前提示词
  progress.json                 页级状态、细节审核、选中版本、ComfyUI 任务与时间
  edit-inputs/<job-id>/        局部裁图、蒙版、输入工作流、模型输出
  partner-jobs/<job-id>/      Partner Node 的请求快照与下载图
  openai-jobs/<job-id>/       OpenAI Images API 的请求快照与下载图
  versions/NNN/<version-id>/
    original.image             原始生成文件（原字节）
    render.jpg                 输出成品
    prompt.txt                 对应提示词
  NNN.jpg                      当前选中成品
pipeline/                      可复用脚本
templates/                     阅读器
site/                          仅构建产物
```

## 命令

```bash
python pipeline/make_prompts.py --slug my-book
python pipeline/make_prompts.py --slug my-book --page 3
python pipeline/post_process.py --slug my-book
python pipeline/progress.py --slug my-book import --page 3 --file candidate.png --backend manual --candidate
python pipeline/progress.py --slug my-book status
python pipeline/progress.py --slug my-book checklist --page 3
python pipeline/progress.py --slug my-book versions --page 3
python pipeline/progress.py --slug my-book reject --page 3 --note "视线错误"
python pipeline/progress.py --slug my-book rollback --page 3 --version VERSION
python pipeline/progress.py --slug my-book approve --page 3 --note "逐项核对通过" --checks-file review-03.json
python pipeline/verify.py --slug my-book --require-approved
python pipeline/build_site.py --require-approved
python pipeline/serve.py 8788
```

`--backend` 是自由字符串，只记录来源（`manual`、`imagegen`、`comfyui` 都行），不参与验收。用 Agent 内置出图时写 `imagegen`，流程见 [Agent 出图](agent-imagegen.md)。

## 逐页审核记录

`checklist --page N` 输出一个数组。复制该页对象的 `results`，把每项改为实际观察结果，保存为审核 JSON。可用 `--version` 查看候选稿的清单。若清单还有自定义检查，逐项加入同一个对象。

```json
{
  "scene": {"status": "pass", "note": "画面可见山路通向树下，与分镜动作一致。"},
  "composition": {"status": "pass", "note": "横幅画面两侧保留山坡景物，与邻页比例一致。"}
}
```

批准要求所有规则的状态为 `pass`，并各自有可见观察记录。候选审核后加 `approve --version <版本> --select` 选用，正式阅读稿从建站命令更新。

## 进度恢复

状态：missing、untracked、generating、pending、approved、rejected、stale、missing_or_changed。状态从指纹与选中图片实时判断，脚本退出和重启后保留记录。回退不会删除历史；过时版本仍是 stale。手工导入图片的提示词对应关系由导入者确认，历史输入来源记为 legacy-import。已有成品无版本记录时，重新导入原图、视觉审核后才能交付。原始图片保留，不在原文件上裁剪。

重复相同原始页码会在写入前报错。ComfyUI 每次推理一张图，等待时可以审完工页。用命令行操作进度和版本目录，保持系统写入协调。ComfyUI 超时后按任务 ID 续作。本地 Qwen 任务可在确认已结束后使用 `forget-job`。付费任务在核对终止状态和账务后用 `settle-paid` 结案。

## 验收、预览、发布

`verify.py` 严格校验分镜、图片尺寸、实际解码、体积、缺图、多余页、状态。省略 --require-approved 仅供程序预览，不能宣称视觉验收通过。建站前完整预检所有作品，并重新生成到独立目录，替换旧站，避免旧资源污染。构建失败保留上次成功站点。CSS/JS/图片 URL 使用内容哈希。

把 site/ 目录作为静态站部署，部署前使用 --require-approved，不自动发布。页面使用 0 封面、连续正文、深链接 #p12。网站不复制原图、定妆照、工作流或版本记录。

## 迁移

- 在副本更新 `pipeline/`、`templates/` 和 `workflows/` 中的运行文件。自定义工作流、样式和模板保留后逐项合并。保留故事、图片、`progress.json`、版本归档和待跑任务。用 `status` 对照原选稿和审核状态，成书后再切换正式项目。

- 方图画册重制为原生横版时，保留旧项目，在新目录复制分镜及角色参考。把生成与交付设为同宽高比，启用 `output.fit: "strict"`，再跑横版样张和逐页审图。导入会检查旧方图的比例。

- v1.0 原始素材与图片目录可保留；重新从 raw 导入建立版本记录。
- 文件名 NN-页名.txt 改为 NN.txt，避免标题改名导致旧文件误用。
- --cut/--quality 参数迁移至 story.output，保证处理和验收共享同一规格。
- 页数含封面。用户明确指定整数或范围时写入 `page_count`，验收与建站按该字段核对；未指定默认 12–20 页。允许分镜尚未完成时拼 prompt 和导入，但验收/建站要求整本完整。
- 所有生成物放项目目录；预览不用上传，正式发布须取得用户许可。

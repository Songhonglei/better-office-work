# 有声连环画的发布材料

已有 OpenMontage 成片时复用母版、音轨和字幕。仅需封面时到本地材料为止。此路径只需要 Python 3.10+ 和 Pillow 10+。

0. 为对应成片在配置顶层填写 `"content_risk": "sensitive"`、`"uncertain"` 或 `"standard"`。见[可见范围判定](release-behavior.md#visibility)。缺省按未确定风险处理。打包后各平台的 `CONTENT_RISK` 应保留到实际提交，人工接管也必须遵守。敏感原版即使已获发布授权也仅自己可见。
1. 复制 [配置示例](illustrated-example.json) 至项目。按本篇换字体路径、书名、系列、三组短句 hook、标题 title、正文 desc、话题数组 topics。避免跨平台引流。建议标题控制在抖音 30、小红书 20、视频号 16 字以内，脚本按此上限检查。改编与扩写信息保留在合适位置。
2. 选择两张已许可、清晰、无字的原图。`portrait` 为 3:4，主脸在中上，底部留标题区，`landscape` 为 4:3，主体偏右、左侧留字。路径相对配置文件。竖排标题可用 `"column":"right"` 改放右侧。横图、竖图要分别选，额外窄裁与宽裁检查人物及凭据等关键物。无合适原图，先取本篇其他已审页或用获准的出图工具另做底图。
3. 在 Skill 目录运行。`EDITION` 是 `edit/renders/v1` 一类已验收目录，`OUT` 须为新目录。只接受通过同步与成片验收且指纹相符的版本。早期《鲁公女》一类无新式回执的旧片，用 `--sync "$PROJECT/verification/media-sync-check.json"` 替换 `--edition "$EDITION"`，旧报告中的视频和 SRT 路径须仍有效。

```bash
"$PY" scripts/illustrated_release.py --edition "$EDITION" --config "$PROJECT/release.json" --out "$OUT"
```

4. 看 `covers/_check/covers.png` 与 `small.png`，再看原图。抖音主封面 3:4、横封面 4:3，小红书 3:4，视频号 3:4。另备抖音、视频号 9:16 和分享卡 16:9。确认人脸、书名、完整字形、缩略图辨识度及平台遮挡。更换底图或文案重出新版。封面比例不改变母版画幅。
5. `upload.json` 仅含本地路径、指纹、分平台环境字段，不含发布指令。只做封面就交付图片与复核图。获得对应操作授权后，按 [发布流程](../workflow-details.md#platforms) 和 [原创声明要求](../SKILL.md#上传与发布) 核对平台、账号、原创声明、AI 标注、视频、文案与封面。复查指纹，每次只将 `platforms` 下选定平台的字段作为环境变量传给 `bash scripts/release.sh`，另指定获准的 MODE。禁止 eval。`MAX_VIDEO_MB=0` 保留已验收母版，如需副本，按[上传画质与复核](release-behavior.md#upload-quality)单独转码并重验，更新对应平台的视频路径与指纹。
6. stage 已经上传。上传、草稿、发布分别记录。特别核对小红书自定义封面是否真正生效，失败时保留现场，避免重复上传或把默认首帧当成定制成功。逐平台回读状态和作品链接。

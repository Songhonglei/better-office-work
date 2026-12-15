---
name: imagegen-batch
description: >-
  当用户需要批量生成系列配图、封面或插画时，用 ImageGen 分批出图、验样并核对归档。首次或风格未定先确认一张样片。
slug: imagegen-batch
displayName: ImageGen Batch — 批量生图先验样（防覆盖 / 避水印 / 归档）
version: 1.8.0
python: [PIL]
---

# ImageGen 批量生图

- **Version**: 1.8.0
- **License**: MIT
- **Author**: Evan Song · [github.com/Songhonglei](https://github.com/Songhonglei)
- **Repository**: https://github.com/Songhonglei/better-office-work/tree/main/skills/imagegen-batch

需要一组配图时，先确定用途、数量、风格和输出目录。首次使用或风格未定只出一张样片，得到确认后再批量。保留用户指定的尺寸和交付范围。

## 依赖与流程

1. 先读[验样顺序](workflow-details.md#sample)、[依赖](workflow-details.md#deps)和[工具行为](workflow-details.md#tools)。确认实际可用的生图工具及其输出方式。按需看[风格库](references/style-library.md)。
2. 按[提示词规范](workflow-details.md#prompts)设置每张图的唯一标识，遵守[批量策略](workflow-details.md#batch)。先核实每次实际输出再改名，防止覆盖。
3. 按[归档步骤](workflow-details.md#archive)写 manifest 和配图说明。接续时沿用验样目录，核对已确认样片、清单和实际文件，只补缺图或重做未通过的图。失败按[重试上限](workflow-details.md#retry)处理，不能用重复图片补数。
4. 依据[交付检查](workflow-details.md#deliver)逐张核对数量、归位与使用位置。根目录只留定稿，每批附 `$RUN/配图说明.md`，过程版本进 `_drafts/`。仅在明确要求时按[相框步骤](workflow-details.md#frame)使用 `scripts/add_frame.py`。

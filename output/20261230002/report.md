# Issue #6 图片转可编辑 PPT 处理报告

- 任务目录：output/20261230002/
- 状态：succeeded
- 创建时间（Asia/Shanghai）：2026-12-30T22:31:54+08:00
- 更新时间（Asia/Shanghai）：2026-12-30T22:31:54+08:00

## 输入图片
| 序号 | 原始文件名 | 标准化文件名 | 字节数 |
| --- | --- | --- | --- |
| 1 | Snipaste_2026-12-28_16-41-58-crop | image_001.jpg | 508614 |
| 2 | Snipaste_2026-12-28_16-42-17-crop | image_002.jpg | 540920 |

## 输出文件
- 最终 PPTX：`result.pptx`（966654 bytes）
- 预览目录：`preview/`（2 张）
  - `preview/slide_001.png`
  - `preview/slide_002.png`
- 处理报告：`report.md`
- 任务清单：`manifest.json`

## 质量检查
- 是否通过：True
- 页数：2
- 可编辑元素数：25
- 图片元素数：33
- 预览渲染器：python-pptx+pillow_composite (LibreOffice 不可用)
- 质检告警：preview_degraded:fallback_structural

## 转换环境
- 转换引擎：fallback
- 是否降级：True
- 缺失模型配置：SAM2_MODEL, LAMA_MODEL, GROUNDING_DINO_MODEL
- 上游组件就绪：False
- 模型环境变量：
  - SAM2_MODEL：未设置
  - LAMA_MODEL：未设置
  - GROUNDING_DINO_MODEL：未设置
- 环境告警：torch_missing, ocr_missing, runtime_models_missing:SAM2_MODEL,LAMA_MODEL,GROUNDING_DINO_MODEL, preview_degraded:libreoffice_missing

## 任务清单
- [x] parse: done
- [x] convert: done
- [x] qa: done
- [x] archive: done
- [ ] publish: pending

## 转换与预览说明
- 已检查项目内固定版本上游组件 `DSY-Xueai/image2editable` v0.2.0（commit `1a2ee66f99a534de2a88bb44d9358154748045ce`，MIT）及官方 Skill；本机缺少 `torch`、OCR、LibreOffice，且 `SAM2_MODEL`、`LAMA_MODEL`、`GROUNDING_DINO_MODEL` 均未配置，上游运行时未就绪。
- 转换通过适配器 `auto` 模式调用本地确定性降级引擎（`engine=fallback`，`degraded=true`）；未将整张原图作为整页背景，页 1/页 2 分别包含 8/17 个原生可编辑矩形，以及 13/20 个独立裁剪图片组件。
- 由于 OCR 不可用，文字与细线条保留为独立图片组件，未转换为原生文本框；后续配置 OCR 与模型权重后可重新执行上游路径转换。
- 两张输入按正文顺序 [1,2] 生成 2 页并合并为 `result.pptx`，对象结构与覆盖检查通过（整页图片覆盖率分别为 0.4524 与 0.3436，均低于 0.9 阈值）。
- 因 LibreOffice 不可用，页面预览基于 PPTX 对象用 python-pptx+Pillow 合成（原 QA 结构化降级预览告警 `preview_degraded:fallback_structural` 已保留）。

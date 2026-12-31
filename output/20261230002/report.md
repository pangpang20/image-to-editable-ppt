# Issue #6 图片转可编辑 PPT 处理报告

- 任务目录：output/20261230002/
- 状态：succeeded
- 创建时间（Asia/Shanghai）：2026-12-30T22:31:54+08:00
- 更新时间（Asia/Shanghai）：2026-12-31T10:29:50+08:00

## 输入图片
| 序号 | 原始文件名 | 标准化文件名 | 字节数 |
| --- | --- | --- | --- |
| 1 | Snipaste_2026-12-28_16-41-58-crop | image_001.jpg | 508614 |
| 2 | Snipaste_2026-12-28_16-42-17-crop | image_002.jpg | 540920 |

## 输出文件
- 最终 PPTX：`result.pptx`（220535 bytes）
- 预览目录：`preview/`（2 张）
  - `preview/preview-001.png`
  - `preview/preview-002.png`
- 处理报告：`report.md`
- 任务清单：`manifest.json`

## 质量检查
- 是否通过：True
- 页数：2
- 可编辑元素数：110
- 原生文本框数：104
- 图片元素数：17
- 预览渲染器：fallback_structural
- 质检告警：preview_degraded:fallback_structural

## 转换环境
- 转换引擎：fallback
- 是否降级：True
- OCR 引擎：rapidocr
- 原生文本框数：104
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

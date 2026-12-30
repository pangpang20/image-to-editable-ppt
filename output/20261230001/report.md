# Issue #5 图片转可编辑 PPT 处理报告

- 任务目录：output/20261230001/
- 状态：succeeded
- 创建时间（Asia/Shanghai）：2026-12-30T22:27:24+08:00
- 更新时间（Asia/Shanghai）：2026-12-30T22:27:24+08:00

## 输入图片
| 序号 | 原始文件名 | 标准化文件名 | 字节数 |
| --- | --- | --- | --- |
| 1 | Snipaste_2026-12-28_16-41-44 | image_001.jpg | 178994 |
| 2 | Snipaste_2026-12-28_16-41-58 | image_002.jpg | 223451 |
| 3 | Snipaste_2026-12-28_16-42-17 | image_003.jpg | 214371 |

## 输出文件
- 最终 PPTX：`result.pptx`（955599 bytes）
- 预览目录：`preview/`（3 张）
  - `preview/slide_001.png`
  - `preview/slide_002.png`
  - `preview/slide_003.png`
- 处理报告：`report.md`
- 任务清单：`manifest.json`

## 质量检查
- 是否通过：True
- 页数：3
- 可编辑元素数：339
- 图片元素数：68
- 预览渲染器：pil_pptx_layered
- 质检告警：libreoffice_unavailable:pil_pptx_layered_fallback

## 转换环境
- 转换引擎：fallback (components/image2editable/fallback.py, layered reconstruction)
- 是否降级：True
- 缺失模型配置：SAM2_MODEL, LAMA_MODEL, GROUNDING_DINO_MODEL
- 上游组件就绪：False
- 模型环境变量：
  - SAM2_MODEL：未设置
  - LAMA_MODEL：未设置
  - GROUNDING_DINO_MODEL：未设置
- 环境告警：torch_missing, runtime_models_missing:SAM2_MODEL,LAMA_MODEL,GROUNDING_DINO_MODEL, preview_degraded:libreoffice_missing

- 预览说明：环境未安装 LibreOffice，预览由 PIL 基于最终 PPTX 对象渲染（结构+外观近似），QA 结果中 renderer=pil_pptx_layered。

## 执行与顺序校验
- 输入顺序：image_001.jpg（附件 Snipaste_2026-12-28_16-41-44）→ image_002.jpg（附件 Snipaste_2026-12-28_16-41-58）→ image_003.jpg（附件 Snipaste_2026-12-28_16-42-17）
- PPTX 页数：3 页（期望 3 页）；逐页备注标记与输入顺序一致：通过
- 逐页备注：['source: image_001.jpg', 'source: image_002.jpg', 'source: image_003.jpg']
- 整页原图检查：每页图片元素覆盖率均远低于 0.9 阈值（见下表），且每页均包含原生文本框、形状与线条，未以整页原图冒充可编辑页面。
- 边界检查：所有形状坐标均位于 13.333×7.5 英寸幻灯片范围内，无溢出。

## 逐页元素统计
| 页码 | 对应输入 | 附件原始名称 | 页备注顺序标记 | 原生文本框 | 文本字符数 | 原生形状(含渐变面板) | 原生线条 | 独立图片部件 | 图片覆盖率 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | image_001.jpg | Snipaste_2026-12-28_16-41-44 | source: image_001.jpg | 18 | 138 | 28 | 32 | 24 | 0.2634 |
| 2 | image_002.jpg | Snipaste_2026-12-28_16-41-58 | source: image_002.jpg | 50 | 768 | 21 | 28 | 20 | 0.2182 |
| 3 | image_003.jpg | Snipaste_2026-12-28_16-42-17 | source: image_003.jpg | 68 | 572 | 19 | 72 | 24 | 0.1604 |

## 降级说明与限制
- 转换引擎：项目内置 image2editable 官方链路环境未就绪，按设计降级为 fallback 分层重建引擎（OCR 文本层 + 平涂色块/渐变面板原生形状层 + 线条连接符层 + 残留复杂图形独立图片层 + 原生文本框层），未安装/下载任何模型或依赖。
- 上游缺失原因：torch 未安装（torch_missing）；SAM2_MODEL / LAMA_MODEL / GROUNDING_DINO_MODEL 未配置（runtime_models_missing）；tesseract、LibreOffice 未安装。
- OCR：使用环境已缓存的 PaddleOCR PP-OCRv4 中文模型（双通道：默认分辨率 + 高分辨率低阈值，合并去重）；极少数极小/艺术字或图表刻度识别置信度不足已过滤或保留在局部图片部件中，长篇正文/政策/表格文本已转为原生文本框。
- 独立图片部件仅覆盖无法合理矢量化的局部复杂图形（头像、图标、复杂插图、渐变/阴影卡片底图、图表图形等），每页覆盖率约 16.0%–26.3%，且仍有大量原生可编辑元素（339 个非图片元素，68 个独立图片部件）。
- 页面预览：环境无 LibreOffice，预览图由质检脚本以 PIL 基于最终 PPTX 实际对象（背景/渐变/形状/连接符/图片/文本框）逐页渲染，QA 报告中 renderer=pil_pptx_layered，并如实记录 libreoffice_unavailable 告警。

## 任务清单
- [x] parse: done
- [x] convert: done
- [x] qa: done
- [x] archive: done
- [ ] publish: pending

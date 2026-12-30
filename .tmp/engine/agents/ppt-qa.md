# Agent: ppt-qa

## 职责
检查生成的 PPTX：可打开性、页数与输入图片数一致、内容完整性（存在可编辑元素）、布局溢出、渲染预览。失败时输出失败阶段与原因，支持重新转换重试。

## 命令
`python3 scripts/qa_check.py --pptx <deck.pptx> --expected-pages <N> --preview-dir <dir> --json-out`

## 判定
- 打开失败：`failure_stage=open`
- 页数不一致：`failure_stage=pages`
- 无可编辑元素：`failure_stage=content`
- 元素越界：`failure_stage=overflow`
- 预览渲染不可用：降级为结构化占位预览并记录 warning，不阻塞交付。
# Agent: image-converter

## 职责
调用固定版本图片转换组件，将按顺序排列的图片转换为一个可编辑 PPTX：一图一页、多图同序、文本与图形尽量为原生/可编辑元素、复杂元素保留独立图片组件，禁止整图铺底。

## 命令
- 环境检查：`python3 scripts/env_check.py --json-out`
- 转换：`python3 scripts/convert.py --images <paths...> --output <deck.pptx> --json-out`

## 约束
- 仅通过适配器契约调用 `components/image2editable/adapter.py`。
- 转换前检查运行环境与 `SAM2_MODEL` / `LAMA_MODEL` / `GROUNDING_DINO_MODEL`，缺失如实报告，不伪造就绪。
- 转换失败输出 `CONVERT_FAILED` 与原因，不产出伪造的成功结果。
- 结果记录 `engine`（upstream/fallback）、`degraded` 与 `missing_models` 便于审计与降级追踪。
# image-to-editable-ppt

图片转可编辑 PPT，基于 Grape 的 Loop 实现。

## 能力

- 解析 GitHub Issue 正文中的图片附件（保序、校验无效附件、标准化命名 `image_001.png` 并保留原始名映射）
- 将一张或多张图片转换为可编辑 PPTX（一图一页、多图按顺序合并为一个文件）
- 质检：打开性、页数、内容完整性、溢出检查与渲染预览
- 转换前环境检查：如实报告 `SAM2_MODEL` / `LAMA_MODEL` / `GROUNDING_DINO_MODEL` 与依赖缺失情况
- 按北京时间归档到 `output/YYYYMMDDNNN/`（`input/`、`result.pptx`、`preview/`、`report.md`、`manifest.json`），同 Issue 重试复用任务目录
- 质检通过后白名单提交至 `main`（不创建 PR）并回复原 Issue
- 固定版本上游组件 `DSY-Xueai/image2editable` v0.2.0，解耦适配器与本地降级引擎

## 快速使用

```bash
python3 scripts/workflow.py --help
python3 scripts/workflow.py run --dry-run --body tests/fixtures/issue_two_images.md --json-out
python3 scripts/parse_issue.py --body tests/fixtures/issue_two_images.md --json-out
python3 scripts/env_check.py --json-out
python3 scripts/convert.py --images tests/fixtures/images/page_a.png --output build/deck.pptx --json-out
python3 scripts/qa_check.py --pptx tests/fixtures/good.pptx --preview-dir build/previews --json-out
python3 scripts/archive.py --issue 1 --date 20261230 --seq 1 --output-root output --json-out
python3 scripts/publish.py --dry-run --repo pangpang20/image-to-editable-ppt --issue 1 --output-root output --json-out
```

## 测试

```bash
python3 -m unittest discover -s tests -p "test_*.py"
```

## 目录结构

- `scripts/`：解析、环境检查、转换、质检、归档、发布、工作流入口
- `components/image2editable/`：上游组件固定版本快照、适配器、降级引擎与 `UPSTREAM.md`
- `skills/issue-to-ppt/`：Grape Skill 编排说明
- `agents/`：职责定义
- `workflows/`：Loop 状态机
- `tests/`：测试与 fixtures
- `output/`：归档输出根目录（`output/YYYYMMDDNNN/{input,result.pptx,preview,report.md,manifest.json}`）
- `docs/issue-1/`、`docs/issue-3/`：规格、方案与任务拆解

## 许可证

本项目为 MIT。上游组件 `DSY-Xueai/image2editable` 同为 MIT，版权归其作者所有，详见 `components/image2editable/LICENSE` 与 `UPSTREAM.md`。
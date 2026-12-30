# Spec: Issue #3 — 初始化（图片批量转可编辑 PPT 自动化工作流）

## Objective
按 Issue #3 标准化任务规格实现完整自动化工作流：Issue 标题/正文/附件解析与保序校验、标准化命名与映射、固定版本 `DSY-Xueai/image2editable` 组件解耦集成、一图一页可编辑 PPTX 合并、质量检查、北京时间归档到 `output/YYYYMMDDNNN/`（`input/`、`result.pptx`、`preview/`、`report.md`、`manifest.json`）、质检通过后直推 `main`（不创建 PR）并自动回复原 Issue。本 Issue 输入图片 0 张，无直接图片转换任务。

## Tech Stack
- Python 3.10–3.12（实测 Python 3.12.13，依赖 `/opt/grape/.venv` 预装 python-pptx 1.0.2、Pillow 13.0.0）
- 上游转换组件 `DSY-Xueai/image2editable` 固定 tag `v0.2.0`（commit `1a2ee66f99a534de2a88bb44d9358154748045ce`，MIT）
- Grape Agent / Skill / Loop 编排

## Output Convention
- 任务目录：`output/YYYYMMDDNNN/`（北京时间，同 Issue 重试复用原编号）
- `input/`：标准化命名 `image_001.png` 等；原始文件名→标准化文件名映射写入 `manifest.json`（`inputs`）与 `report.md`
- `result.pptx`：一图一页、多图同序合并的最终 PPTX
- `preview/`：页面预览图
- `report.md`：状态、失败阶段/原因、输入映射、输出文件、质检结果、转换环境（含模型环境变量就绪情况）、任务清单
- `manifest.json`：结构化任务信息、输入映射、输出与文件哈希清单（output 根另有 Issue→目录幂等映射）

## Commands
- 解析：`python3 scripts/parse_issue.py --body tests/fixtures/issue_two_images.md --download-dir <dir> --json-out`
- 环境检查：`python3 scripts/env_check.py --json-out`
- 转换：`python3 scripts/convert.py --images a.png b.png --output deck.pptx --json-out`
- 质检：`python3 scripts/qa_check.py --pptx deck.pptx --expected-pages 2 --preview-dir preview --json-out`
- 归档：`python3 scripts/archive.py --issue 3 --date 20261230 --seq 1 --output-root output --original a.png --pptx deck.pptx --preview p1.png --json-out`
- 发布：`python3 scripts/publish.py --dry-run --repo pangpang20/image-to-editable-ppt --issue 3 --output-root output --json-out`
- 编排：`python3 scripts/workflow.py run --dry-run --body tests/fixtures/issue_two_images.md --json-out`
- 测试：`python3 -m unittest discover -s tests -p "test_*.py"`

## Success Criteria
- 单图/多图解析保序；无效附件 `INVALID_ATTACHMENT` 非 0；标准化命名 `image_001.png` 且输出原始名映射
- 转换组件独立可测、固定版本溯源（`UPSTREAM.md`、LICENSE、commit）
- 转换前环境检查如实报告 `SAM2_MODEL`/`LAMA_MODEL`/`GROUNDING_DINO_MODEL` 缺失，不伪造成成功
- 质检覆盖打开性、页数、内容完整性、可编辑元素、整页图片覆盖、溢出与预览
- 归档目录结构 `input/`、`result.pptx`、`preview/`、`report.md`、`manifest.json`，同 Issue 重试复用并清理陈旧产物
- 发布仅白名单 `output/YYYYMMDDNNN/**` 与 `output/manifest.json` 直推 `main`、不建 PR、失败分支回复原 Issue
- 重复触发/失败重试幂等
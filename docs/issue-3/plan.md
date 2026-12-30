# Implementation Plan: Issue #3 初始化与工作流对齐

## Overview
以 PR #2（feat/issue-1）实现为复用基线，按 Issue #3 标准化任务规格对齐归档目录、标准化命名、报告格式与环境探测，并保持既有安全边界、幂等发布与测试门禁。

## Alignment Changes (Issue #3 vs PR #2 baseline)
- 归档布局：`originals/`、`pptx/`、`previews/`、`report.json` → `input/`、`result.pptx`、`preview/`、`report.md`、`manifest.json`（`scripts/archive.py`）。
- 标准化命名：`parse_issue.py` 输出 `image_001.png` 等，并给出 `original_name` / `standardized_name` / `naming_map`；归档在 `inputs` 中保留原始名→标准化名映射。
- 报告：`archive.py` 生成 `report.md`（状态、失败阶段/原因、输入映射、输出文件、质检、转换环境、任务清单），`manifest.json` 保留结构化字段与文件哈希。
- 环境检查：新增 `scripts/env_check.py`，检查 Python 依赖、上游源码、OCR、预览渲染与 `SAM2_MODEL`/`LAMA_MODEL`/`GROUNDING_DINO_MODEL`，缺失如实报告（不伪造就绪）；`workflow.py` 在 `parsed` 后执行 `environment` 阶段并写入报告。
- 适配器：`components/image2editable/adapter.py` 的 `probe` 增加模型环境变量探测，`convert` 结果标注 `engine`、`degraded`、`missing_models`。
- 发布回复：路径更新为 `output/{dir}/result.pptx`、`preview/`、`report.md`、`manifest.json`。
- 编排资产：`skills/issue-to-ppt/SKILL.md`、`agents/*.md`、`workflows/issue-to-ppt.yaml` 同步新状态机（含 `environment`）与新目录约定。

## Task List
### Phase 1: 解析与命名
- [x] Task 1: `parse_issue.py` 标准化命名与映射
  - Acceptance: 保存为 `image_001.png`/`image_002.png`；输出 `original_name`/`standardized_name`/`naming_map`
  - Verify: `python3 -m unittest tests.test_parse_issue`

### Phase 2: 环境与转换
- [x] Task 2: 新增 `env_check.py` 与适配器模型探测
  - Acceptance: 未设置模型环境变量时 `missing_models` 列出三项且 `upstream_ready=false`；已配置存在路径则从缺失列表移除
  - Verify: `python3 -m unittest tests.test_env_check`
- [x] Task 3: 转换/质检保持一图一页、同序合并、禁止整图铺底
  - Verify: `python3 -m unittest tests.test_convert tests.test_qa_check`

### Phase 3: 归档与发布
- [x] Task 4: `archive.py` 对齐 Issue #3 目录结构并生成 `report.md`
  - Acceptance: 目录含 `input/image_001.png`、`result.pptx`、`preview/`、`report.md`、`manifest.json`；同 Issue 复用目录并清理陈旧产物；manifest 哈希与磁盘一致
  - Verify: `python3 -m unittest tests.test_archive`
- [x] Task 5: `publish.py` 回复路径更新与白名单保持
  - Verify: `python3 -m unittest tests.test_publish`

### Phase 4: 编排与文档
- [x] Task 6: `workflow.py` 增加 `environment` 阶段并传递转换环境到报告
  - Verify: `python3 -m unittest tests.test_workflow`
- [x] Task 7: 更新 Skill/Agent/Workflow/README/AGENTS 与 `docs/issue-3/`

## Checkpoint: Complete
- [x] `python3 -m unittest discover -s tests -p "test_*.py"` 全部通过
- [x] `python3 scripts/workflow.py run --dry-run --body tests/fixtures/issue_two_images.md --json-out` 成功并生成完整归档结构
- [x] `python3 scripts/env_check.py --json-out` 如实报告缺失模型环境变量

## Risks and Mitigations
| Risk | Impact | Mitigation |
|------|--------|------------|
| 上游模型/OCR 依赖缺失 | 无法走上游转换 | 环境检查如实报告缺失；`adapter` 降级到确定性本地引擎并标注 `engine/fallback`、`degraded`，不伪造就绪 |
| 归档布局变更破坏发布/测试 | 发布路径错误 | 同步更新 publish 回复、workflow 路径解析与全部测试 |
| 整图铺底 | 违反可编辑要求 | 质检图片覆盖并集 + 每页非图片可编辑元素双检查 |
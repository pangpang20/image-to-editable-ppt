# Task Breakdown: Issue #3 初始化

## Task 1: Issue 解析与标准化命名
- [x] 解析 Markdown/HTML/裸链图片，保持正文顺序，支持单图/多图
- [x] 校验扩展名、魔数与 Content-Type，无效附件报 `INVALID_ATTACHMENT` 并非 0
- [x] 有效图片标准化命名 `image_001.png` 等，输出 `original_name` / `standardized_name` / `naming_map`
- Verify: `python3 -m unittest tests.test_parse_issue`
- Files: `scripts/parse_issue.py`, `tests/test_parse_issue.py`

## Task 2: 转换组件与环境检查
- [x] `components/image2editable/` 固定版本快照（v0.2.0 / commit `1a2ee66` / MIT / `UPSTREAM.md`）
- [x] 独立适配接口 `adapter.py`（describe/probe/convert，JSON 契约）
- [x] 新增 `scripts/env_check.py`：检查 Python 依赖、上游源码、OCR、预览与 `SAM2_MODEL` / `LAMA_MODEL` / `GROUNDING_DINO_MODEL`
- [x] 适配器 `probe` 与 `convert` 如实报告 `missing_models` / `degraded` / `engine`
- Verify: `python3 -m unittest tests.test_component tests.test_env_check tests.test_convert`
- Files: `scripts/env_check.py`, `components/image2editable/adapter.py`, `tests/test_env_check.py`

## Task 3: 质检
- [x] 打开性、页数、内容完整性、整页图片覆盖并集、每页可编辑元素、溢出、渲染预览
- [x] 失败输出 `failure_stage` 且非 0
- Verify: `python3 -m unittest tests.test_qa_check`

## Task 4: 归档
- [x] 北京时间编号 `output/YYYYMMDDNNN/`
- [x] 目录结构 `input/`、`result.pptx`、`preview/`、`report.md`、`manifest.json`
- [x] `manifest.json` 保留原始文件名→标准化文件名映射与文件哈希
- [x] 同 Issue 重试复用原目录并清理陈旧产物
- Verify: `python3 -m unittest tests.test_archive`

## Task 5: 发布
- [x] 仅白名单 `output/YYYYMMDDNNN/**` 与 `output/manifest.json` 直推 `main`，不建 PR
- [x] 哈希去重、待推送提交幂等恢复、失败分支回复原 Issue
- [x] 回复路径更新为 `result.pptx` / `preview/` / `report.md` / `manifest.json`
- Verify: `python3 -m unittest tests.test_publish`

## Task 6: 编排与编排资产
- [x] 状态机 `received → parsed → environment → converted → qa → archived → published`
- [x] `environment` 阶段缺失模型环境变量如实记录到事件、manifest 与 `report.md`
- [x] Skill / Agent / Workflow YAML 同步新目录约定
- Verify: `python3 -m unittest tests.test_workflow`
- Files: `scripts/workflow.py`, `skills/issue-to-ppt/SKILL.md`, `agents/*.md`, `workflows/issue-to-ppt.yaml`

## Checkpoint: Complete
- [x] `python3 -m unittest discover -s tests -p "test_*.py"` 全部通过
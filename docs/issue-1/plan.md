# Implementation Plan: Issue #1 图片批量转换可编辑 PPT 自动化工作流

## Overview
建设一套可独立测试、CLI/JSON 解耦的图片转可编辑 PPTX 工作流：解析 Issue 图片附件并校验，调用固定版本上游组件（不可用时使用本地确定性降级引擎），逐页生成可编辑元素，质检并生成预览，按北京时间编号归档，幂等发布至 `main` 并回复原 Issue。Grape Skill/Agent/Loop 负责编排与状态机。

## Architecture Decisions
- **固定版本上游集成**：将 `DSY-Xueai/image2editable` v0.2.0 源码快照放入 `components/image2editable/`，移除 VCS 元数据与大体积 benchmark/docs 图片资产，保留许可证与 `UPSTREAM.md` 溯源；通过独立 `adapter` 以 JSON 契约调用，工作流不直接依赖上游内部实现。
- **降级引擎**：上游运行依赖 OCR/模型/GPU 等重型环境，适配器检测不可用时由 `scripts/convert.py` 使用 python-pptx + Pillow 生成确定性结果：前景区域分割为独立图片/原生形状，永远不用整张原图铺底，保证一图一页与多图顺序。
- **质检分层**：打开性 → 页数 → 内容完整性 → 溢出检查 → 预览渲染；LibreOffice 不可用时生成结构化占位预览并标注降级，不误报失败。
- **归档幂等**：`output/manifest.json` 维护 issue → 目录映射；显式 `--date/--seq` 首次落盘，重试复用同一目录，序号冲突自动顺延。
- **发布白名单**：仅 `output/` 下文件允许进入计划；哈希去重；`--dry-run` 不触网、不创建 PR；真实发布所需凭证只从环境/凭证管理读取，不写入文件、日志或输出。
- **状态机**：`received → parsed → converted → qa → archived → published`，任一阶段失败记录 `failure_stage` 与原因，支持转换/质检重试。

## Task List

### Phase 1: 基础与解析
- [ ] Task 1: 解析 Issue 正文图片并保序校验附件
  - Acceptance: 顺序正确；无效附件非 0 且 stderr 含 `INVALID_ATTACHMENT`
  - Verify: `python3 -m unittest tests.test_parse_issue`
  - Files: `scripts/parse_issue.py`, `tests/test_parse_issue.py`, `tests/fixtures/*`

### Checkpoint: 解析
- [ ] `parse_issue` 测试通过

### Phase 2: 组件与转换
- [ ] Task 2: 集成上游组件与适配器
  - Acceptance: `components/image2editable/` 含固定版本源码、LICENSE、`UPSTREAM.md`；适配器提供 JSON 接口
  - Verify: `python3 -m unittest tests.test_component`
  - Files: `components/image2editable/**`, `tests/test_component.py`
- [ ] Task 3: 图片转 PPTX 与多图合并
  - Acceptance: 单图 1 页、多图同序、禁止整图铺底
  - Verify: `python3 -m unittest tests.test_convert`
  - Files: `scripts/convert.py`, `tests/test_convert.py`

### Checkpoint: 转换
- [ ] 单图/多图转换测试通过

### Phase 3: 质检、归档、发布与编排
- [ ] Task 4: 质检与预览
  - Acceptance: 正常文件 0 且含 `pages`；损坏文件非 0 并输出失败阶段
  - Verify: `python3 -m unittest tests.test_qa_check`
  - Files: `scripts/qa_check.py`, `tests/test_qa_check.py`
- [ ] Task 5: 幂等归档
  - Acceptance: 生成 `output/YYYYMMDDNNN/` 完整结构；重复执行同目录
  - Verify: `python3 -m unittest tests.test_archive`
  - Files: `scripts/archive.py`, `tests/test_archive.py`
- [ ] Task 6: 发布计划与回复
  - Acceptance: `--dry-run` 仅输出 `output/` 计划、不建 PR、无明文 Token
  - Verify: `python3 -m unittest tests.test_publish`
  - Files: `scripts/publish.py`, `tests/test_publish.py`
- [ ] Task 7: 工作流编排与 Loop 资产
  - Acceptance: `workflow.py --help` 0；`run --dry-run` 覆盖成败状态与失败阶段
  - Verify: `python3 -m unittest tests.test_workflow`
  - Files: `scripts/workflow.py`, `skills/issue-to-ppt/SKILL.md`, `agents/*`, `workflows/*`, `tests/test_workflow.py`

### Checkpoint: Complete
- [ ] `python3 -m unittest discover -s tests -p "test_*.py"` 全部通过
- [ ] 全部 Spec 验收命令实跑通过

## Risks and Mitigations
| Risk | Impact | Mitigation |
|------|--------|------------|
| 上游重型依赖/模型缺失 | 转换不可用 | 适配器能力探测 + 本地确定性降级引擎，结果标注 engine |
| 整图铺底违反可编辑要求 | 验收失败 | 前景区域分割为独立元素；单连通块过大时切块，禁止整图背景 |
| LibreOffice 不可用 | 无法渲染真实预览 | 预览降级生成结构化占位图并记录 warning，不阻塞交付 |
| 重试产生重复目录/发布 | 幂等失败 | manifest 映射复用 + 文件哈希去重 |
| 凭证泄露 | 安全风险 | 仅从环境/凭证管理读取；dry-run 不读取；输出脱敏 |

## Open Questions
无
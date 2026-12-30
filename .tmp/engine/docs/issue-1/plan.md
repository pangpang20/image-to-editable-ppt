# Implementation Plan: Issue #1 图片批量转换可编辑 PPT 自动化工作流

## Overview
建设一套可独立测试、CLI/JSON 解耦的图片转可编辑 PPTX 工作流：解析 Issue 图片附件并校验，调用固定版本上游组件（不可用时使用本地确定性降级引擎），逐页生成可编辑元素，质检并生成预览，按北京时间编号归档，幂等发布至 `main` 并回复原 Issue。Grape Skill/Agent/Loop 负责编排与状态机。

## Architecture Decisions
- **固定版本上游集成**：将 `DSY-Xueai/image2editable` v0.2.0 源码快照放入 `components/image2editable/`，移除 VCS 元数据与大体积 benchmark/docs 图片资产，保留许可证与 `UPSTREAM.md` 溯源；通过独立 `adapter` 以 JSON 契约调用，工作流不直接依赖上游内部实现。
- **降级引擎**：上游运行依赖 OCR/模型/GPU 等重型环境，适配器检测不可用时由 `scripts/convert.py` 使用 python-pptx + Pillow 生成确定性结果：前景区域分割为独立图片/原生形状，永远不用整张原图或瓦片铺底；纯色图生成原生背景形状，无法分解的整图拒绝转换。
- **输入安全边界**：远程图片仅允许可信 GitHub 域名且解析 IP 必须为公网地址，逐跳复验重定向并跨域剥离 `Authorization`，限制下载体积与超时；本地路径限定在正文目录或仓库工作目录内；支持无扩展名 GitHub 附件 URL 并以 Content-Type + 魔数校验。
- **质检分层**：打开性 → 页数 → 内容完整性（整页图片覆盖率并集检测 + 每页非图片可编辑元素）→ 溢出检查 → 预览渲染；LibreOffice 不可用时生成结构化占位预览并标注降级，不误报失败。
- **归档幂等**：`output/manifest.json` 维护 issue → 目录映射；显式 `--date/--seq` 首次落盘，重试复用同一目录并清理陈旧产物、重建 manifest，序号冲突自动顺延。
- **发布白名单**：仅 `output/YYYYMMDDNNN/**` 与 `output/manifest.json` 允许进入计划；发布提交基于最新 `origin/main` 在隔离索引中重建，推送前校验变更路径全部属于白名单；推送失败保留待推送提交以便幂等重试；`--dry-run` 不触网、不创建 PR；真实发布所需凭证只从环境/凭证管理读取，不写入文件、日志或输出。
- **状态机**：`received → parsed → converted → qa → archived → published`；qa 失败自动回环 convert 最多 2 次，任何阶段失败统一归档失败报告并通过 publish 回复失败阶段与原因。

## Task List

### Phase 1: 基础与解析
- [x] Task 1: 解析 Issue 正文图片并保序校验附件
  - Acceptance: 顺序正确；无效附件非 0 且 stderr 含 `INVALID_ATTACHMENT`；越界本地路径/私网地址被拒绝；GitHub 无扩展名附件可解析
  - Verify: `python3 -m unittest tests.test_parse_issue`
  - Files: `scripts/parse_issue.py`, `tests/test_parse_issue.py`, `tests/fixtures/*`

### Checkpoint: 解析
- [x] `parse_issue` 测试通过

### Phase 2: 组件与转换
- [x] Task 2: 集成上游组件与适配器
  - Acceptance: `components/image2editable/` 含固定版本源码、LICENSE、`UPSTREAM.md`；适配器提供 JSON 接口
  - Verify: `python3 -m unittest tests.test_component`
  - Files: `components/image2editable/**`, `tests/test_component.py`
- [x] Task 3: 图片转 PPTX 与多图合并
  - Acceptance: 单图 1 页、多图同序、禁止整图铺底；纯色图生成原生背景形状且通过质检
  - Verify: `python3 -m unittest tests.test_convert`
  - Files: `components/image2editable/fallback.py`, `scripts/convert.py`, `tests/test_convert.py`

### Checkpoint: 转换
- [x] 单图/多图转换测试通过

### Phase 3: 质检、归档、发布与编排
- [x] Task 4: 质检与预览
  - Acceptance: 正常文件 0 且含 `pages`；损坏文件非 0 并输出失败阶段；整页图片覆盖率并集与无图片可编辑元素可拦截
  - Verify: `python3 -m unittest tests.test_qa_check`
  - Files: `scripts/qa_check.py`, `tests/test_qa_check.py`
- [x] Task 5: 幂等归档
  - Acceptance: 生成 `output/YYYYMMDDNNN/` 完整结构；重复执行同目录并清理陈旧产物；manifest 仅含本次文件
  - Verify: `python3 -m unittest tests.test_archive`
  - Files: `scripts/archive.py`, `tests/test_archive.py`
- [x] Task 6: 发布计划与回复
  - Acceptance: `--dry-run` 仅输出 `output/` 计划、不建 PR、无明文 Token；真实发布基于 `origin/main` 只推送白名单；推送失败可幂等重试
  - Verify: `python3 -m unittest tests.test_publish`
  - Files: `scripts/publish.py`, `tests/test_publish.py`
- [x] Task 7: 工作流编排与 Loop 资产
  - Acceptance: `workflow.py --help` 0；`run --dry-run` 覆盖成败状态与失败阶段；qa 失败重试 2 次并归档/回复失败报告
  - Verify: `python3 -m unittest tests.test_workflow`
  - Files: `scripts/workflow.py`, `skills/issue-to-ppt/SKILL.md`, `agents/*`, `workflows/*`, `tests/test_workflow.py`

### Phase 4: 审查修复与交付门禁（PR #2 QA 反馈）
- [x] F1: 发布仅基于 `origin/main` 重建白名单提交，推送前校验变更路径
- [x] F2: 移除整图瓦片兜底，质检增加图片覆盖率并集与每页非图片可编辑元素检查
- [x] F3: 远程 URL 域名/公网 IP 校验、逐跳重定向复验与跨域剥离凭据、本地路径可信根约束
- [x] F4: 支持无扩展名 GitHub 附件 URL，按 Content-Type 与魔数校验
- [x] F5: qa 失败回环 convert 最多 2 次，失败路径统一归档报告并回复失败阶段/原因
- [x] F6: 发布推送失败保留待推送提交，重试幂等且不重复提交
- [x] F7: 复用任务目录时清理陈旧 originals/pptx/previews 并重建 manifest
- [x] G1: 增量发布以本次完整本地白名单为保留集，保留 main 上既有白名单文件
- [x] G2: 发布各失败分支独立回复原 Issue 失败阶段与原因，不依赖推送成功
- [x] G3: 复用目录重建 manifest 时排除 manifest.json 自身，保证条目哈希与磁盘一致
- [x] G4: 工作流回收构建、质检与示例临时目录
- [x] G5: 发布路径前缀固定为 output，非 output 输出根仍落于白名单口径
- [ ] 工作流门禁：已在 `docs/issue-1/ci-test.yml` 提供 CI 工作流草案；`.github/workflows/test.yml` 推送被 GitHub 拒绝（当前凭据缺少 `workflow` scope），待维护者/具备 `workflow` scope 的凭据启用后落位并设为必需检查
- [x] 仓库指引：新增 `AGENTS.md` 汇总命令、不可信输入边界、测试与发布约束

### Checkpoint: Complete
- [x] `python3 -m unittest discover -s tests -p "test_*.py"` 全部通过
- [x] 全部 Spec 验收命令实跑通过

## Risks and Mitigations
| Risk | Impact | Mitigation |
|------|--------|------------|
| 上游重型依赖/模型缺失 | 转换不可用 | 适配器能力探测 + 本地确定性降级引擎，结果标注 engine |
| 整图铺底违反可编辑要求 | 验收失败 | 前景区域分割为独立元素；纯色图仅生成原生背景形状；无法分解的整图拒绝转换；质检覆盖并集+非图片元素双检查 |
| LibreOffice 不可用 | 无法渲染真实预览 | 预览降级生成结构化占位图并记录 warning，不阻塞交付 |
| 重试产生重复目录/发布 | 幂等失败 | manifest 映射复用 + 陈旧产物清理 + 待推送提交恢复 + 文件哈希去重 |
| 不可信 Issue 触发 SSRF/任意路径读取 | 安全风险 | 可信域名/公网 IP 白名单 + 重定向逐跳复验 + 本地路径根约束 + 大小/超时限制 |
| 凭证泄露 | 安全风险 | 仅从环境/凭证管理读取；dry-run 不读取；跨域剥离 Authorization；输出脱敏 |

## Open Questions
无
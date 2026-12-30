# Task Breakdown: Issue #1

## Task 1: Issue 解析与附件校验
- [x] 解析 Markdown/HTML/裸链图片，保持正文顺序
- [x] 支持本地相对路径与远程 URL 下载
- [x] 校验扩展名与文件魔数，无效附件报 `INVALID_ATTACHMENT` 并非 0
- Verify: `python3 -m unittest tests.test_parse_issue`
- Files: `scripts/parse_issue.py`, `tests/test_parse_issue.py`, `tests/fixtures/`

## Task 2: 上游组件固定版本集成
- [x] 复制 `DSY-Xueai/image2editable` v0.2.0 核心源码至 `components/image2editable/`
- [x] 编写 `UPSTREAM.md`（来源/版本/commit/许可证/版权/裁剪说明）
- [x] 提供独立 JSON 适配接口与能力探测
- Verify: `python3 -m unittest tests.test_component`
- Files: `components/image2editable/**`, `tests/test_component.py`

## Task 3: 图片转换与多图合并
- [x] `--help` 退出 0
- [x] 单图 1 页、多图按输入顺序合并一个 PPTX
- [x] 元素可编辑：原生形状/文本框或独立图片组件，禁止整图铺底
- Verify: `python3 -m unittest tests.test_convert`
- Files: `scripts/convert.py`, `tests/test_convert.py`

## Task 4: 质检与预览
- [x] 打开性、页数、内容完整性、溢出检查
- [x] 失败输出 `failure_stage` 且非 0
- [x] 渲染预览，无法渲染时显式降级
- Verify: `python3 -m unittest tests.test_qa_check`
- Files: `scripts/qa_check.py`, `tests/test_qa_check.py`

## Task 5: 幂等归档
- [x] 北京时间日期与 `output/YYYYMMDDNNN/` 目录
- [x] 目录含 `originals/`、`pptx/`、`previews/`、`report.json`、`manifest.json`
- [x] 同 Issue 重试复用同一目录
- Verify: `python3 -m unittest tests.test_archive`
- Files: `scripts/archive.py`, `tests/test_archive.py`

## Task 6: 发布计划与回复
- [x] 仅计划 `output/` 白名单文件，哈希去重
- [x] `--dry-run` 不建 PR、不触网、无明文 Token
- [x] 生成原 Issue 回复内容模板
- Verify: `python3 -m unittest tests.test_publish`
- Files: `scripts/publish.py`, `tests/test_publish.py`

## Task 7: 编排与 Grape Loop 资产
- [x] 状态机含成功/失败路径与失败阶段
- [x] `workflow.py --help` 退出 0；`run --dry-run` 覆盖成败状态
- [x] Skill/Agent/Workflow 定义齐备
- Verify: `python3 -m unittest tests.test_workflow`
- Files: `scripts/workflow.py`, `skills/issue-to-ppt/SKILL.md`, `agents/`, `workflows/`, `tests/test_workflow.py`

## Task 8: PR #2 审查修复
- [x] F1 发布只基于 `origin/main` 重建白名单提交，push 前校验 diff 路径
- [x] F2 移除整图瓦片兜底，质检检查图片覆盖率并集与每页非图片可编辑元素
- [x] F3 远程 URL 域名/公网 IP 白名单、逐跳重定向复验与跨域剥离 Authorization、本地路径可信根约束
- [x] F4 支持无扩展名 GitHub 附件 URL（Content-Type + 魔数校验）
- [x] F5 qa 失败回环 convert 最多 2 次，失败统一归档并回复失败阶段/原因
- [x] F6 推送失败保留待推送提交，重试幂等不重复提交
- [x] F7 复用任务目录清理陈旧产物并重建 manifest
- [x] G1 增量发布保留 main 既有白名单文件
- [x] G2 发布失败分支独立回复原 Issue（不依赖推送成功）
- [x] G3 归档 manifest 排除自身，复用后哈希与磁盘一致
- [x] G4 回收工作流临时目录
- [x] G5 发布前缀固定为 output
- [ ] 新增 CI 工作流 `.github/workflows/test.yml`：草案见 `docs/issue-1/ci-test.yml`，待具备 `workflow` scope 的凭据/维护者落位；已新增仓库指引 `AGENTS.md`
- Verify: `python3 -m unittest discover -s tests -p "test_*.py"`

## Checkpoint: Complete
- [x] `python3 -m unittest discover -s tests -p "test_*.py"` 全部通过
- [x] Spec 验收命令逐条实跑通过
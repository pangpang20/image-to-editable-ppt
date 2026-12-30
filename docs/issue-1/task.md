# Task Breakdown: Issue #1

## Task 1: Issue 解析与附件校验
- [ ] 解析 Markdown/HTML/裸链图片，保持正文顺序
- [ ] 支持本地相对路径与远程 URL 下载
- [ ] 校验扩展名与文件魔数，无效附件报 `INVALID_ATTACHMENT` 并非 0
- Verify: `python3 -m unittest tests.test_parse_issue`
- Files: `scripts/parse_issue.py`, `tests/test_parse_issue.py`, `tests/fixtures/`

## Task 2: 上游组件固定版本集成
- [ ] 复制 `DSY-Xueai/image2editable` v0.2.0 核心源码至 `components/image2editable/`
- [ ] 编写 `UPSTREAM.md`（来源/版本/commit/许可证/版权/裁剪说明）
- [ ] 提供独立 JSON 适配接口与能力探测
- Verify: `python3 -m unittest tests.test_component`
- Files: `components/image2editable/**`, `tests/test_component.py`

## Task 3: 图片转换与多图合并
- [ ] `--help` 退出 0
- [ ] 单图 1 页、多图按输入顺序合并一个 PPTX
- [ ] 元素可编辑：原生形状/文本框或独立图片组件，禁止整图铺底
- Verify: `python3 -m unittest tests.test_convert`
- Files: `scripts/convert.py`, `tests/test_convert.py`

## Task 4: 质检与预览
- [ ] 打开性、页数、内容完整性、溢出检查
- [ ] 失败输出 `failure_stage` 且非 0
- [ ] 渲染预览，无法渲染时显式降级
- Verify: `python3 -m unittest tests.test_qa_check`
- Files: `scripts/qa_check.py`, `tests/test_qa_check.py`

## Task 5: 幂等归档
- [ ] 北京时间日期与 `output/YYYYMMDDNNN/` 目录
- [ ] 目录含 `originals/`、`pptx/`、`previews/`、`report.json`、`manifest.json`
- [ ] 同 Issue 重试复用同一目录
- Verify: `python3 -m unittest tests.test_archive`
- Files: `scripts/archive.py`, `tests/test_archive.py`

## Task 6: 发布计划与回复
- [ ] 仅计划 `output/` 白名单文件，哈希去重
- [ ] `--dry-run` 不建 PR、不触网、无明文 Token
- [ ] 生成原 Issue 回复内容模板
- Verify: `python3 -m unittest tests.test_publish`
- Files: `scripts/publish.py`, `tests/test_publish.py`

## Task 7: 编排与 Grape Loop 资产
- [ ] 状态机含成功/失败路径与失败阶段
- [ ] `workflow.py --help` 退出 0；`run --dry-run` 覆盖成败状态
- [ ] Skill/Agent/Workflow 定义齐备
- Verify: `python3 -m unittest tests.test_workflow`
- Files: `scripts/workflow.py`, `skills/issue-to-ppt/SKILL.md`, `agents/`, `workflows/`, `tests/test_workflow.py`

## Checkpoint: Complete
- [ ] `python3 -m unittest discover -s tests -p "test_*.py"` 全部通过
- [ ] Spec 验收命令逐条实跑通过
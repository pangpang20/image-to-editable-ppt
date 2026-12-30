# Spec: Issue #1 — 图片批量转换可编辑 PPT 自动化工作流

## Objective
通过 GitHub Issue 提交一张或多张图片，自动解析附件、按正文顺序转换为一图一页的可编辑 PPTX、执行质量检查、按北京时间归档到 `output/YYYYMMDDNNN/` 并直推 `main`，最后回复原 Issue；全程无人值守、重试幂等。

## Tech Stack
- Python 3.10–3.12（当前实测 Python 3.12.14）
- python-pptx 1.0.2、Pillow 13.0.0
- 上游转换组件 `DSY-Xueai/image2editable` 固定 tag `v0.2.0`（commit `1a2ee66f99a534de2a88bb44d9358154748045ce`，MIT）
- Grape Agent / Skill / Loop 编排

## Commands
- 帮助：`python3 scripts/workflow.py --help`
- 解析：`python3 scripts/parse_issue.py --body tests/fixtures/issue_two_images.md --json-out`
- 转换：`python3 scripts/convert.py --images tests/fixtures/images/page_a.png tests/fixtures/images/page_b.png --output build/deck.pptx --json-out`
- 质检：`python3 scripts/qa_check.py --pptx tests/fixtures/good.pptx --json-out`
- 归档：`python3 scripts/archive.py --issue 1 --date 20261230 --seq 1`
- 发布：`python3 scripts/publish.py --dry-run --repo pangpang20/image-to-editable-ppt`
- 测试：`python3 -m unittest discover -s tests -p "test_*.py"`

## Project Structure
- `scripts/`：解析、转换、质检、归档、发布、编排入口
- `components/image2editable/`：固定版本上游源码与解耦适配器、`UPSTREAM.md`
- `skills/issue-to-ppt/SKILL.md`：Loop 技能编排说明
- `agents/`：Issue 接收、转换、质检、发布职责定义
- `workflows/`：状态机与失败阶段定义
- `tests/`：单元/集成冒烟测试与 fixtures
- `output/`：运行时归档根目录（`output/YYYYMMDDNNN/`）
- `docs/issue-1/`：本 Issue 规格、方案与任务拆解

## Code Style
- Python 脚本零注释，函数与变量名语义明确
- 统一 CLI 参数：`--json-out` 输出机器可读 JSON，失败向 stderr 输出结构化原因
- 外部输入（Issue 正文、附件、路径）一律视为不可信数据并校验

## Testing Strategy
- 标准库 `unittest`，位于 `tests/test_*.py`
- 以公开 CLI 行为与 JSON 契约为测试 seam，不测内部实现细节
- 覆盖正常、失败（无效附件、损坏 PPTX、页数不一致）与幂等场景

## Boundaries
- Always：校验输入与附件；保持顺序；质检失败记录失败阶段；归档幂等；发布仅白名单 `output/`；凭证仅从安全环境读取且不落日志
- Ask first：更改上游组件版本、更改 `output/` 目录结构、接入新的外部服务
- Never：明文写入 Token/密钥；整图铺底冒充可编辑 PPT；创建 PR 代替直推 `main`；提交无关运维脚本或本地临时文件

## Success Criteria
- `python3 scripts/workflow.py --help` 退出码 0；`run --dry-run` 覆盖成功与失败状态并给出失败阶段
- `parse_issue.py` 保序解析；无效附件非 0 且 stderr 含 `INVALID_ATTACHMENT`
- `convert.py` 单图 1 页、多图顺序一致、每页含可编辑元素
- `qa_check.py` 正常文件 0 且含 `pages`；损坏文件非 0 且输出失败阶段
- `archive.py` 生成 `output/YYYYMMDDNNN/`（含 originals/pptx/previews/report.json/manifest.json），重复执行复用同目录
- `publish.py --dry-run` 仅输出 `output/` 发布计划、不建 PR、无明文 Token
- 上游组件固定版本、保留来源/许可证/版权声明，具备独立 JSON 适配接口

## Open Questions
无
# Agent: ppt-publisher

## 职责
将质检通过的结果按北京时间归档到 `output/YYYYMMDDNNN/`（`input/`、`result.pptx`、`preview/`、`report.md`、`manifest.json`），白名单提交至 `main`（不建 PR），哈希去重与任务编号幂等，并回复原 Issue 状态、路径与预览。

## 命令
- 归档：`python3 scripts/archive.py --issue <N> --date <YYYYMMDD> --seq <NNN> --output-root output ... --json-out`
- 发布：`python3 scripts/publish.py --dry-run --repo <owner/repo> --issue <N> --output-root output --json-out`

## 约束
- 仅允许 `output/YYYYMMDDNNN/**` 与 `output/manifest.json` 进入发布计划。
- 凭证仅从安全凭证管理/环境读取，禁止明文写入仓库、日志或评论。
- 同一 Issue 重试复用同一目录，哈希未变不重复提交。
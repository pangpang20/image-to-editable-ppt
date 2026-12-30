# Upstream Component: DSY-Xueai/image2editable

- 来源仓库（Source）：https://github.com/DSY-Xueai/image2editable
- 固定版本（Version）：v0.2.0
- 固定提交（Commit）：`1a2ee66f99a534de2a88bb44d9358154748045ce`
- 提交时间（Commit Date）：2026-08-27T21:20:54+08:00
- 许可证（License）：MIT
- 版权声明（Copyright）：Copyright (c) 2026 DSY-Xueai（见同目录 `LICENSE`）
- 集成方式：按固定 tag/commit 克隆源码快照入库，通过 `adapter.py` 的 CLI/JSON 接口与工作流解耦。
- 上游定位：图片/PDF/图片版 PPTX 转可编辑 PPTX，尽量输出原生文本框与可编辑视觉元素，复杂元素保留为独立图片组件。

## 快照裁剪说明

为控制仓库体积与避免无关资产进入交付仓库，快照保留运行所需的源码、脚本、Skills、测试与许可证文件，排除：

- `.git/`、`.github/`、`.claude-plugin/`
- `docs/`、`benchmark/`、`benchmarks/`（README 图片与 benchmark 语料，非运行依赖）

被排除文件不改变上游源码与许可证内容；完整仓库可通过上述固定 commit 复原。

## 内部适配接口

`adapter.py` 为工作流提供独立调用契约：

- `python3 components/image2editable/adapter.py --describe --json-out`
- `python3 components/image2editable/adapter.py probe --json-out`
- `python3 components/image2editable/adapter.py convert --images a.png b.png --output deck.pptx --json-out`

适配器优先调用固定版本上游 CLI（需 OCR、运行时模型与重型依赖就绪）；不可用时在 `auto` 模式下回退到同目录 `fallback.py` 的确定性本地转换引擎，并明确标注 `engine=fallback`。`--engine upstream` 可强制上游路径，未就绪时返回 `UPSTREAM_UNAVAILABLE`。

## 第三方声明

上游第三方依赖与许可证见 `THIRD_PARTY_NOTICES.md` 与 `third_party/licenses/`。本项目仅集成其源码快照，未修改上游核心算法。
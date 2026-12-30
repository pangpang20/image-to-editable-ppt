from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

try:
    from zoneinfo import ZoneInfo

    SHANGHAI = ZoneInfo("Asia/Shanghai")
except Exception:
    SHANGHAI = timezone(timedelta(hours=8))

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
INPUT_DIR_NAME = "input"
PREVIEW_DIR_NAME = "preview"
RESULT_PPTX_NAME = "result.pptx"
REPORT_MD_NAME = "report.md"
MANIFEST_NAME = "manifest.json"


def _now_iso() -> str:
    return datetime.now(tz=SHANGHAI).isoformat(timespec="seconds")


def _today_shanghai() -> str:
    return datetime.now(tz=SHANGHAI).strftime("%Y%m%d")


def _read_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _detect_ext(data: bytes, fallback: str) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if data.startswith(b"BM"):
        return ".bmp"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data.startswith((b"II*\x00", b"MM\x00*")):
        return ".tif"
    return fallback


def _image_ext(source: Path) -> str:
    suffix = source.suffix.lower()
    try:
        head = source.read_bytes()[:16]
    except OSError:
        head = b""
    return _detect_ext(head, suffix if suffix in IMAGE_EXTS else ".png")


def _copy_inputs(originals: list[str], input_dir: Path, input_names: list[str] | None = None) -> list[dict[str, Any]]:
    input_dir.mkdir(parents=True, exist_ok=True)
    mapping: list[dict[str, Any]] = []
    index = 0
    for position, raw in enumerate(originals or []):
        source = Path(raw)
        if not source.is_file():
            continue
        index += 1
        extension = _image_ext(source)
        standardized = f"image_{index:03d}{extension}"
        destination = input_dir / standardized
        shutil.copy2(source, destination)
        original_name = source.name
        if input_names and position < len(input_names) and input_names[position]:
            original_name = input_names[position]
        mapping.append(
            {
                "index": index,
                "original_name": original_name,
                "standardized_name": standardized,
                "path": f"{INPUT_DIR_NAME}/{standardized}",
                "sha256": _sha256(destination),
                "bytes": destination.stat().st_size,
            }
        )
    return mapping


def _copy_result(pptx: list[str], task_dir: Path) -> dict[str, Any] | None:
    for raw in pptx or []:
        source = Path(raw)
        if not source.is_file():
            continue
        destination = task_dir / RESULT_PPTX_NAME
        shutil.copy2(source, destination)
        return {
            "original_name": source.name,
            "path": RESULT_PPTX_NAME,
            "sha256": _sha256(destination),
            "bytes": destination.stat().st_size,
        }
    return None


def _copy_previews(previews: list[str], preview_dir: Path) -> list[dict[str, Any]]:
    preview_dir.mkdir(parents=True, exist_ok=True)
    copied: list[dict[str, Any]] = []
    used: set[str] = set()
    for raw in previews or []:
        source = Path(raw)
        if not source.is_file():
            continue
        name = source.name
        if name in used:
            name = f"{source.stem}-{len(used) + 1}{source.suffix}"
        used.add(name)
        destination = preview_dir / name
        shutil.copy2(source, destination)
        copied.append(
            {
                "name": name,
                "path": f"{PREVIEW_DIR_NAME}/{name}",
                "sha256": _sha256(destination),
                "bytes": destination.stat().st_size,
            }
        )
    return copied


def _allocate_seq(root: Path, date: str, requested: int | None) -> int:
    if requested is not None and requested > 0:
        seq = requested
    else:
        seq = 1
    while seq < 1000:
        candidate = root / f"{date}{seq:03d}"
        if not candidate.exists():
            return seq
        seq += 1
    raise RuntimeError("no available sequence number for date")


def _render_report_md(report: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append(f"# Issue #{report['issue']} 图片转可编辑 PPT 处理报告")
    lines.append("")
    lines.append(f"- 任务目录：output/{report['dir']}/")
    lines.append(f"- 状态：{report['status']}")
    if report.get("failure_stage") or report.get("failure_reason"):
        lines.append(f"- 失败阶段：{report.get('failure_stage') or 'unknown'}")
        lines.append(f"- 失败原因：{report.get('failure_reason') or 'unknown'}")
    lines.append(f"- 创建时间（Asia/Shanghai）：{report.get('created_at', '')}")
    lines.append(f"- 更新时间（Asia/Shanghai）：{report.get('updated_at', '')}")
    lines.append("")
    lines.append("## 输入图片")
    inputs = report.get("inputs") or []
    if inputs:
        lines.append("| 序号 | 原始文件名 | 标准化文件名 | 字节数 |")
        lines.append("| --- | --- | --- | --- |")
        for item in inputs:
            lines.append(
                f"| {item['index']} | {item['original_name']} | {item['standardized_name']} | {item['bytes']} |"
            )
    else:
        lines.append("（本次任务无有效输入图片）")
    lines.append("")
    lines.append("## 输出文件")
    result = report.get("result_pptx")
    if result:
        lines.append(f"- 最终 PPTX：`{result['path']}`（{result['bytes']} bytes）")
    else:
        lines.append("- 最终 PPTX：未生成")
    previews = report.get("previews") or []
    if previews:
        lines.append(f"- 预览目录：`{PREVIEW_DIR_NAME}/`（{len(previews)} 张）")
        for item in previews:
            lines.append(f"  - `{item['path']}`")
    else:
        lines.append(f"- 预览目录：`{PREVIEW_DIR_NAME}/`（无预览文件）")
    lines.append(f"- 处理报告：`{REPORT_MD_NAME}`")
    lines.append(f"- 任务清单：`{MANIFEST_NAME}`")
    lines.append("")
    lines.append("## 质量检查")
    qa = report.get("qa") or {}
    if qa:
        lines.append(f"- 是否通过：{bool(qa.get('ok'))}")
        lines.append(f"- 页数：{qa.get('pages', 0)}")
        if qa.get("failure_stage"):
            lines.append(f"- 质检失败阶段：{qa.get('failure_stage')}")
        if qa.get("reason"):
            lines.append(f"- 质检原因：{qa.get('reason')}")
        checks = qa.get("checks") or {}
        content = checks.get("content") or {}
        if content:
            lines.append(f"- 可编辑元素数：{content.get('editable_elements', 0)}")
            lines.append(f"- 图片元素数：{content.get('picture_elements', 0)}")
        preview_info = checks.get("preview") or {}
        if preview_info:
            lines.append(f"- 预览渲染器：{preview_info.get('renderer', qa.get('preview_renderer', ''))}")
        if qa.get("warnings"):
            lines.append(f"- 质检告警：{', '.join(str(w) for w in (qa.get('warnings') or []))}")
    else:
        lines.append("- 未执行质检")
    lines.append("")
    extra = report.get("extra_report") or {}
    env_info = extra.get("env_check") if isinstance(extra, dict) else None
    engine = extra.get("engine") if isinstance(extra, dict) else None
    if engine or env_info:
        lines.append("## 转换环境")
        if engine:
            lines.append(f"- 转换引擎：{engine}")
        if isinstance(extra, dict) and extra.get("degraded") is not None:
            lines.append(f"- 是否降级：{extra.get('degraded')}")
        if isinstance(extra, dict) and extra.get("missing_models"):
            lines.append(f"- 缺失模型配置：{', '.join(extra.get('missing_models') or [])}")
        if isinstance(env_info, dict):
            lines.append(f"- 上游组件就绪：{env_info.get('upstream_ready')}")
            models = env_info.get("models") or {}
            if models:
                lines.append("- 模型环境变量：")
                for name, info in models.items():
                    state = "已配置且存在" if info.get("exists") else ("已设置但路径不存在" if info.get("env_set") else "未设置")
                    lines.append(f"  - {name}：{state}")
            if env_info.get("warnings"):
                lines.append(f"- 环境告警：{', '.join(str(w) for w in (env_info.get('warnings') or []))}")
        lines.append("")
    if isinstance(extra, dict):
        if extra.get("preview_note"):
            lines.append(f"- 预览说明：{extra.get('preview_note')}")
            lines.append("")
        for section in extra.get("extra_sections") or []:
            if not isinstance(section, dict):
                continue
            heading = section.get("heading") or "补充说明"
            lines.append(f"## {heading}")
            body = section.get("lines") or []
            if isinstance(body, str):
                body = body.splitlines()
            for item in body:
                lines.append(str(item))
            lines.append("")
    lines.append("## 任务清单")
    for step in report.get("task_list") or []:
        mark = "x" if step.get("status") == "done" else " "
        lines.append(f"- [{mark}] {step.get('step')}: {step.get('status')}")
    lines.append("")
    return "\n".join(lines)


def archive(
    issue: int,
    date: str | None,
    seq: int | None,
    output_root: str,
    originals: list[str],
    input_names: list[str] | None,
    pptx: list[str],
    previews: list[str],
    report_file: str | None,
    status: str,
    failure_stage: str,
    failure_reason: str,
    qa_report: str | None,
) -> dict[str, Any]:
    root = Path(output_root)
    root.mkdir(parents=True, exist_ok=True)
    day = date or _today_shanghai()
    global_manifest_path = root / MANIFEST_NAME
    global_manifest = _read_json(global_manifest_path, {"version": 1, "issues": {}, "tasks": []})
    issues_map = global_manifest.setdefault("issues", {})
    issue_key = str(issue)
    reused = False
    existing = issues_map.get(issue_key)
    if existing and (root / existing["dir"]).is_dir():
        task_dir = root / existing["dir"]
        reused = True
        day = existing.get("date", task_dir.name[:8])
        seq_value = existing.get("seq", int(task_dir.name[8:]))
    else:
        allocated = _allocate_seq(root, day, seq)
        seq_value = allocated
        dir_name = f"{day}{allocated:03d}"
        task_dir = root / dir_name
        task_dir.mkdir(parents=True, exist_ok=True)
    dir_name = task_dir.name
    previous_manifest = _read_json(task_dir / MANIFEST_NAME, {})
    if reused:
        for entry in sorted(task_dir.iterdir()):
            if entry.is_dir() and not entry.is_symlink():
                shutil.rmtree(entry)
            else:
                entry.unlink()
    input_dir = task_dir / INPUT_DIR_NAME
    preview_dir = task_dir / PREVIEW_DIR_NAME
    input_dir.mkdir(parents=True, exist_ok=True)
    preview_dir.mkdir(parents=True, exist_ok=True)
    input_mapping = _copy_inputs(originals, input_dir, input_names)
    result_pptx = _copy_result(pptx, task_dir)
    copied_previews = _copy_previews(previews, preview_dir)
    created_at = previous_manifest.get("created_at") or _now_iso()
    qa_payload = _read_json(Path(qa_report), {}) if qa_report else previous_manifest.get("qa", {})
    extra_report: dict[str, Any] = {}
    if report_file:
        extra = _read_json(Path(report_file), {})
        if isinstance(extra, dict):
            extra_report = extra
    report: dict[str, Any] = {
        "issue": issue,
        "dir": dir_name,
        "date": day,
        "seq": seq_value,
        "status": status,
        "failure_stage": failure_stage,
        "failure_reason": failure_reason,
        "created_at": created_at,
        "updated_at": _now_iso(),
        "inputs": input_mapping,
        "result_pptx": result_pptx,
        "previews": copied_previews,
        "qa": qa_payload,
        "task_list": [
            {"step": "parse", "status": "done"},
            {"step": "convert", "status": "done" if status == "succeeded" or result_pptx else "failed"},
            {"step": "qa", "status": "done" if qa_payload.get("ok") else ("failed" if qa_payload else "pending")},
            {"step": "archive", "status": "done"},
            {"step": "publish", "status": "pending"},
        ],
    }
    if extra_report:
        report["extra_report"] = extra_report
    report_md_path = task_dir / REPORT_MD_NAME
    report_md_path.write_text(_render_report_md(report), encoding="utf-8")
    files = []
    for path in sorted(task_dir.rglob("*")):
        if path.is_file() and path.relative_to(task_dir).as_posix() != MANIFEST_NAME:
            files.append(
                {
                    "path": path.relative_to(task_dir).as_posix(),
                    "sha256": _sha256(path),
                    "bytes": path.stat().st_size,
                }
            )
    local_manifest = dict(report)
    local_manifest["files"] = files
    local_manifest["manifest_version"] = 1
    local_manifest["report_md"] = REPORT_MD_NAME
    _write_json(task_dir / MANIFEST_NAME, local_manifest)
    issues_map[issue_key] = {
        "dir": dir_name,
        "date": day,
        "seq": seq_value,
        "status": status,
        "updated_at": local_manifest["updated_at"],
    }
    tasks = [t for t in global_manifest.get("tasks", []) if t.get("issue") != issue]
    tasks.append({"issue": issue, "dir": dir_name, "status": status, "updated_at": local_manifest["updated_at"]})
    global_manifest["tasks"] = tasks
    global_manifest["updated_at"] = local_manifest["updated_at"]
    _write_json(global_manifest_path, global_manifest)
    return {
        "ok": True,
        "dir": str(task_dir.resolve()),
        "dir_name": dir_name,
        "date": day,
        "seq": seq_value,
        "reused": reused,
        "output_root": str(root.resolve()),
        "report": str(report_md_path.resolve()),
        "manifest": str((task_dir / MANIFEST_NAME).resolve()),
        "result_pptx": str((task_dir / RESULT_PPTX_NAME).resolve()) if result_pptx else "",
        "inputs": input_mapping,
        "report_data": report,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="archive.py", description="Archive Issue artifacts into output/YYYYMMDDNNN/ (input/, result.pptx, preview/, report.md, manifest.json) with idempotent issue mapping")
    parser.add_argument("--issue", type=int, required=True, help="Issue number")
    parser.add_argument("--date", default=None, help="Beijing date YYYYMMDD (default: today Asia/Shanghai)")
    parser.add_argument("--seq", type=int, default=None, help="sequence number NNN (default: next free)")
    parser.add_argument("--output-root", default="output", help="archive root directory")
    parser.add_argument("--original", action="append", default=[], help="original image path in order (repeatable)")
    parser.add_argument("--input-name", action="append", default=[], help="original display filename aligned with --original order (repeatable, optional)")
    parser.add_argument("--pptx", action="append", default=[], help="final PPTX path (stored as result.pptx)")
    parser.add_argument("--preview", action="append", default=[], help="preview image path (repeatable)")
    parser.add_argument("--report-file", default=None, help="extra JSON report to embed")
    parser.add_argument("--qa-report", default=None, help="QA JSON result to embed")
    parser.add_argument("--status", default="succeeded", help="task status")
    parser.add_argument("--failure-stage", default="", help="failure stage if status is failed")
    parser.add_argument("--failure-reason", default="", help="failure reason if status is failed")
    parser.add_argument("--json-out", action="store_true", help="emit JSON result")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.date is not None:
        if len(args.date) != 8 or not args.date.isdigit():
            print(f"ARCHIVE_FAILED: invalid date {args.date}", file=sys.stderr)
            return 2
    if args.seq is not None and (args.seq < 1 or args.seq > 999):
        print(f"ARCHIVE_FAILED: invalid seq {args.seq}", file=sys.stderr)
        return 2
    payload = archive(
        args.issue,
        args.date,
        args.seq,
        args.output_root,
        args.original,
        args.input_name,
        args.pptx,
        args.preview,
        args.report_file,
        args.status,
        args.failure_stage,
        args.failure_reason,
        args.qa_report,
    )
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
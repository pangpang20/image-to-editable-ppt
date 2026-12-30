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


def _copy_into(files: list[str], target_dir: Path) -> list[str]:
    target_dir.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    used: set[str] = set()
    for raw in files or []:
        source = Path(raw)
        if not source.is_file():
            continue
        name = source.name
        if name in used:
            name = f"{source.stem}-{len(used) + 1}{source.suffix}"
        used.add(name)
        destination = target_dir / name
        if not (destination.is_file() and _sha256(destination) == _sha256(source)):
            shutil.copy2(source, destination)
        copied.append(str(destination))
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


def archive(
    issue: int,
    date: str | None,
    seq: int | None,
    output_root: str,
    originals: list[str],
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
    global_manifest_path = root / "manifest.json"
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
    originals_dir = task_dir / "originals"
    pptx_dir = task_dir / "pptx"
    previews_dir = task_dir / "previews"
    if reused:
        for entry in sorted(task_dir.iterdir()):
            if entry.name in {"originals", "pptx", "previews"}:
                if entry.is_dir() and not entry.is_symlink():
                    shutil.rmtree(entry)
                else:
                    entry.unlink()
            elif entry.name not in {"report.json", "manifest.json"}:
                if entry.is_dir() and not entry.is_symlink():
                    shutil.rmtree(entry)
                else:
                    entry.unlink()
    for sub in (originals_dir, pptx_dir, previews_dir):
        sub.mkdir(parents=True, exist_ok=True)
    copied_originals = _copy_into(originals, originals_dir)
    copied_pptx = _copy_into(pptx, pptx_dir)
    copied_previews = _copy_into(previews, previews_dir)
    report_path = task_dir / "report.json"
    previous = _read_json(report_path, {})
    created_at = previous.get("created_at") or _now_iso()
    qa_payload = _read_json(Path(qa_report), {}) if qa_report else previous.get("qa", {})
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
        "originals": copied_originals,
        "pptx": copied_pptx,
        "previews": copied_previews,
        "qa": qa_payload,
        "task_list": [
            {"step": "parse", "status": "done"},
            {"step": "convert", "status": "done" if status == "succeeded" else "failed"},
            {"step": "qa", "status": "done" if qa_payload.get("ok") else ("failed" if qa_payload else "pending")},
            {"step": "archive", "status": "done"},
            {"step": "publish", "status": "pending"},
        ],
    }
    if report_file:
        extra = _read_json(Path(report_file), {})
        if isinstance(extra, dict):
            report["extra_report"] = extra
    _write_json(report_path, report)
    files = []
    for path in sorted(task_dir.rglob("*")):
        if path.is_file() and path.name != "manifest.json":
            files.append(
                {
                    "path": str(path.relative_to(task_dir)),
                    "sha256": _sha256(path),
                    "bytes": path.stat().st_size,
                }
            )
    local_manifest = {
        "issue": issue,
        "dir": dir_name,
        "date": day,
        "seq": seq_value,
        "updated_at": _now_iso(),
        "files": files,
    }
    _write_json(task_dir / "manifest.json", local_manifest)
    issues_map[issue_key] = {
        "dir": dir_name,
        "date": day,
        "seq": seq_value,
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
        "report": str(report_path.resolve()),
        "manifest": str((task_dir / "manifest.json").resolve()),
        "report_data": report,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="archive.py", description="Archive Issue artifacts into output/YYYYMMDDNNN/ with idempotent issue mapping")
    parser.add_argument("--issue", type=int, required=True, help="Issue number")
    parser.add_argument("--date", default=None, help="Beijing date YYYYMMDD (default: today Asia/Shanghai)")
    parser.add_argument("--seq", type=int, default=None, help="sequence number NNN (default: next free)")
    parser.add_argument("--output-root", default="output", help="archive root directory")
    parser.add_argument("--original", action="append", default=[], help="original image path (repeatable)")
    parser.add_argument("--pptx", action="append", default=[], help="final PPTX path (repeatable)")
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
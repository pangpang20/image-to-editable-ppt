from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
STAGES = ["received", "parsed", "converted", "qa", "archived", "published"]


def _run(script: str, args: list[str]) -> tuple[int, dict[str, Any], str]:
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / script), *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    try:
        payload = json.loads(proc.stdout) if proc.stdout.strip() else {}
    except json.JSONDecodeError:
        payload = {"raw": proc.stdout[-500:]}
    return proc.returncode, payload, proc.stderr


def _make_sample_image(path: Path, label: str, color: str) -> None:
    image = Image.new("RGB", (640, 360), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle([40, 80, 280, 220], fill=color)
    draw.ellipse([360, 60, 520, 220], fill="#ffbb00")
    draw.text((40, 20), label, fill="black")
    image.save(path)


def _event(stage: str, status: str, detail: str = "", failure_stage: str = "", failure_reason: str = "") -> dict[str, Any]:
    return {
        "stage": stage,
        "status": status,
        "detail": detail,
        "failure_stage": failure_stage,
        "failure_reason": failure_reason,
    }


def _pipeline(
    dry_run: bool,
    body: str | None,
    images: list[str],
    issue: int,
    date: str | None,
    seq: int | None,
    output_root: Path,
    fail_stage: str,
    repo: str,
) -> dict[str, Any]:
    events: list[dict[str, Any]] = [_event("received", "ok", f"issue={issue}")]
    build_dir = Path(tempfile.mkdtemp(prefix="workflow-"))
    image_paths: list[str] = list(images)
    try:
        if fail_stage == "parse":
            events.append(_event("parsed", "failed", "", failure_stage="parse", failure_reason="simulated parse failure"))
            return {"status": "failed", "failure_stage": "parse", "failure_reason": "simulated parse failure", "events": events, "pages": 0, "published": False, "archive_dir": "", "pptx": ""}
        if body:
            rc, parsed, stderr = _run("parse_issue.py", ["--body", body, "--download-dir", str(build_dir / "downloads"), "--json-out"])
            if rc != 0 or not parsed.get("ok"):
                reason = parsed.get("errors") or stderr.strip() or "parse failed"
                events.append(_event("parsed", "failed", "", failure_stage="parse", failure_reason=str(reason)))
                return {"status": "failed", "failure_stage": "parse", "failure_reason": str(reason), "events": events, "pages": 0, "published": False, "archive_dir": "", "pptx": ""}
            image_paths = [item["path"] for item in parsed["images"] if item.get("path")]
            events.append(_event("parsed", "ok", f"images={len(image_paths)}"))
        else:
            events.append(_event("parsed", "ok", f"images={len(image_paths)}"))
        if fail_stage == "convert":
            events.append(_event("parsed", "ok", f"images={len(image_paths)}"))
            events.append(_event("converted", "failed", "", failure_stage="convert", failure_reason="simulated convert failure"))
            return {"status": "failed", "failure_stage": "convert", "failure_reason": "simulated convert failure", "events": events, "pages": 0, "published": False, "archive_dir": "", "pptx": ""}
        if not image_paths:
            if fail_stage in {"qa", "archive", "publish"}:
                sample = build_dir / "simulated.png"
                _make_sample_image(sample, "SIMULATED", "#1f77b4")
                image_paths = [str(sample)]
                events.append(_event("parsed", "ok", "images=1 simulated"))
            else:
                events.append(_event("parsed", "failed", "", failure_stage="parse", failure_reason="no images provided"))
                return {"status": "failed", "failure_stage": "parse", "failure_reason": "no images provided", "events": events, "pages": 0, "published": False, "archive_dir": "", "pptx": ""}

        pptx_path = build_dir / "deck.pptx"
        rc, converted, stderr = _run("convert.py", ["--images", *image_paths, "--output", str(pptx_path), "--json-out"])
        if rc != 0 or not converted.get("ok"):
            reason = converted.get("reason") or stderr.strip() or "convert failed"
            events.append(_event("converted", "failed", "", failure_stage="convert", failure_reason=str(reason)))
            return {"status": "failed", "failure_stage": "convert", "failure_reason": str(reason), "events": events, "pages": 0, "published": False, "archive_dir": "", "pptx": ""}
        pages = int(converted.get("pages") or 0)
        events.append(_event("converted", "ok", f"engine={converted.get('engine')} pages={pages}"))

        if fail_stage == "qa":
            events.append(_event("qa", "failed", "", failure_stage="qa", failure_reason="simulated qa failure"))
            return {"status": "failed", "failure_stage": "qa", "failure_reason": "simulated qa failure", "events": events, "pages": pages, "published": False, "archive_dir": "", "pptx": str(pptx_path)}

        preview_dir = build_dir / "previews"
        rc, qa, stderr = _run("qa_check.py", ["--pptx", str(pptx_path), "--expected-pages", str(pages), "--preview-dir", str(preview_dir), "--json-out"])
        if rc != 0 or not qa.get("ok"):
            detail_stage = qa.get("failure_stage") or "open"
            reason = qa.get("reason") or stderr.strip() or "qa failed"
            events.append(_event("qa", "failed", "", failure_stage=detail_stage, failure_reason=str(reason)))
            return {"status": "failed", "failure_stage": "qa", "failure_detail": detail_stage, "failure_reason": str(reason), "events": events, "pages": pages, "published": False, "archive_dir": "", "pptx": str(pptx_path)}

        if fail_stage == "archive":
            events.append(_event("archived", "failed", "", failure_stage="archive", failure_reason="simulated archive failure"))
            return {"status": "failed", "failure_stage": "archive", "failure_reason": "simulated archive failure", "events": events, "pages": pages, "published": False, "archive_dir": "", "pptx": str(pptx_path)}
        events.append(_event("qa", "ok", f"preview_renderer={qa.get('preview_renderer')} previews={len(qa.get('previews') or [])}"))

        qa_json = build_dir / "qa.json"
        qa_json.write_text(json.dumps(qa, ensure_ascii=False), encoding="utf-8")
        archive_args = [
            "--issue",
            str(issue),
            "--output-root",
            str(output_root),
            "--status",
            "succeeded",
            "--qa-report",
            str(qa_json),
            "--json-out",
        ]
        if date:
            archive_args += ["--date", date]
        if seq is not None:
            archive_args += ["--seq", str(seq)]
        for item in image_paths:
            archive_args += ["--original", item]
        for item in qa.get("previews") or []:
            archive_args += ["--preview", item]
        archive_args += ["--pptx", str(pptx_path)]
        rc, archived, stderr = _run("archive.py", archive_args)
        if rc != 0 or not archived.get("ok"):
            reason = archived.get("reason") or stderr.strip() or "archive failed"
            events.append(_event("archived", "failed", "", failure_stage="archive", failure_reason=str(reason)))
            return {"status": "failed", "failure_stage": "archive", "failure_reason": str(reason), "events": events, "pages": pages, "published": False, "archive_dir": "", "pptx": str(pptx_path)}
        archive_dir = archived["dir"]
        dir_name = archived.get("dir_name", Path(archive_dir).name)
        archived_pptx = ""
        pptx_dir = Path(archive_dir) / "pptx"
        if pptx_dir.is_dir():
            files = sorted(pptx_dir.glob("*.pptx"))
            if files:
                archived_pptx = str(files[0])
        events.append(_event("archived", "ok", f"dir=output/{dir_name} reused={archived.get('reused')}"))

        if fail_stage == "publish":
            events.append(_event("published", "failed", "", failure_stage="publish", failure_reason="simulated publish failure"))
            return {"status": "failed", "failure_stage": "publish", "failure_reason": "simulated publish failure", "events": events, "pages": pages, "published": False, "archive_dir": archive_dir, "pptx": archived_pptx or str(pptx_path)}

        publish_args = [
            "--issue",
            str(issue),
            "--output-root",
            str(output_root),
            "--dir-name",
            dir_name,
            "--repo",
            repo,
            "--json-out",
        ]
        if dry_run:
            publish_args.append("--dry-run")
        else:
            publish_args += ["--branch", "main"]
        rc, published, stderr = _run("publish.py", publish_args)
        if rc != 0 or not published.get("ok"):
            reason = published.get("reason") or published.get("error") or stderr.strip() or "publish failed"
            events.append(_event("published", "failed", "", failure_stage="publish", failure_reason=str(reason)))
            return {"status": "failed", "failure_stage": "publish", "failure_reason": str(reason), "events": events, "pages": pages, "published": False, "archive_dir": archive_dir, "pptx": archived_pptx or str(pptx_path)}
        published_flag = bool(published.get("pushed")) and not dry_run
        events.append(_event("published", "ok" if not dry_run else "dry_run", f"plan={published.get('commit_candidates')} candidates"))
        return {
            "status": "succeeded",
            "failure_stage": "",
            "failure_reason": "",
            "events": events,
            "pages": pages,
            "published": published_flag,
            "archive_dir": archive_dir,
            "pptx": archived_pptx or str(pptx_path),
            "publish": published,
        }
    finally:
        pass


def _default_scenarios(output_root: Path, repo: str) -> dict[str, Any]:
    sample_dir = Path(tempfile.mkdtemp(prefix="workflow-samples-"))
    first = sample_dir / "sample_a.png"
    second = sample_dir / "sample_b.png"
    _make_sample_image(first, "SAMPLE A", "#1f77b4")
    _make_sample_image(second, "SAMPLE B", "#d62728")
    success = _pipeline(True, None, [str(first), str(second)], 1, None, None, output_root, "", repo)
    success["name"] = "success"

    bad_pptx = sample_dir / "corrupt.pptx"
    bad_pptx.write_bytes(b"not a valid pptx")
    rc, qa_payload, stderr = _run("qa_check.py", ["--pptx", str(bad_pptx), "--json-out"])
    events = [
        _event("received", "ok", "issue=1"),
        _event("parsed", "ok", "images=1"),
        _event("converted", "ok", "engine=simulated pages=1"),
        _event(
            "qa",
            "failed",
            "",
            failure_stage=qa_payload.get("failure_stage") or "qa",
            failure_reason=qa_payload.get("reason") or stderr.strip() or "qa failed",
        ),
    ]
    failure = {
        "name": "failure",
        "status": "failed",
        "failure_stage": "qa",
        "failure_detail": qa_payload.get("failure_stage") or "open",
        "failure_reason": qa_payload.get("reason") or stderr.strip(),
        "events": events,
        "pages": 1,
        "published": False,
        "archive_dir": "",
        "pptx": "",
    }
    return {"ok": True, "dry_run": True, "scenarios": [success, failure]}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="workflow.py", description="Issue-to-editable-PPT automation workflow state machine")
    sub = parser.add_subparsers(dest="command")
    run_parser = sub.add_parser("run", help="run the workflow pipeline")
    run_parser.add_argument("--dry-run", action="store_true", help="simulate conversion/QA/archive/publish without remote changes")
    run_parser.add_argument("--body", default=None, help="Issue markdown body file")
    run_parser.add_argument("--images", nargs="*", default=[], help="image paths for direct conversion")
    run_parser.add_argument("--issue", type=int, default=1, help="Issue number")
    run_parser.add_argument("--date", default=None, help="Beijing date YYYYMMDD")
    run_parser.add_argument("--seq", type=int, default=None, help="sequence number NNN")
    run_parser.add_argument("--output-root", default=None, help="archive root directory")
    run_parser.add_argument("--fail-stage", default="", help="simulate failure at a stage")
    run_parser.add_argument("--repo", default=os.environ.get("REPO_FULL_NAME", ""), help="owner/repo for publish reply")
    run_parser.add_argument("--json-out", action="store_true", help="emit JSON result")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command != "run":
        parser.print_help()
        return 0
    repo = args.repo or "pangpang20/image-to-editable-ppt"
    if args.body or args.images or args.fail_stage:
        if args.output_root:
            output_root = Path(args.output_root)
        elif args.dry_run:
            output_root = Path(tempfile.mkdtemp(prefix="workflow-output-"))
        else:
            output_root = ROOT / "output"
        payload = _pipeline(
            args.dry_run,
            args.body,
            args.images,
            args.issue,
            args.date,
            args.seq,
            output_root,
            args.fail_stage,
            repo,
        )
        payload["dry_run"] = args.dry_run
        print(json.dumps(payload, ensure_ascii=False))
        if args.dry_run:
            return 0
        return 0 if payload["status"] == "succeeded" else 1
    if args.dry_run:
        output_root = Path(args.output_root) if args.output_root else Path(tempfile.mkdtemp(prefix="workflow-output-"))
        payload = _default_scenarios(output_root, repo)
        payload["dry_run"] = True
        print(json.dumps(payload, ensure_ascii=False))
        return 0
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
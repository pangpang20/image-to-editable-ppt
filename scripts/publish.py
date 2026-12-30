from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any

TASK_DIR_RE = re.compile(r"^\d{11}$")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _prefix_for(root: Path) -> str:
    try:
        relative = root.resolve().relative_to(Path.cwd().resolve())
        return str(relative).replace(os.sep, "/")
    except ValueError:
        return root.name or "output"


def whitelist_files(output_root: Path) -> list[tuple[str, Path]]:
    prefix = _prefix_for(output_root)
    result: list[tuple[str, Path]] = []
    if not output_root.exists():
        return result
    for path in sorted(output_root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(output_root)
        if any(part.startswith(".") for part in rel.parts):
            continue
        if len(rel.parts) == 1:
            if rel.name != "manifest.json":
                continue
        elif not TASK_DIR_RE.match(rel.parts[0]):
            continue
        display = f"{prefix}/{rel.as_posix()}" if prefix and prefix != "." else rel.as_posix()
        result.append((display, path))
    return result


def build_plan(output_root: Path, hashes_path: Path) -> tuple[list[dict[str, Any]], dict[str, str]]:
    hashes: dict[str, str] = {}
    if hashes_path.is_file():
        try:
            loaded = json.loads(hashes_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                hashes = {str(k): str(v) for k, v in loaded.items()}
        except Exception:
            hashes = {}
    plan: list[dict[str, Any]] = []
    for display, path in whitelist_files(output_root):
        digest = _sha256(path)
        previous = hashes.get(display)
        unchanged = previous == digest
        action = "unchanged" if unchanged else ("update" if previous else "add")
        plan.append(
            {
                "path": display,
                "sha256": digest,
                "bytes": path.stat().st_size,
                "unchanged": unchanged,
                "action": action,
            }
        )
    return plan, hashes


def _reply_body(issue: int, dir_name: str, previews: list[str], status: str, failure_stage: str, reason: str) -> str:
    if status == "succeeded":
        lines = [
            f"[Issue to PPT] Issue #{issue} 处理完成。",
            f"归档目录：output/{dir_name}/",
            f"PPTX：output/{dir_name}/pptx/",
            f"预览：output/{dir_name}/previews/",
            f"处理报告：output/{dir_name}/report.json",
        ]
        if previews:
            lines.append("预览文件：" + ", ".join(previews))
        return "\n".join(lines)
    return "\n".join(
        [
            f"[Issue to PPT] Issue #{issue} 处理失败。",
            f"失败阶段：{failure_stage or 'unknown'}",
            f"失败原因：{reason or 'unknown'}",
            f"归档目录：output/{dir_name}/",
        ]
    )


def _post_comment(repo: str, issue: int, body: str) -> tuple[bool, str]:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if not token:
        return False, "AUTH_MISSING"
    url = f"https://api.github.com/repos/{repo}/issues/{issue}/comments"
    request = urllib.request.Request(
        url,
        data=json.dumps({"body": body}).encode("utf-8"),
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "User-Agent": "issue-to-ppt-workflow/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return 200 <= response.status < 300, f"HTTP {response.status}"
    except Exception as exc:
        return False, f"COMMENT_FAILED:{exc}"


def _git(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], capture_output=True, text=True)


def publish(
    dry_run: bool,
    repo: str,
    issue: int,
    output_root: str,
    branch: str,
    message: str,
    status: str,
    failure_stage: str,
    failure_reason: str,
    dir_name: str,
    previews: list[str],
    no_reply: bool,
) -> dict[str, Any]:
    root = Path(output_root)
    hashes_path = root / ".publish-hashes.json"
    plan, hashes = build_plan(root, hashes_path)
    changed = [item for item in plan if not item["unchanged"]]
    reply_body = _reply_body(issue, dir_name, previews, status, failure_stage, failure_reason)
    payload: dict[str, Any] = {
        "ok": True,
        "dry_run": dry_run,
        "creates_pr": False,
        "branch": branch,
        "repo": repo,
        "issue": issue,
        "output_root": str(root),
        "plan": plan,
        "commit_candidates": len(changed),
        "reply_body": reply_body,
        "comments_posted": False,
        "pushed": False,
    }
    if dry_run:
        return payload
    if not changed:
        payload["message"] = "no changed files under whitelist"
        if not no_reply and repo:
            ok, detail = _post_comment(repo, issue, reply_body)
            payload["comments_posted"] = ok
            payload["comment_detail"] = detail
        return payload
    add = _git(["add", "--", *[item["path"] for item in changed]])
    if add.returncode != 0:
        payload["ok"] = False
        payload["error"] = "GIT_ADD_FAILED"
        payload["reason"] = add.stderr.strip()[-300:]
        return payload
    commit = _git(["commit", "-m", message])
    if commit.returncode != 0:
        payload["ok"] = False
        payload["error"] = "GIT_COMMIT_FAILED"
        payload["reason"] = (commit.stderr or commit.stdout).strip()[-300:]
        return payload
    push = _git(["push", "origin", f"HEAD:{branch}"])
    if push.returncode != 0:
        payload["ok"] = False
        payload["error"] = "GIT_PUSH_FAILED"
        payload["reason"] = (push.stderr or push.stdout).strip()[-300:]
        return payload
    payload["pushed"] = True
    for item in plan:
        hashes[item["path"]] = item["sha256"]
    hashes_path.write_text(json.dumps(hashes, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not no_reply and repo:
        ok, detail = _post_comment(repo, issue, reply_body)
        payload["comments_posted"] = ok
        payload["comment_detail"] = detail
    return payload


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="publish.py", description="Publish archived output/ artifacts to main (no PR) with hash dedupe and Issue reply")
    parser.add_argument("--dry-run", action="store_true", help="only print the publish plan; no network, no commit, no reply")
    parser.add_argument("--repo", default=os.environ.get("REPO_FULL_NAME", ""), help="owner/repo")
    parser.add_argument("--issue", type=int, default=0, help="Issue number")
    parser.add_argument("--output-root", default="output", help="archive root directory")
    parser.add_argument("--branch", default="main", help="target branch for direct push")
    parser.add_argument("--dir-name", default="", help="task directory name YYYYMMDDNNN")
    parser.add_argument("--preview", action="append", default=[], help="preview path to mention in reply")
    parser.add_argument("--status", default="succeeded", help="task status for reply")
    parser.add_argument("--failure-stage", default="", help="failure stage for failed reply")
    parser.add_argument("--failure-reason", default="", help="failure reason for failed reply")
    parser.add_argument("--message", default="", help="commit message")
    parser.add_argument("--no-reply", action="store_true", help="skip posting Issue comment")
    parser.add_argument("--json-out", action="store_true", help="emit JSON result")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    dir_name = args.dir_name
    if not dir_name:
        manifest_path = Path(args.output_root) / "manifest.json"
        if manifest_path.is_file():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                entry = manifest.get("issues", {}).get(str(args.issue))
                if entry:
                    dir_name = entry.get("dir", "")
            except Exception:
                dir_name = ""
        if not dir_name:
            candidates = sorted(
                p.name for p in Path(args.output_root).iterdir() if p.is_dir() and TASK_DIR_RE.match(p.name)
            ) if Path(args.output_root).exists() else []
            dir_name = candidates[-1] if candidates else ""
    message = args.message or f"chore: publish issue #{args.issue} output artifacts"
    payload = publish(
        args.dry_run,
        args.repo,
        args.issue,
        args.output_root,
        args.branch,
        message,
        args.status,
        args.failure_stage,
        args.failure_reason,
        dir_name,
        args.preview,
        args.no_reply,
    )
    print(json.dumps(payload, ensure_ascii=False))
    if not payload.get("ok") and not args.dry_run:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
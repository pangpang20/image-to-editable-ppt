from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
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
    return "output"


def _whitelist_rel(rel: Path) -> bool:
    if any(part.startswith(".") for part in rel.parts):
        return False
    if len(rel.parts) == 1:
        return rel.name == "manifest.json"
    return bool(TASK_DIR_RE.match(rel.parts[0]))


def whitelist_files(output_root: Path) -> list[tuple[str, Path]]:
    prefix = _prefix_for(output_root)
    result: list[tuple[str, Path]] = []
    if not output_root.exists():
        return result
    for path in sorted(output_root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(output_root)
        if not _whitelist_rel(rel):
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
            f"PPTX：output/{dir_name}/result.pptx",
            f"预览：output/{dir_name}/preview/",
            f"处理报告：output/{dir_name}/report.md",
            f"任务清单：output/{dir_name}/manifest.json",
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


def _git(args: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], capture_output=True, text=True, env=env)


def _git_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    author_name = env.get("GIT_AUTHOR_NAME") or env.get("BOT_USERNAME") or "grape-agent"
    author_email = env.get("GIT_AUTHOR_EMAIL") or f"{author_name}@noreply.git.com"
    committer_name = env.get("GIT_COMMITTER_NAME") or author_name
    committer_email = env.get("GIT_COMMITTER_EMAIL") or author_email
    env.setdefault("GIT_AUTHOR_NAME", author_name)
    env.setdefault("GIT_AUTHOR_EMAIL", author_email)
    env.setdefault("GIT_COMMITTER_NAME", committer_name)
    env.setdefault("GIT_COMMITTER_EMAIL", committer_email)
    if extra:
        env.update(extra)
    return env


def _display_allowed(display: str, prefix: str) -> bool:
    rel_text = display
    if prefix and prefix != ".":
        if not display.startswith(prefix + "/"):
            return False
        rel_text = display[len(prefix) + 1:]
    return _whitelist_rel(Path(rel_text))


def _build_commit(
    root: Path,
    base_sha: str,
    message: str,
    items: list[tuple[str, Path]],
    managed_dirs: set[str],
) -> tuple[str | None, str]:
    env_base = _git_env()
    with tempfile.TemporaryDirectory(prefix="publish-index-") as index_dir:
        index_env = dict(env_base)
        index_env["GIT_INDEX_FILE"] = str(Path(index_dir) / "index")
        read = _git(["read-tree", base_sha], env=index_env)
        if read.returncode != 0:
            return None, f"GIT_READ_TREE_FAILED:{read.stderr.strip()[-300:]}"
        for display, path in items:
            blob = _git(["hash-object", "-w", "--", str(path)], env=env_base)
            if blob.returncode != 0:
                return None, f"GIT_HASH_OBJECT_FAILED:{blob.stderr.strip()[-300:]}"
            blob_oid = blob.stdout.strip()
            update = _git(
                ["update-index", "--add", "--cacheinfo", f"100644,{blob_oid},{display}"],
                env=index_env,
            )
            if update.returncode != 0:
                return None, f"GIT_UPDATE_INDEX_FAILED:{update.stderr.strip()[-300:]}"
        local_displays = {display for display, _ in items}
        if managed_dirs:
            listed = _git(["ls-tree", "-r", "--name-only", base_sha], env=env_base)
            if listed.returncode != 0:
                return None, f"GIT_LS_TREE_FAILED:{listed.stderr.strip()[-300:]}"
            for base_path in listed.stdout.splitlines():
                base_path = base_path.strip()
                if not base_path or base_path in local_displays:
                    continue
                if any(base_path.startswith(prefix + "/") for prefix in managed_dirs):
                    _git(["update-index", "--force-remove", "--", base_path], env=index_env)
        write_tree = _git(["write-tree"], env=index_env)
        if write_tree.returncode != 0:
            return None, f"GIT_WRITE_TREE_FAILED:{write_tree.stderr.strip()[-300:]}"
        tree_sha = write_tree.stdout.strip()
    base_tree = _git(["rev-parse", f"{base_sha}^{{tree}}"], env=env_base)
    if base_tree.returncode != 0:
        return None, f"GIT_BASE_TREE_FAILED:{base_tree.stderr.strip()[-300:]}"
    if tree_sha == base_tree.stdout.strip():
        return "", ""
    commit = _git(["commit-tree", tree_sha, "-p", base_sha, "-m", message], env=env_base)
    if commit.returncode != 0:
        return None, f"GIT_COMMIT_FAILED:{commit.stderr.strip()[-300:]}"
    return commit.stdout.strip(), ""


def _load_pending(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else {}
    except Exception:
        return {}


def _clear_pending(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def _signature(plan: list[dict[str, Any]]) -> str:
    payload = [(item["path"], item["sha256"]) for item in plan]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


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
    pending_path = root / ".publish-pending.json"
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

    def fail(error: str, reason: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        payload["ok"] = False
        payload["error"] = error
        payload["reason"] = reason
        reply_reason = f"{error}: {reason}" if reason else error
        failure_body = _reply_body(issue, dir_name, previews, "failed", failure_stage or "publish", reply_reason)
        payload["reply_body"] = failure_body
        if not no_reply and repo:
            ok, detail = _post_comment(repo, issue, failure_body)
            payload["comments_posted"] = ok
            payload["comment_detail"] = detail
        if extra:
            payload.update(extra)
        return payload

    if dry_run:
        return payload
    pending = _load_pending(pending_path)
    if pending and pending.get("branch") == branch:
        pending_commit = str(pending.get("commit") or "")
        commit_exists = pending_commit and _git(["cat-file", "-e", f"{pending_commit}^{{commit}}"]).returncode == 0
        if not commit_exists:
            pending = {}
            _clear_pending(pending_path)
    else:
        pending = {}
    if not changed and not pending:
        payload["message"] = "no changed files under whitelist"
        if not no_reply and repo:
            ok, detail = _post_comment(repo, issue, reply_body)
            payload["comments_posted"] = ok
            payload["comment_detail"] = detail
        return payload

    fetch = _git(["fetch", "origin", branch], env=_git_env())
    if fetch.returncode != 0:
        return fail("GIT_FETCH_FAILED", (fetch.stderr or fetch.stdout).strip()[-300:])
    base_ref = _git(["rev-parse", "--verify", f"origin/{branch}"], env=_git_env())
    if base_ref.returncode != 0:
        return fail("BASE_NOT_FOUND", (base_ref.stderr or base_ref.stdout).strip()[-300:])
    base_sha = base_ref.stdout.strip()
    signature = _signature(plan)
    candidate = ""

    if pending:
        pending_commit = str(pending.get("commit") or "")
        ancestor = _git(["merge-base", "--is-ancestor", pending_commit, base_sha], env=_git_env())
        if ancestor.returncode == 0:
            for item in plan:
                hashes[item["path"]] = item["sha256"]
            hashes_path.write_text(json.dumps(hashes, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            _clear_pending(pending_path)
            payload["pushed"] = True
            payload["commit"] = pending_commit
            payload["message"] = "pending publish already on remote"
            if not no_reply and repo:
                ok, detail = _post_comment(repo, issue, reply_body)
                payload["comments_posted"] = ok
                payload["comment_detail"] = detail
            return payload
        if pending.get("base") == base_sha and pending.get("signature") == signature:
            candidate = pending_commit
        else:
            _clear_pending(pending_path)

    if not candidate:
        if not changed:
            payload["message"] = "no changed files under whitelist"
            if not no_reply and repo:
                ok, detail = _post_comment(repo, issue, reply_body)
                payload["comments_posted"] = ok
                payload["comment_detail"] = detail
            return payload
        prefix = _prefix_for(root)
        managed_dirs: set[str] = set()
        for display, _ in whitelist_files(root):
            rel_text = display
            if prefix and prefix != ".":
                if not display.startswith(prefix + "/"):
                    continue
                rel_text = display[len(prefix) + 1:]
            parts = Path(rel_text).parts
            if len(parts) >= 2:
                managed_dirs.add(f"{prefix}/{parts[0]}" if prefix and prefix != "." else parts[0])
        file_map = dict(whitelist_files(root))
        items = [(item["path"], file_map[item["path"]]) for item in plan]
        candidate, error = _build_commit(root, base_sha, message, items, managed_dirs)
        if candidate is None:
            return fail(error.split(":", 1)[0], error)
        if not candidate:
            for item in plan:
                hashes[item["path"]] = item["sha256"]
            hashes_path.write_text(json.dumps(hashes, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            _clear_pending(pending_path)
            payload["message"] = "already up to date on remote"
            if not no_reply and repo:
                ok, detail = _post_comment(repo, issue, reply_body)
                payload["comments_posted"] = ok
                payload["comment_detail"] = detail
            return payload
        diff = _git(["diff", "--name-only", base_sha, candidate], env=_git_env())
        if diff.returncode != 0:
            return fail("GIT_DIFF_FAILED", (diff.stderr or diff.stdout).strip()[-300:])
        bad_paths = [line.strip() for line in diff.stdout.splitlines() if line.strip() and not _display_allowed(line.strip(), prefix)]
        if bad_paths:
            return fail("WHITELIST_VIOLATION", ", ".join(bad_paths[:10]))

    pending_path.write_text(
        json.dumps(
            {
                "branch": branch,
                "base": base_sha,
                "commit": candidate,
                "signature": signature,
                "updated_at": "pending",
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    push = _git(["push", "origin", f"{candidate}:refs/heads/{branch}"], env=_git_env())
    if push.returncode != 0:
        return fail(
            "GIT_PUSH_FAILED",
            (push.stderr or push.stdout).strip()[-300:],
            {"pending_commit": candidate},
        )
    _clear_pending(pending_path)
    payload["pushed"] = True
    payload["commit"] = candidate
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

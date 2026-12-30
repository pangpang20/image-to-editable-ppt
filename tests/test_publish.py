import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_script(*args, env=None, cwd=None):
    merged = dict(os.environ)
    if env:
        merged.update(env)
    return subprocess.run(
        [sys.executable, *args],
        cwd=cwd or ROOT,
        capture_output=True,
        text=True,
        env=merged,
    )


def git(cwd, *args):
    proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {proc.stderr}\n{proc.stdout}")
    return proc.stdout


def make_repo(base):
    remote = base / "origin.git"
    seed = base / "seed"
    git(base, "init", "--bare", str(remote))
    git(base, "init", "-b", "main", str(seed))
    (seed / "README.md").write_text("base\n", encoding="utf-8")
    git(seed, "add", "README.md")
    git(seed, "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "init")
    git(seed, "remote", "add", "origin", str(remote))
    git(seed, "push", "origin", "main")
    git(seed, "checkout", "-b", "feat/issue-1")
    (seed / "app.py").write_text("unreviewed feature code\n", encoding="utf-8")
    git(seed, "add", "app.py")
    git(seed, "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "feature code")
    out = seed / "output" / "20261230001" / "pptx"
    out.mkdir(parents=True)
    (out / "deck.pptx").write_bytes(b"deck-content")
    return remote, seed, out


class PublishTest(unittest.TestCase):
    def test_dry_run_plan_only_output_and_no_secret(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_root = Path(tmp) / "output"
            task_dir = output_root / "20261230001"
            (task_dir / "pptx").mkdir(parents=True)
            (task_dir / "pptx" / "deck.pptx").write_bytes(b"fake-pptx")
            (output_root / "outside.txt").write_text("not allowed")
            secret_value = "ghp_" + "A" * 36
            proc = run_script(
                "scripts/publish.py",
                "--dry-run",
                "--repo",
                "pangpang20/image-to-editable-ppt",
                "--issue",
                "1",
                "--output-root",
                str(output_root),
                "--json-out",
                env={"GITHUB_TOKEN": secret_value, "GH_TOKEN": secret_value},
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["dry_run"])
            self.assertFalse(payload["creates_pr"])
            self.assertEqual(payload["branch"], "main")
            planned = [item["path"] for item in payload["plan"]]
            self.assertTrue(all(path.startswith("output/") for path in planned))
            self.assertNotIn("output/outside.txt", planned)
            self.assertNotIn(secret_value, proc.stdout)
            self.assertNotIn(secret_value, proc.stderr)
            self.assertIn("reply_body", payload)
            self.assertIn("20261230001", payload["reply_body"])
            self.assertIn("20261230001/result.pptx", payload["reply_body"])
            self.assertIn("20261230001/report.md", payload["reply_body"])

    def test_hash_dedupe_marks_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_root = Path(tmp) / "output"
            task_dir = output_root / "20261230001" / "pptx"
            task_dir.mkdir(parents=True)
            deck = task_dir / "deck.pptx"
            deck.write_bytes(b"deck-content")
            digest = hashlib.sha256(deck.read_bytes()).hexdigest()
            index = output_root / ".publish-hashes.json"
            rel = "output/20261230001/pptx/deck.pptx"
            index.write_text(json.dumps({rel: digest}))
            proc = run_script(
                "scripts/publish.py",
                "--dry-run",
                "--output-root",
                str(output_root),
                "--json-out",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            entries = {item["path"]: item for item in payload["plan"]}
            self.assertTrue(entries[rel]["unchanged"])
            self.assertEqual(payload["commit_candidates"], 0)

    def test_publish_only_pushes_whitelist_without_feature_branch_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            remote, seed, _ = make_repo(Path(tmp))
            proc = run_script(
                str(ROOT / "scripts" / "publish.py"),
                "--branch",
                "main",
                "--issue",
                "1",
                "--output-root",
                "output",
                "--message",
                "chore: publish output",
                "--no-reply",
                "--json-out",
                cwd=seed,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["pushed"])
            names = set(
                git(Path(tmp), "--git-dir", str(remote), "ls-tree", "-r", "--name-only", "main").splitlines()
            )
            self.assertIn("README.md", names)
            self.assertIn("output/20261230001/pptx/deck.pptx", names)
            self.assertNotIn("app.py", names)
            log = git(Path(tmp), "--git-dir", str(remote), "log", "--oneline", "main").splitlines()
            self.assertEqual(len(log), 2)

    def test_push_failure_recovers_on_retry_without_duplicate_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            remote, seed, _ = make_repo(Path(tmp))
            hook = remote / "hooks" / "pre-receive"
            flag = remote / "reject_once"
            hook.write_text(
                "#!/bin/sh\n"
                f'if [ -f "{flag}" ]; then rm -f "{flag}"; exit 1; fi\n'
                "exit 0\n",
                encoding="utf-8",
            )
            hook.chmod(0o755)
            flag.write_text("1", encoding="utf-8")
            args = [
                str(ROOT / "scripts" / "publish.py"),
                "--branch",
                "main",
                "--issue",
                "1",
                "--output-root",
                "output",
                "--message",
                "chore: publish output",
                "--no-reply",
                "--json-out",
            ]
            first = run_script(*args, cwd=seed)
            self.assertNotEqual(first.returncode, 0)
            first_payload = json.loads(first.stdout)
            self.assertEqual(first_payload["error"], "GIT_PUSH_FAILED")
            self.assertTrue((seed / "output" / ".publish-pending.json").is_file())
            self.assertFalse((seed / "output" / ".publish-hashes.json").exists())
            self.assertEqual(
                len(git(Path(tmp), "--git-dir", str(remote), "log", "--oneline", "main").splitlines()),
                1,
            )
            second = run_script(*args, cwd=seed)
            self.assertEqual(second.returncode, 0, second.stderr)
            second_payload = json.loads(second.stdout)
            self.assertTrue(second_payload["pushed"])
            self.assertFalse((seed / "output" / ".publish-pending.json").exists())
            self.assertTrue((seed / "output" / ".publish-hashes.json").is_file())
            log = git(Path(tmp), "--git-dir", str(remote), "log", "--oneline", "main").splitlines()
            self.assertEqual(len(log), 2)
            names = set(
                git(Path(tmp), "--git-dir", str(remote), "ls-tree", "-r", "--name-only", "main").splitlines()
            )
            self.assertIn("output/20261230001/pptx/deck.pptx", names)
            self.assertNotIn("app.py", names)
            third = run_script(*args, cwd=seed)
            self.assertEqual(third.returncode, 0, third.stderr)
            self.assertEqual(json.loads(third.stdout)["commit_candidates"], 0)
            self.assertEqual(
                len(git(Path(tmp), "--git-dir", str(remote), "log", "--oneline", "main").splitlines()),
                2,
            )

    def test_incremental_publish_preserves_existing_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            remote, seed, out = make_repo(Path(tmp))
            args = [
                str(ROOT / "scripts" / "publish.py"),
                "--branch",
                "main",
                "--issue",
                "1",
                "--output-root",
                "output",
                "--message",
                "chore: publish output",
                "--no-reply",
                "--json-out",
            ]
            first = run_script(*args, cwd=seed)
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertTrue(json.loads(first.stdout)["pushed"])
            (out / "extra.pptx").write_bytes(b"extra-content")
            second = run_script(*args, cwd=seed)
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertTrue(json.loads(second.stdout)["pushed"])
            names = set(
                git(Path(tmp), "--git-dir", str(remote), "ls-tree", "-r", "--name-only", "main").splitlines()
            )
            self.assertIn("output/20261230001/pptx/deck.pptx", names)
            self.assertIn("output/20261230001/pptx/extra.pptx", names)
            self.assertNotIn("app.py", names)

    def test_push_failure_attempts_failure_reply_without_auth(self):
        with tempfile.TemporaryDirectory() as tmp:
            remote, seed, _ = make_repo(Path(tmp))
            hook = remote / "hooks" / "pre-receive"
            hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
            hook.chmod(0o755)
            proc = run_script(
                str(ROOT / "scripts" / "publish.py"),
                "--branch",
                "main",
                "--issue",
                "1",
                "--output-root",
                "output",
                "--repo",
                "pangpang20/image-to-editable-ppt",
                "--message",
                "chore: publish output",
                "--json-out",
                cwd=seed,
                env={"GITHUB_TOKEN": "", "GH_TOKEN": ""},
            )
            self.assertNotEqual(proc.returncode, 0)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["error"], "GIT_PUSH_FAILED")
            self.assertFalse(payload["comments_posted"])
            self.assertEqual(payload["comment_detail"], "AUTH_MISSING")
            self.assertIn("处理失败", payload["reply_body"])
            self.assertIn("失败阶段：publish", payload["reply_body"])
            self.assertIn("GIT_PUSH_FAILED", payload["reply_body"])

    def test_non_output_root_still_publishes_under_output_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            remote, seed, _ = make_repo(Path(tmp))
            alt = Path(tmp) / "outroot" / "20261230001" / "pptx"
            alt.mkdir(parents=True)
            (alt / "custom.pptx").write_bytes(b"custom-deck")
            proc = run_script(
                str(ROOT / "scripts" / "publish.py"),
                "--branch",
                "main",
                "--issue",
                "1",
                "--output-root",
                "../outroot",
                "--message",
                "chore: publish output",
                "--no-reply",
                "--json-out",
                cwd=seed,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["pushed"])
            names = set(
                git(Path(tmp), "--git-dir", str(remote), "ls-tree", "-r", "--name-only", "main").splitlines()
            )
            self.assertIn("output/20261230001/pptx/custom.pptx", names)
            self.assertFalse(any(name.startswith("outroot/") for name in names))


if __name__ == "__main__":
    unittest.main()
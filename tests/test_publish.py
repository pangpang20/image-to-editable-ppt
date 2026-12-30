import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_script(*args, env=None):
    merged = dict(os.environ)
    if env:
        merged.update(env)
    return subprocess.run(
        [sys.executable, *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=merged,
    )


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


if __name__ == "__main__":
    unittest.main()
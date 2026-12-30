import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_script(*args):
    return subprocess.run(
        [sys.executable, *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


class WorkflowTest(unittest.TestCase):
    def test_help(self):
        proc = run_script("scripts/workflow.py", "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_dry_run_covers_success_and_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = run_script(
                "scripts/workflow.py",
                "run",
                "--dry-run",
                "--output-root",
                tmp,
                "--json-out",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            scenarios = {item["name"]: item for item in payload["scenarios"]}
            self.assertIn("success", scenarios)
            self.assertIn("failure", scenarios)
            self.assertEqual(scenarios["success"]["status"], "succeeded")
            self.assertEqual(scenarios["failure"]["status"], "failed")
            self.assertTrue(scenarios["failure"]["failure_stage"])
            self.assertIn(
                "qa",
                [event["stage"] for event in scenarios["failure"]["events"]],
            )

    def test_dry_run_with_issue_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = run_script(
                "scripts/workflow.py",
                "run",
                "--dry-run",
                "--body",
                "tests/fixtures/issue_two_images.md",
                "--issue",
                "1",
                "--date",
                "20261230",
                "--seq",
                "1",
                "--output-root",
                tmp,
                "--json-out",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "succeeded")
            self.assertEqual(payload["pages"], 2)
            self.assertFalse(payload["published"])
            self.assertTrue(Path(payload["archive_dir"]).is_dir())
            self.assertTrue(payload["pptx"].endswith(".pptx"))
            self.assertTrue(Path(payload["pptx"]).is_file())

    def test_failure_stage_option(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = run_script(
                "scripts/workflow.py",
                "run",
                "--dry-run",
                "--fail-stage",
                "convert",
                "--output-root",
                tmp,
                "--json-out",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "failed")
            self.assertEqual(payload["failure_stage"], "convert")


if __name__ == "__main__":
    unittest.main()
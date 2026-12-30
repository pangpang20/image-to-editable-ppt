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


class QaCheckTest(unittest.TestCase):
    def test_good_pptx_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = run_script(
                "scripts/qa_check.py",
                "--pptx",
                "tests/fixtures/good.pptx",
                "--preview-dir",
                tmp,
                "--json-out",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["pages"], 1)
            self.assertEqual(payload["failure_stage"], "")
            self.assertEqual(len(payload["previews"]), 1)
            self.assertTrue(Path(payload["previews"][0]).is_file())

    def test_corrupt_pptx_fails_with_stage(self):
        proc = run_script(
            "scripts/qa_check.py",
            "--pptx",
            "tests/fixtures/bad.pptx",
            "--json-out",
        )
        self.assertNotEqual(proc.returncode, 0)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["failure_stage"], "open")
        self.assertIn("failure_stage=open", proc.stderr)

    def test_page_mismatch_fails(self):
        proc = run_script(
            "scripts/qa_check.py",
            "--pptx",
            "tests/fixtures/good.pptx",
            "--expected-pages",
            "2",
            "--json-out",
        )
        self.assertNotEqual(proc.returncode, 0)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["failure_stage"], "pages")


if __name__ == "__main__":
    unittest.main()
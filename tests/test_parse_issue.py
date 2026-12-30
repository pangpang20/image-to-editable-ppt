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


class ParseIssueTest(unittest.TestCase):
    def test_order_preserved(self):
        proc = run_script(
            "scripts/parse_issue.py",
            "--body",
            "tests/fixtures/issue_two_images.md",
            "--json-out",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        names = [Path(item["url"]).name for item in payload["images"]]
        self.assertEqual(names, ["page_a.png", "page_b.png"])
        self.assertTrue(all(item["valid"] for item in payload["images"]))

    def test_invalid_attachment_fails_with_code(self):
        proc = run_script(
            "scripts/parse_issue.py",
            "--body",
            "tests/fixtures/issue_invalid_attachment.md",
            "--json-out",
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("INVALID_ATTACHMENT", proc.stderr)

    def test_download_validates_and_orders(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = run_script(
                "scripts/parse_issue.py",
                "--body",
                "tests/fixtures/issue_two_images.md",
                "--download-dir",
                tmp,
                "--json-out",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            saved = [Path(item["path"]).name for item in payload["images"]]
            self.assertEqual(len(saved), 2)
            self.assertTrue(saved[0].startswith("001_"))
            self.assertTrue(saved[1].startswith("002_"))
            self.assertIn("page_a", saved[0])
            self.assertIn("page_b", saved[1])
            for item in payload["images"]:
                self.assertTrue(Path(item["path"]).is_file())

    def test_body_from_stdin(self):
        body = "# t\n![one](tests/fixtures/images/page_a.png)\n"
        proc = subprocess.run(
            [sys.executable, "scripts/parse_issue.py", "--body", "-", "--json-out"],
            cwd=ROOT,
            input=body,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(len(payload["images"]), 1)
        self.assertEqual(Path(payload["images"][0]["url"]).name, "page_a.png")


if __name__ == "__main__":
    unittest.main()
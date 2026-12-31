import json
import subprocess
import sys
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


class ComponentTest(unittest.TestCase):
    def test_upstream_metadata_and_license(self):
        base = ROOT / "components" / "image2editable"
        upstream = base / "UPSTREAM.md"
        self.assertTrue(upstream.is_file())
        text = upstream.read_text(encoding="utf-8")
        self.assertIn("DSY-Xueai/image2editable", text)
        self.assertIn("v0.2.0", text)
        self.assertIn("1a2ee66f99a534de2a88bb44d9358154748045ce", text)
        self.assertIn("MIT", text)
        self.assertTrue((base / "LICENSE").is_file())
        self.assertTrue((base / "image_to_ppt.py").is_file())
        self.assertTrue((base / "image2editable" / "cli.py").is_file())

    def test_adapter_describe_json(self):
        proc = run_script(
            "components/image2editable/adapter.py",
            "--describe",
            "--json-out",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["source"], "DSY-Xueai/image2editable")
        self.assertEqual(payload["version"], "v0.2.0")
        self.assertEqual(
            payload["commit"], "1a2ee66f99a534de2a88bb44d9358154748045ce"
        )
        self.assertEqual(payload["license"], "MIT")
        self.assertIn("convert", payload["interface"])

    def test_adapter_help(self):
        proc = run_script("components/image2editable/adapter.py", "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
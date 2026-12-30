import hashlib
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


class ArchiveTest(unittest.TestCase):
    def test_archive_structure_and_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = [
                "scripts/archive.py",
                "--issue",
                "1",
                "--date",
                "20261230",
                "--seq",
                "1",
                "--output-root",
                tmp,
                "--json-out",
            ]
            first = run_script(*args)
            self.assertEqual(first.returncode, 0, first.stderr)
            payload = json.loads(first.stdout)
            task_dir = Path(payload["dir"])
            self.assertEqual(task_dir.name, "20261230001")
            expected = [
                task_dir / "originals",
                task_dir / "pptx",
                task_dir / "previews",
                task_dir / "report.json",
                task_dir / "manifest.json",
            ]
            for path in expected:
                self.assertTrue(path.exists(), str(path))
            self.assertEqual(Path(payload["output_root"]).resolve(), Path(tmp).resolve())

            second = run_script(*args)
            self.assertEqual(second.returncode, 0, second.stderr)
            payload2 = json.loads(second.stdout)
            self.assertEqual(Path(payload2["dir"]), task_dir)
            self.assertTrue(payload2["reused"])
            dirs = [p for p in Path(tmp).iterdir() if p.is_dir()]
            self.assertEqual(len(dirs), 1)

    def test_same_issue_reuses_mapping(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = run_script(
                "scripts/archive.py",
                "--issue",
                "7",
                "--date",
                "20261230",
                "--seq",
                "2",
                "--output-root",
                tmp,
                "--json-out",
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            first_dir = json.loads(first.stdout)["dir"]
            second = run_script(
                "scripts/archive.py",
                "--issue",
                "7",
                "--date",
                "20261231",
                "--seq",
                "9",
                "--output-root",
                tmp,
                "--json-out",
            )
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual(json.loads(second.stdout)["dir"], first_dir)

    def test_seq_conflict_moves_next(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = run_script(
                "scripts/archive.py",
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
            self.assertEqual(first.returncode, 0, first.stderr)
            second = run_script(
                "scripts/archive.py",
                "--issue",
                "2",
                "--date",
                "20261230",
                "--seq",
                "1",
                "--output-root",
                tmp,
                "--json-out",
            )
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual(
                Path(json.loads(second.stdout)["dir"]).name, "20261230002"
            )

    def test_reuse_removes_stale_artifacts_and_rebuilds_manifest(self):
        page_a = "tests/fixtures/images/page_a.png"
        page_b = "tests/fixtures/images/page_b.png"
        with tempfile.TemporaryDirectory() as tmp:
            first = run_script(
                "scripts/archive.py",
                "--issue",
                "1",
                "--date",
                "20261230",
                "--seq",
                "1",
                "--output-root",
                tmp,
                "--original",
                page_a,
                "--original",
                page_b,
                "--preview",
                page_a,
                "--preview",
                page_b,
                "--json-out",
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            task_dir = Path(json.loads(first.stdout)["dir"])
            self.assertTrue((task_dir / "originals" / "page_b.png").is_file())
            self.assertTrue((task_dir / "previews" / "page_b.png").is_file())
            second = run_script(
                "scripts/archive.py",
                "--issue",
                "1",
                "--date",
                "20261230",
                "--seq",
                "1",
                "--output-root",
                tmp,
                "--original",
                page_a,
                "--preview",
                page_a,
                "--json-out",
            )
            self.assertEqual(second.returncode, 0, second.stderr)
            payload = json.loads(second.stdout)
            self.assertTrue(payload["reused"])
            self.assertFalse((task_dir / "originals" / "page_b.png").exists())
            self.assertFalse((task_dir / "previews" / "page_b.png").exists())
            manifest = json.loads((task_dir / "manifest.json").read_text(encoding="utf-8"))
            paths = [entry["path"] for entry in manifest["files"]]
            self.assertFalse(any("page_b" in path for path in paths))
            self.assertIn("originals/page_a.png", paths)

    def test_manifest_hashes_match_disk_on_reuse(self):
        page_a = "tests/fixtures/images/page_a.png"
        with tempfile.TemporaryDirectory() as tmp:
            args = [
                "scripts/archive.py",
                "--issue",
                "1",
                "--date",
                "20261230",
                "--seq",
                "1",
                "--output-root",
                tmp,
                "--original",
                page_a,
                "--json-out",
            ]
            first = run_script(*args)
            self.assertEqual(first.returncode, 0, first.stderr)
            task_dir = Path(json.loads(first.stdout)["dir"])
            second = run_script(*args)
            self.assertEqual(second.returncode, 0, second.stderr)
            manifest = json.loads((task_dir / "manifest.json").read_text(encoding="utf-8"))
            paths = [entry["path"] for entry in manifest["files"]]
            self.assertNotIn("manifest.json", paths)
            for entry in manifest["files"]:
                digest = hashlib.sha256((task_dir / entry["path"]).read_bytes()).hexdigest()
                self.assertEqual(entry["sha256"], digest, entry["path"])


if __name__ == "__main__":
    unittest.main()
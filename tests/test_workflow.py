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
            archive_dir = Path(payload["archive_dir"])
            self.assertTrue(archive_dir.is_dir())
            self.assertTrue(payload["pptx"].endswith(".pptx"))
            self.assertTrue(Path(payload["pptx"]).is_file())
            self.assertTrue((archive_dir / "input" / "image_001.png").is_file())
            self.assertTrue((archive_dir / "input" / "image_002.png").is_file())
            self.assertTrue((archive_dir / "result.pptx").is_file())
            self.assertTrue((archive_dir / "report.md").is_file())
            self.assertTrue((archive_dir / "manifest.json").is_file())
            self.assertTrue((archive_dir / "preview").is_dir())
            self.assertIn("environment", [event["stage"] for event in payload["events"]])
            manifest = json.loads((archive_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["status"], "succeeded")
            self.assertEqual(len(manifest["inputs"]), 2)
            self.assertEqual(
                [item["original_name"] for item in manifest["inputs"]],
                ["page_a.png", "page_b.png"],
            )
            report_md = (archive_dir / "report.md").read_text(encoding="utf-8")
            self.assertIn("转换引擎", report_md)
            self.assertIn("缺失模型配置", report_md)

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

    def test_qa_failure_retries_convert_twice_then_archives_failure_and_replies(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = run_script(
                "scripts/workflow.py",
                "run",
                "--dry-run",
                "--images",
                "tests/fixtures/images/page_a.png",
                "--fail-stage",
                "qa",
                "--issue",
                "1",
                "--date",
                "20261230",
                "--seq",
                "1",
                "--output-root",
                tmp,
                "--repo",
                "pangpang20/image-to-editable-ppt",
                "--json-out",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "failed")
            self.assertEqual(payload["failure_stage"], "qa")
            events = payload["events"]
            qa_retries = [e for e in events if e["stage"] == "qa" and e["status"] == "retry"]
            self.assertEqual(len(qa_retries), 2)
            converted_ok = [e for e in events if e["stage"] == "converted" and e["status"] == "ok"]
            self.assertEqual(len(converted_ok), 3)
            archive_dir = Path(payload["archive_dir"])
            self.assertTrue(archive_dir.is_dir())
            report = (archive_dir / "report.md").read_text(encoding="utf-8")
            self.assertIn("状态：failed", report)
            self.assertIn("失败阶段：qa", report)
            self.assertIn("simulated qa failure", report)
            manifest = json.loads((archive_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["status"], "failed")
            self.assertEqual(manifest["failure_stage"], "qa")
            self.assertIn("simulated qa failure", manifest["failure_reason"])
            publish_payload = payload["publish"]
            self.assertIn("失败阶段：qa", publish_payload["reply_body"])
            self.assertIn("simulated qa failure", publish_payload["reply_body"])

    def test_parse_and_publish_failures_archive_and_prepare_failure_reply(self):
        for stage in ("parse", "publish"):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as tmp:
                proc = run_script(
                    "scripts/workflow.py",
                    "run",
                    "--dry-run",
                    "--images",
                    "tests/fixtures/images/page_a.png",
                    "--fail-stage",
                    stage,
                    "--issue",
                    "3",
                    "--date",
                    "20261230",
                    "--seq",
                    "2",
                    "--output-root",
                    tmp,
                    "--repo",
                    "pangpang20/image-to-editable-ppt",
                    "--json-out",
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                payload = json.loads(proc.stdout)
                self.assertEqual(payload["status"], "failed")
                self.assertEqual(payload["failure_stage"], stage)
                archive_dir = Path(payload["archive_dir"])
                self.assertTrue(archive_dir.is_dir(), str(payload))
                manifest = json.loads((archive_dir / "manifest.json").read_text(encoding="utf-8"))
                self.assertEqual(manifest["status"], "failed")
                self.assertEqual(manifest["failure_stage"], stage)
                self.assertIn(f"失败阶段：{stage}", payload["publish"]["reply_body"])

    def test_workflow_cleans_temporary_directories(self):
        for stage in ("", "qa"):
            with self.subTest(stage=stage or "success"), tempfile.TemporaryDirectory() as tmp:
                tmpdir = Path(tmp) / "tmpdir"
                tmpdir.mkdir()
                out = Path(tmp) / "out"
                args = [
                    "scripts/workflow.py",
                    "run",
                    "--dry-run",
                    "--images",
                    "tests/fixtures/images/page_a.png",
                    "--issue",
                    "1",
                    "--date",
                    "20261230",
                    "--seq",
                    "1",
                    "--output-root",
                    str(out),
                    "--json-out",
                ]
                if stage:
                    args += ["--fail-stage", stage]
                proc = run_script(*args, env={"TMPDIR": str(tmpdir)})
                self.assertEqual(proc.returncode, 0, proc.stderr)
                leftovers = [p.name for p in tmpdir.iterdir() if p.name.startswith("workflow-")]
                self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()
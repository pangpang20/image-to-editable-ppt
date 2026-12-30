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
    for name in ("SAM2_MODEL", "LAMA_MODEL", "GROUNDING_DINO_MODEL"):
        merged.pop(name, None)
    if env:
        merged.update(env)
    return subprocess.run(
        [sys.executable, *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=merged,
    )


class EnvCheckTest(unittest.TestCase):
    def test_reports_missing_model_envs_honestly(self):
        proc = run_script("scripts/env_check.py", "--json-out")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(
            payload["missing_models"],
            ["SAM2_MODEL", "LAMA_MODEL", "GROUNDING_DINO_MODEL"],
        )
        self.assertFalse(payload["upstream_ready"])
        self.assertTrue(payload["degraded"])
        for name in ("SAM2_MODEL", "LAMA_MODEL", "GROUNDING_DINO_MODEL"):
            self.assertFalse(payload["models"][name]["env_set"])
        self.assertIn("ENV_NOT_READY", proc.stderr)
        self.assertIn("runtime_models_missing", " ".join(payload["upstream"]["reasons"]))

    def test_configured_model_path_reduces_missing_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "sam2.pt"
            model.write_bytes(b"stub")
            proc = run_script(
                "scripts/env_check.py",
                "--json-out",
                env={"SAM2_MODEL": str(model)},
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertNotIn("SAM2_MODEL", payload["missing_models"])
            self.assertIn("LAMA_MODEL", payload["missing_models"])
            self.assertTrue(payload["models"]["SAM2_MODEL"]["exists"])

    def test_adapter_probe_reports_missing_models(self):
        proc = run_script(
            "components/image2editable/adapter.py",
            "probe",
            "--json-out",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertIn("missing_models", payload)
        self.assertEqual(payload["missing_models"], ["SAM2_MODEL", "LAMA_MODEL", "GROUNDING_DINO_MODEL"])
        self.assertFalse(payload["ready"])


if __name__ == "__main__":
    unittest.main()
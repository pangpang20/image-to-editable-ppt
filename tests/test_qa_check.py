import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches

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

    def test_full_slide_picture_tiles_fail_content_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            prs = Presentation()
            slide = prs.slides.add_slide(prs.slide_layouts[6])
            image = ROOT / "tests" / "fixtures" / "images" / "page_a.png"
            half_w = prs.slide_width // 2
            half_h = prs.slide_height // 2
            for row in range(2):
                for col in range(2):
                    slide.shapes.add_picture(
                        str(image),
                        col * half_w,
                        row * half_h,
                        half_w,
                        half_h,
                    )
            pptx_path = Path(tmp) / "tiles.pptx"
            prs.save(str(pptx_path))
            proc = run_script(
                "scripts/qa_check.py",
                "--pptx",
                str(pptx_path),
                "--preview-dir",
                str(Path(tmp) / "previews"),
                "--json-out",
            )
            self.assertNotEqual(proc.returncode, 0)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["failure_stage"], "content")
            issues = " ".join(payload["checks"]["content"]["issues"])
            self.assertIn("picture coverage", issues)
            self.assertIn("no non-picture editable elements", issues)

    def test_small_picture_without_editable_shapes_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            prs = Presentation()
            slide = prs.slides.add_slide(prs.slide_layouts[6])
            image = ROOT / "tests" / "fixtures" / "images" / "page_a.png"
            slide.shapes.add_picture(str(image), Inches(0.5), Inches(0.5), width=Inches(2), height=Inches(1.5))
            pptx_path = Path(tmp) / "picture-only.pptx"
            prs.save(str(pptx_path))
            proc = run_script(
                "scripts/qa_check.py",
                "--pptx",
                str(pptx_path),
                "--preview-dir",
                str(Path(tmp) / "previews"),
                "--json-out",
            )
            self.assertNotEqual(proc.returncode, 0)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["failure_stage"], "content")
            self.assertIn("no non-picture editable elements", " ".join(payload["checks"]["content"]["issues"]))

    def test_picture_components_without_native_text_fail_content_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            prs = Presentation()
            slide = prs.slides.add_slide(prs.slide_layouts[6])
            image = ROOT / "tests" / "fixtures" / "images" / "page_a.png"
            slide.shapes.add_picture(
                str(image), Inches(0.5), Inches(0.5), width=Inches(2), height=Inches(1.5)
            )
            slide.shapes.add_shape(
                MSO_SHAPE.RECTANGLE, Inches(4), Inches(4), Inches(1), Inches(1)
            )
            pptx_path = Path(tmp) / "picture-no-text.pptx"
            prs.save(str(pptx_path))
            proc = run_script(
                "scripts/qa_check.py",
                "--pptx",
                str(pptx_path),
                "--preview-dir",
                str(Path(tmp) / "previews"),
                "--json-out",
            )
            self.assertNotEqual(proc.returncode, 0)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["failure_stage"], "content")
            self.assertEqual(payload["checks"]["content"]["text_elements"], 0)
            self.assertIn(
                "no native text boxes with text",
                " ".join(payload["checks"]["content"]["issues"]),
            )


if __name__ == "__main__":
    unittest.main()
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from pptx import Presentation

ROOT = Path(__file__).resolve().parent.parent


def run_script(*args):
    return subprocess.run(
        [sys.executable, *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


class ConvertTest(unittest.TestCase):
    def test_help(self):
        proc = run_script("scripts/convert.py", "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_single_image_one_page_editable(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "single.pptx"
            proc = run_script(
                "scripts/convert.py",
                "--images",
                "tests/fixtures/images/page_a.png",
                "--output",
                str(out),
                "--json-out",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["pages"], 1)
            prs = Presentation(str(out))
            self.assertEqual(len(prs.slides), 1)
            shapes = list(prs.slides[0].shapes)
            self.assertGreater(len(shapes), 0)
            full_slide_pictures = [
                s
                for s in shapes
                if s.shape_type == 13
                and s.width >= prs.slide_width * 0.95
                and s.height >= prs.slide_height * 0.95
            ]
            self.assertEqual(full_slide_pictures, [])
            self.assertIn("page_a.png", prs.slides[0].notes_slide.notes_text_frame.text)

    def test_multiple_images_same_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "multi.pptx"
            proc = run_script(
                "scripts/convert.py",
                "--images",
                "tests/fixtures/images/page_a.png",
                "tests/fixtures/images/page_b.png",
                "--output",
                str(out),
                "--json-out",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["pages"], 2)
            prs = Presentation(str(out))
            self.assertEqual(len(prs.slides), 2)
            notes = [s.notes_slide.notes_text_frame.text for s in prs.slides]
            self.assertIn("page_a.png", notes[0])
            self.assertIn("page_b.png", notes[1])
            self.assertEqual(
                [Path(p).name for p in payload["order"]],
                ["page_a.png", "page_b.png"],
            )

    def test_invalid_input_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = run_script(
                "scripts/convert.py",
                "--images",
                "tests/fixtures/images/fake.png",
                "--output",
                str(Path(tmp) / "bad.pptx"),
                "--json-out",
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("CONVERT_FAILED", proc.stderr)

    def test_solid_color_image_uses_native_background_and_passes_qa(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "solid.png"
            Image.new("RGB", (1280, 720), "#3366cc").save(source)
            out = Path(tmp) / "solid.pptx"
            proc = run_script(
                "scripts/convert.py",
                "--images",
                str(source),
                "--output",
                str(out),
                "--json-out",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["pages"], 1)
            prs = Presentation(str(out))
            shapes = list(prs.slides[0].shapes)
            pictures = [shape for shape in shapes if shape.shape_type == 13]
            editable = [shape for shape in shapes if shape.shape_type != 13]
            self.assertEqual(pictures, [])
            self.assertGreaterEqual(len(editable), 1)
            qa = run_script(
                "scripts/qa_check.py",
                "--pptx",
                str(out),
                "--expected-pages",
                "1",
                "--preview-dir",
                str(Path(tmp) / "previews"),
                "--json-out",
            )
            self.assertEqual(qa.returncode, 0, qa.stderr)
            qa_payload = json.loads(qa.stdout)
            self.assertTrue(qa_payload["ok"])
            self.assertEqual(qa_payload["checks"]["content"]["picture_elements"], 0)

    def test_detailed_region_kept_as_picture_not_solid_rectangle(self):
        from PIL import Image, ImageDraw

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "stripes.png"
            image = Image.new("RGB", (800, 450), "white")
            draw = ImageDraw.Draw(image)
            for index, x in enumerate(range(200, 400, 10)):
                color = (200, 30, 30) if index % 2 == 0 else (30, 30, 200)
                draw.rectangle([x, 120, x + 9, 240], fill=color)
            image.save(source)
            out = Path(tmp) / "stripes.pptx"
            proc = run_script(
                "scripts/convert.py",
                "--images",
                str(source),
                "--output",
                str(out),
                "--json-out",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            elements = [
                element for element in payload["elements"] if element.get("kind") and "bbox" in element
            ]
            overlaps_region = [
                element
                for element in elements
                if element["bbox"][0] < 400
                and element["bbox"][2] > 200
                and element["bbox"][1] < 240
                and element["bbox"][3] > 120
            ]
            self.assertTrue(
                [element for element in overlaps_region if element["kind"] == "picture_component"]
            )
            self.assertEqual(
                [
                    element
                    for element in overlaps_region
                    if element["kind"] in ("native_rectangle", "native_oval")
                ],
                [],
            )


if __name__ == "__main__":
    unittest.main()
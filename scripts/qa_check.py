from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw
from pptx import Presentation

SLIDE_W_EMU_TOLERANCE = 0.02
FULL_SLIDE_PICTURE_COVERAGE = 0.9


def _union_area(rects: list[tuple[float, float, float, float]]) -> float:
    if not rects:
        return 0.0
    xs = sorted({value for rect in rects for value in (rect[0], rect[2])})
    total = 0.0
    for index in range(len(xs) - 1):
        x1 = xs[index]
        x2 = xs[index + 1]
        if x2 <= x1:
            continue
        intervals = sorted((rect[1], rect[3]) for rect in rects if rect[0] <= x1 and rect[2] >= x2)
        if not intervals:
            continue
        union_y = 0.0
        current_start, current_end = intervals[0]
        for start, end in intervals[1:]:
            if start > current_end:
                union_y += current_end - current_start
                current_start, current_end = start, end
            else:
                current_end = max(current_end, end)
        union_y += current_end - current_start
        total += (x2 - x1) * union_y
    return total


def _failure(pptx: str, stage: str, reason: str, pages: int = 0) -> dict[str, Any]:
    return {
        "ok": False,
        "pptx": pptx,
        "pages": pages,
        "failure_stage": stage,
        "reason": reason,
        "checks": {},
        "previews": [],
        "preview_renderer": "",
        "warnings": [],
    }


def _render_previews(prs: Presentation, prs_path: str, preview_dir: Path) -> tuple[list[str], str, list[str]]:
    warnings: list[str] = []
    preview_dir.mkdir(parents=True, exist_ok=True)
    previews: list[str] = []
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice:
        try:
            with tempfile.TemporaryDirectory() as tmp:
                proc = subprocess.run(
                    [
                        soffice,
                        "--headless",
                        "--convert-to",
                        "pdf",
                        "--outdir",
                        tmp,
                        str(prs_path),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=90,
                )
                if proc.returncode == 0:
                    pdfs = list(Path(tmp).glob("*.pdf"))
                    if pdfs:
                        try:
                            import pypdfium2

                            doc = pypdfium2.PdfDocument(str(pdfs[0]))
                            for index in range(len(doc)):
                                page = doc[index]
                                bitmap = page.render(scale=1.5)
                                pil_image = bitmap.to_pil()
                                target = preview_dir / f"preview-{index + 1:03d}.png"
                                pil_image.save(target)
                                previews.append(str(target))
                            if previews:
                                return previews, "libreoffice+pypdfium2", warnings
                        except Exception as exc:
                            warnings.append(f"pdf_render_failed:{exc}")
                else:
                    warnings.append(f"libreoffice_failed:{proc.returncode}")
        except Exception as exc:
            warnings.append(f"libreoffice_error:{exc}")
    warnings.append("preview_degraded:fallback_structural")
    width = max(320, min(960, int(prs.slide_width / 914400 * 72)))
    height = max(180, min(540, int(prs.slide_height / 914400 * 72)))
    sw = prs.slide_width or 1
    sh = prs.slide_height or 1
    for index, slide in enumerate(prs.slides, start=1):
        image = Image.new("RGB", (width, height), "white")
        draw = ImageDraw.Draw(image)
        for shape in slide.shapes:
            try:
                left = int(shape.left / sw * width)
                top = int(shape.top / sh * height)
                right = int((shape.left + shape.width) / sw * width)
                bottom = int((shape.top + shape.height) / sh * height)
            except Exception:
                continue
            fill = None
            try:
                if shape.fill.type is not None and shape.fill.type == 1:
                    rgb = shape.fill.fore_color.rgb
                    fill = (rgb[0], rgb[1], rgb[2])
            except Exception:
                fill = None
            outline = (80, 80, 80)
            if fill:
                draw.rectangle([left, top, right, bottom], fill=fill, outline=outline)
            else:
                draw.rectangle([left, top, right, bottom], outline=outline)
            if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
                text = shape.text_frame.text.strip().replace("\n", " ")[:40]
                if text:
                    draw.text((left + 4, top + 4), text, fill=(20, 20, 20))
        target = preview_dir / f"preview-{index:03d}.png"
        image.save(target)
        previews.append(str(target))
    return previews, "fallback_structural", warnings


def check_pptx(path: str, expected_pages: int | None, preview_dir: str | None) -> dict[str, Any]:
    source = Path(path)
    if not source.is_file():
        return _failure(path, "open", f"file not found: {path}")
    try:
        prs = Presentation(str(source))
    except Exception as exc:
        return _failure(path, "open", f"cannot open pptx: {exc}")
    pages = len(prs.slides)
    if pages < 1:
        return _failure(path, "open", "presentation has no slides", pages=pages)
    checks: dict[str, Any] = {"open": True, "pages": pages}
    if expected_pages is not None and pages != expected_pages:
        result = _failure(path, "pages", f"expected {expected_pages} pages, got {pages}", pages=pages)
        result["checks"] = checks
        return result
    content_issues: list[str] = []
    non_picture_count = 0
    picture_count = 0
    text_count = 0
    picture_coverages: list[dict[str, Any]] = []
    slide_width = prs.slide_width or 1
    slide_height = prs.slide_height or 1
    slide_area = float(slide_width * slide_height)
    overflow: list[dict[str, Any]] = []
    sw_in = slide_width / 914400.0
    sh_in = slide_height / 914400.0
    for index, slide in enumerate(prs.slides, start=1):
        shapes = list(slide.shapes)
        if not shapes:
            content_issues.append(f"slide {index} has no shapes")
            continue
        slide_non_picture = 0
        slide_picture = 0
        slide_text = 0
        picture_rects: list[tuple[float, float, float, float]] = []
        for shape in shapes:
            shape_type = getattr(shape, "shape_type", None)
            is_picture = shape_type == 13
            if is_picture:
                picture_count += 1
                slide_picture += 1
                left_px = max(0.0, float(shape.left))
                top_px = max(0.0, float(shape.top))
                right_px = min(float(slide_width), float(shape.left + shape.width))
                bottom_px = min(float(slide_height), float(shape.top + shape.height))
                if right_px > left_px and bottom_px > top_px:
                    picture_rects.append((left_px, top_px, right_px, bottom_px))
            else:
                non_picture_count += 1
                slide_non_picture += 1
                if (
                    getattr(shape, "has_text_frame", False)
                    and shape.has_text_frame
                    and shape.text_frame.text.strip()
                ):
                    text_count += 1
                    slide_text += 1
            left_in = shape.left / 914400.0
            top_in = shape.top / 914400.0
            right_in = (shape.left + shape.width) / 914400.0
            bottom_in = (shape.top + shape.height) / 914400.0
            if (
                left_in < -SLIDE_W_EMU_TOLERANCE
                or top_in < -SLIDE_W_EMU_TOLERANCE
                or right_in > sw_in + SLIDE_W_EMU_TOLERANCE
                or bottom_in > sh_in + SLIDE_W_EMU_TOLERANCE
            ):
                overflow.append(
                    {
                        "slide": index,
                        "shape": getattr(shape, "name", ""),
                        "bbox_in": [round(left_in, 3), round(top_in, 3), round(right_in, 3), round(bottom_in, 3)],
                    }
                )
        coverage = _union_area(picture_rects) / slide_area if slide_area > 0 else 0.0
        picture_coverages.append({"slide": index, "coverage": round(coverage, 4), "pictures": len(picture_rects)})
        if coverage >= FULL_SLIDE_PICTURE_COVERAGE:
            content_issues.append(f"slide {index} picture coverage {coverage:.2f} >= {FULL_SLIDE_PICTURE_COVERAGE:.2f} (full-slide image coverage)")
        if slide_non_picture == 0:
            content_issues.append(f"slide {index} has no non-picture editable elements")
        if slide_picture > 0 and slide_text == 0:
            content_issues.append(f"slide {index} has {slide_picture} picture components but no native text boxes with text")
    checks["content"] = {
        "issues": content_issues,
        "editable_elements": non_picture_count,
        "text_elements": text_count,
        "picture_elements": picture_count,
        "picture_coverage": picture_coverages,
    }
    checks["overflow"] = overflow
    if content_issues:
        result = _failure(path, "content", "; ".join(content_issues), pages=pages)
        result["checks"] = checks
        return result
    if overflow:
        result = _failure(path, "overflow", f"{len(overflow)} shapes exceed slide bounds", pages=pages)
        result["checks"] = checks
        return result
    target_dir = Path(preview_dir) if preview_dir else Path(tempfile.mkdtemp(prefix="qa-preview-"))
    previews, renderer, warnings = _render_previews(prs, str(source), target_dir)
    checks["preview"] = {"renderer": renderer, "count": len(previews), "warnings": warnings}
    return {
        "ok": True,
        "pptx": str(source),
        "pages": pages,
        "failure_stage": "",
        "reason": "",
        "checks": checks,
        "previews": previews,
        "preview_renderer": renderer,
        "warnings": warnings,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="qa_check.py", description="Quality-check a generated PPTX: openability, page count, content completeness, overflow, preview rendering")
    parser.add_argument("--pptx", required=True, help="PPTX file to inspect")
    parser.add_argument("--expected-pages", type=int, default=None, help="expected number of slides")
    parser.add_argument("--preview-dir", default=None, help="directory for rendered preview images")
    parser.add_argument("--json-out", action="store_true", help="emit JSON result")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    payload = check_pptx(args.pptx, args.expected_pages, args.preview_dir)
    print(json.dumps(payload, ensure_ascii=False))
    if not payload["ok"]:
        print(f"QA_FAILED failure_stage={payload['failure_stage']} reason={payload['reason']}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
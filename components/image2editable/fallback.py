from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches, Pt

SLIDE_W_IN = 13.333
SLIDE_H_IN = 7.5
ANALYSIS_MAX = 140
MIN_COMPONENT_AREA_RATIO = 0.0015
MAX_COMPONENTS = 80


def _diff(a: tuple[int, int, int], b: tuple[int, int, int]) -> int:
    return abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2])


def _background_color(image: Image.Image) -> tuple[int, int, int]:
    small = image.resize((60, 60))
    pixels = small.load()
    samples = []
    for x in range(60):
        samples.append(pixels[x, 0])
        samples.append(pixels[x, 59])
    for y in range(60):
        samples.append(pixels[0, y])
        samples.append(pixels[59, y])
    counts: dict[tuple[int, int, int], int] = {}
    for p in samples:
        counts[p] = counts.get(p, 0) + 1
    return max(counts.items(), key=lambda kv: kv[1])[0]


def _components(mask: list[list[bool]], width: int, height: int) -> list[dict[str, Any]]:
    seen = [[False] * width for _ in range(height)]
    result: list[dict[str, Any]] = []
    total = width * height
    for sy in range(height):
        for sx in range(width):
            if seen[sy][sx] or not mask[sy][sx]:
                seen[sy][sx] = True
                continue
            stack = [(sx, sy)]
            seen[sy][sx] = True
            area = 0
            minx = maxx = sx
            miny = maxy = sy
            while stack:
                cx, cy = stack.pop()
                area += 1
                if cx < minx:
                    minx = cx
                if cx > maxx:
                    maxx = cx
                if cy < miny:
                    miny = cy
                if cy > maxy:
                    maxy = cy
                for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if 0 <= nx < width and 0 <= ny < height and not seen[ny][nx] and mask[ny][nx]:
                        seen[ny][nx] = True
                        stack.append((nx, ny))
            if area < total * MIN_COMPONENT_AREA_RATIO:
                continue
            result.append(
                {
                    "area": area,
                    "minx": minx,
                    "maxx": maxx,
                    "miny": miny,
                    "maxy": maxy,
                    "box_area": (maxx - minx + 1) * (maxy - miny + 1),
                }
            )
    result.sort(key=lambda c: (c["miny"], c["minx"]))
    if len(result) > MAX_COMPONENTS:
        result = sorted(result, key=lambda c: c["area"], reverse=True)[:MAX_COMPONENTS]
        result.sort(key=lambda c: (c["miny"], c["minx"]))
    return result


def _median_color(image: Image.Image, box: tuple[int, int, int, int]) -> tuple[int, int, int]:
    region = image.crop(box).resize((1, 1))
    return region.getpixel((0, 0))


def _is_full(comp: dict[str, Any], width: int, height: int) -> bool:
    return comp["minx"] <= 0 and comp["miny"] <= 0 and comp["maxx"] >= width - 1 and comp["maxy"] >= height - 1


def _add_picture(slide: Any, path: Path, box: tuple[int, int, int, int], image_size: tuple[int, int], placement: tuple[float, float, float, float], crop: Image.Image | None = None) -> None:
    img_w, img_h = image_size
    fit_left, fit_top, fit_w, fit_h = placement
    x1, y1, x2, y2 = box
    if crop is not None:
        temp = crop
    else:
        temp = None
    left_in = fit_left + fit_w * (x1 / img_w)
    top_in = fit_top + fit_h * (y1 / img_h)
    width_in = max(fit_w * ((x2 - x1) / img_w), 0.01)
    height_in = max(fit_h * ((y2 - y1) / img_h), 0.01)
    if temp is None:
        slide.shapes.add_picture(str(path), Inches(left_in), Inches(top_in), Inches(width_in), Inches(height_in))
    else:
        import io

        buffer = io.BytesIO()
        temp.save(buffer, format="PNG")
        buffer.seek(0)
        slide.shapes.add_picture(buffer, Inches(left_in), Inches(top_in), Inches(width_in), Inches(height_in))


def _add_shape(slide: Any, shape_type: Any, color: tuple[int, int, int], box: tuple[int, int, int, int], image_size: tuple[int, int], placement: tuple[float, float, float, float]) -> None:
    img_w, img_h = image_size
    fit_left, fit_top, fit_w, fit_h = placement
    x1, y1, x2, y2 = box
    left_in = fit_left + fit_w * (x1 / img_w)
    top_in = fit_top + fit_h * (y1 / img_h)
    width_in = max(fit_w * ((x2 - x1) / img_w), 0.01)
    height_in = max(fit_h * ((y2 - y1) / img_h), 0.01)
    shape = slide.shapes.add_shape(shape_type, Inches(left_in), Inches(top_in), Inches(width_in), Inches(height_in))
    shape.fill.solid()
    shape.fill.fore_color.rgb = RGBColor(*color)
    shape.line.fill.background()
    shape.shadow.inherit = False


def _try_ocr(image: Image.Image, placement: tuple[float, float, float, float], slide: Any) -> tuple[bool, int]:
    try:
        import pytesseract
        import shutil

        if not shutil.which("tesseract"):
            return False, 0
        data = pytesseract.image_to_data(image, output_type=pytesseract.Output.DICT)
    except Exception:
        return False, 0
    added = 0
    fit_left, fit_top, fit_w, fit_h = placement
    img_w, img_h = image.size
    for i in range(len(data.get("text", []))):
        text = (data["text"][i] or "").strip()
        if not text:
            continue
        x = data["left"][i]
        y = data["top"][i]
        w = data["width"][i]
        h = data["height"][i]
        if w <= 0 or h <= 0:
            continue
        box = slide.shapes.add_textbox(
            Inches(fit_left + fit_w * (x / img_w)),
            Inches(fit_top + fit_h * (y / img_h)),
            Inches(max(fit_w * (w / img_w), 0.05)),
            Inches(max(fit_h * (h / img_h), 0.05)),
        )
        box.text_frame.text = text
        box.text_frame.paragraphs[0].font.size = Pt(10)
        added += 1
    return added > 0, added


def _add_tiles(slide: Any, path: Path, image: Image.Image, placement: tuple[float, float, float, float]) -> int:
    img_w, img_h = image.size
    cols, rows = 2, 2
    count = 0
    for row in range(rows):
        for col in range(cols):
            x1 = int(col * img_w / cols)
            x2 = int((col + 1) * img_w / cols)
            y1 = int(row * img_h / rows)
            y2 = int((row + 1) * img_h / rows)
            if x2 <= x1 or y2 <= y1:
                continue
            crop = image.crop((x1, y1, x2, y2))
            _add_picture(slide, path, (x1, y1, x2, y2), (img_w, img_h), placement, crop=crop)
            count += 1
    return count


def convert_images(images: list[str], output: str) -> dict[str, Any]:
    image_paths = [Path(p) for p in images]
    if not image_paths:
        raise ValueError("no input images")
    for path in image_paths:
        if not path.is_file():
            raise FileNotFoundError(str(path))
        try:
            with Image.open(path) as probe:
                probe.verify()
        except Exception as exc:
            raise ValueError(f"invalid image {path}: {exc}") from exc

    prs = Presentation()
    prs.slide_width = Inches(SLIDE_W_IN)
    prs.slide_height = Inches(SLIDE_H_IN)
    blank = prs.slide_layouts[6]
    elements: list[dict[str, Any]] = []

    for path in image_paths:
        with Image.open(path) as opened:
            image = opened.convert("RGB")
        img_w, img_h = image.size
        ratio = img_w / img_h if img_h else 16 / 9
        if ratio >= SLIDE_W_IN / SLIDE_H_IN:
            fit_w = SLIDE_W_IN
            fit_h = fit_w / ratio if ratio else SLIDE_H_IN
        else:
            fit_h = SLIDE_H_IN
            fit_w = fit_h * ratio
        fit_left = (SLIDE_W_IN - fit_w) / 2
        fit_top = (SLIDE_H_IN - fit_h) / 2
        placement = (fit_left, fit_top, fit_w, fit_h)

        slide = prs.slides.add_slide(blank)
        slide.notes_slide.notes_text_frame.text = f"source: {path.name}"

        scale = min(1.0, ANALYSIS_MAX / float(max(img_w, img_h) or 1))
        sw = max(1, int(img_w * scale))
        sh = max(1, int(img_h * scale))
        small = image.resize((sw, sh))
        pixels = small.load()
        bg = _background_color(image)
        mask = [[False] * sw for _ in range(sh)]
        for y in range(sh):
            for x in range(sw):
                mask[y][x] = _diff(pixels[x, y], bg) > 45
        comps = _components(mask, sw, sh)
        usable = [c for c in comps if not _is_full(c, sw, sh)]
        slide_elements = 0
        if not usable:
            slide_elements += _add_tiles(slide, path, image, placement)
            elements.append({"image": path.name, "mode": "tiles", "elements": slide_elements})
        else:
            for comp in usable:
                x1 = int(math.floor(comp["minx"] / scale))
                y1 = int(math.floor(comp["miny"] / scale))
                x2 = int(math.ceil((comp["maxx"] + 1) / scale))
                y2 = int(math.ceil((comp["maxy"] + 1) / scale))
                x1 = max(0, min(x1, img_w - 1))
                y1 = max(0, min(y1, img_h - 1))
                x2 = max(x1 + 1, min(x2, img_w))
                y2 = max(y1 + 1, min(y2, img_h))
                box = (x1, y1, x2, y2)
                fill_ratio = comp["area"] / float(max(comp["box_area"], 1))
                bw = x2 - x1
                bh = y2 - y1
                aspect = bw / float(max(bh, 1))
                color = _median_color(image, box)
                if fill_ratio >= 0.86:
                    _add_shape(slide, MSO_SHAPE.RECTANGLE, color, box, (img_w, img_h), placement)
                    kind = "native_rectangle"
                elif 0.62 <= fill_ratio <= 0.86 and 0.75 <= aspect <= 1.33:
                    _add_shape(slide, MSO_SHAPE.OVAL, color, box, (img_w, img_h), placement)
                    kind = "native_oval"
                else:
                    crop = image.crop(box)
                    _add_picture(slide, path, box, (img_w, img_h), placement, crop=crop)
                    kind = "picture_component"
                slide_elements += 1
                if len(elements) < 200:
                    elements.append(
                        {
                            "image": path.name,
                            "kind": kind,
                            "bbox": [x1, y1, x2, y2],
                        }
                    )
        ocr_ok, ocr_count = _try_ocr(image, placement, slide)
        slide_elements += ocr_count
        elements.append({"image": path.name, "kind": "ocr", "ok": ocr_ok, "count": ocr_count, "slide_elements": slide_elements})

    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(output_path))
    return {
        "ok": True,
        "pptx": str(output_path),
        "pages": len(image_paths),
        "order": [str(p) for p in image_paths],
        "engine": "fallback",
        "elements": elements,
    }
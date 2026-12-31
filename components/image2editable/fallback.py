from __future__ import annotations

import io
import math
import shutil
from pathlib import Path
from typing import Any

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR
from pptx.util import Inches, Pt

SLIDE_W_IN = 13.333
SLIDE_H_IN = 7.5
ANALYSIS_MAX = 200
MIN_COMPONENT_AREA_RATIO = 0.0012
MAX_COMPONENTS = 100
BACKGROUND_DIFF_THRESHOLD = 45
OCR_MIN_SCORE = 0.30
TEXT_MASK_PAD = 3
SOLID_UNIFORM_RATIO = 0.80
SOLID_TOLERANCE = 26
SOLID_MIN_FILL_RATIO = 0.50
TEXT_FONT_NAME = "Microsoft YaHei"

_OCR_CACHE: tuple[str, Any] | None = None


def _diff(a: tuple[int, int, int], b: tuple[int, int, int]) -> int:
    return abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2])


def _median(colors: list[tuple[int, int, int]]) -> tuple[int, int, int]:
    if not colors:
        return (0, 0, 0)
    channels = []
    for index in range(3):
        values = sorted(color[index] for color in colors)
        channels.append(values[len(values) // 2])
    return (channels[0], channels[1], channels[2])


def _background_color(image: Image.Image) -> tuple[int, int, int]:
    small = image.resize((80, 80))
    pixels = small.load()
    samples: list[tuple[int, int, int]] = []
    for x in range(80):
        samples.append(pixels[x, 0])
        samples.append(pixels[x, 79])
    for y in range(80):
        samples.append(pixels[0, y])
        samples.append(pixels[79, y])
    bins: dict[tuple[int, int, int], list[tuple[int, int, int]]] = {}
    for sample in samples:
        key = (sample[0] // 8, sample[1] // 8, sample[2] // 8)
        bins.setdefault(key, []).append(sample)
    dominant = max(bins.values(), key=len)
    return (
        round(sum(value[0] for value in dominant) / len(dominant)),
        round(sum(value[1] for value in dominant) / len(dominant)),
        round(sum(value[2] for value in dominant) / len(dominant)),
    )


def _load_ocr() -> tuple[str, Any]:
    global _OCR_CACHE
    if _OCR_CACHE is not None:
        return _OCR_CACHE
    try:
        from rapidocr_onnxruntime import RapidOCR

        _OCR_CACHE = ("rapidocr", RapidOCR())
        return _OCR_CACHE
    except Exception:
        pass
    try:
        import pytesseract

        if shutil.which("tesseract"):
            _OCR_CACHE = ("tesseract", pytesseract)
            return _OCR_CACHE
    except Exception:
        pass
    _OCR_CACHE = ("none", None)
    return _OCR_CACHE


def _normalize_text(text: str) -> str:
    return " ".join((text or "").split())


def _detect_text(image: Image.Image, engine_name: str, engine: Any) -> list[dict[str, Any]]:
    if engine is None:
        return []
    detections: list[dict[str, Any]] = []
    img_w, img_h = image.size
    try:
        if engine_name == "rapidocr":
            import numpy as np

            result, _ = engine(np.asarray(image))
            for item in result or []:
                if not item or len(item) < 3:
                    continue
                points, raw_text, raw_score = item[0], item[1], item[2]
                text = _normalize_text(str(raw_text))
                score = float(raw_score)
                if not text or score < OCR_MIN_SCORE:
                    continue
                xs = [float(point[0]) for point in points]
                ys = [float(point[1]) for point in points]
                x1 = max(0, int(math.floor(min(xs))))
                y1 = max(0, int(math.floor(min(ys))))
                x2 = min(img_w, int(math.ceil(max(xs))))
                y2 = min(img_h, int(math.ceil(max(ys))))
                if x2 - x1 < 3 or y2 - y1 < 3:
                    continue
                detections.append({"text": text, "score": score, "bbox": (x1, y1, x2, y2)})
        else:
            data = engine.image_to_data(image, output_type=engine.Output.DICT)
            for index in range(len(data.get("text", []))):
                text = _normalize_text(str(data["text"][index] or ""))
                if not text:
                    continue
                x1 = max(0, int(data["left"][index]))
                y1 = max(0, int(data["top"][index]))
                x2 = min(img_w, x1 + int(data["width"][index]))
                y2 = min(img_h, y1 + int(data["height"][index]))
                if x2 - x1 < 3 or y2 - y1 < 3:
                    continue
                detections.append({"text": text, "score": 1.0, "bbox": (x1, y1, x2, y2)})
    except Exception:
        return []
    detections.sort(key=lambda item: (item["bbox"][1], item["bbox"][0]))
    return detections


def _text_cells(detections: list[dict[str, Any]], scale: float, width: int, height: int) -> list[list[bool]]:
    cells = [[False] * width for _ in range(height)]
    for detection in detections:
        x1, y1, x2, y2 = detection["bbox"]
        cx1 = max(0, int(math.floor((x1 - TEXT_MASK_PAD) * scale)))
        cy1 = max(0, int(math.floor((y1 - TEXT_MASK_PAD) * scale)))
        cx2 = min(width, int(math.ceil((x2 + TEXT_MASK_PAD) * scale)) + 1)
        cy2 = min(height, int(math.ceil((y2 + TEXT_MASK_PAD) * scale)) + 1)
        for yy in range(cy1, cy2):
            row = cells[yy]
            for xx in range(cx1, cx2):
                row[xx] = True
    return cells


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
            cells: list[tuple[int, int]] = []
            while stack:
                cx, cy = stack.pop()
                area += 1
                cells.append((cx, cy))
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
            corners = sum(
                1
                for cx, cy in ((minx, miny), (maxx, miny), (minx, maxy), (maxx, maxy))
                if 0 <= cx < width and 0 <= cy < height and mask[cy][cx]
            )
            result.append(
                {
                    "area": area,
                    "minx": minx,
                    "maxx": maxx,
                    "miny": miny,
                    "maxy": maxy,
                    "box_area": (maxx - minx + 1) * (maxy - miny + 1),
                    "corners": corners,
                    "cells": cells,
                }
            )
    result.sort(key=lambda c: (c["miny"], c["minx"]))
    if len(result) > MAX_COMPONENTS:
        result = sorted(result, key=lambda c: c["area"], reverse=True)[:MAX_COMPONENTS]
        result.sort(key=lambda c: (c["miny"], c["minx"]))
    return result


def _is_full(comp: dict[str, Any], width: int, height: int) -> bool:
    return comp["minx"] <= 0 and comp["miny"] <= 0 and comp["maxx"] >= width - 1 and comp["maxy"] >= height - 1


def _component_colors(image: Image.Image, comp: dict[str, Any], scale: float) -> list[tuple[int, int, int]]:
    img_w, img_h = image.size
    pixels = image.load()
    colors: list[tuple[int, int, int]] = []
    for cx, cy in comp["cells"]:
        fx = min(img_w - 1, max(0, int((cx + 0.5) / scale)))
        fy = min(img_h - 1, max(0, int((cy + 0.5) / scale)))
        colors.append(pixels[fx, fy])
    return colors


def _fit_box(box: tuple[int, int, int, int], image_size: tuple[int, int], placement: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    img_w, img_h = image_size
    fit_left, fit_top, fit_w, fit_h = placement
    x1, y1, x2, y2 = box
    left = fit_left + fit_w * (x1 / img_w)
    top = fit_top + fit_h * (y1 / img_h)
    width = max(fit_w * ((x2 - x1) / img_w), 0.01)
    height = max(fit_h * ((y2 - y1) / img_h), 0.01)
    return left, top, width, height


def _clamp_box(left: float, top: float, width: float, height: float) -> tuple[float, float, float, float]:
    left = max(0.0, min(left, SLIDE_W_IN))
    top = max(0.0, min(top, SLIDE_H_IN))
    width = max(0.02, min(width, SLIDE_W_IN - left))
    height = max(0.02, min(height, SLIDE_H_IN - top))
    return left, top, width, height


def _add_picture(slide: Any, box: tuple[int, int, int, int], image_size: tuple[int, int], placement: tuple[float, float, float, float], crop: Image.Image) -> None:
    left, top, width, height = _clamp_box(*_fit_box(box, image_size, placement))
    buffer = io.BytesIO()
    crop.save(buffer, format="PNG")
    buffer.seek(0)
    slide.shapes.add_picture(buffer, Inches(left), Inches(top), Inches(width), Inches(height))


def _add_shape(slide: Any, shape_type: Any, color: tuple[int, int, int], box: tuple[int, int, int, int], image_size: tuple[int, int], placement: tuple[float, float, float, float]) -> Any:
    left, top, width, height = _clamp_box(*_fit_box(box, image_size, placement))
    shape = slide.shapes.add_shape(shape_type, Inches(left), Inches(top), Inches(width), Inches(height))
    shape.fill.solid()
    shape.fill.fore_color.rgb = RGBColor(int(color[0]), int(color[1]), int(color[2]))
    shape.line.fill.background()
    shape.shadow.inherit = False
    return shape


def _crop_without_text(image: Image.Image, box: tuple[int, int, int, int], text_rects: list[tuple[int, int, int, int]], fallback_color: tuple[int, int, int]) -> Image.Image:
    x1, y1, x2, y2 = box
    crop = image.crop(box)
    relevant = [rect for rect in text_rects if rect[2] > x1 and rect[0] < x2 and rect[3] > y1 and rect[1] < y2]
    if not relevant:
        return crop
    try:
        import cv2
        import numpy as np

        array = np.array(crop)
        mask = np.zeros(array.shape[:2], dtype=np.uint8)
        for rect in relevant:
            rx1 = max(x1, rect[0]) - x1
            ry1 = max(y1, rect[1]) - y1
            rx2 = min(x2, rect[2]) - x1
            ry2 = min(y2, rect[3]) - y1
            if rx2 > rx1 and ry2 > ry1:
                mask[ry1:ry2, rx1:rx2] = 255
        if not mask.any():
            return crop
        repaired = cv2.inpaint(array, mask, 3, cv2.INPAINT_TELEA)
        return Image.fromarray(repaired)
    except Exception:
        repaired = crop.copy()
        pixels = repaired.load()
        width, height = repaired.size
        for rect in relevant:
            rx1 = max(0, rect[0] - x1)
            ry1 = max(0, rect[1] - y1)
            rx2 = min(width, rect[2] - x1)
            ry2 = min(height, rect[3] - y1)
            for yy in range(ry1, ry2):
                for xx in range(rx1, rx2):
                    pixels[xx, yy] = fallback_color
        return repaired


def _text_color(image: Image.Image, bbox: tuple[int, int, int, int]) -> tuple[int, int, int]:
    x1, y1, x2, y2 = bbox
    crop = image.crop(bbox)
    sample_w = max(1, min(64, crop.width))
    sample_h = max(1, min(64, crop.height))
    small = crop.resize((sample_w, sample_h))
    pixels = small.load()
    colors: list[tuple[int, int, int]] = []
    for yy in range(sample_h):
        for xx in range(sample_w):
            colors.append(pixels[xx, yy])
    if not colors:
        return (40, 40, 40)
    border: list[tuple[int, int, int]] = []
    for xx in range(sample_w):
        border.append(pixels[xx, 0])
        border.append(pixels[xx, sample_h - 1])
    for yy in range(sample_h):
        border.append(pixels[0, yy])
        border.append(pixels[sample_w - 1, yy])
    background = _median(border)
    ranked = sorted(colors, key=lambda color: _diff(color, background), reverse=True)
    top = ranked[: max(1, len(ranked) // 8)]
    contrast = [color for color in top if _diff(color, background) > 24]
    if not contrast:
        return (40, 40, 40)
    return (
        round(sum(color[0] for color in contrast) / len(contrast)),
        round(sum(color[1] for color in contrast) / len(contrast)),
        round(sum(color[2] for color in contrast) / len(contrast)),
    )


def _add_text(slide: Any, detection: dict[str, Any], image: Image.Image, image_size: tuple[int, int], placement: tuple[float, float, float, float], index: int) -> tuple[int, int, int, int]:
    img_w, img_h = image_size
    fit_left, fit_top, fit_w, fit_h = placement
    x1, y1, x2, y2 = detection["bbox"]
    text = detection["text"]
    left = fit_left + fit_w * (x1 / img_w)
    top = fit_top + fit_h * (y1 / img_h)
    width = fit_w * ((x2 - x1) / img_w)
    height = fit_h * ((y2 - y1) / img_h)
    units = sum(1.0 if ord(character) > 127 else 0.55 for character in text) or 1.0
    font_pt = min(height * 72 * 0.90, width * 72 * 0.96 / units)
    font_pt = max(6.0, min(40.0, font_pt))
    required_width = units * font_pt / 72 + 0.04
    width = max(width, required_width)
    left, top, width, height = _clamp_box(left, top, width, max(height, 0.06))
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    box.name = f"Text {index}"
    frame = box.text_frame
    frame.word_wrap = False
    frame.margin_left = 0
    frame.margin_right = 0
    frame.margin_top = 0
    frame.margin_bottom = 0
    frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    paragraph = frame.paragraphs[0]
    paragraph.text = text
    run = paragraph.runs[0]
    run.font.size = Pt(font_pt)
    run.font.name = TEXT_FONT_NAME
    color = _text_color(image, (x1, y1, x2, y2))
    run.font.color.rgb = RGBColor(int(color[0]), int(color[1]), int(color[2]))
    return detection["bbox"]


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
    engine_name, engine = _load_ocr()
    total_texts = 0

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
        image_size = (img_w, img_h)

        slide = prs.slides.add_slide(blank)
        slide.notes_slide.notes_text_frame.text = f"source: {path.name}"

        scale = min(1.0, ANALYSIS_MAX / float(max(img_w, img_h) or 1))
        sw = max(1, int(round(img_w * scale)))
        sh = max(1, int(round(img_h * scale)))
        small = image.resize((sw, sh))
        pixels = small.load()
        bg = _background_color(image)
        raw_mask = [[_diff(pixels[x, y], bg) > BACKGROUND_DIFF_THRESHOLD for x in range(sw)] for y in range(sh)]
        detections = _detect_text(image, engine_name, engine) if any(any(row) for row in raw_mask) else []
        text_rects = [tuple(detection["bbox"]) for detection in detections]
        text_cells = _text_cells(detections, scale, sw, sh)
        mask = [[raw_mask[y][x] and not text_cells[y][x] for x in range(sw)] for y in range(sh)]
        comps = _components(mask, sw, sh)
        usable = [comp for comp in comps if not _is_full(comp, sw, sh)]

        _add_shape(slide, MSO_SHAPE.RECTANGLE, bg, (0, 0, img_w, img_h), image_size, placement)
        slide_elements = 1
        elements.append({"image": path.name, "kind": "native_background", "bbox": [0, 0, img_w, img_h]})

        if not usable and comps:
            raise ValueError(f"no editable components found in {path.name}; full-slide picture fallback is not allowed")

        for comp in usable:
            x1 = max(0, min(int(math.floor(comp["minx"] / scale)), img_w - 1))
            y1 = max(0, min(int(math.floor(comp["miny"] / scale)), img_h - 1))
            x2 = max(x1 + 1, min(int(math.ceil((comp["maxx"] + 1) / scale)), img_w))
            y2 = max(y1 + 1, min(int(math.ceil((comp["maxy"] + 1) / scale)), img_h))
            box = (x1, y1, x2, y2)
            colors = _component_colors(image, comp, scale)
            if not colors:
                continue
            median_color = _median(colors)
            uniform_ratio = sum(1 for color in colors if _diff(color, median_color) <= SOLID_TOLERANCE) / len(colors)
            fill_ratio = comp["area"] / float(max(comp["box_area"], 1))
            bw = x2 - x1
            bh = y2 - y1
            aspect = bw / float(max(bh, 1))
            is_solid = uniform_ratio >= SOLID_UNIFORM_RATIO and fill_ratio >= SOLID_MIN_FILL_RATIO
            if is_solid and 0.55 <= fill_ratio <= 0.90 and 0.70 <= aspect <= 1.40 and comp["corners"] <= 1:
                _add_shape(slide, MSO_SHAPE.OVAL, median_color, box, image_size, placement)
                kind = "native_oval"
            elif is_solid:
                _add_shape(slide, MSO_SHAPE.RECTANGLE, median_color, box, image_size, placement)
                kind = "native_rectangle"
            else:
                crop = _crop_without_text(image, box, text_rects, median_color)
                _add_picture(slide, box, image_size, placement, crop)
                kind = "picture_component"
            slide_elements += 1
            if len(elements) < 400:
                elements.append({"image": path.name, "kind": kind, "bbox": [x1, y1, x2, y2]})

        text_count = 0
        for index, detection in enumerate(detections, start=1):
            detected_box = _add_text(slide, detection, image, image_size, placement, index)
            text_count += 1
            if len(elements) < 400:
                elements.append(
                    {
                        "image": path.name,
                        "kind": "native_text",
                        "bbox": list(detected_box),
                        "text": detection["text"],
                        "score": round(float(detection["score"]), 3),
                    }
                )
        total_texts += text_count
        slide_elements += text_count
        elements.append(
            {
                "image": path.name,
                "kind": "ocr",
                "ok": engine_name != "none" and text_count > 0,
                "engine": engine_name,
                "count": text_count,
                "slide_elements": slide_elements,
            }
        )

    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(output_path))
    return {
        "ok": True,
        "pptx": str(output_path),
        "pages": len(image_paths),
        "order": [str(p) for p in image_paths],
        "engine": "fallback",
        "ocr_engine": engine_name,
        "text_elements": total_texts,
        "elements": elements,
    }
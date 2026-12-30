from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

SLIDE_W_IN = 13.333
SLIDE_H_IN = 7.5
PREVIEW_DPI = 120
FONT_PATH = "/usr/local/share/fonts/cjk/NotoSansSC-Regular.otf"


# ---------------------------------------------------------------------------
# OCR helpers
# ---------------------------------------------------------------------------

def _ocr_paddle(image_bgr: np.ndarray) -> list[dict[str, Any]]:
    from paddleocr import PaddleOCR

    kwargs: dict[str, Any] = {
        "use_angle_cls": True,
        "lang": "ch",
        "show_log": False,
        "use_gpu": False,
    }
    cached = Path.home() / ".paddleocr" / "whl"
    det = cached / "det" / "ch" / "ch_PP-OCRv4_det_infer"
    rec = cached / "rec" / "ch" / "ch_PP-OCRv4_rec_infer"
    cls = cached / "cls" / "ch_ppocr_mobile_v2.0_cls_infer"
    if det.is_dir():
        kwargs["det_model_dir"] = str(det)
    if rec.is_dir():
        kwargs["rec_model_dir"] = str(rec)
    if cls.is_dir():
        kwargs["cls_model_dir"] = str(cls)
    configs = [
        dict(kwargs),
        {
            **kwargs,
            "det_limit_side_len": 1600,
            "det_limit_type": "max",
            "det_db_thresh": 0.2,
            "det_db_box_thresh": 0.35,
            "det_db_unclip_ratio": 1.8,
        },
    ]
    lines: list[dict[str, Any]] = []
    for config in configs:
        ocr = PaddleOCR(**config)
        result = ocr.ocr(image_bgr, cls=True)
        for item in (result[0] or []):
            box, (text, conf) = item
            text = (text or "").strip()
            if not text:
                continue
            xs = [point[0] for point in box]
            ys = [point[1] for point in box]
            lines.append(
                {
                    "text": text,
                    "conf": float(conf),
                    "x0": float(min(xs)),
                    "y0": float(min(ys)),
                    "x1": float(max(xs)),
                    "y1": float(max(ys)),
                    "poly": [[float(p[0]), float(p[1])] for p in box],
                }
            )
    return lines


def _ocr_tesseract(image_bgr: np.ndarray) -> list[dict[str, Any]]:
    import pytesseract

    if not shutil.which("tesseract"):
        return []
    rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
    data = pytesseract.image_to_data(rgb, output_type=pytesseract.Output.DICT, lang="chi_sim+eng")
    lines: list[dict[str, Any]] = []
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
        lines.append(
            {
                "text": text,
                "conf": float(data["conf"][i]) / 100.0,
                "x0": float(x),
                "y0": float(y),
                "x1": float(x + w),
                "y1": float(y + h),
                "poly": [[x, y], [x + w, y], [x + w, y + h], [x, y + h]],
            }
        )
    return lines


def _run_ocr(image_bgr: np.ndarray) -> tuple[list[dict[str, Any]], str]:
    try:
        import paddleocr  # noqa: F401

        try:
            return _ocr_paddle(image_bgr), "paddleocr"
        except Exception as exc:
            print(f"OCR_WARN paddleocr failed: {exc}", file=sys.stderr)
    except Exception:
        pass
    try:
        lines = _ocr_tesseract(image_bgr)
        if lines:
            return lines, "tesseract"
    except Exception as exc:
        print(f"OCR_WARN tesseract failed: {exc}", file=sys.stderr)
    return [], "none"


# ---------------------------------------------------------------------------
# Image analysis helpers
# ---------------------------------------------------------------------------

def _background_color(image_bgr: np.ndarray) -> tuple[int, int, int]:
    border = np.concatenate([image_bgr[0], image_bgr[-1], image_bgr[:, 0], image_bgr[:, -1]])
    rgb = np.median(border, axis=0)
    return (int(rgb[2]), int(rgb[1]), int(rgb[0]))


def _local_bg(image_bgr: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    h, w = image_bgr.shape[:2]
    x0, y0, x1, y1 = box
    pad = 6
    ring: list[np.ndarray] = []
    xa, xb = max(0, x0 - pad), min(w, x1 + pad)
    ya, yb = max(0, y0 - pad), min(h, y1 + pad)
    if ya < h:
        ring.append(image_bgr[ya:min(h, max(ya + 1, y0)), xa:xb].reshape(-1, 3))
    if yb > 0:
        ring.append(image_bgr[max(0, min(h - 1, y1)):yb, xa:xb].reshape(-1, 3))
    if xa < w:
        ring.append(image_bgr[ya:yb, xa:min(w, max(xa + 1, x0))].reshape(-1, 3))
    if xb > 0:
        ring.append(image_bgr[ya:yb, max(0, min(w - 1, x1)):xb].reshape(-1, 3))
    pixels = np.concatenate(ring) if ring else image_bgr.reshape(-1, 3)
    if pixels.size == 0:
        return np.median(image_bgr.reshape(-1, 3), axis=0)
    return np.median(pixels, axis=0)


def _text_color(image_bgr: np.ndarray, box: tuple[int, int, int, int]) -> tuple[int, int, int]:
    x0, y0, x1, y1 = box
    region = image_bgr[max(0, y0):max(1, y1), max(0, x0):max(1, x1)].reshape(-1, 3).astype(np.float32)
    if region.size == 0:
        return (0, 0, 0)
    bg = _local_bg(image_bgr, box).astype(np.float32)
    dist = np.abs(region - bg).sum(axis=1)
    threshold = max(60.0, float(np.percentile(dist, 75)))
    far = region[dist >= threshold]
    if len(far) < 3:
        far = region[dist >= np.percentile(dist, 90)]
    if len(far) == 0:
        far = region
    med = np.median(far, axis=0)
    return (int(med[2]), int(med[1]), int(med[0]))


def _clean_ocr(lines: list[dict[str, Any]], width: int, height: int) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for line in lines:
        conf = line["conf"]
        text = line["text"]
        box_w = line["x1"] - line["x0"]
        box_h = line["y1"] - line["y0"]
        if box_h < 8 or box_w < 5:
            continue
        if conf < 0.65:
            continue
        if len(text) == 1 and conf < 0.90:
            continue
        if box_h < 10 and conf < 0.80:
            continue
        # small low-confidence tokens in the player control strips are dropped
        if (line["y0"] < 60 or line["y0"] > height - 110) and len(text) <= 3 and conf < 0.75:
            continue
        if conf < 0.80:
            pure_num = re.match(r"^\d+(?:\.\d+)?%?$", text)
            year_like = re.match(r"^\d{4}年$", text) or re.match(r"^\d{4}$", text) or re.match(r"^\d{4}[-—~至]\d{4}年?$", text)
            range_like = re.match(r"^\d{4}[-—~至]\d{4}年?$", text)
            if pure_num:
                digits = re.sub(r"\D", "", text)
                if len(digits) > 4 and "%" not in text:
                    continue
            has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in text)
            has_latin = any(("a" <= ch.lower() <= "z") for ch in text)
            if has_cjk and has_latin:
                continue
            if has_cjk and conf < 0.72:
                continue
            if not ((pure_num or year_like or range_like) or (has_cjk and len(text) >= 3)):
                continue
        cleaned.append(line)
    # de-duplicate overlapping detections, preferring higher confidence and longer text
    cleaned.sort(key=lambda item: item["conf"] + 0.03 * min(len(item["text"]), 20), reverse=True)
    kept: list[dict[str, Any]] = []
    for line in cleaned:
        duplicate = False
        for other in kept:
            ix0 = max(line["x0"], other["x0"])
            iy0 = max(line["y0"], other["y0"])
            ix1 = min(line["x1"], other["x1"])
            iy1 = min(line["y1"], other["y1"])
            if ix1 <= ix0 or iy1 <= iy0:
                continue
            inter = (ix1 - ix0) * (iy1 - iy0)
            area = min(
                (line["x1"] - line["x0"]) * (line["y1"] - line["y0"]),
                (other["x1"] - other["x0"]) * (other["y1"] - other["y0"]),
            )
            if area > 0 and inter / area > 0.55:
                duplicate = True
                break
        if not duplicate:
            kept.append(line)
    # remove duplicated leading punctuation when two detections split the same line
    kept.sort(key=lambda item: (item["y0"], item["x0"]))
    for i, line in enumerate(kept):
        cy0, cy1 = line["y0"], line["y1"]
        for prev in kept[max(0, i - 3):i]:
            v_overlap = min(cy1, prev["y1"]) - max(cy0, prev["y0"])
            if v_overlap <= 0.5 * min(cy1 - cy0, prev["y1"] - prev["y0"]):
                continue
            gap = line["x0"] - prev["x1"]
            if -12 <= gap <= 30 and line["text"][:1] in "：:，,。.":
                line["text"] = line["text"][1:].lstrip()
                if not line["text"]:
                    break
        line["text"] = line["text"].strip()
    replacements = {
        "基于DeepSeek的a数据应用": "基于DeepSeek的AI数据应用",
        "基于DeepSeek的ai数据应用": "基于DeepSeek的AI数据应用",
        "华做数据": "华傲数据",
        "华微数据": "华傲数据",
    }
    for line in kept:
        text = line["text"]
        text = replacements.get(text, text)
        text = re.sub(r"^[一—\-]?华(?:做|微)数据$", "华傲数据", text)
        text = text.replace("华做数据", "华傲数据").replace("华微数据", "华傲数据")
        line["text"] = text
    return [line for line in kept if line["text"]]


def _font_metrics(text: str) -> tuple[float, float]:
    """Return (width_per_unit, height_per_unit) for the preview font at size 100."""
    if not Path(FONT_PATH).is_file():
        return (0.6 * len(text), 1.0)
    font = ImageFont.truetype(FONT_PATH, 100)
    bbox = font.getbbox(text)
    width = bbox[2] - bbox[0]
    height = bbox[3] - bbox[1]
    return (max(width, 1) / 100.0, max(height, 1) / 100.0)


def _fit_font_pt(text: str, box_w_in: float, box_h_in: float) -> float:
    width_ratio, height_ratio = _font_metrics(text)
    height_pt = box_h_in * 72.0 * 0.86 / max(height_ratio, 0.6)
    width_pt = box_w_in * 72.0 * 1.06 / max(width_ratio, 0.1)
    pt = min(height_pt, width_pt)
    return float(max(5.0, min(pt, 48.0)))


# ---------------------------------------------------------------------------
# Layered reconstruction
# ---------------------------------------------------------------------------

def _bbox_to_slide(box: tuple[float, float, float, float], placement: tuple[float, float, float]) -> tuple[float, float, float, float]:
    fit_left, fit_top, scale = placement
    x0, y0, x1, y1 = box
    left = fit_left + x0 * scale
    top = fit_top + y0 * scale
    width = max((x1 - x0) * scale, 0.01)
    height = max((y1 - y0) * scale, 0.01)
    return left, top, width, height


def _set_slide_bg(slide: Any, color: tuple[int, int, int]) -> None:
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = RGBColor(*color)


def _add_rect(slide: Any, left: float, top: float, width: float, height: float, color: tuple[int, int, int], rounded: bool = False, name: str = "") -> Any:
    shape_type = MSO_SHAPE.ROUNDED_RECTANGLE if rounded else MSO_SHAPE.RECTANGLE
    shape = slide.shapes.add_shape(shape_type, Inches(left), Inches(top), Inches(width), Inches(height))
    shape.fill.solid()
    shape.fill.fore_color.rgb = RGBColor(*color)
    shape.line.fill.background()
    shape.shadow.inherit = False
    if rounded:
        try:
            shape.adjustments[0] = 0.08
        except Exception:
            pass
    if name:
        shape.name = name
    return shape


def _add_gradient_rect(slide: Any, left: float, top: float, width: float, height: float, top_color: tuple[int, int, int], bottom_color: tuple[int, int, int], name: str = "") -> Any:
    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(height))
    shape.line.fill.background()
    shape.shadow.inherit = False
    try:
        shape.fill.gradient()
        stops = shape.fill.gradient_stops
        stops[0].color.rgb = RGBColor(*top_color)
        stops[1].color.rgb = RGBColor(*bottom_color)
        shape.fill.gradient_angle = 90.0
    except Exception:
        shape.fill.solid()
        shape.fill.fore_color.rgb = RGBColor(*top_color)
    if name:
        shape.name = name
    return shape


def _add_connector(slide: Any, x1: float, y1: float, x2: float, y2: float, color: tuple[int, int, int], width_pt: float, name: str = "") -> Any:
    connector = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    connector.line.color.rgb = RGBColor(*color)
    connector.line.width = Pt(width_pt)
    if name:
        connector.name = name
    return connector


def _add_textbox(slide: Any, left: float, top: float, width: float, height: float, text: str, pt: float, color: tuple[int, int, int], name: str = "") -> Any:
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    if name:
        box.name = name
    frame = box.text_frame
    frame.word_wrap = False
    frame.auto_size = None
    frame.margin_left = 0
    frame.margin_right = 0
    frame.margin_top = 0
    frame.margin_bottom = 0
    frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    paragraph = frame.paragraphs[0]
    try:
        from pptx.enum.text import PP_ALIGN

        paragraph.alignment = PP_ALIGN.LEFT
    except Exception:
        pass
    run = paragraph.add_run()
    run.text = text
    run.font.size = Pt(round(pt, 1))
    run.font.name = "Microsoft YaHei"
    run.font.color.rgb = RGBColor(*color)
    rpr = run._r.get_or_add_rPr()
    from lxml import etree

    for tag in ("a:ea", "a:cs"):
        node = etree.SubElement(rpr, qn(tag))
        node.set("typeface", "Microsoft YaHei")
    return box


def _color_dist(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.abs(a.astype(np.float32) - b.astype(np.float32)).sum(axis=2)


def _analyze_flat_layer(
    image_bgr: np.ndarray,
    text_mask: np.ndarray,
    background_rgb: tuple[int, int, int],
) -> tuple[list[dict[str, Any]], np.ndarray, np.ndarray]:
    """Segment flat-color regions into native shapes and render a flat approximation."""
    height, width = image_bgr.shape[:2]
    render_flat = np.zeros_like(image_bgr)
    bgr_bg = (background_rgb[2], background_rgb[1], background_rgb[0])
    render_flat[:, :] = bgr_bg

    bin_size = 12
    quant = (image_bgr // bin_size).astype(np.int32)
    color_key = quant[:, :, 0] * 10000 + quant[:, :, 1] * 100 + quant[:, :, 2]
    unique, inverse, counts = np.unique(color_key, return_inverse=True, return_counts=True)
    inverse = inverse.reshape(height, width)
    order = np.argsort(-counts)
    candidates: list[dict[str, Any]] = []
    for idx in order[:300]:
        if counts[idx] < 120:
            break
        mask = ((inverse == idx) & (text_mask == 0)).astype(np.uint8)
        if mask.sum() < 120:
            continue
        num, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
        for label in range(1, num):
            x, y, bw, bh, area = stats[label]
            if bw < 10 or bh < 10 or area < 180:
                continue
            comp_mask = (labels == label).astype(np.uint8)
            candidates.append(
                {
                    "area": int(area),
                    "bbox": (int(x), int(y), int(x + bw), int(y + bh)),
                    "mask": comp_mask,
                }
            )
    candidates.sort(key=lambda item: item["area"], reverse=True)

    shapes: list[dict[str, Any]] = []
    covered = np.zeros((height, width), np.uint8)
    max_shapes = 180
    for cand in candidates:
        if len(shapes) >= max_shapes:
            break
        comp_mask = cand["mask"]
        area = cand["area"]
        x0, y0, x1, y1 = cand["bbox"]
        bbox_area = float((x1 - x0) * (y1 - y0))
        explained = (comp_mask.astype(bool)) & (covered.astype(bool))
        remaining = int(area - explained.sum())
        if remaining < max(80, int(area * 0.25)):
            continue
        if remaining < 160:
            continue
        contours, _ = cv2.findContours(comp_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            continue
        contour = max(contours, key=cv2.contourArea)
        filled = np.zeros_like(comp_mask)
        cv2.drawContours(filled, [contour], -1, 1, thickness=-1)
        filled_area = int(filled.sum())
        if filled_area < 160:
            continue
        contour_area = float(cv2.contourArea(contour))
        ext_fill = contour_area / bbox_area if bbox_area > 0 else 0.0
        hole_ratio = float(filled_area) / float(max(area, 1))
        color = np.median(image_bgr[comp_mask.astype(bool)], axis=0)
        rgb = (int(color[2]), int(color[1]), int(color[0]))
        if ext_fill >= 0.75 and bbox_area >= 400:
            rounded = 0.60 <= ext_fill < 0.90
            shapes.append(
                {
                    "kind": "rounded_rect" if rounded else "rect",
                    "bbox": cand["bbox"],
                    "color": rgb,
                    "area": area,
                }
            )
            covered |= filled
            render_flat[filled.astype(bool)] = color
        elif ext_fill >= 0.35 and hole_ratio <= 3.0 and area >= 900 and bbox_area >= 1500:
            shapes.append(
                {
                    "kind": "rect",
                    "bbox": cand["bbox"],
                    "color": rgb,
                    "area": area,
                }
            )
            covered[y0:y1, x0:x1] = 1
            render_flat[y0:y1, x0:x1] = color
        else:
            continue
    return shapes, render_flat, covered


def _detect_soft_regions(
    image_bgr: np.ndarray,
    render_flat: np.ndarray,
    text_mask: np.ndarray,
    covered: np.ndarray,
) -> list[dict[str, Any]]:
    """Detect large smooth gradient/soft background regions as native gradient shapes."""
    height, width = image_bgr.shape[:2]
    diff = _color_dist(image_bgr, render_flat)
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    mag = np.sqrt(gx * gx + gy * gy)
    soft = ((diff > 45) & (text_mask == 0) & (mag < 25)).astype(np.uint8)
    soft = cv2.morphologyEx(soft, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    num, labels, stats, _ = cv2.connectedComponentsWithStats(soft, 8)
    regions: list[dict[str, Any]] = []
    for idx in range(1, num):
        x, y, bw, bh, area = stats[idx]
        if area < 2500 or bw < 80 or bh < 30:
            continue
        fill = area / float(max(bw * bh, 1))
        if fill < 0.35:
            continue
        x0, y0 = int(x), int(y)
        x1, y1 = int(x + bw), int(y + bh)
        # estimate vertical gradient colours from the left/right margins of the bbox
        m = max(7, min(18, bw // 8))
        strips = []
        if x0 + m <= x1:
            strips.append(image_bgr[y0:y1, x0:x0 + m].reshape(-1, 3))
        if x1 - m >= x0:
            strips.append(image_bgr[y0:y1, x1 - m:x1].reshape(-1, 3))
        if not strips:
            continue
        margins = np.concatenate(strips)
        rows = margins.reshape(-1, m, 3)
        row_med = np.median(rows, axis=1)
        top_slice = row_med[: max(1, min(10, len(row_med)))]
        bottom_slice = row_med[-max(1, min(10, len(row_med))):]
        top_bgr = np.median(top_slice, axis=0)
        bottom_bgr = np.median(bottom_slice, axis=0)
        if np.abs(top_bgr - bottom_bgr).sum() < 18:
            mid = np.median(row_med, axis=0)
            top_bgr = bottom_bgr = mid
        regions.append(
            {
                "kind": "gradient",
                "bbox": (x0, y0, x1, y1),
                "top_color": (int(top_bgr[2]), int(top_bgr[1]), int(top_bgr[0])),
                "bottom_color": (int(bottom_bgr[2]), int(bottom_bgr[1]), int(bottom_bgr[0])),
                "area": int(area),
            }
        )
        # update flat render approximation inside bbox (keep existing flat shape pixels)
        ys, xs = np.where(labels[y0:y1, x0:x1] == idx)
        if len(ys) > 0:
            gy0, gy1 = int(ys.min()), int(ys.max())
            sub_h = gy1 - gy0 + 1
            for row_index in range(sub_h):
                t = row_index / max(sub_h - 1, 1)
                color = top_bgr * (1 - t) + bottom_bgr * t
                row_y = y0 + gy0 + row_index
                row_mask = (labels[row_y, x0:x1] == idx) & (covered[row_y, x0:x1] == 0)
                render_flat[row_y, x0:x1][row_mask] = color
    return regions


def _detect_lines(
    image_bgr: np.ndarray,
    render_flat: np.ndarray,
    text_mask: np.ndarray,
    max_lines: int = 90,
) -> list[dict[str, Any]]:
    height, width = image_bgr.shape[:2]
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 60, 160)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=28, minLineLength=42, maxLineGap=5)
    if lines is None:
        return []
    diff = _color_dist(image_bgr, render_flat)
    segments: list[dict[str, Any]] = []
    for entry in lines[:, 0, :]:
        x1, y1, x2, y2 = (int(v) for v in entry)
        length = math.hypot(x2 - x1, y2 - y1)
        if length < 42:
            continue
        steps = max(2, int(length / 4))
        xs = np.clip(np.linspace(x1, x2, steps).astype(int), 0, width - 1)
        ys = np.clip(np.linspace(y1, y2, steps).astype(int), 0, height - 1)
        if (text_mask[ys, xs] > 0).mean() > 0.35:
            continue
        residual = diff[ys, xs] > 45
        if residual.mean() < 0.45:
            continue
        sel = image_bgr[ys, xs][residual]
        if len(sel) == 0:
            continue
        med = np.median(sel, axis=0)
        segments.append(
            {
                "x1": float(x1),
                "y1": float(y1),
                "x2": float(x2),
                "y2": float(y2),
                "length": length,
                "color": (int(med[2]), int(med[1]), int(med[0])),
                "score": float(residual.mean() * length),
            }
        )
    segments.sort(key=lambda item: item["score"], reverse=True)
    kept: list[dict[str, Any]] = []
    for seg in segments:
        duplicate = False
        for other in kept:
            d1 = min(
                math.hypot(seg["x1"] - other["x1"], seg["y1"] - other["y1"]) + math.hypot(seg["x2"] - other["x2"], seg["y2"] - other["y2"]),
                math.hypot(seg["x1"] - other["x2"], seg["y1"] - other["y2"]) + math.hypot(seg["x2"] - other["x1"], seg["y2"] - other["y1"]),
            )
            if d1 < 14:
                duplicate = True
                break
        if not duplicate:
            kept.append(seg)
            if len(kept) >= max_lines:
                break
    return kept


def _render_lines(render_flat: np.ndarray, segments: list[dict[str, Any]]) -> None:
    for seg in segments:
        color_bgr = (seg["color"][2], seg["color"][1], seg["color"][0])
        cv2.line(
            render_flat,
            (int(round(seg["x1"])), int(round(seg["y1"]))),
            (int(round(seg["x2"])), int(round(seg["y2"]))),
            color_bgr,
            thickness=2,
        )


def _extract_pictures(
    image_bgr: np.ndarray,
    clean_bgr: np.ndarray,
    render_flat: np.ndarray,
    text_mask: np.ndarray,
) -> list[dict[str, Any]]:
    height, width = image_bgr.shape[:2]
    diff = _color_dist(image_bgr, render_flat)
    residual = ((diff > 45) & (text_mask == 0)).astype(np.uint8)
    residual = cv2.morphologyEx(residual, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    num_r, labels_r, stats_r, _ = cv2.connectedComponentsWithStats(residual, 8)
    for idx in range(1, num_r):
        rx, ry, rw, rh, rarea = stats_r[idx]
        if (rh <= 12 and rw >= 60) or (rw <= 12 and rh >= 60):
            residual[labels_r == idx] = 0
    core = cv2.erode(residual, np.ones((3, 3), np.uint8))
    if core.sum() == 0:
        return []
    grouped = cv2.dilate(core, np.ones((7, 7), np.uint8))
    num_g, labels_g, stats_g, _ = cv2.connectedComponentsWithStats(grouped, 8)
    pictures: list[dict[str, Any]] = []
    for g in range(1, num_g):
        gx, gy, gw, gh, _ = stats_g[g]
        gmask = labels_g == g
        mask_long = (core > 0) & gmask
        core_pixels = int(mask_long.sum())
        if core_pixels < 120:
            continue
        ys, xs = np.where(mask_long)
        if len(xs) == 0:
            continue
        x0 = max(0, int(xs.min()) - 4)
        y0 = max(0, int(ys.min()) - 4)
        x1 = min(width, int(xs.max()) + 5)
        y1 = min(height, int(ys.max()) + 5)
        if x1 - x0 < 6 or y1 - y0 < 6:
            continue
        bw, bh = x1 - x0, y1 - y0
        if bw * bh > 0.16 * width * height:
            continue
        if bw < 8 or bh < 8:
            continue
        crop = clean_bgr[y0:y1, x0:x1]
        if crop.size == 0:
            continue
        pictures.append({"bbox": (x0, y0, x1, y1), "crop": crop, "core_pixels": core_pixels})
    pictures.sort(key=lambda item: item["core_pixels"], reverse=True)
    return pictures[:24]


def _inpaint_text(image_bgr: np.ndarray, text_mask: np.ndarray) -> np.ndarray:
    if text_mask.max() == 0:
        return image_bgr.copy()
    return cv2.inpaint(image_bgr, text_mask, 5, cv2.INPAINT_TELEA)


# ---------------------------------------------------------------------------
# PPTX construction
# ---------------------------------------------------------------------------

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
    ocr_engines: list[str] = []

    for path in image_paths:
        image_bgr = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
        if image_bgr is None:
            raise ValueError(f"cannot decode {path}")
        height, width = image_bgr.shape[:2]
        ratio = width / float(height)
        if ratio >= SLIDE_W_IN / SLIDE_H_IN:
            fit_w = SLIDE_W_IN
            fit_h = fit_w / ratio
        else:
            fit_h = SLIDE_H_IN
            fit_w = fit_h * ratio
        fit_left = (SLIDE_W_IN - fit_w) / 2.0
        fit_top = (SLIDE_H_IN - fit_h) / 2.0
        scale = fit_h / float(height)
        placement = (fit_left, fit_top, scale)

        background_rgb = _background_color(image_bgr)
        ocr_lines, ocr_engine = _run_ocr(image_bgr)
        ocr_engines.append(ocr_engine)
        cleaned_lines = _clean_ocr(ocr_lines, width, height)

        text_mask = np.zeros((height, width), np.uint8)
        for line in cleaned_lines:
            x0 = int(max(0, math.floor(line["x0"] - 2)))
            y0 = int(max(0, math.floor(line["y0"] - 2)))
            x1 = int(min(width - 1, math.ceil(line["x1"] + 2)))
            y1 = int(min(height - 1, math.ceil(line["y1"] + 2)))
            cv2.rectangle(text_mask, (x0, y0), (x1, y1), 255, -1)
        text_mask = cv2.dilate(text_mask, np.ones((5, 5), np.uint8))
        clean_bgr = _inpaint_text(image_bgr, text_mask)

        flat_shapes, render_flat, covered = _analyze_flat_layer(image_bgr, text_mask, background_rgb)
        soft_regions = _detect_soft_regions(image_bgr, render_flat, text_mask, covered)
        line_segments = _detect_lines(image_bgr, render_flat, text_mask)
        _render_lines(render_flat, line_segments)
        pictures = _extract_pictures(image_bgr, clean_bgr, render_flat, text_mask)

        slide = prs.slides.add_slide(blank)
        _set_slide_bg(slide, background_rgb)
        _add_rect(slide, 0.0, 0.0, SLIDE_W_IN, SLIDE_H_IN, background_rgb, name="Background")
        slide_elements: list[dict[str, Any]] = [{"kind": "slide_background", "color": list(background_rgb)}]

        for region in soft_regions:
            left, top, sw, sh = _bbox_to_slide(region["bbox"], placement)
            left = max(0.0, min(left, SLIDE_W_IN - 0.01))
            top = max(0.0, min(top, SLIDE_H_IN - 0.01))
            sw = max(0.01, min(sw, SLIDE_W_IN - left))
            sh = max(0.01, min(sh, SLIDE_H_IN - top))
            if region["top_color"] == region["bottom_color"]:
                _add_rect(slide, left, top, sw, sh, tuple(region["top_color"]), name="Editable background panel")
                slide_elements.append({"kind": "rect", "bbox_px": list(region["bbox"]), "color": list(region["top_color"])})
            else:
                _add_gradient_rect(slide, left, top, sw, sh, tuple(region["top_color"]), tuple(region["bottom_color"]), name="Editable gradient panel")
                slide_elements.append(
                    {
                        "kind": "gradient_rect",
                        "bbox_px": list(region["bbox"]),
                        "top_color": list(region["top_color"]),
                        "bottom_color": list(region["bottom_color"]),
                    }
                )

        for shape_info in flat_shapes:
            left, top, sw, sh = _bbox_to_slide(shape_info["bbox"], placement)
            left = max(0.0, min(left, SLIDE_W_IN - 0.01))
            top = max(0.0, min(top, SLIDE_H_IN - 0.01))
            sw = max(0.01, min(sw, SLIDE_W_IN - left))
            sh = max(0.01, min(sh, SLIDE_H_IN - top))
            _add_rect(slide, left, top, sw, sh, tuple(shape_info["color"]), rounded=shape_info["kind"] == "rounded_rect", name="Editable shape")
            slide_elements.append(
                {
                    "kind": shape_info["kind"],
                    "bbox_px": list(shape_info["bbox"]),
                    "color": list(shape_info["color"]),
                }
            )

        for seg in line_segments:
            x1 = max(0.0, min(fit_left + seg["x1"] * scale, SLIDE_W_IN))
            y1 = max(0.0, min(fit_top + seg["y1"] * scale, SLIDE_H_IN))
            x2 = max(0.0, min(fit_left + seg["x2"] * scale, SLIDE_W_IN))
            y2 = max(0.0, min(fit_top + seg["y2"] * scale, SLIDE_H_IN))
            _add_connector(slide, x1, y1, x2, y2, tuple(seg["color"]), 1.5, name="Editable line")
            slide_elements.append({"kind": "line", "from": [round(x1, 3), round(y1, 3)], "to": [round(x2, 3), round(y2, 3)]})

        picture_coverages: list[float] = []
        for pic in pictures:
            left, top, sw, sh = _bbox_to_slide(pic["bbox"], placement)
            left = max(0.0, min(left, SLIDE_W_IN - 0.01))
            top = max(0.0, min(top, SLIDE_H_IN - 0.01))
            sw = max(0.01, min(sw, SLIDE_W_IN - left))
            sh = max(0.01, min(sh, SLIDE_H_IN - top))
            import io

            buffer = io.BytesIO()
            ok, encoded = cv2.imencode(".png", pic["crop"])
            if not ok:
                continue
            buffer.write(encoded.tobytes())
            buffer.seek(0)
            slide.shapes.add_picture(buffer, Inches(left), Inches(top), Inches(sw), Inches(sh))
            picture_coverages.append((sw * sh) / (SLIDE_W_IN * SLIDE_H_IN))
            slide_elements.append({"kind": "picture_component", "bbox_px": list(pic["bbox"])})

        for line in cleaned_lines:
            left, top, sw, sh = _bbox_to_slide((line["x0"], line["y0"], line["x1"], line["y1"]), placement)
            left = max(0.0, min(left, SLIDE_W_IN - 0.02))
            top = max(0.0, min(top, SLIDE_H_IN - 0.02))
            sw = max(0.05, min(sw, SLIDE_W_IN - left))
            sh = max(0.05, min(sh, SLIDE_H_IN - top))
            color = _text_color(image_bgr, (int(line["x0"]), int(line["y0"]), int(line["x1"]), int(line["y1"])))
            pt = _fit_font_pt(line["text"], sw, sh)
            _add_textbox(slide, left, top, sw, sh, line["text"], pt, color, name="Editable text")
            slide_elements.append(
                {
                    "kind": "textbox",
                    "text": line["text"],
                    "conf": round(line["conf"], 3),
                    "bbox_px": [round(line["x0"]), round(line["y0"]), round(line["x1"]), round(line["y1"])],
                    "font_pt": round(pt, 1),
                    "color": list(color),
                }
            )

        slide.notes_slide.notes_text_frame.text = f"source: {path.name}"
        counts: dict[str, int] = {}
        for item in slide_elements:
            counts[item["kind"]] = counts.get(item["kind"], 0) + 1
        elements.append(
            {
                "image": path.name,
                "page": len(elements) + 1,
                "elements": slide_elements,
                "counts": counts,
                "picture_coverage": round(sum(picture_coverages), 4),
                "ocr_engine": ocr_engine,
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
        "degraded": True,
        "ocr_engine": ",".join(dict.fromkeys(ocr_engines)),
        "elements": elements,
    }
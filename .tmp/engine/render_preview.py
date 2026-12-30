from __future__ import annotations

import io
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
import numpy as np
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

FONT_CANDIDATES = (
    "/usr/local/share/fonts/cjk/NotoSansSC-Regular.otf",
    "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",
    "/root/video-pipeline-local-library/06-字体图标/字体-思源黑体/NotoSansSC_400Regular.ttf",
)
FONT_PATH = ""
for _candidate in FONT_CANDIDATES:
    if Path(_candidate).is_file():
        FONT_PATH = _candidate
        break
OUT_W = 1600


def _load_font(size: int) -> ImageFont.FreeTypeFont:
    if FONT_PATH:
        try:
            return ImageFont.truetype(FONT_PATH, size)
        except Exception:
            pass
    return ImageFont.load_default()


def _emu_to_px(v: float, scale: float) -> float:
    return v / 914400.0 * scale


def _wrap_text(text: str, font: ImageFont.ImageFont, max_width: float) -> list[str]:
    lines: list[str] = []
    for raw_line in text.split("\n"):
        if raw_line == "":
            lines.append("")
            continue
        current = ""
        for ch in raw_line:
            trial = current + ch
            try:
                width = font.getlength(trial)
            except Exception:
                width = len(trial) * 10
            if width > max_width and current:
                lines.append(current)
                current = ch
            else:
                current = trial
        if current:
            lines.append(current)
    return lines or [""]


def _draw_text_box(canvas: Image.Image, shape: object, box: tuple[float, float, float, float], px_per_in: float) -> None:
    left, top, w, h = box
    if w <= 1 or h <= 1:
        return
    text = shape.text_frame.text
    if not text.strip():
        return
    frame = shape.text_frame
    try:
        word_wrap = bool(frame.word_wrap)
    except Exception:
        word_wrap = True
    size_pt = 12.0
    color = (0, 0, 0)
    align = "left"
    try:
        for paragraph in frame.paragraphs:
            if paragraph.runs:
                run = paragraph.runs[0]
                if run.font.size is not None:
                    size_pt = float(run.font.size.pt)
                try:
                    if run.font.color is not None and run.font.color.rgb is not None:
                        c = run.font.color.rgb
                        color = (int(c[0]), int(c[1]), int(c[2]))
                except Exception:
                    pass
                break
    except Exception:
        pass
    try:
        p0 = frame.paragraphs[0]
        if p0.alignment is not None:
            name = str(p0.alignment).lower()
            if "center" in name:
                align = "center"
            elif "right" in name:
                align = "right"
    except Exception:
        pass
    font_px = max(6, int(round(size_pt * px_per_in / 72.0)))
    max_width = max(2.0, w - 2.0)
    max_height = max(2.0, h)
    chosen = None
    chosen_lines: list[str] = []
    for _ in range(12):
        font = _load_font(font_px)
        lines = _wrap_text(text, font, max_width) if word_wrap else text.split("\n")
        try:
            line_h = max(1.0, float(font.getbbox("Ag")[3] - font.getbbox("Ag")[1])) * 1.16
        except Exception:
            line_h = font_px * 1.2
        if len(lines) * line_h <= max_height + 1 or font_px <= 6:
            chosen = font
            chosen_lines = lines
            break
        font_px = max(6, int(font_px * 0.9))
    if chosen is None:
        chosen = _load_font(font_px)
        chosen_lines = _wrap_text(text, chosen, max_width) if word_wrap else text.split("\n")
    try:
        line_h = max(1.0, float(chosen.getbbox("Ag")[3] - chosen.getbbox("Ag")[1])) * 1.16
    except Exception:
        line_h = font_px * 1.2
    total_h = line_h * len(chosen_lines)
    text_img = Image.new("RGBA", (max(1, int(round(w))), max(1, int(round(h)))), (0, 0, 0, 0))
    draw = ImageDraw.Draw(text_img)
    y = max(0.0, (h - total_h) / 2.0)
    for line in chosen_lines:
        try:
            line_w = chosen.getlength(line)
        except Exception:
            line_w = len(line) * font_px
        if align == "center":
            x = max(0.0, (w - line_w) / 2.0)
        elif align == "right":
            x = max(0.0, w - line_w)
        else:
            x = 0.0
        draw.text((x, y), line, font=chosen, fill=color + (255,))
        y += line_h
        if y > h:
            break
    canvas.paste(text_img, (int(round(left)), int(round(top))), text_img)


def render_pptx(pptx_path: str, out_dir: str, prefix: str = "slide", width_px: int = OUT_W) -> list[str]:
    prs = Presentation(pptx_path)
    slide_w_in = prs.slide_width / 914400.0
    slide_h_in = prs.slide_height / 914400.0
    px_per_in = width_px / slide_w_in
    height_px = int(round(slide_h_in * px_per_in))
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    results: list[str] = []
    for index, slide in enumerate(prs.slides, start=1):
        canvas = Image.new("RGB", (width_px, height_px), (255, 255, 255))
        draw = ImageDraw.Draw(canvas)
        try:
            if slide.background.fill.type == 1:
                rgb = slide.background.fill.fore_color.rgb
                canvas.paste((rgb[0], rgb[1], rgb[2]), [0, 0, width_px, height_px])
                draw = ImageDraw.Draw(canvas)
        except Exception:
            pass
        for shape in slide.shapes:
            stype = getattr(shape, "shape_type", None)
            left = _emu_to_px(shape.left or 0, px_per_in)
            top = _emu_to_px(shape.top or 0, px_per_in)
            w = _emu_to_px(shape.width or 0, px_per_in)
            h = _emu_to_px(shape.height or 0, px_per_in)
            if stype == MSO_SHAPE_TYPE.PICTURE:
                try:
                    img = Image.open(io.BytesIO(shape.image.blob)).convert("RGB")
                    img = img.resize((max(1, int(round(w))), max(1, int(round(h)))), Image.LANCZOS)
                    canvas.paste(img, (int(round(left)), int(round(top))))
                except Exception:
                    pass
                continue
            if stype == MSO_SHAPE_TYPE.LINE or shape.shape_type == 20 or "CONNECTOR" in str(stype):
                try:
                    begin_x = _emu_to_px(shape.begin_x, px_per_in)
                    begin_y = _emu_to_px(shape.begin_y, px_per_in)
                    end_x = _emu_to_px(shape.end_x, px_per_in)
                    end_y = _emu_to_px(shape.end_y, px_per_in)
                except Exception:
                    begin_x, begin_y = left, top
                    end_x, end_y = left + w, top + h
                try:
                    color = shape.line.color.rgb
                    line_color = (color[0], color[1], color[2])
                except Exception:
                    line_color = (0, 0, 0)
                width_line = max(1, int(round((shape.line.width or 9525) / 914400.0 * px_per_in)))
                draw.line([begin_x, begin_y, end_x, end_y], fill=line_color, width=width_line)
                continue
            fill = None
            gradient = None
            try:
                if shape.fill.type == 1:
                    rgb = shape.fill.fore_color.rgb
                    fill = (rgb[0], rgb[1], rgb[2])
                elif shape.fill.type == 3:
                    stops = list(shape.fill.gradient_stops)
                    c0 = stops[0].color.rgb
                    c1 = stops[-1].color.rgb
                    gradient = ((c0[0], c0[1], c0[2]), (c1[0], c1[1], c1[2]))
            except Exception:
                fill = None
            outline = None
            try:
                if shape.line.fill.type == 1:
                    c = shape.line.color.rgb
                    outline = (c[0], c[1], c[2])
            except Exception:
                outline = None
            is_round = False
            try:
                if shape.adjustments and len(shape.adjustments) > 0:
                    is_round = "ROUNDED" in str(shape.auto_shape_type)
            except Exception:
                is_round = False
            x0i, y0i = max(0, int(round(left))), max(0, int(round(top)))
            x1i, y1i = min(width_px, int(round(left + w))), min(height_px, int(round(top + h)))
            if gradient is not None and x1i > x0i and y1i > y0i:
                top_c, bottom_c = gradient
                arr = np.zeros((y1i - y0i, x1i - x0i, 3), dtype=np.uint8)
                for row in range(y1i - y0i):
                    t = row / max(y1i - y0i - 1, 1)
                    arr[row, :] = [int(top_c[k] * (1 - t) + bottom_c[k] * t) for k in range(3)]
                patch = Image.fromarray(arr)
                if is_round:
                    mask = Image.new("L", patch.size, 0)
                    md = ImageDraw.Draw(mask)
                    radius = max(2, int(round(min(w, h) * 0.08)))
                    md.rounded_rectangle([0, 0, patch.size[0] - 1, patch.size[1] - 1], radius=radius, fill=255)
                    canvas.paste(patch, (x0i, y0i), mask)
                else:
                    canvas.paste(patch, (x0i, y0i))
                draw = ImageDraw.Draw(canvas)
            elif fill is not None or outline is not None:
                if x1i > x0i and y1i > y0i:
                    if is_round:
                        radius = max(2, int(round(min(w, h) * 0.08)))
                        draw.rounded_rectangle([left, top, left + w, top + h], radius=radius, fill=fill, outline=outline)
                    else:
                        draw.rectangle([left, top, left + w, top + h], fill=fill, outline=outline)
            if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
                _draw_text_box(canvas, shape, (left, top, w, h), px_per_in)
                draw = ImageDraw.Draw(canvas)
        target = out / f"{prefix}_{index:03d}.png"
        canvas.save(target)
        results.append(str(target))
    return results


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("usage: render_preview.py <pptx> <out_dir> [prefix]")
        raise SystemExit(2)
    prefix = sys.argv[3] if len(sys.argv) > 3 else "slide"
    for path in render_pptx(sys.argv[1], sys.argv[2], prefix=prefix):
        print(path)

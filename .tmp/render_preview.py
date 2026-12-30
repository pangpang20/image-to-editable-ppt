from __future__ import annotations

import io
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
import numpy as np
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.oxml.ns import qn

FONT_PATH = "/usr/local/share/fonts/cjk/NotoSansSC-Regular.otf"
OUT_W = 1600


def _emu_to_px(v: float, scale: float) -> float:
    return v / 914400.0 * scale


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
        # slide background fill
        try:
            if slide.background.fill.type == 1:
                rgb = slide.background.fill.fore_color.rgb
                canvas.paste((rgb[0], rgb[1], rgb[2]), [0, 0, width_px, height_px])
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
                # connector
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
            # generic autoshape / text box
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
            if gradient is not None:
                top_c, bottom_c = gradient
                x0i, y0i = int(round(left)), int(round(top))
                x1i, y1i = int(round(left + w)), int(round(top + h))
                x0i, y0i = max(0, x0i), max(0, y0i)
                x1i, y1i = min(width_px, x1i), min(height_px, y1i)
                if x1i > x0i and y1i > y0i:
                    arr = np.zeros((y1i - y0i, x1i - x0i, 3), dtype=np.uint8)
                    for row in range(y1i - y0i):
                        t = row / max(y1i - y0i - 1, 1)
                        arr[row, :] = [
                            int(top_c[k] * (1 - t) + bottom_c[k] * t) for k in range(3)
                        ]
                    canvas.paste(Image.fromarray(arr), (x0i, y0i))
            if fill is not None or outline is not None:
                is_round = False
                try:
                    is_round = shape.adjustments and len(shape.adjustments) > 0 and shape.auto_shape_type is not None
                except Exception:
                    is_round = False
                if fill is not None:
                    if is_round:
                        radius = max(2, int(round(min(w, h) * 0.08)))
                        draw.rounded_rectangle([left, top, left + w, top + h], radius=radius, fill=fill, outline=outline)
                    else:
                        draw.rectangle([left, top, left + w, top + h], fill=fill, outline=outline)
            if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
                text = shape.text_frame.text
                if text.strip():
                    run = None
                    try:
                        for paragraph in shape.text_frame.paragraphs:
                            if paragraph.runs:
                                run = paragraph.runs[0]
                                break
                    except Exception:
                        run = None
                    size_pt = 12.0
                    color = (0, 0, 0)
                    if run is not None:
                        try:
                            if run.font.size is not None:
                                size_pt = run.font.size.pt
                        except Exception:
                            pass
                        try:
                            if run.font.color is not None and run.font.color.rgb is not None:
                                c = run.font.color.rgb
                                color = (c[0], c[1], c[2])
                        except Exception:
                            pass
                    font_px = max(6, int(round(size_pt * px_per_in / 72.0)))
                    try:
                        font = ImageFont.truetype(FONT_PATH, font_px)
                    except Exception:
                        font = ImageFont.load_default()
                    cy = top + h / 2.0
                    draw.text((left, cy), text, font=font, fill=color, anchor="lm")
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
"""Turn a label design (plain JSON-style dict) into a black-and-white image.

All positions and sizes in a design are millimetres. See DESIGN_GUIDE for the format.
"""
from __future__ import annotations

import base64
import datetime as dt
import functools
import io
import re
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageOps

from . import icons
from .fonts import get_font

DPMM = 8  # dots per millimetre at 203 dpi
MAX_LABEL_MM = 400

LABEL_SIZES = [  # width x height as you read the label
    {"name": "50 x 30 mm", "width_mm": 50, "height_mm": 30},
    {"name": "40 x 30 mm", "width_mm": 40, "height_mm": 30},
    {"name": "50 x 50 mm", "width_mm": 50, "height_mm": 50},
    {"name": "40 x 20 mm", "width_mm": 40, "height_mm": 20},
    {"name": "30 x 20 mm", "width_mm": 30, "height_mm": 20},
    {"name": "30 x 15 mm", "width_mm": 30, "height_mm": 15},
    {"name": "50 x 80 mm", "width_mm": 50, "height_mm": 80},
    {"name": "40 x 60 mm", "width_mm": 40, "height_mm": 60},
    {"name": "40 x 70 mm", "width_mm": 40, "height_mm": 70},
    {"name": "70 x 40 mm (sideways roll)", "width_mm": 70, "height_mm": 40, "rotate": 90},
    {"name": "40 x 12 mm (D11/D110, sideways)", "width_mm": 40, "height_mm": 12, "rotate": 90},
    {"name": "30 x 12 mm (D11/D110, sideways)", "width_mm": 30, "height_mm": 12, "rotate": 90},
]

DESIGN_GUIDE = """\
A label design is a JSON object:

{
  "label": {"width_mm": 50, "height_mm": 30, "rotate": 0},
  "elements": [ ... drawn in order, later ones on top ... ]
}

label.width_mm / height_mm describe the label as you read it. label.rotate (0, 90, 180, 270)
turns the finished picture before printing; use 90 for rolls that feed sideways (the printed
width after rotation must fit the print head: 48 mm on a B1/B21, 12 mm on a D11/D110).

Every element has "type" and a box in millimetres from the top-left corner: "x", "y", "w", "h"
(the box defaults to the whole label). Optional on any element: "rotate" (0/90/180/270,
clockwise, inside its box).

text     {"type":"text","text":"Hello\\nWorld","x":2,"y":2,"w":46,"h":26,
          "size":"auto" | points (12 pt is about 4 mm tall), "font":"Arial","bold":true,"italic":false,
          "align":"left|center|right","valign":"top|middle|bottom","wrap":true,
          "line_spacing":1.0,"padding":0,"invert":false}
          size "auto" picks the largest size that fits the box. invert = white on black.
icon     {"type":"icon","name":"home", box}            names: Material Icons (search for them)
image    {"type":"image","src": file path | "data:image/png;base64,...", box,
          "fit":"contain|cover|stretch","mode":"dither|threshold","threshold":128,
          "brightness":1.0,"contrast":1.0,"invert":false}
          dither suits photos; threshold suits logos and line art.
qr       {"type":"qr","data":"https://example.com", box, "error":"L|M|Q|H"}
barcode  {"type":"barcode","data":"ABC-123","symbology":"code128|code39|ean13|ean8|upca|itf",
          box, "show_text":true}
rect     {"type":"rect", box, "line_width":0.4,"radius":0,"fill":false}
ellipse  {"type":"ellipse", box, "line_width":0.4,"fill":false}
line     {"type":"line", box, "direction":"horizontal|vertical|down|up","line_width":0.4}
border   {"type":"border","style":"plain|rounded|double|thick|dashed","margin":1,"line_width":0.5}
          a frame around the whole label, inset by margin.

Placeholders: write {{name}} in text, qr data or barcode data and supply values per label
(bulk printing uses the column names of your table). Always available: {{date}}, {{time}},
{{datetime}}, and {{n}} (row number, from 1) when printing in bulk.

Tips: keep about 1.5 mm clear at every edge; text below roughly 7 pt (2.5 mm) gets hard to read;
a QR code wants at least 12 x 12 mm; the print is pure black and white.
"""


class DesignError(ValueError):
    pass


def mm(value) -> int:
    return int(round(float(value) * DPMM))


_PLACEHOLDER = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")


def builtin_values(now: dt.datetime | None = None) -> dict[str, str]:
    now = now or dt.datetime.now()
    return {
        "date": now.strftime("%Y-%m-%d"),
        "time": now.strftime("%H:%M"),
        "datetime": now.strftime("%Y-%m-%d %H:%M"),
    }


def substitute(text: str, data: dict | None) -> str:
    """Fill {{placeholders}}. Without data, unknown ones are left visible for the preview."""
    values = builtin_values()
    lookup = {str(k).strip().lower(): v for k, v in (data or {}).items()}

    def repl(m):
        key = m.group(1).strip().lower()
        if key in lookup:
            v = lookup[key]
            return "" if v is None else str(v)
        if key in values:
            return values[key]
        return m.group(0) if data is None else ""

    return _PLACEHOLDER.sub(repl, str(text))


def placeholders(design: dict) -> list[str]:
    """Placeholder names used by a design, without the built-in ones."""
    found: list[str] = []
    for el in design.get("elements", []):
        for key in ("text", "data"):
            for m in _PLACEHOLDER.finditer(str(el.get(key, ""))):
                name = m.group(1).strip()
                if name.lower() not in ("date", "time", "datetime", "n") and name not in found:
                    found.append(name)
    return found


def label_size_px(design: dict) -> tuple[int, int]:
    label = design.get("label") or {}
    try:
        w, h = float(label.get("width_mm", 50)), float(label.get("height_mm", 30))
    except (TypeError, ValueError):
        raise DesignError("label.width_mm and label.height_mm must be numbers")
    if not (4 <= w <= MAX_LABEL_MM and 4 <= h <= MAX_LABEL_MM):
        raise DesignError(f"Label size must be between 4 and {MAX_LABEL_MM} mm")
    return mm(w), mm(h)


# ---------------------------------------------------------------- elements


def _wrap(draw, text: str, font, max_width: int) -> str:
    lines = []
    for para in text.split("\n"):
        line = ""
        for word in para.split(" "):
            trial = f"{line} {word}" if line else word
            if line and draw.textlength(trial, font=font) > max_width:
                lines.append(line)
                line = word
            else:
                line = trial
        lines.append(line)
    return "\n".join(lines)


def _draw_text(tile: Image.Image, el: dict, data):
    text = substitute(el.get("text", ""), data)
    if not text.strip():
        return
    W, H = tile.size
    pad = mm(el.get("padding", 0))
    box_w, box_h = max(1, W - 2 * pad), max(1, H - 2 * pad)
    align = el.get("align", "center")
    valign = el.get("valign", "middle")
    if align not in ("left", "center", "right"):
        raise DesignError("align must be left, center or right")
    spacing_factor = float(el.get("line_spacing", 1.0))
    bold, italic = bool(el.get("bold", False)), bool(el.get("italic", False))
    wrap = bool(el.get("wrap", True))
    draw = ImageDraw.Draw(tile)

    def layout(px: int):
        font = get_font(el.get("font"), px, bold, italic)
        laid = _wrap(draw, text, font, box_w) if wrap else text
        spacing = round(px * 0.18 * spacing_factor)
        bbox = draw.multiline_textbbox((0, 0), laid, font=font, spacing=spacing, align=align)
        return font, laid, spacing, bbox

    size = el.get("size", "auto")
    if size in ("auto", None, ""):
        lo, hi = 6, max(6, box_h)
        best = layout(lo)
        while lo <= hi:
            mid = (lo + hi) // 2
            cand = layout(mid)
            b = cand[3]
            if b[2] - b[0] <= box_w and b[3] - b[1] <= box_h:
                best, lo = cand, mid + 1
            else:
                hi = mid - 1
        font, laid, spacing, bbox = best
    else:
        try:
            px = max(6, round(float(size) * DPMM * 25.4 / 72))
        except (TypeError, ValueError):
            raise DesignError('text size must be a number of points or "auto"')
        font, laid, spacing, bbox = layout(px)

    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    x = {"left": pad, "center": (W - tw) // 2, "right": W - pad - tw}[align] - bbox[0]
    y = {"top": pad, "middle": (H - th) // 2, "bottom": H - pad - th}.get(valign, (H - th) // 2) - bbox[1]
    fill = 255 if el.get("invert") else 0
    draw.multiline_text((x, y), laid, font=font, fill=fill, spacing=spacing, align=align)


@functools.lru_cache(maxsize=32)
def _load_image(src: str) -> Image.Image:
    if src.startswith("data:"):
        try:
            raw = base64.b64decode(src.split(",", 1)[1])
        except Exception:
            raise DesignError("image src is not a valid data: URL")
        img = Image.open(io.BytesIO(raw))
    else:
        path = Path(src).expanduser()
        if not path.is_file():
            raise DesignError(f"image file not found: {src}")
        img = Image.open(path)
    img = ImageOps.exif_transpose(img).convert("RGBA")
    flat = Image.new("RGBA", img.size, "white")
    flat.alpha_composite(img)
    return flat.convert("L")


def _draw_image(tile: Image.Image, el: dict, data):
    src = el.get("src")
    if not src:
        raise DesignError("image needs src (a file path or data: URL)")
    img = _load_image(str(src))
    fit = el.get("fit", "contain")
    if fit == "stretch":
        img = img.resize(tile.size, Image.LANCZOS)
    elif fit == "cover":
        img = ImageOps.fit(img, tile.size, Image.LANCZOS)
    elif fit == "contain":
        img = ImageOps.pad(img, tile.size, Image.LANCZOS, color=255)
    else:
        raise DesignError("fit must be contain, cover or stretch")
    if (b := float(el.get("brightness", 1.0))) != 1.0:
        img = ImageEnhance.Brightness(img).enhance(b)
    if (c := float(el.get("contrast", 1.0))) != 1.0:
        img = ImageEnhance.Contrast(img).enhance(c)
    if el.get("invert"):
        img = ImageOps.invert(img)
    if el.get("mode", "dither") == "threshold":
        t = int(el.get("threshold", 128))
        img = img.point(lambda v: 0 if v < t else 255)
    else:
        img = img.convert("1").convert("L")
    tile.paste(img)


def _draw_icon(tile: Image.Image, el: dict, data):
    size = min(tile.size)
    icon = icons.render(str(el.get("name", "")), size)
    if el.get("invert"):
        icon = ImageOps.invert(icon)
    tile.paste(icon, ((tile.width - size) // 2, (tile.height - size) // 2))


def _draw_qr(tile: Image.Image, el: dict, data):
    import segno

    value = substitute(el.get("data", ""), data)
    if not value:
        return
    matrix = segno.make(value, error=str(el.get("error", "m")).lower(), micro=False).matrix
    n = len(matrix)
    quiet = int(el.get("quiet", 1))
    scale = min(tile.size) // (n + 2 * quiet)
    if scale < 1:
        raise DesignError(
            f"QR code needs at least {(n + 2 * quiet) / DPMM:.0f} mm; make the box bigger or the data shorter"
        )
    size = n * scale
    ox, oy = (tile.width - size) // 2, (tile.height - size) // 2
    draw = ImageDraw.Draw(tile)
    for r, row in enumerate(matrix):
        for c, bit in enumerate(row):
            if bit:
                draw.rectangle((ox + c * scale, oy + r * scale, ox + (c + 1) * scale - 1, oy + (r + 1) * scale - 1), fill=0)


def _draw_barcode(tile: Image.Image, el: dict, data):
    import barcode

    value = substitute(el.get("data", ""), data)
    if not value:
        return
    sym = str(el.get("symbology", "code128")).lower()
    try:
        cls = barcode.get_barcode_class(sym)
        code = cls(value) if sym != "code39" else cls(value, add_checksum=False)
        modules = code.build()[0]
        shown = code.get_fullcode() if hasattr(code, "get_fullcode") else value
    except Exception as e:
        raise DesignError(f"barcode ({sym}): {e}")
    W, H = tile.size
    quiet = 10
    module = (W - 2 * quiet) // len(modules) if W > 2 * quiet else 0
    if module < 1:
        raise DesignError(
            f"barcode needs at least {(len(modules) + 2 * quiet) / DPMM:.0f} mm of width; make the box wider or the data shorter"
        )
    draw = ImageDraw.Draw(tile)
    text_h = 0
    if el.get("show_text", True):
        text_h = max(14, min(H // 4, 26))
        font = get_font(el.get("font"), text_h - 2, False, False)
        draw.text((W / 2, H - text_h / 2), str(shown), font=font, fill=0, anchor="mm")
    ox = (W - module * len(modules)) // 2
    for i, bit in enumerate(modules):
        if bit == "1":
            draw.rectangle((ox + i * module, 0, ox + (i + 1) * module - 1, H - text_h - 2), fill=0)


def _line_px(el: dict, default: float = 0.4) -> int:
    return max(1, mm(el.get("line_width", default)))


def _draw_rect(tile: Image.Image, el: dict, data):
    draw = ImageDraw.Draw(tile)
    box = (0, 0, tile.width - 1, tile.height - 1)
    radius = min(mm(el.get("radius", 0)), min(tile.size) // 2)
    fill = 0 if el.get("fill") else None
    draw.rounded_rectangle(box, radius=radius, outline=0, width=_line_px(el), fill=fill)


def _draw_ellipse(tile: Image.Image, el: dict, data):
    ImageDraw.Draw(tile).ellipse(
        (0, 0, tile.width - 1, tile.height - 1), outline=0, width=_line_px(el), fill=0 if el.get("fill") else None
    )


def _draw_line(tile: Image.Image, el: dict, data):
    W, H = tile.size
    w = _line_px(el)
    direction = el.get("direction", "horizontal")
    points = {
        "horizontal": (0, H // 2, W, H // 2),
        "vertical": (W // 2, 0, W // 2, H),
        "down": (0, 0, W, H),
        "up": (0, H, W, 0),
    }.get(direction)
    if points is None:
        raise DesignError("line direction must be horizontal, vertical, down or up")
    ImageDraw.Draw(tile).line(points, fill=0, width=w)


def _draw_border(tile: Image.Image, el: dict, data):
    draw = ImageDraw.Draw(tile)
    style = el.get("style", "rounded")
    m = mm(el.get("margin", 1))
    w = _line_px(el, 0.5)
    box = (m, m, tile.width - 1 - m, tile.height - 1 - m)
    if box[2] - box[0] < 8 or box[3] - box[1] < 8:
        raise DesignError("border margin is too large for this label")
    if style == "plain":
        draw.rectangle(box, outline=0, width=w)
    elif style == "rounded":
        draw.rounded_rectangle(box, radius=mm(2), outline=0, width=w)
    elif style == "thick":
        draw.rounded_rectangle(box, radius=mm(1.5), outline=0, width=max(w, mm(1)))
    elif style == "double":
        draw.rounded_rectangle(box, radius=mm(2), outline=0, width=max(w, 3))
        gap = max(w, 3) + 3
        draw.rounded_rectangle(
            (box[0] + gap, box[1] + gap, box[2] - gap, box[3] - gap), radius=mm(1.3), outline=0, width=1
        )
    elif style == "dashed":
        dash, gap = mm(1.5), mm(1)
        x0, y0, x1, y1 = box
        for x in range(x0, x1, dash + gap):
            xe = min(x + dash, x1)
            draw.rectangle((x, y0, xe, y0 + w - 1), fill=0)
            draw.rectangle((x, y1 - w + 1, xe, y1), fill=0)
        for y in range(y0, y1, dash + gap):
            ye = min(y + dash, y1)
            draw.rectangle((x0, y, x0 + w - 1, ye), fill=0)
            draw.rectangle((x1 - w + 1, y, x1, ye), fill=0)
    else:
        raise DesignError("border style must be plain, rounded, double, thick or dashed")


_DRAWERS = {
    "text": _draw_text,
    "image": _draw_image,
    "icon": _draw_icon,
    "qr": _draw_qr,
    "barcode": _draw_barcode,
    "rect": _draw_rect,
    "ellipse": _draw_ellipse,
    "line": _draw_line,
    "border": _draw_border,
}
ELEMENT_TYPES = tuple(_DRAWERS)


def element_box(el: dict, canvas: tuple[int, int]) -> tuple[int, int, int, int]:
    """(x, y, w, h) in pixels; the box defaults to the whole label."""
    if el.get("type") == "border":
        return 0, 0, canvas[0], canvas[1]
    try:
        x, y = mm(el.get("x", 0)), mm(el.get("y", 0))
        w = mm(el["w"]) if el.get("w") is not None else canvas[0] - x
        h = mm(el["h"]) if el.get("h") is not None else canvas[1] - y
    except (TypeError, ValueError):
        raise DesignError("x, y, w and h must be numbers (millimetres)")
    return x, y, max(1, w), max(1, h)


def render(design: dict, data: dict | None = None) -> tuple[Image.Image, list[str]]:
    """(image, warnings). The image is mode "L" holding only 0 and 255, sized as the label reads."""
    if not isinstance(design, dict):
        raise DesignError("design must be an object with 'label' and 'elements'")
    size = label_size_px(design)
    canvas = Image.new("L", size, 255)
    warnings: list[str] = []
    elements = design.get("elements") or []
    if not isinstance(elements, list):
        raise DesignError("'elements' must be a list")
    for i, el in enumerate(elements):
        kind = el.get("type") if isinstance(el, dict) else None
        if kind not in _DRAWERS:
            warnings.append(f"element {i + 1}: unknown type {kind!r} (use one of {', '.join(_DRAWERS)})")
            continue
        if el.get("hidden"):
            continue
        x = y = w = h = 0
        try:
            x, y, w, h = element_box(el, size)
            rot = int(el.get("rotate", 0) or 0) % 360
            if rot not in (0, 90, 180, 270):
                raise DesignError("rotate must be 0, 90, 180 or 270")
            inverted = bool(el.get("invert")) and kind == "text"
            tile = Image.new("L", (h, w) if rot in (90, 270) else (w, h), 0 if inverted else 255)
            _DRAWERS[kind](tile, el, data)
            if rot:
                tile = tile.rotate(-rot, expand=True)
            if inverted or kind == "image":
                canvas.paste(tile, (x, y))
            else:
                region = canvas.crop((x, y, x + tile.width, y + tile.height))
                canvas.paste(ImageChops.darker(region, tile), (x, y))
        except Exception as e:
            msg = str(e) if isinstance(e, (DesignError, ValueError)) else f"{type(e).__name__}: {e}"
            warnings.append(f"element {i + 1} ({kind}): {msg}")
            if w and h:
                d = ImageDraw.Draw(canvas)
                d.rectangle((x, y, x + w - 1, y + h - 1), outline=0)
                d.line((x, y, x + w - 1, y + h - 1), fill=0)
                d.line((x, y + h - 1, x + w - 1, y), fill=0)
    return canvas.point(lambda v: 0 if v < 128 else 255), warnings


def to_print_bitmap(image: Image.Image, design: dict, head_px: int, offset_x_mm: float = 0, offset_y_mm: float = 0):
    """Rotate for the feed direction, apply calibration offsets and fit the print head."""
    rot = int((design.get("label") or {}).get("rotate", 0) or 0) % 360
    if rot not in (0, 90, 180, 270):
        raise DesignError("label.rotate must be 0, 90, 180 or 270")
    if rot:
        image = image.rotate(-rot, expand=True)
    if offset_x_mm or offset_y_mm:
        image = ImageChops.offset(image, mm(offset_x_mm), mm(offset_y_mm))
        d = ImageDraw.Draw(image)
        ox, oy = mm(offset_x_mm), mm(offset_y_mm)  # blank the part that wrapped around
        if ox > 0:
            d.rectangle((0, 0, ox - 1, image.height), fill=255)
        elif ox < 0:
            d.rectangle((image.width + ox, 0, image.width, image.height), fill=255)
        if oy > 0:
            d.rectangle((0, 0, image.width, oy - 1), fill=255)
        elif oy < 0:
            d.rectangle((0, image.height + oy, image.width, image.height), fill=255)
    if image.width > head_px:
        extra = image.width - head_px
        if extra > mm(4):
            raise DesignError(
                f"This label is {image.width / DPMM:.0f} mm across the print head, but the printer prints at most "
                f"{head_px / DPMM:.0f} mm. Turn the label (label.rotate 90) or pick a narrower size."
            )
        left = extra // 2  # e.g. a 50 mm label on a 48 mm head: trim 1 mm from each side
        image = image.crop((left, 0, left + head_px, image.height))
    return image


def contact_sheet(images: list[Image.Image], columns: int = 3, gap: int = 12) -> Image.Image:
    """Several labels on one picture, for previews."""
    if not images:
        return Image.new("L", (8, 8), 255)
    columns = max(1, min(columns, len(images)))
    w, h = max(i.width for i in images), max(i.height for i in images)
    rows = (len(images) + columns - 1) // columns
    sheet = Image.new("L", (columns * (w + gap) + gap, rows * (h + gap) + gap), 200)
    for n, img in enumerate(images):
        sheet.paste(img, (gap + (n % columns) * (w + gap), gap + (n // columns) * (h + gap)))
    return sheet


def png_bytes(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, "PNG")
    return buf.getvalue()

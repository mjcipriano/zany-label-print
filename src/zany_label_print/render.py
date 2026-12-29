"""Turn a label design (plain JSON-style dict) into a black-and-white image.

All positions and sizes in a design are millimetres. See DESIGN_GUIDE for the format.
"""
from __future__ import annotations

import base64
import calendar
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
icon     {"type":"icon","name":"mdi:fridge", box}
          13,000+ icons in five sets; ids look like "set:name". Sets: label (a pack drawn for
          labels: shipping, pantry, allergens, laundry, cables, garden...), mdi, material, fa, ph.
          Always find ids with icon search; a bare name means the material set.
image    {"type":"image","src": file path | "data:image/png;base64,...", box,
          "fit":"contain|cover|stretch","mode":"dither|halftone|threshold","threshold":128,
          "brightness":1.0,"contrast":1.0,"invert":false}
          dither suits photos, halftone gives regular dots, threshold suits logos and line art.
qr       {"type":"qr","data":"https://example.com", box, "error":"L|M|Q|H"}
          Wi-Fi join code: data "WIFI:T:WPA;S:<network name>;P:<password>;;"
          also "tel:+123...", "mailto:a@b.c", "geo:lat,lon", or a vCard / plain text.
barcode  {"type":"barcode","data":"ABC-123","symbology":"code128|code39|ean13|ean8|upca|itf",
          box, "show_text":true}
table    {"type":"table", box, "rows":[["Item","Temp"],["PLA","50°C"]], "header":true,
          "grid":"rows|all|outer|none","align":["left","right"],"col_widths":[2,1],
          "size":"auto","bold_first_column":true}
          a small grid of text; the first row is a black header band when header is true.
rect     {"type":"rect", box, "line_width":0.4,"radius":0,"fill":false}
ellipse  {"type":"ellipse", box, "line_width":0.4,"fill":false}
line     {"type":"line", box, "direction":"horizontal|vertical|down|up","line_width":0.4}
border   {"type":"border","style":"double_rounded","margin":1.5,"line_width":0.5}
          a frame around the whole label, inset by margin. 700+ styles; find ids with border
          search. Families: lines (line_, bold_, heavy_, double_, triple_, thick_thin_ ... with
          _square/_rounded/_soft/_cut/_notched), dashed_/dotted_, patterns (zigzag, wave,
          scallop, hazard, checker...), motifs (hearts, stars, paws...), corners and bars
          (corner_brackets, top_bottom, underline...).
          Shapes: oval, circle, pill, squircle, hexagon, octagon, diamond, ticket, plaque,
          stepped, tag_left, tag_right, luggage_tag, banner, bookmark, pennant, arrow_right,
          arrow_left, double_arrow, chevron, speech, cloud, seal, starburst, folder, tab_top,
          shield, arch, house, heart, leaf, trapezoid, parallelogram; each alone or with a
          suffix _bold _heavy _double _triple _thick_thin _thin_thick _dashed _dotted
          _stitched _shadow _beads (e.g. "heart_shadow").
          Layouts divide the label into areas for you to place text in: header_band,
          footer_band, left_panel, left_section, two_columns, three_rows, grid_2x2,
          header_band_two_columns, header_line_ruled, checklist_3, tearoff_right, corner_box...
          rounded frame by default, suffix _square for square corners, some also _open (no frame).
border   {"type":"border","style":"icon","icon":"label:basil","path":"oval","icon_size":4,
          "gap":0.25,"line":false}
          any icon repeated around the label. path: rectangle, rounded, soft, cut, notched, any
          shape name above, or top_bottom, top, bottom, sides, left, right, corners, top_corners,
          diagonal_corners. icon_size in mm (omit for automatic), gap = space between icons as a
          fraction of their size, line adds a thin frame inside the icons.

Placeholders, usable in text, table cells, qr data and barcode data:
  {{name}}              a value supplied per label (bulk printing uses the table's column names)
  {{name:upper}}        also lower, title; {{price:%.2f}} formats a number
  {{date}} {{time}} {{datetime}}   now; shift with {{date+7d}} {{date-1w}} {{date+3m}} {{date+1y}}
  {{date+3d:DD MMM YYYY}}          pick a format (YYYY YY MMMM MMM MM DD dddd ddd HH mm)
  {{n}}                 row number when printing in bulk
  {{counter}}           running serial number that goes up with every printed label and is
                        remembered between jobs; {{counter:4}} pads to 0001

Tips: keep about 1.5 mm clear at every edge; text below roughly 7 pt (2.5 mm) gets hard to read;
a QR code wants at least 12 x 12 mm; icons print best at 6 mm or larger; the print is pure
black and white. Heavy borders and motifs need a larger margin for the content inside.
"""


class DesignError(ValueError):
    pass


def mm(value) -> int:
    return int(round(float(value) * DPMM))


_PLACEHOLDER = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
_DATE_KEY = re.compile(r"(date|time|datetime)\s*(?:([+-])\s*(\d+)\s*([dwmy]?))?$")
_DATE_DEFAULTS = {"date": "%Y-%m-%d", "time": "%H:%M", "datetime": "%Y-%m-%d %H:%M"}
_DATE_WORDS = [  # friendly date pieces -> strftime, longest first
    ("YYYY", "%Y"), ("MMMM", "%B"), ("dddd", "%A"), ("MMM", "%b"), ("ddd", "%a"),
    ("YY", "%y"), ("MM", "%m"), ("DD", "%d"), ("HH", "%H"), ("mm", "%M"),
]
BUILTIN_KEYS = ("date", "time", "datetime", "n", "counter")


def _shift_date(now: dt.datetime, sign: str, amount: int, unit: str) -> dt.datetime:
    amount = amount if sign == "+" else -amount
    if unit in ("", "d"):
        return now + dt.timedelta(days=amount)
    if unit == "w":
        return now + dt.timedelta(weeks=amount)
    months = now.month - 1 + (amount if unit == "m" else amount * 12)
    year, month = now.year + months // 12, months % 12 + 1
    last = calendar.monthrange(year, month)[1]
    return now.replace(year=year, month=month, day=min(now.day, last))


def _date_format(fmt: str, default: str) -> str:
    if not fmt:
        return default
    if "%" in fmt:
        return fmt
    out, i = "", 0
    while i < len(fmt):
        for word, code in _DATE_WORDS:
            if fmt.startswith(word, i):
                out += code
                i += len(word)
                break
        else:
            out += fmt[i]
            i += 1
    return out


def _apply_format(value, fmt: str) -> str:
    text = "" if value is None else str(value)
    if not fmt:
        return text
    low = fmt.lower()
    if low == "upper":
        return text.upper()
    if low == "lower":
        return text.lower()
    if low == "title":
        return text.title()
    if fmt.isdigit():  # {{counter:4}} -> 0042
        return text.zfill(int(fmt))
    if "%" in fmt:  # {{price:%.2f}}
        try:
            return fmt % float(text.replace(",", "."))
        except (ValueError, TypeError):
            return text
    return text


def builtin_values(now: dt.datetime | None = None) -> dict[str, str]:
    now = now or dt.datetime.now()
    return {k: now.strftime(f) for k, f in _DATE_DEFAULTS.items()}


def substitute(text: str, data: dict | None, now: dt.datetime | None = None) -> str:
    """Fill {{placeholders}}. Without data, unknown ones are left visible for the preview.

    {{column}}            a value supplied for this label (bulk rows use the column names)
    {{column:upper}}      also lower, title; {{price:%.2f}} formats a number
    {{date}} {{time}}     today / now; {{date+7d}}, {{date-1w}}, {{date+3m}}, {{date+1y}} shift it
    {{date:DD/MM/YYYY}}   choose the format (YYYY YY MMMM MMM MM DD dddd ddd HH mm, or strftime codes)
    {{n}}                 row number in a bulk job
    {{counter}}           the running serial number; {{counter:4}} pads it to 0001
    """
    now = now or dt.datetime.now()
    lookup = {str(k).strip().lower(): v for k, v in (data or {}).items()}

    def repl(m):
        key, _, fmt = m.group(1).partition(":")
        key, fmt = key.strip().lower(), fmt.strip()
        if key in lookup:
            return _apply_format(lookup[key], fmt)
        d = _DATE_KEY.match(key)
        if d:
            when = _shift_date(now, d.group(2), int(d.group(3)), d.group(4)) if d.group(2) else now
            try:
                return when.strftime(_date_format(fmt, _DATE_DEFAULTS[d.group(1)]))
            except ValueError:
                return m.group(0)
        return m.group(0) if data is None else ""

    return _PLACEHOLDER.sub(repl, str(text))


def _texts(el: dict):
    for key in ("text", "data"):
        if el.get(key):
            yield str(el[key])
    for row in el.get("rows") or []:
        for cell in row if isinstance(row, (list, tuple)) else [row]:
            yield str(cell)


def _keys(design: dict):
    for el in design.get("elements", []) or []:
        if isinstance(el, dict):
            for text in _texts(el):
                for m in _PLACEHOLDER.finditer(text):
                    yield m.group(1).partition(":")[0].strip()


def placeholders(design: dict) -> list[str]:
    """Placeholder names a design needs values for (built-in ones are left out)."""
    found: list[str] = []
    for name in _keys(design):
        low = name.lower()
        if low not in BUILTIN_KEYS and not _DATE_KEY.match(low) and name not in found:
            found.append(name)
    return found


def uses_counter(design: dict) -> bool:
    return any(name.lower() == "counter" for name in _keys(design))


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


_BAYER = [0, 32, 8, 40, 2, 34, 10, 42, 48, 16, 56, 24, 50, 18, 58, 26, 12, 44, 4, 36, 14, 46, 6, 38, 60, 28, 52, 20, 62, 30, 54, 22,
          3, 35, 11, 43, 1, 33, 9, 41, 51, 19, 59, 27, 49, 17, 57, 25, 15, 47, 7, 39, 13, 45, 5, 37, 63, 31, 55, 23, 61, 29, 53, 21]


@functools.lru_cache(maxsize=8)
def _bayer_tile(size: tuple[int, int]) -> Image.Image:
    cell = Image.new("L", (8, 8))
    cell.putdata([int((v + 0.5) * 4) - 1 for v in _BAYER])
    tile = Image.new("L", size)
    for x in range(0, size[0], 8):
        for y in range(0, size[1], 8):
            tile.paste(cell, (x, y))
    return tile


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
    mode = el.get("mode", "dither")
    if mode == "threshold":
        t = int(el.get("threshold", 128))
        img = img.point(lambda v: 0 if v < t else 255)
    elif mode == "halftone":  # regular dot pattern: cleaner than dither for flat greys
        img = ImageChops.subtract(img, _bayer_tile(img.size)).point(lambda v: 255 if v > 0 else 0)
    elif mode == "dither":
        img = img.convert("1").convert("L")
    else:
        raise DesignError("image mode must be dither, halftone or threshold")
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


def _table_rows(el: dict, data) -> list[list[str]]:
    rows = el.get("rows")
    if rows is None:  # text form: one row per line, cells split by | or tab
        rows = [re.split(r"\s*\|\s*|\t", line) for line in str(el.get("text", "")).split("\n") if line.strip()]
    out = []
    for row in rows:
        cells = row if isinstance(row, (list, tuple)) else [row]
        out.append([substitute("" if c is None else str(c), data) for c in cells])
    width = max((len(r) for r in out), default=0)
    return [r + [""] * (width - len(r)) for r in out]


def _draw_table(tile: Image.Image, el: dict, data):
    rows = _table_rows(el, data)
    if not rows or not rows[0]:
        return
    W, H = tile.size
    draw = ImageDraw.Draw(tile)
    ncols, nrows = len(rows[0]), len(rows)
    header = bool(el.get("header", True))
    grid = el.get("grid", "rows")
    if grid not in ("all", "rows", "outer", "none"):
        raise DesignError("table grid must be all, rows, outer or none")
    lw = _line_px(el, 0.25)
    pad = max(2, mm(el.get("padding", 1)))
    aligns = el.get("align") or (["left"] + ["right"] * (ncols - 1) if ncols > 1 else ["left"])
    if isinstance(aligns, str):
        aligns = [aligns] * ncols
    aligns = (list(aligns) + ["left"] * ncols)[:ncols]
    row_h = H / nrows
    weights = el.get("col_widths")
    if weights and len(weights) != ncols:
        raise DesignError(f"col_widths needs {ncols} numbers, one per column")

    def fonts(px):
        return get_font(el.get("font"), px, bool(el.get("bold", False)), False), get_font(el.get("font"), px, True, False)

    def needed(px):
        regular, bold = fonts(px)
        cols = [0.0] * ncols
        for r, row in enumerate(rows):
            for c, cell in enumerate(row):
                f = bold if (header and r == 0) or (c == 0 and el.get("bold_first_column", True)) else regular
                cols[c] = max(cols[c], draw.textlength(cell, font=f) + 2 * pad)
        return cols

    def fits(px):
        cols = needed(px)
        if px + 2 > row_h - 1:
            return False
        if weights:
            total = float(sum(weights))
            return all(cols[c] <= W * weights[c] / total for c in range(ncols))
        return sum(cols) <= W

    size = el.get("size", "auto")
    if size in ("auto", None, ""):
        lo, hi, px = 6, max(6, int(row_h)), 6
        while lo <= hi:
            mid = (lo + hi) // 2
            if fits(mid):
                px, lo = mid, mid + 1
            else:
                hi = mid - 1
    else:
        px = max(6, round(float(size) * DPMM * 25.4 / 72))
    cols = needed(px)
    if weights:
        total = float(sum(weights))
        widths = [W * w / total for w in weights]
    else:
        spare = max(0.0, W - sum(cols))
        widths = [c + spare * (c / (sum(cols) or 1)) for c in cols]
    xs = [0.0]
    for w in widths:
        xs.append(xs[-1] + w)
    regular, bold = fonts(px)
    for r, row in enumerate(rows):
        y0, y1 = r * row_h, (r + 1) * row_h
        inverted = header and r == 0
        if inverted:
            draw.rounded_rectangle((0, y0, W - 1, y1 - 1), radius=min(6, int(row_h / 4)), fill=0)
        for c, cell in enumerate(row):
            f = bold if inverted or (c == 0 and el.get("bold_first_column", True)) else regular
            align = aligns[c]
            x = {"left": xs[c] + pad, "center": (xs[c] + xs[c + 1]) / 2, "right": xs[c + 1] - pad}.get(align)
            if x is None:
                raise DesignError("table align values must be left, center or right")
            anchor = {"left": "lm", "center": "mm", "right": "rm"}[align]
            draw.text((x, (y0 + y1) / 2), cell, font=f, fill=255 if inverted else 0, anchor=anchor)
        if grid in ("rows", "all") and r > (1 if header else 0):
            draw.line((0, y0, W, y0), fill=0, width=lw)
    if grid == "all":
        for x in xs[1:-1]:
            draw.line((x, row_h if header else 0, x, H), fill=0, width=lw)
    if grid in ("all", "outer"):
        draw.rectangle((0, 0, W - 1, H - 1), outline=0, width=lw)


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
    from . import borders

    borders.draw_border(tile, el.get("style", "line_rounded"), mm(el.get("margin", 1)), _line_px(el, 0.5), el)


_DRAWERS = {
    "text": _draw_text,
    "image": _draw_image,
    "icon": _draw_icon,
    "qr": _draw_qr,
    "barcode": _draw_barcode,
    "table": _draw_table,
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

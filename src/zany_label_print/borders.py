"""Border library: every frame is drawn from code, so it stays crisp at any label size.

CATALOG maps an id to a Border (name, category, search tags, draw function). A draw function
gets (draw, box, lw): an ImageDraw on a white tile, the frame rectangle in pixels and the
basic line thickness in pixels.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

from PIL import Image, ImageDraw

from . import icons

Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class Border:
    id: str
    name: str
    category: str
    tags: str
    draw: Callable
    group: str = ""  # sub-family inside a category (the shape, or the kind of layout)


CATALOG: dict[str, Border] = {}
ALIASES = {"plain": "line_square", "rounded": "line_rounded", "double": "thick_thin_rounded", "thick": "heavy_rounded", "dashed": "dashed_square"}
CATEGORY_ORDER = ["Simple lines", "Double & triple", "Dashed & dotted", "Patterns", "Motifs", "Corners & bars", "Layouts", "Shapes"]


def _add(id: str, name: str, category: str, tags: str, fn: Callable, group: str = ""):
    CATALOG[id] = Border(id, name, category, tags, fn, group)


# ------------------------------------------------------------------ geometry


def _arc(cx, cy, r, a0, a1, steps=None):
    steps = steps or max(4, int(abs(a1 - a0) / 9))
    return [
        (cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / steps)), cy + r * math.sin(math.radians(a0 + (a1 - a0) * i / steps)))
        for i in range(steps + 1)
    ]


def corner_path(box: Box, corner: str = "square", r: float = 0) -> list[tuple[float, float]]:
    """Closed outline of a rectangle, clockwise from the top edge, with styled corners."""
    x0, y0, x1, y1 = box
    r = max(0.0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    if corner == "square" or r < 1:
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    if corner == "round":
        return _arc(x1 - r, y0 + r, r, -90, 0) + _arc(x1 - r, y1 - r, r, 0, 90) + _arc(x0 + r, y1 - r, r, 90, 180) + _arc(x0 + r, y0 + r, r, 180, 270)
    if corner == "chamfer":
        return [(x1 - r, y0), (x1, y0 + r), (x1, y1 - r), (x1 - r, y1), (x0 + r, y1), (x0, y1 - r), (x0, y0 + r), (x0 + r, y0)]
    if corner == "notch":  # concave quarter circles, like a ticket or plaque
        return _arc(x1, y0, r, 180, 90) + _arc(x1, y1, r, 270, 180) + _arc(x0, y1, r, 360, 270) + _arc(x0, y0, r, 90, 0)
    if corner == "step":
        return [(x1 - r, y0), (x1 - r, y0 + r), (x1, y0 + r), (x1, y1 - r), (x1 - r, y1 - r), (x1 - r, y1), (x0 + r, y1), (x0 + r, y1 - r), (x0, y1 - r), (x0, y0 + r), (x0 + r, y0 + r), (x0 + r, y0)]
    raise ValueError(corner)


def _inset(box: Box, d: float) -> Box:
    return box[0] + d, box[1] + d, box[2] - d, box[3] - d


def _inner_radius(corner: str, r: float, d: float) -> float:
    if corner == "round":
        return max(0.0, r - d)
    if corner == "chamfer":
        return max(0.0, r - d * 0.59)
    if corner in ("notch", "step"):
        return r  # the arc moves in with the corner it is centred on
    return 0.0


def band(draw, box: Box, corner: str, r: float, offset: float, width: float):
    """A solid line following the outline, `offset` in from the frame, `width` thick."""
    outer = _inset(box, offset)
    inner = _inset(box, offset + width)
    if inner[2] - inner[0] < 2 or inner[3] - inner[1] < 2:
        return
    draw.polygon(corner_path(outer, corner, _inner_radius(corner, r, offset)), fill=0)
    draw.polygon(corner_path(inner, corner, _inner_radius(corner, r, offset + width)), fill=255)


def _lengths(pts):
    closed = pts + [pts[0]]
    seg = [math.dist(closed[i], closed[i + 1]) for i in range(len(pts))]
    return closed, seg, sum(seg)


def subpath(pts, a: float, b: float):
    """Points of the closed path between distances a and b along it."""
    closed, seg, total = _lengths(pts)
    out, pos = [], 0.0
    for i, length in enumerate(seg):
        if length <= 0:
            continue
        p, q = closed[i], closed[i + 1]
        if pos + length >= a and pos <= b:
            t0, t1 = max(0.0, (a - pos) / length), min(1.0, (b - pos) / length)
            start = (p[0] + (q[0] - p[0]) * t0, p[1] + (q[1] - p[1]) * t0)
            end = (p[0] + (q[0] - p[0]) * t1, p[1] + (q[1] - p[1]) * t1)
            if not out:
                out.append(start)
            out.append(end)
        pos += length
    return out


def along(pts, spacing: float, even: bool = False):
    """Evenly spaced (x, y, nx, ny) around a closed path; n is the outward normal."""
    closed, seg, total = _lengths(pts)
    n = max(4, round(total / max(1.0, spacing)))
    if even and n % 2:
        n += 1
    step = total / n
    out, pos, i, target = [], 0.0, 0, 0.0
    for k in range(n):
        target = k * step
        while i < len(seg) - 1 and pos + seg[i] < target:
            pos += seg[i]
            i += 1
        p, q = closed[i], closed[i + 1]
        length = seg[i] or 1.0
        t = (target - pos) / length
        dx, dy = (q[0] - p[0]) / length, (q[1] - p[1]) / length
        out.append((p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t, dy, -dx))  # clockwise path: outward = (dy, -dx)
    return out, step


def ring(box: Box, spacing: float):
    """Like along() for a plain rectangle, but with a shape exactly on every corner."""
    x0, y0, x1, y1 = box
    W, H = x1 - x0, y1 - y0
    nx, ny = max(2, round(W / max(1.0, spacing))), max(2, round(H / max(1.0, spacing)))
    pts = [(x0 + i * W / nx, y0, 0, -1) for i in range(nx)]
    pts += [(x1, y0 + j * H / ny, 1, 0) for j in range(ny)]
    pts += [(x1 - i * W / nx, y1, 0, 1) for i in range(nx)]
    pts += [(x0, y1 - j * H / ny, -1, 0) for j in range(ny)]
    return pts, min(W / nx, H / ny)


def stroke(draw, pts, width: float, closed: bool = True):
    w = max(1, round(width))
    line = list(pts) + ([pts[0], pts[1]] if closed else [])
    draw.line(line, fill=0, width=w, joint="curve")


def dashes(draw, pts, width: float, dash: float, gap: float):
    _c, _s, total = _lengths(pts)
    n = max(4, round(total / (dash + gap)))
    unit = total / n
    on = unit * dash / (dash + gap)
    for k in range(n):
        piece = subpath(pts, k * unit, k * unit + on)
        if len(piece) >= 2:
            draw.line(piece, fill=0, width=max(1, round(width)), joint="curve")


def dots(draw, pts, radius: float, spacing: float, fill: bool = True, width: float = 1):
    for x, y, _nx, _ny in along(pts, spacing)[0]:
        box = (x - radius, y - radius, x + radius, y + radius)
        if fill:
            draw.ellipse(box, fill=0)
        else:
            draw.ellipse(box, outline=0, width=max(1, round(width)))


# ------------------------------------------------------------------ line families

_R = {"square": 0, "round": 2.0, "soft": 4.5, "chamfer": 2.2, "notch": 2.2, "step": 1.6}  # corner size in mm-ish units of 8 px


def _line_border(strokes: list[tuple[float, float]], corner: str, radius_key: str):
    def fn(draw, box, lw):
        r = _R[radius_key] * 8 * max(0.75, min(1.6, (box[3] - box[1]) / 220))
        for offset, width in strokes:
            band(draw, box, corner, r, offset * lw, max(1, width * lw))

    return fn


_SOLID = [
    ("hairline", "Hairline", [(0, 0.45)], "thin fine light delicate"),
    ("line", "Line", [(0, 1)], "simple plain single basic"),
    ("bold", "Bold", [(0, 2)], "thick strong single"),
    ("heavy", "Heavy", [(0, 3.6)], "very thick chunky block"),
    ("double", "Double", [(0, 1), (2.3, 1)], "two lines classic"),
    ("triple", "Triple", [(0, 0.8), (2, 0.8), (4, 0.8)], "three lines"),
    ("thick_thin", "Thick-thin", [(0, 2.4), (3.6, 0.7)], "double elegant certificate"),
    ("thin_thick", "Thin-thick", [(0, 0.7), (2, 2.4)], "double elegant certificate"),
    ("sandwich", "Thin-thick-thin", [(0, 0.6), (1.8, 2.2), (5.2, 0.6)], "triple formal certificate"),
    ("wide_double", "Wide double", [(0, 1), (5, 1)], "two lines spaced gap"),
]
_CORNERS = [
    ("square", "square", "square", "", "sharp corners rectangle"),
    ("rounded", "round", "round", "rounded", "round corners soft"),
    ("soft", "round", "soft", "extra round", "very round corners bubble friendly"),
    ("cut", "chamfer", "chamfer", "cut corners", "chamfer bevel octagon angled"),
    ("notched", "notch", "notch", "notched", "ticket plaque concave scooped vintage"),
]
for sid, sname, strokes, stags in _SOLID:
    for cid, corner, rkey, cname, ctags in _CORNERS:
        category = "Simple lines" if len(strokes) == 1 else "Double & triple"
        _add(f"{sid}_{cid}", f"{sname}{', ' + cname if cname else ''}", category, f"{stags} {ctags} frame line", _line_border(strokes, corner, rkey))
_add("line_stepped", "Line, stepped corners", "Simple lines", "art deco step corners retro frame", _line_border([(0, 1)], "step", "step"))
_add("double_stepped", "Double, stepped corners", "Double & triple", "art deco step corners retro frame", _line_border([(0, 1), (2.3, 1)], "step", "step"))


def _dash_border(kind: str, corner: str):
    def fn(draw, box, lw):
        r = _R["round"] * 8 if corner != "square" else 0
        pts = corner_path(_inset(box, lw / 2), corner, r)
        if kind == "dashed":
            dashes(draw, pts, lw, 5 * lw, 3 * lw)
        elif kind == "long_dash":
            dashes(draw, pts, lw, 11 * lw, 4 * lw)
        elif kind == "dotted":
            dots(draw, pts, max(1.2, lw * 0.75), 3.2 * lw)
        elif kind == "dash_dot":
            _c, _s, total = _lengths(pts)
            n = max(4, round(total / (13 * lw)))
            unit = total / n
            for k in range(n):
                piece = subpath(pts, k * unit, k * unit + unit * 0.55)
                if len(piece) >= 2:
                    draw.line(piece, fill=0, width=max(1, round(lw)))
                mid = subpath(pts, k * unit + unit * 0.775, k * unit + unit * 0.78)
                if mid:
                    x, y = mid[0]
                    rr = max(1.2, lw * 0.8)
                    draw.ellipse((x - rr, y - rr, x + rr, y + rr), fill=0)
        elif kind == "cut_line":  # scissors line: short dashes
            dashes(draw, pts, max(1, lw * 0.7), 2.2 * lw, 2.2 * lw)

    return fn


for kid, kname, ktags in (
    ("dashed", "Dashed", "dash broken coupon"),
    ("long_dash", "Long dashes", "dash broken"),
    ("dotted", "Dotted", "dots points round"),
    ("dash_dot", "Dash-dot", "dash dot technical"),
    ("cut_line", "Cut here", "scissors coupon cut short dashes"),
):
    for cid, corner, cname in (("square", "square", ""), ("rounded", "round", "rounded"), ("cut", "chamfer", "cut corners")):
        if kid == "cut_line" and cid != "square":
            continue
        _add(f"{kid}_{cid}", f"{kname}{', ' + cname if cname else ''}", "Dashed & dotted", f"{ktags} frame {cname}", _dash_border(kid, corner))


def _dashed_solid(draw, box, lw):
    band(draw, box, "round", 16, 0, lw)
    dashes(draw, corner_path(_inset(box, 3.2 * lw), "round", 12), max(1, lw * 0.8), 4 * lw, 3 * lw)


_add("stitched", "Stitched patch", "Dashed & dotted", "stitch sewing patch fabric denim craft dashed", _dashed_solid)

# ------------------------------------------------------------------ patterns


def _unit(box, lw) -> float:
    """Size of one repeated shape, scaled with the label and the line thickness."""
    return max(8.0, min(26.0, min(box[2] - box[0], box[3] - box[1]) * 0.075)) * max(0.7, min(1.8, lw / 4))


def _zigzag(draw, box, lw):
    u = _unit(box, lw)
    pts, _ = along(corner_path(_inset(box, u * 0.45)), u * 0.8, even=True)
    stroke(draw, [(x + nx * u * 0.4 * (1 if i % 2 else -1), y + ny * u * 0.4 * (1 if i % 2 else -1)) for i, (x, y, nx, ny) in enumerate(pts)], lw)


def _wave(draw, box, lw):
    u = _unit(box, lw)
    path = corner_path(_inset(box, u * 0.45), "round", u * 1.5)
    _c, _s, total = _lengths(path)
    waves = max(6, round(total / (u * 1.9)))
    pts, _ = along(path, total / (waves * 12))
    n = len(pts)
    stroke(draw, [(x + nx * u * 0.4 * math.sin(2 * math.pi * waves * i / n), y + ny * u * 0.4 * math.sin(2 * math.pi * waves * i / n)) for i, (x, y, nx, ny) in enumerate(pts)], lw)


def _scallop(with_line: bool):
    def fn(draw, box, lw):
        u = _unit(box, lw)
        inner = _inset(box, u * 0.55)
        path = corner_path(inner)
        pts, step = along(path, u * 1.05)
        for x, y, _nx, _ny in pts:
            rr = step / 2 + lw * 0.3
            draw.ellipse((x - rr, y - rr, x + rr, y + rr), outline=0, width=max(1, round(lw)))
        draw.polygon(path, fill=255)
        if with_line:
            band(draw, inner, "square", 0, lw * 1.4, max(1, lw * 0.6))

    return fn


def _beads(draw, box, lw):
    u = _unit(box, lw)
    pts, step = ring(_inset(box, u * 0.5), u * 1.0)
    for x, y, _nx, _ny in pts:
        rr = step * 0.42
        draw.ellipse((x - rr, y - rr, x + rr, y + rr), outline=0, width=max(1, round(lw * 0.8)))


def _pearls(draw, box, lw):
    u = _unit(box, lw)
    dots(draw, corner_path(_inset(box, u * 0.35), "round", u), u * 0.3, u * 0.95)
    band(draw, _inset(box, u * 0.95), "round", u * 0.6, 0, max(1, lw * 0.6))


def _dots_two_rows(draw, box, lw):
    u = _unit(box, lw)
    r = max(1.5, u * 0.16)
    a, _ = along(corner_path(_inset(box, r + 1)), u * 0.9, even=True)
    for i, (x, y, nx, ny) in enumerate(a):
        k = 0 if i % 2 else u * 0.5
        draw.ellipse((x - nx * k - r, y - ny * k - r, x - nx * k + r, y - ny * k + r), fill=0)


def _sawtooth(draw, box, lw):
    u = _unit(box, lw)
    inner = _inset(box, u * 0.7)
    pts, step = along(corner_path(inner), u * 0.9)
    for x, y, nx, ny in pts:
        tx, ty = -ny, nx
        draw.polygon([(x - tx * step / 2, y - ty * step / 2), (x + tx * step / 2, y + ty * step / 2), (x + nx * u * 0.65, y + ny * u * 0.65)], fill=0)
    draw.polygon(corner_path(_inset(inner, max(1, lw * 0.6))), fill=255)


def _checker(draw, box, lw):
    u = max(5.0, _unit(box, lw) * 0.5)
    x0, y0, x1, y1 = box
    nx_, ny_ = max(4, round((x1 - x0) / u)), max(4, round((y1 - y0) / u))
    sx, sy = (x1 - x0) / nx_, (y1 - y0) / ny_
    for i in range(nx_):
        for j in range(ny_):
            if (i < 2 or i >= nx_ - 2 or j < 2 or j >= ny_ - 2) and (i + j) % 2 == 0:
                draw.rectangle((x0 + i * sx, y0 + j * sy, x0 + (i + 1) * sx - 1, y0 + (j + 1) * sy - 1), fill=0)


def _shapes_along(shape: str):
    def fn(draw, box, lw):
        u = _unit(box, lw)
        pts, step = ring(_inset(box, u * 0.5), u * (1.15 if shape != "chevron" else 0.9))
        w = max(1, round(lw * 0.8))
        s = step * 0.36
        for x, y, nx, ny in pts:
            tx, ty = -ny, nx
            if shape == "square":
                draw.rectangle((x - s, y - s, x + s, y + s), outline=0, width=w)
            elif shape == "diamond":
                draw.polygon([(x, y - s * 1.2), (x + s * 1.2, y), (x, y + s * 1.2), (x - s * 1.2, y)], fill=0)
            elif shape == "cross":
                draw.line((x - s, y - s, x + s, y + s), fill=0, width=w)
                draw.line((x - s, y + s, x + s, y - s), fill=0, width=w)
            elif shape == "plus":
                draw.line((x - s, y, x + s, y), fill=0, width=w)
                draw.line((x, y - s, x, y + s), fill=0, width=w)
            elif shape == "chevron":
                draw.line([(x - tx * s - nx * s, y - ty * s - ny * s), (x + tx * s * 0.2, y + ty * s * 0.2), (x - tx * s + nx * s, y - ty * s + ny * s)], fill=0, width=w, joint="curve")
            elif shape == "rope":
                draw.line((x - tx * s - nx * s, y - ty * s - ny * s, x + tx * s + nx * s, y + ty * s + ny * s), fill=0, width=max(2, round(lw * 1.4)))
            elif shape == "triangle":
                draw.polygon([(x - tx * s, y - ty * s), (x + tx * s, y + ty * s), (x + nx * s * 1.4, y + ny * s * 1.4)], fill=0)

    return fn


def _stripe_band(draw, box, lw, sides=("top", "bottom", "left", "right"), thickness=None):
    """Diagonal warning stripes in a band along the chosen sides."""
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    t = int(thickness or max(8, _unit(box, lw) * 0.9))
    w, h = x1 - x0, y1 - y0
    stripes = Image.new("L", (w, h), 255)
    sd = ImageDraw.Draw(stripes)
    for k in range(-h, w + h, t * 2):
        sd.polygon([(k, 0), (k + t, 0), (k + t - h, h), (k - h, h)], fill=0)
    mask = Image.new("L", (w, h), 0)
    md = ImageDraw.Draw(mask)
    for side in sides:
        md.rectangle({"top": (0, 0, w, t), "bottom": (0, h - t, w, h), "left": (0, 0, t, h), "right": (w - t, 0, w, h)}[side], fill=255)
    draw._image.paste(stripes, (x0, y0), mask)
    for side in sides:
        e = {"top": (x0, y0 + t, x1, y0 + t), "bottom": (x0, y1 - t, x1, y1 - t), "left": (x0 + t, y0, x0 + t, y1), "right": (x1 - t, y0, x1 - t, y1)}[side]
        draw.line(e, fill=0, width=max(1, round(lw * 0.6)))
    if len(sides) == 4:
        draw.rectangle((x0, y0, x1, y1), outline=0, width=max(1, round(lw * 0.6)))


def _film(draw, box, lw):
    x0, y0, x1, y1 = box
    t = max(10, _unit(box, lw) * 1.1)
    draw.rectangle((x0, y0, x1, y0 + t), fill=0)
    draw.rectangle((x0, y1 - t, x1, y1), fill=0)
    n = max(6, round((x1 - x0) / (t * 1.1)))
    step = (x1 - x0) / n
    for i in range(n):
        hx = x0 + i * step + step * 0.25
        for hy in (y0 + t * 0.25, y1 - t * 0.75):
            draw.rounded_rectangle((hx, hy, hx + step * 0.5, hy + t * 0.5), radius=2, fill=255)
    draw.line((x0, y0, x0, y1), fill=0, width=max(1, round(lw)))
    draw.line((x1 - 1, y0, x1 - 1, y1), fill=0, width=max(1, round(lw)))


def _stamp(draw, box, lw):
    u = _unit(box, lw)
    t = u * 0.55
    draw.rectangle(box, fill=0)
    draw.rectangle(_inset(box, t), fill=255)
    pts, step = along(corner_path(box), u * 0.8)
    for x, y, _nx, _ny in pts:
        rr = step * 0.3
        draw.ellipse((x - rr, y - rr, x + rr, y + rr), fill=255)
    band(draw, _inset(box, t + lw * 1.2), "square", 0, 0, max(1, lw * 0.5))


def _castle(draw, box, lw):
    u = _unit(box, lw) * 0.8
    pts, step = along(corner_path(_inset(box, u * 0.5)), u, even=True)
    out = []
    for i, (x, y, nx, ny) in enumerate(pts):
        tx, ty = -ny, nx
        k = u * 0.35 * (1 if i % 2 else -1)
        out += [(x - tx * step / 2 + nx * k, y - ty * step / 2 + ny * k), (x + tx * step / 2 + nx * k, y + ty * step / 2 + ny * k)]
    stroke(draw, out, max(1, lw * 0.8))


def _ruler(draw, box, lw):
    x0, y0, x1, y1 = box
    w = max(1, round(lw * 0.5))
    draw.rectangle(box, outline=0, width=w)
    for i, x in enumerate(range(int(x0), int(x1), 8)):
        t = 14 if i % 10 == 0 else 10 if i % 5 == 0 else 5
        draw.line((x, y0, x, y0 + t), fill=0, width=w)
        draw.line((x, y1 - t, x, y1), fill=0, width=w)
    for i, y in enumerate(range(int(y0), int(y1), 8)):
        t = 14 if i % 10 == 0 else 10 if i % 5 == 0 else 5
        draw.line((x0, y, x0 + t, y), fill=0, width=w)
        draw.line((x1 - t, y, x1, y), fill=0, width=w)


def _hazard(draw, box, lw):
    _stripe_band(draw, box, lw)


_add("zigzag", "Zigzag", "Patterns", "zig zag chevron teeth fun retro", _zigzag)
_add("wave", "Waves", "Patterns", "wavy water sea squiggle fun", _wave)
_add("scallop", "Scalloped edge", "Patterns", "scallop lace doily cute baking", _scallop(False))
_add("lace", "Lace", "Patterns", "scallop lace doily wedding elegant", _scallop(True))
_add("beads", "Beads", "Patterns", "circles rings bubbles chain", _beads)
_add("pearls", "Pearls", "Patterns", "dots pearls necklace elegant", _pearls)
_add("dots_two_rows", "Dots, two rows", "Patterns", "dots polka staggered", _dots_two_rows)
_add("sawtooth", "Sawtooth", "Patterns", "teeth triangles spikes sunburst", _sawtooth)
_add("checker", "Checkerboard", "Patterns", "checker checkered racing flag squares gingham", _checker)
_add("squares", "Little squares", "Patterns", "squares boxes tiles", _shapes_along("square"))
_add("diamonds", "Diamonds", "Patterns", "diamond rhombus argyle", _shapes_along("diamond"))
_add("crosses", "Crosses", "Patterns", "x cross stitch kisses", _shapes_along("cross"))
_add("plus_signs", "Plus signs", "Patterns", "plus medical swiss first aid", _shapes_along("plus"))
_add("chevrons", "Chevrons", "Patterns", "arrows chevron direction", _shapes_along("chevron"))
_add("rope", "Rope", "Patterns", "rope nautical twist slanted", _shapes_along("rope"))
_add("triangles", "Triangles", "Patterns", "triangle bunting teeth", _shapes_along("triangle"))
_add("hazard", "Hazard stripes", "Patterns", "warning caution danger stripes tape construction", _hazard)
_add("film", "Film strip", "Patterns", "movie cinema film photo video", _film)
_add("stamp", "Postage stamp", "Patterns", "stamp perforated mail post", _stamp)
_add("castle", "Castle wall", "Patterns", "battlement greek key square wave crenel", _castle)
_add("ruler", "Ruler", "Patterns", "ruler measure ticks scale technical", _ruler)

# ------------------------------------------------------------------ motifs (little pictures all the way round)


def _motif(icon: str, with_line: bool = False):
    def fn(draw, box, lw):
        u = _unit(box, lw) * 1.15
        size = max(10, int(u))
        glyph = icons.render(icon, size)
        pts, _ = ring(_inset(box, size / 2), size * 1.25)
        for x, y, _nx, _ny in pts:
            px, py = int(round(x - size / 2)), int(round(y - size / 2))
            region = draw._image.crop((px, py, px + size, py + size))
            from PIL import ImageChops

            draw._image.paste(ImageChops.darker(region, glyph), (px, py))
        if with_line:
            band(draw, _inset(box, size * 1.2), "round", 10, 0, max(1, lw * 0.6))

    return fn


for mid, mname, icon, mtags in (
    ("hearts", "Hearts", "favorite", "heart love valentine wedding"),
    ("stars", "Stars", "star", "star night reward kids"),
    ("flowers", "Flowers", "local_florist", "flower floral spring garden"),
    ("paws", "Paw prints", "pets", "paw pet dog cat animal"),
    ("snowflakes", "Snowflakes", "ac_unit", "snow winter christmas frozen freezer"),
    ("music_notes", "Music notes", "music_note", "music note song"),
    ("leaves", "Leaves", "eco", "leaf nature eco green plant organic"),
    ("lightning", "Lightning bolts", "bolt", "bolt electric power energy"),
    ("smileys", "Smiley faces", "mood", "smile happy face kids fun"),
    ("suns", "Suns", "wb_sunny", "sun summer bright weather"),
    ("drops", "Water drops", "water_drop", "water drop rain liquid"),
    ("bugs", "Bugs", "bug_report", "bug insect ladybird garden kids"),
    ("cakes", "Cakes", "cake", "cake birthday party baking"),
    ("gifts", "Gifts", "redeem", "gift present christmas birthday"),
    ("anchors", "Anchors", "anchor", "anchor nautical sea boat"),
    ("stars_framed", "Stars and line", "grade", "star frame award certificate"),
):
    _add(mid, mname, "Motifs", mtags + " border pattern", _motif(icon, with_line=(mid == "stars_framed")))

# ------------------------------------------------------------------ corners and bars


def _corner_marks(kind: str):
    def fn(draw, box, lw):
        x0, y0, x1, y1 = box
        L = max(14.0, min(x1 - x0, y1 - y0) * 0.2)
        w = max(1, round(lw * (2 if kind == "brackets_bold" else 1)))
        for cx, cy, sx, sy in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x1, y1, -1, -1), (x0, y1, 1, -1)):
            if kind in ("brackets", "brackets_bold"):
                o = w / 2
                draw.line([(cx + sx * L, cy + sy * o), (cx + sx * o, cy + sy * o), (cx + sx * o, cy + sy * L)], fill=0, width=w, joint="curve")
            elif kind == "dots":
                r = L * 0.22
                draw.ellipse((cx + sx * r * 1.2 - r, cy + sy * r * 1.2 - r, cx + sx * r * 1.2 + r, cy + sy * r * 1.2 + r), fill=0)
            elif kind == "squares":
                s = L * 0.4
                draw.rectangle((min(cx, cx + sx * s), min(cy, cy + sy * s), max(cx, cx + sx * s), max(cy, cy + sy * s)), fill=0)
            elif kind == "triangles":
                draw.polygon([(cx, cy), (cx + sx * L, cy), (cx, cy + sy * L)], fill=0)
            elif kind == "crop":
                g = L * 0.3
                draw.line((cx + sx * g, cy + sy * L, cx + sx * g, cy), fill=0, width=w)
                draw.line((cx, cy + sy * g, cx + sx * L, cy + sy * g), fill=0, width=w)
            elif kind in ("arcs", "double_arcs"):
                for rr in ((L, L * 0.6) if kind == "double_arcs" else (L,)):
                    draw.arc((cx - rr, cy - rr, cx + rr, cy + rr), 0, 360, fill=0, width=w)
        if kind in ("arcs", "double_arcs"):  # keep only the quarter that lies inside the frame
            pass

    return fn


def _bars(kind: str):
    def fn(draw, box, lw):
        x0, y0, x1, y1 = box
        w = max(1, round(lw))
        if kind == "top_bottom":
            draw.rectangle((x0, y0, x1, y0 + w - 1), fill=0)
            draw.rectangle((x0, y1 - w + 1, x1, y1), fill=0)
        elif kind == "top_bottom_bold":
            draw.rectangle((x0, y0, x1, y0 + w * 3), fill=0)
            draw.rectangle((x0, y1 - w * 3, x1, y1), fill=0)
        elif kind == "top_bottom_double":
            for y in (y0, y0 + w * 2.4, y1 - w * 3.4, y1 - w):
                draw.rectangle((x0, y, x1, y + w - 1), fill=0)
        elif kind == "top_bottom_dashed":
            for y in (y0 + w / 2, y1 - w / 2):
                x = x0
                while x < x1:
                    draw.line((x, y, min(x + 5 * w, x1), y), fill=0, width=w)
                    x += 8 * w
        elif kind == "left_bar":
            draw.rectangle((x0, y0, x0 + w * 4, y1), fill=0)
        elif kind == "side_bars":
            draw.rectangle((x0, y0, x0 + w * 3, y1), fill=0)
            draw.rectangle((x1 - w * 3, y0, x1, y1), fill=0)
        elif kind == "underline":
            draw.rectangle((x0, y1 - w * 2, x1, y1), fill=0)
        elif kind == "underline_double":
            draw.rectangle((x0, y1 - w * 4.2, x1, y1 - w * 2.4), fill=0)
            draw.rectangle((x0, y1 - w * 0.8, x1, y1), fill=0)
        elif kind == "square_brackets":
            t = (x1 - x0) * 0.07
            for xa, xb in ((x0, x0 + t), (x1, x1 - t)):
                draw.line([(xb, y0 + w), (xa + (w if xa == x0 else -w), y0 + w), (xa + (w if xa == x0 else -w), y1 - w), (xb, y1 - w)], fill=0, width=w * 2, joint="curve")
        elif kind == "hazard_top_bottom":
            _stripe_band(draw, box, lw, ("top", "bottom"))
        elif kind == "hazard_left":
            _stripe_band(draw, box, lw, ("left",), thickness=max(14, (x1 - x0) * 0.08))
        elif kind == "zigzag_top_bottom":
            u = _unit(box, lw)
            n = max(6, round((x1 - x0) / u)) // 2 * 2
            step = (x1 - x0) / n
            for base, sign in ((y0 + u * 0.5, 1), (y1 - u * 0.5, -1)):
                draw.line([(x0 + i * step, base + (u * 0.4 if i % 2 else -u * 0.4) * sign) for i in range(n + 1)], fill=0, width=w, joint="curve")
        elif kind == "dots_top_bottom":
            u = _unit(box, lw)
            n = max(6, round((x1 - x0) / u))
            r = u * 0.22
            for i in range(n + 1):
                x = x0 + r + i * ((x1 - x0 - 2 * r) / n)
                for y in (y0 + r, y1 - r):
                    draw.ellipse((x - r, y - r, x + r, y + r), fill=0)

    return fn


def _arc_corners(double: bool):
    def fn(draw, box, lw):
        x0, y0, x1, y1 = (int(round(v)) for v in box)
        L = int(max(16, min(x1 - x0, y1 - y0) * 0.24))
        w = max(1, round(lw))
        tile = Image.new("L", (x1 - x0 + 1, y1 - y0 + 1), 255)
        td = ImageDraw.Draw(tile)
        for cx, cy in ((0, 0), (tile.width - 1, 0), (tile.width - 1, tile.height - 1), (0, tile.height - 1)):
            for rr in ((L, int(L * 0.62)) if double else (L,)):
                td.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), outline=0, width=w)
        draw._image.paste(tile, (x0, y0))

    return fn


def _frame_plus(kind: str):
    def fn(draw, box, lw):
        x0, y0, x1, y1 = box
        s = max(6.0, min(x1 - x0, y1 - y0) * 0.055)
        band(draw, _inset(box, s * 0.6), "square", 0, 0, max(1, lw * 0.8))
        for cx, cy in ((x0 + s * 0.6, y0 + s * 0.6), (x1 - s * 0.6, y0 + s * 0.6), (x1 - s * 0.6, y1 - s * 0.6), (x0 + s * 0.6, y1 - s * 0.6)):
            if kind == "dots":
                draw.ellipse((cx - s, cy - s, cx + s, cy + s), fill=0)
            elif kind == "squares":
                draw.rectangle((cx - s, cy - s, cx + s, cy + s), fill=0)
            elif kind == "rings":
                draw.ellipse((cx - s, cy - s, cx + s, cy + s), fill=255, outline=0, width=max(1, round(lw * 0.8)))
            elif kind == "diamonds":
                draw.polygon([(cx, cy - s * 1.3), (cx + s * 1.3, cy), (cx, cy + s * 1.3), (cx - s * 1.3, cy)], fill=0)

    return fn


_add("corner_brackets", "Corner brackets", "Corners & bars", "corners brackets viewfinder minimal modern", _corner_marks("brackets"))
_add("corner_brackets_bold", "Corner brackets, bold", "Corners & bars", "corners brackets viewfinder bold", _corner_marks("brackets_bold"))
_add("corner_dots", "Corner dots", "Corners & bars", "corners dots minimal rivets", _corner_marks("dots"))
_add("corner_squares", "Corner squares", "Corners & bars", "corners squares blocks", _corner_marks("squares"))
_add("corner_triangles", "Photo corners", "Corners & bars", "corners triangles photo album scrapbook", _corner_marks("triangles"))
_add("crop_marks", "Crop marks", "Corners & bars", "crop marks print registration technical", _corner_marks("crop"))
_add("corner_arcs", "Corner arcs", "Corners & bars", "corners arcs quarter circle art deco", _arc_corners(False))
_add("corner_double_arcs", "Corner arcs, double", "Corners & bars", "corners arcs fan art deco vintage", _arc_corners(True))
_add("frame_corner_dots", "Frame with corner dots", "Corners & bars", "frame rivets studs plate", _frame_plus("dots"))
_add("frame_corner_squares", "Frame with corner blocks", "Corners & bars", "frame blocks picture", _frame_plus("squares"))
_add("frame_corner_rings", "Frame with corner rings", "Corners & bars", "frame rings eyelets screws plate", _frame_plus("rings"))
_add("frame_corner_diamonds", "Frame with corner diamonds", "Corners & bars", "frame diamonds vintage", _frame_plus("diamonds"))
_add("top_bottom", "Lines above and below", "Corners & bars", "top bottom rules horizontal minimal", _bars("top_bottom"))
_add("top_bottom_bold", "Bars above and below", "Corners & bars", "top bottom bars thick horizontal", _bars("top_bottom_bold"))
_add("top_bottom_double", "Double lines above and below", "Corners & bars", "top bottom double rules menu", _bars("top_bottom_double"))
_add("top_bottom_dashed", "Dashed above and below", "Corners & bars", "top bottom dashed coupon", _bars("top_bottom_dashed"))
_add("zigzag_top_bottom", "Zigzag above and below", "Corners & bars", "zigzag top bottom fun", _bars("zigzag_top_bottom"))
_add("dots_top_bottom", "Dots above and below", "Corners & bars", "dots top bottom", _bars("dots_top_bottom"))
_add("hazard_top_bottom", "Hazard tape above and below", "Corners & bars", "warning caution stripes tape", _bars("hazard_top_bottom"))
_add("hazard_left", "Hazard stripe at the left", "Corners & bars", "warning caution stripes side", _bars("hazard_left"))
_add("left_bar", "Bar at the left", "Corners & bars", "accent side bar modern", _bars("left_bar"))
_add("side_bars", "Bars left and right", "Corners & bars", "side bars vertical", _bars("side_bars"))
_add("underline", "Underline", "Corners & bars", "underline bottom rule minimal", _bars("underline"))
_add("underline_double", "Double underline", "Corners & bars", "underline bottom double total", _bars("underline_double"))
_add("square_brackets", "Square brackets", "Corners & bars", "brackets sides code", _bars("square_brackets"))

# ------------------------------------------------------------------ shapes


def _poly_arc(pts_before, pts_after):
    return pts_before + pts_after


def _ellipse_pts(box, n=96, mod=None):
    x0, y0, x1, y1 = box
    cx, cy, a, b = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
    out = []
    for i in range(n):
        t = 2 * math.pi * i / n - math.pi / 2
        k = mod(t) if mod else 1.0
        out.append((cx + a * k * math.cos(t), cy + b * k * math.sin(t)))
    return out


def _quad(p0, c, p1, n=14):
    return [((1 - t) ** 2 * p0[0] + 2 * t * (1 - t) * c[0] + t * t * p1[0], (1 - t) ** 2 * p0[1] + 2 * t * (1 - t) * c[1] + t * t * p1[1]) for t in (i / n for i in range(n + 1))]


def _sh_heart(box):
    x0, y0, x1, y1 = box
    raw = [(16 * math.sin(t) ** 3, -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))) for t in (2 * math.pi * i / 90 for i in range(90))]
    xs, ys = [p[0] for p in raw], [p[1] for p in raw]
    return [(x0 + (x - min(xs)) / (max(xs) - min(xs)) * (x1 - x0), y0 + (y - min(ys)) / (max(ys) - min(ys)) * (y1 - y0)) for x, y in raw]


def _sh_squircle(box):
    x0, y0, x1, y1 = box
    cx, cy, a, b = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
    f = lambda v: math.copysign(abs(v) ** 0.5, v)
    return [(cx + a * f(math.cos(t)), cy + b * f(math.sin(t))) for t in (2 * math.pi * i / 96 - math.pi / 2 for i in range(96))]


def _shape_points(kind: str, box: Box) -> list[tuple[float, float]]:
    """Closed outline of a named shape filling the box, clockwise."""
    x0, y0, x1, y1 = box
    W, H = x1 - x0, y1 - y0
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    d = min(H * 0.32, W * 0.22)
    if kind == "rectangle":
        return corner_path(box)
    if kind == "rounded":
        return corner_path(box, "round", min(W, H) * 0.12)
    if kind == "soft":
        return corner_path(box, "round", min(W, H) * 0.26)
    if kind == "cut":
        return corner_path(box, "chamfer", min(W, H) * 0.13)
    if kind == "notched":
        return corner_path(box, "notch", min(W, H) * 0.13)
    if kind == "oval":
        return _ellipse_pts(box)
    if kind == "circle":
        r = min(W, H) / 2
        return _ellipse_pts((cx - r, cy - r, cx + r, cy + r))
    if kind == "pill":
        return corner_path(box, "round", min(W, H) / 2)
    if kind == "squircle":
        return _sh_squircle(box)
    if kind == "hexagon":
        return [(x0, cy), (x0 + d, y0), (x1 - d, y0), (x1, cy), (x1 - d, y1), (x0 + d, y1)][1:] + [(x0, cy)]
    if kind == "octagon":
        return corner_path(box, "chamfer", min(W, H) * 0.29)
    if kind == "diamond":
        return [(cx, y0), (x1, cy), (cx, y1), (x0, cy)]
    if kind == "ticket":
        n = H * 0.16
        return [(x0, y0), (x1, y0)] + _arc(x1, cy, n, 270, 90) + [(x1, y1), (x0, y1)] + _arc(x0, cy, n, 90, -90)
    if kind == "plaque":
        return corner_path(box, "notch", min(W, H) * 0.2)
    if kind == "stepped":
        return corner_path(box, "step", min(W, H) * 0.15)
    if kind == "tag_left":
        return [(x0 + d, y0), (x1, y0), (x1, y1), (x0 + d, y1), (x0, cy)]
    if kind == "tag_right":
        return [(x0, y0), (x1 - d, y0), (x1, cy), (x1 - d, y1), (x0, y1)]
    if kind == "luggage_tag":
        c = d * 0.6
        return [(x0 + c, y0), (x1, y0), (x1, y1), (x0 + c, y1), (x0, y1 - c), (x0, y0 + c)]
    if kind == "banner":
        return [(x0, y0), (x1, y0), (x1 - d * 0.6, cy), (x1, y1), (x0, y1), (x0 + d * 0.6, cy)]
    if kind == "bookmark":
        return [(x0, y0), (x1, y0), (x1 - d * 0.7, cy), (x1, y1), (x0, y1)]
    if kind == "pennant":
        return [(x0, y0), (x1, y0 + H * 0.3), (x1, y1 - H * 0.3), (x0, y1)]
    if kind == "arrow_right":
        return [(x0, y0), (x1 - d, y0), (x1, cy), (x1 - d, y1), (x0, y1)]
    if kind == "arrow_left":
        return [(x0 + d, y0), (x1, y0), (x1, y1), (x0 + d, y1), (x0, cy)]
    if kind == "double_arrow":
        s = H * 0.17
        return [(x0 + d, y0), (x0 + d, y0 + s), (x1 - d, y0 + s), (x1 - d, y0), (x1, cy), (x1 - d, y1), (x1 - d, y1 - s), (x0 + d, y1 - s), (x0 + d, y1), (x0, cy)]
    if kind == "chevron":
        return [(x0, y0), (x1 - d, y0), (x1, cy), (x1 - d, y1), (x0, y1), (x0 + d, cy)]
    if kind == "speech":
        t = H * 0.2
        r = min(H * 0.2, W * 0.1)
        by = y1 - t
        return (_arc(x1 - r, y0 + r, r, -90, 0) + _arc(x1 - r, by - r, r, 0, 90) + [(x0 + W * 0.36, by), (x0 + W * 0.2, y1), (x0 + W * 0.22, by)]
                + _arc(x0 + r, by - r, r, 90, 180) + _arc(x0 + r, y0 + r, r, 180, 270))
    if kind == "cloud":
        return _ellipse_pts(box, 180, lambda t: 0.9 + 0.1 * abs(math.sin(5.5 * (t + math.pi / 2))))
    if kind == "seal":
        return _ellipse_pts(box, 240, lambda t: 0.95 + 0.05 * math.cos(20 * t))
    if kind == "starburst":
        n = 28
        return [(cx + W / 2 * (1.0 if i % 2 == 0 else 0.86) * math.cos(math.pi * i / n), cy + H / 2 * (1.0 if i % 2 == 0 else 0.86) * math.sin(math.pi * i / n)) for i in range(n * 2)]
    if kind == "folder":
        t = H * 0.16
        return [(x0, y0), (x0 + W * 0.36, y0), (x0 + W * 0.36 + t, y0 + t), (x1, y0 + t), (x1, y1), (x0, y1)]
    if kind == "tab_top":
        t = H * 0.16
        return [(x0, y0 + t), (x0 + W * 0.28, y0 + t), (x0 + W * 0.28 + t * 0.7, y0), (x1 - W * 0.28 - t * 0.7, y0), (x1 - W * 0.28, y0 + t), (x1, y0 + t), (x1, y1), (x0, y1)]
    if kind == "shield":
        return [(x0, y0), (x1, y0), (x1, y0 + H * 0.42)] + _quad((x1, y0 + H * 0.42), (x1, y1 - H * 0.08), (cx, y1))[1:] + _quad((cx, y1), (x0, y1 - H * 0.08), (x0, y0 + H * 0.42))[1:]
    if kind == "arch":
        r = min(W / 2, H * 0.55)
        return _arc(x1 - r, y0 + r, r, -90, 0) + [(x1, y1), (x0, y1)] + _arc(x0 + r, y0 + r, r, 180, 270)
    if kind == "house":
        return [(cx, y0), (x1, y0 + H * 0.3), (x1, y1), (x0, y1), (x0, y0 + H * 0.3)]
    if kind == "heart":
        return _sh_heart(box)
    if kind == "leaf":
        r = min(W, H) * 0.5
        return [(x0 + r, y0)] + [(x1, y0), (x1, y1 - r)] + _arc(x1 - r, y1 - r, r, 0, 90)[1:] + [(x0, y1)] + _arc(x0 + r, y0 + r, r, 180, 270)
    if kind == "trapezoid":
        return [(x0 + d * 0.6, y0), (x1 - d * 0.6, y0), (x1, y1), (x0, y1)]
    if kind == "parallelogram":
        return [(x0 + d * 0.6, y0), (x1, y0), (x1 - d * 0.6, y1), (x0, y1)]
    raise ValueError(f"unknown shape {kind!r}")


def _fill_mask(size, pts, erode: float = 0.0) -> Image.Image:
    """White where the shape is, shrunk inwards by `erode` pixels (works for any outline)."""
    mask = Image.new("L", size, 0)
    d = ImageDraw.Draw(mask)
    d.polygon(pts, fill=255)
    if erode > 0.5:
        d.line(list(pts) + [pts[0], pts[1]], fill=0, width=max(1, round(erode * 2)), joint="curve")
        r = erode
        for x, y in pts:
            d.ellipse((x - r, y - r, x + r, y + r), fill=0)
    return mask


def shape_band(tile: Image.Image, pts, offset: float, width: float, gate: Image.Image | None = None):
    """A line of the given width following the inside of any closed outline."""
    outer = _fill_mask(tile.size, pts, offset)
    inner = _fill_mask(tile.size, pts, offset + max(1.0, width))
    from PIL import ImageChops

    ring_mask = ImageChops.subtract(outer, inner)
    if gate is not None:
        ring_mask = ImageChops.multiply(ring_mask, gate)
    tile.paste(0, (0, 0), ring_mask)


_SHAPE_EXTRAS = {"tag_left": (0.0, 0.5, 1), "tag_right": (1.0, 0.5, -1), "luggage_tag": (0.0, 0.5, 1)}


def _shape_border(kind: str, style: str):
    def fn(draw, box, lw):
        tile = draw._image
        x0, y0, x1, y1 = box
        H, W = y1 - y0, x1 - x0
        shadow = max(3.0, lw * 2.4) if style == "shadow" else 0
        pts = _shape_points(kind, (x0, y0, x1 - shadow, y1 - shadow))
        if style == "line":
            shape_band(tile, pts, 0, lw)
        elif style == "bold":
            shape_band(tile, pts, 0, lw * 2)
        elif style == "heavy":
            shape_band(tile, pts, 0, lw * 3.4)
        elif style == "double":
            shape_band(tile, pts, 0, lw)
            shape_band(tile, pts, lw * 2.4, max(1, lw * 0.7))
        elif style == "triple":
            for k in range(3):
                shape_band(tile, pts, lw * 2 * k, max(1, lw * 0.8))
        elif style == "thick_thin":
            shape_band(tile, pts, 0, lw * 2.4)
            shape_band(tile, pts, lw * 3.6, max(1, lw * 0.7))
        elif style == "thin_thick":
            shape_band(tile, pts, 0, max(1, lw * 0.7))
            shape_band(tile, pts, lw * 2, lw * 2.4)
        elif style in ("dashed", "stitched"):
            gate = Image.new("L", tile.size, 0)
            gd = ImageDraw.Draw(gate)
            _c, _s, total = _lengths(pts)
            n = max(6, round(total / (8 * lw)))
            unit = total / n
            for k in range(n):
                piece = subpath(pts, k * unit, k * unit + unit * 0.6)
                if len(piece) >= 2:
                    gd.line(piece, fill=255, width=round(lw * 14))
            if style == "stitched":
                shape_band(tile, pts, 0, lw)
                shape_band(tile, pts, lw * 3, max(1, lw * 0.8), gate)
            else:
                shape_band(tile, pts, 0, lw, gate)
        elif style == "dotted":
            r = max(1.3, lw * 0.8)
            dots(draw, _shape_points(kind, _inset(box, r)), r, 3.4 * lw)
        elif style == "beads":
            u = _unit(box, lw) * 0.8
            path = _shape_points(kind, _inset(box, u * 0.42))
            pos, step = along(path, u)
            for x, y, _nx, _ny in pos:
                rr = step * 0.42
                draw.ellipse((x - rr, y - rr, x + rr, y + rr), outline=0, width=max(1, round(lw * 0.8)))
        elif style == "shadow":
            draw.polygon([(x + shadow, y + shadow) for x, y in pts], fill=0)
            draw.polygon(pts, fill=255)
            shape_band(tile, pts, 0, lw)
        extra = _SHAPE_EXTRAS.get(kind)
        if extra and style not in ("beads",):
            d = min(H * 0.32, W * 0.22)
            hx = x0 + d * 0.95 if extra[2] > 0 else x1 - shadow - d * 0.95
            hr = max(4, H * 0.07)
            draw.ellipse((hx - hr, (y0 + y1 - shadow) / 2 - hr, hx + hr, (y0 + y1 - shadow) / 2 + hr), outline=0, width=max(1, round(lw)))

    return fn


SHAPES = [  # id, name, tags
    ("oval", "Oval", "ellipse round egg"), ("circle", "Circle", "round dot sticker"), ("pill", "Pill", "capsule stadium rounded"),
    ("squircle", "Squircle", "soft square app rounded superellipse"), ("hexagon", "Hexagon", "hex six sides honey"),
    ("octagon", "Octagon", "stop sign eight sides"), ("diamond", "Diamond", "rhombus kite warning sign"),
    ("ticket", "Ticket", "admit coupon notch"), ("plaque", "Plaque", "vintage scooped corners certificate"),
    ("stepped", "Stepped corners", "art deco retro step"), ("tag_left", "Tag, pointing left", "price luggage gift hole"),
    ("tag_right", "Tag, pointing right", "price luggage gift hole"), ("luggage_tag", "Luggage tag", "tag cut corners hole travel"),
    ("banner", "Ribbon banner", "ribbon flag swallowtail"), ("bookmark", "Bookmark", "ribbon flag notch"),
    ("pennant", "Pennant", "flag taper sport"), ("arrow_right", "Arrow sign, right", "direction this way pointer"),
    ("arrow_left", "Arrow sign, left", "direction this way pointer"), ("double_arrow", "Double arrow", "both ways direction"),
    ("chevron", "Chevron", "arrow step process next"), ("speech", "Speech bubble", "talk comic note say"),
    ("cloud", "Cloud", "thought bubble fluffy dream"), ("seal", "Seal", "scalloped badge award stamp rosette"),
    ("starburst", "Starburst", "burst sale new offer price"), ("folder", "Folder tab", "file office tab"),
    ("tab_top", "Top tab", "tab index divider"), ("shield", "Shield", "badge crest security"),
    ("arch", "Arch", "window door rounded top tombstone"), ("house", "House", "home roof pointed"),
    ("heart", "Heart", "love valentine wedding"), ("leaf", "Leaf", "organic rounded two corners"),
    ("trapezoid", "Trapezoid", "taper slant"), ("parallelogram", "Parallelogram", "slant italic lean"),
]
SHAPE_STYLES = [
    ("line", "", "single plain"), ("bold", "bold", "thick strong"), ("heavy", "heavy", "very thick chunky"),
    ("double", "double", "two lines"), ("triple", "triple", "three lines"), ("thick_thin", "thick-thin", "double elegant"),
    ("thin_thick", "thin-thick", "double elegant"), ("dashed", "dashed", "dash broken coupon cut"), ("dotted", "dotted", "dots"),
    ("stitched", "stitched", "stitch sewing patch dashed"), ("shadow", "with shadow", "shadow 3d drop pop sticker"), ("beads", "beads", "circles rings chain"),
]
_SKIP = {("starburst", "beads"), ("seal", "beads"), ("cloud", "beads"), ("starburst", "dotted"), ("seal", "stitched"), ("starburst", "stitched"), ("double_arrow", "dotted"), ("double_arrow", "beads")}
for _sid, _sname, _stags in SHAPES:
    for _yid, _yname, _ytags in SHAPE_STYLES:
        if (_sid, _yid) in _SKIP:
            continue
        _add(_sid if _yid == "line" else f"{_sid}_{_yid}", _sname + (f", {_yname}" if _yname else ""), "Shapes",
             f"{_stags} {_ytags} shape", _shape_border(_sid, _yid), _sname)

# ------------------------------------------------------------------ layouts (frames that divide the label)
# A layout is a list of parts in fractions of the frame: bands are filled black, lines divide.
#   ("band", x0, y0, x1, y1)   ("h", y, x0, x1[, "dash"])   ("v", x, y0, y1[, "dash"])
#   ("hole", cx, cy, r)  white disc, r in fractions of the height   ("ring", cx, cy, r)  outlined circle
#   ("box", x, y, s)  small outlined square, s in fractions of the height   ("tri", (x, y), (x, y), (x, y))


def _layout(parts, frame: str):
    def fn(draw, box, lw):
        from PIL import ImageChops

        tile = draw._image
        x0, y0, x1, y1 = box
        W, H = x1 - x0, y1 - y0
        w = max(1, round(lw))
        X = lambda f: x0 + W * f
        Y = lambda f: y0 + H * f
        r = min(W, H) * 0.1 if frame == "rounded" else 0
        outline = corner_path(box, "round", r) if r else corner_path(box)
        layer = Image.new("L", tile.size, 0)  # white = ink
        ld = ImageDraw.Draw(layer)
        for p in parts:
            if p[0] == "band":
                ld.rectangle((X(p[1]), Y(p[2]), X(p[3]), Y(p[4])), fill=255)
            elif p[0] == "tri":
                ld.polygon([(X(a), Y(b)) for a, b in p[1:]], fill=255)
        for p in parts:
            if p[0] == "hole":
                rr = H * p[3]
                ld.ellipse((X(p[1]) - rr, Y(p[2]) - rr, X(p[1]) + rr, Y(p[2]) + rr), fill=0)
        tile.paste(0, (0, 0), ImageChops.multiply(layer, _fill_mask(tile.size, outline)))
        for p in parts:
            dash = len(p) > 4 and p[4] == "dash"
            if p[0] in ("h", "v"):
                a = (X(p[2]), Y(p[1])) if p[0] == "h" else (X(p[1]), Y(p[2]))
                b = (X(p[3]), Y(p[1])) if p[0] == "h" else (X(p[1]), Y(p[3]))
                if not dash:
                    draw.line([a, b], fill=0, width=w)
                else:
                    length = math.dist(a, b)
                    n = max(3, round(length / (7 * w)))
                    for k in range(n):
                        t0, t1 = k / n, (k + 0.6) / n
                        draw.line([(a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0), (a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1)], fill=0, width=w)
            elif p[0] == "ring":
                rr = H * p[3]
                draw.ellipse((X(p[1]) - rr, Y(p[2]) - rr, X(p[1]) + rr, Y(p[2]) + rr), outline=0, width=w)
            elif p[0] == "box":
                s = H * p[3]
                draw.rectangle((X(p[1]), Y(p[2]), X(p[1]) + s, Y(p[2]) + s), outline=0, width=w)
        if frame != "open":
            shape_band(tile, outline, 0, w)

    return fn


def _rows(n, x0=0.0, x1=1.0, y0=0.0, y1=1.0):
    return [("h", y0 + (y1 - y0) * k / n, x0, x1) for k in range(1, n)]


def _cols(n, x0=0.0, x1=1.0, y0=0.0, y1=1.0):
    return [("v", x0 + (x1 - x0) * k / n, y0, y1) for k in range(1, n)]


def _ruled(n, y0=0.0, x0=0.08, x1=0.92):
    return [("h", y0 + (1 - y0) * (k + 0.8) / (n + 0.3), x0, x1) for k in range(n)]


def _checks(n, y0=0.0):
    out = []
    for k in range(n):
        mid = y0 + (1 - y0) * (k + 0.5) / n
        s = min(0.16, (1 - y0) / n * 0.55)
        out += [("box", 0.06, mid - s / 2, s), ("h", mid + s / 2, 0.06 + s * 1.2, 0.94)]
    return out


HB, HL = ("band", 0, 0, 1, 0.27), ("h", 0.3, 0, 1)
LAYOUTS = [  # id, name, group, tags, parts, frames ("rounded", "square", "open")
    ("header_band", "Black header", "Bands", "header title top filled name badge", [HB], "rso"),
    ("header_band_slim", "Black header, slim", "Bands", "header title top filled thin", [("band", 0, 0, 1, 0.17)], "rso"),
    ("header_band_tall", "Black header, tall", "Bands", "header title top filled big", [("band", 0, 0, 1, 0.42)], "rso"),
    ("footer_band", "Black footer", "Bands", "footer bottom filled", [("band", 0, 0.76, 1, 1)], "rso"),
    ("footer_band_slim", "Black footer, slim", "Bands", "footer bottom filled thin", [("band", 0, 0.84, 1, 1)], "rso"),
    ("header_footer_bands", "Black header and footer", "Bands", "top bottom filled bold", [("band", 0, 0, 1, 0.2), ("band", 0, 0.8, 1, 1)], "rso"),
    ("header_band_footer_line", "Black header, footer line", "Bands", "header filled footer divider", [HB, ("h", 0.78, 0, 1)], "rs"),
    ("header_band_footer_slim", "Black header, slim footer", "Bands", "header footer filled", [HB, ("band", 0, 0.88, 1, 1)], "rso"),
    ("middle_band", "Black band across the middle", "Bands", "centre stripe filled", [("band", 0, 0.34, 1, 0.66)], "rso"),
    ("left_panel", "Black side panel", "Side panels", "side left filled icon", [("band", 0, 0, 0.2, 1)], "rso"),
    ("left_panel_wide", "Black side panel, wide", "Side panels", "side left filled third", [("band", 0, 0, 0.34, 1)], "rso"),
    ("right_panel", "Black panel at the right", "Side panels", "side right filled", [("band", 0.8, 0, 1, 1)], "rso"),
    ("right_panel_wide", "Black panel at the right, wide", "Side panels", "side right filled third", [("band", 0.66, 0, 1, 1)], "rso"),
    ("both_panels", "Black panels both sides", "Side panels", "left right filled", [("band", 0, 0, 0.13, 1), ("band", 0.87, 0, 1, 1)], "rso"),
    ("half_black_left", "Half black, left", "Side panels", "half split filled two tone", [("band", 0, 0, 0.5, 1)], "rs"),
    ("half_black_top", "Half black, top", "Side panels", "half split filled two tone", [("band", 0, 0, 1, 0.5)], "rs"),
    ("left_panel_circle", "Side panel with circle", "Side panels", "number circle icon hole badge", [("band", 0, 0, 0.3, 1), ("hole", 0.15, 0.5, 0.2)], "rs"),
    ("left_panel_two_rows", "Side panel, two rows", "Side panels", "left filled rows", [("band", 0, 0, 0.2, 1)] + _rows(2, 0.2), "rs"),
    ("left_panel_three_rows", "Side panel, three rows", "Side panels", "left filled rows", [("band", 0, 0, 0.2, 1)] + _rows(3, 0.2), "rs"),
    ("left_panel_header_line", "Side panel with title line", "Side panels", "left filled header", [("band", 0, 0, 0.2, 1), ("h", 0.32, 0.2, 1)], "rs"),
    ("right_panel_two_rows", "Right panel, two rows", "Side panels", "right filled rows", [("band", 0.8, 0, 1, 1)] + _rows(2, 0, 0.8), "rs"),
    ("header_left_panels", "Black header and side", "Side panels", "corner L header left filled", [("band", 0, 0, 1, 0.24), ("band", 0, 0, 0.18, 1)], "rs"),
    ("left_stripe", "Stripe at the left", "Stripes", "accent side thin", [("band", 0.03, 0, 0.07, 1)], "rso"),
    ("double_left_stripe", "Two stripes at the left", "Stripes", "accent side racing", [("band", 0.03, 0, 0.06, 1), ("band", 0.08, 0, 0.1, 1)], "rso"),
    ("top_stripe", "Stripe at the top", "Stripes", "accent top thin", [("band", 0, 0.05, 1, 0.12)], "rso"),
    ("bottom_stripe", "Stripe at the bottom", "Stripes", "accent bottom thin", [("band", 0, 0.88, 1, 0.95)], "rso"),
    ("top_bottom_stripes", "Stripes top and bottom", "Stripes", "accent bands", [("band", 0, 0.05, 1, 0.12), ("band", 0, 0.88, 1, 0.95)], "rso"),
    ("racing_stripes", "Racing stripes", "Stripes", "two stripes across sport", [("band", 0, 0.08, 1, 0.13), ("band", 0, 0.16, 1, 0.19)], "rso"),
    ("corner_ribbon_left", "Corner ribbon, left", "Corners", "corner triangle new sash", [("tri", (0, 0), (0.24, 0), (0, 0.4))], "rs"),
    ("corner_ribbon_right", "Corner ribbon, right", "Corners", "corner triangle new sash", [("tri", (1, 0), (0.76, 0), (1, 0.4))], "rs"),
    ("corner_ribbons", "Corner ribbons, opposite", "Corners", "corner triangles", [("tri", (0, 0), (0.2, 0), (0, 0.33)), ("tri", (1, 1), (0.8, 1), (1, 0.67))], "rs"),
    ("corner_block", "Corner block", "Corners", "corner square number filled", [("band", 0, 0, 0.2, 0.33)], "rs"),
    ("corner_box", "Corner box, top right", "Corners", "corner quantity number box", [("h", 0.33, 0.78, 1), ("v", 0.78, 0, 0.33)], "rs"),
    ("corner_box_left", "Corner box, top left", "Corners", "corner quantity number box", [("h", 0.33, 0, 0.22), ("v", 0.22, 0, 0.33)], "rs"),
    ("corner_box_bottom", "Corner box, bottom right", "Corners", "corner quantity price box", [("h", 0.67, 0.74, 1), ("v", 0.74, 0.67, 1)], "rs"),
    ("header_tab", "Title tab", "Corners", "tab title corner label", [("h", 0.26, 0, 0.42), ("v", 0.42, 0, 0.26)], "rs"),
    ("header_tab_black", "Title tab, black", "Corners", "tab title corner filled", [("band", 0, 0, 0.42, 0.26)], "rs"),
    ("title_pill", "Title bar in the middle", "Corners", "title centre top filled", [("band", 0.22, 0, 0.78, 0.2)], "rs"),
    ("header_pointer", "Black header with pointer", "Bands", "header arrow speech filled", [("band", 0, 0, 1, 0.24), ("tri", (0.1, 0.24), (0.22, 0.24), (0.16, 0.36))], "rs"),
    ("header_line", "Title line", "Lines", "header title divider form", [HL], "rs"),
    ("header_line_slim", "Title line, slim", "Lines", "header title divider", [("h", 0.2, 0, 1)], "rs"),
    ("footer_line", "Footer line", "Lines", "footer divider", [("h", 0.74, 0, 1)], "rs"),
    ("header_footer_lines", "Title and footer lines", "Lines", "header footer dividers", [("h", 0.24, 0, 1), ("h", 0.76, 0, 1)], "rs"),
    ("header_double_line", "Title double line", "Lines", "header divider double", [("h", 0.28, 0, 1), ("h", 0.33, 0, 1)], "rs"),
    ("short_rule", "Short rule under the title", "Lines", "underline centre divider", [("h", 0.4, 0.25, 0.75)], "rso"),
    ("left_section", "Left section", "Columns", "divider column icon", [("v", 0.3, 0, 1)], "rs"),
    ("left_section_small", "Left section, small", "Columns", "divider column icon narrow", [("v", 0.2, 0, 1)], "rs"),
    ("right_section", "Right section", "Columns", "divider column qr", [("v", 0.7, 0, 1)], "rs"),
    ("right_section_small", "Right section, small", "Columns", "divider column narrow", [("v", 0.8, 0, 1)], "rs"),
    ("two_columns", "Two columns", "Columns", "halves split vertical", _cols(2), "rs"),
    ("three_columns", "Three columns", "Columns", "thirds vertical", _cols(3), "rs"),
    ("four_columns", "Four columns", "Columns", "quarters vertical", _cols(4), "rs"),
    ("left_section_two_rows", "Left section, two rows", "Columns", "column rows", [("v", 0.3, 0, 1)] + _rows(2, 0.3), "rs"),
    ("left_section_three_rows", "Left section, three rows", "Columns", "column rows", [("v", 0.3, 0, 1)] + _rows(3, 0.3), "rs"),
    ("right_section_two_rows", "Right section, two rows", "Columns", "column rows", [("v", 0.7, 0, 1)] + _rows(2, 0, 0.7), "rs"),
    ("left_split_section", "Left section split", "Columns", "two boxes left", [("v", 0.3, 0, 1)] + _rows(2, 0, 0.3), "rs"),
    ("right_split_section", "Right section split", "Columns", "two boxes right", [("v", 0.7, 0, 1)] + _rows(2, 0.7, 1), "rs"),
    ("left_circle", "Circle at the left", "Columns", "ring number icon", [("ring", 0.16, 0.5, 0.21)], "rs"),
    ("two_rows", "Two rows", "Rows", "halves split horizontal", _rows(2), "rs"),
    ("three_rows", "Three rows", "Rows", "thirds table form", _rows(3), "rs"),
    ("four_rows", "Four rows", "Rows", "table form lines", _rows(4), "rs"),
    ("grid_2x2", "Grid, 2 × 2", "Grids", "table cells four", _rows(2) + _cols(2), "rs"),
    ("grid_3x2", "Grid, 3 × 2", "Grids", "table cells six", _rows(2) + _cols(3), "rs"),
    ("grid_2x3", "Grid, 2 × 3", "Grids", "table cells six", _rows(3) + _cols(2), "rs"),
    ("grid_4x2", "Grid, 4 × 2", "Grids", "table cells eight", _rows(2) + _cols(4), "rs"),
    ("grid_3x3", "Grid, 3 × 3", "Grids", "table cells nine", _rows(3) + _cols(3), "rs"),
    ("header_two_columns", "Title line, two columns", "Grids", "header columns", [HL] + _cols(2, y0=0.3), "rs"),
    ("header_three_columns", "Title line, three columns", "Grids", "header columns", [HL] + _cols(3, y0=0.3), "rs"),
    ("header_left_section", "Title line, left section", "Grids", "header column", [HL, ("v", 0.3, 0.3, 1)], "rs"),
    ("header_two_rows", "Title line, two rows", "Grids", "header rows", [HL] + _rows(2, y0=0.3), "rs"),
    ("header_grid", "Title line, 2 × 2 grid", "Grids", "header table", [HL] + _rows(2, y0=0.3) + _cols(2, y0=0.3), "rs"),
    ("footer_two_columns", "Footer, two columns", "Grids", "footer columns", [("h", 0.7, 0, 1)] + _cols(2, y0=0.7), "rs"),
    ("footer_three_columns", "Footer, three columns", "Grids", "footer columns", [("h", 0.7, 0, 1)] + _cols(3, y0=0.7), "rs"),
    ("header_band_two_columns", "Black header, two columns", "Grids", "header filled columns", [HB] + _cols(2, y0=0.27), "rs"),
    ("header_band_three_columns", "Black header, three columns", "Grids", "header filled columns", [HB] + _cols(3, y0=0.27), "rs"),
    ("header_band_left_section", "Black header, left section", "Grids", "header filled column", [HB, ("v", 0.3, 0.27, 1)], "rs"),
    ("header_band_right_section", "Black header, right section", "Grids", "header filled column", [HB, ("v", 0.7, 0.27, 1)], "rs"),
    ("header_band_two_rows", "Black header, two rows", "Grids", "header filled rows", [HB] + _rows(2, y0=0.27), "rs"),
    ("header_band_three_rows", "Black header, three rows", "Grids", "header filled rows table", [HB] + _rows(3, y0=0.27), "rs"),
    ("header_band_grid", "Black header, 2 × 2 grid", "Grids", "header filled table", [HB] + _rows(2, y0=0.27) + _cols(2, y0=0.27), "rs"),
    ("header_band_table", "Black header, 3 × 2 table", "Grids", "header filled table", [HB] + _rows(2, y0=0.27) + _cols(3, y0=0.27), "rs"),
    ("ruled_3", "Writing lines, three", "Writing", "ruled lines handwriting fill in", _ruled(3), "rs"),
    ("ruled_4", "Writing lines, four", "Writing", "ruled lines handwriting fill in", _ruled(4), "rs"),
    ("ruled_5", "Writing lines, five", "Writing", "ruled lines handwriting fill in", _ruled(5), "rs"),
    ("header_ruled", "Black header, writing lines", "Writing", "header ruled lines fill in", [HB] + _ruled(3, 0.27), "rs"),
    ("header_line_ruled", "Title line, writing lines", "Writing", "header ruled lines fill in", [HL] + _ruled(3, 0.3), "rs"),
    ("checklist_3", "Checklist, three", "Writing", "tick boxes check to do", _checks(3), "rs"),
    ("checklist_4", "Checklist, four", "Writing", "tick boxes check to do", _checks(4), "rs"),
    ("header_checklist", "Black header, checklist", "Writing", "header tick boxes check", [HB] + _checks(3, 0.27), "rs"),
    ("form_fields", "Form, label and line", "Writing", "form fields fill in", [("v", 0.3, 0, 1)] + _rows(3), "rs"),
    ("tearoff_right", "Tear-off stub, right", "Tear-off", "ticket coupon stub dashed", [("v", 0.74, 0.04, 0.96, "dash")], "rs"),
    ("tearoff_left", "Tear-off stub, left", "Tear-off", "ticket coupon stub dashed", [("v", 0.26, 0.04, 0.96, "dash")], "rs"),
    ("tearoff_bottom", "Tear-off strip, bottom", "Tear-off", "coupon strip dashed", [("h", 0.72, 0.03, 0.97, "dash")], "rs"),
    ("tearoff_top", "Tear-off strip, top", "Tear-off", "coupon strip dashed", [("h", 0.28, 0.03, 0.97, "dash")], "rs"),
    ("tearoff_both", "Tear-off stubs, both sides", "Tear-off", "ticket stubs dashed", [("v", 0.2, 0.04, 0.96, "dash"), ("v", 0.8, 0.04, 0.96, "dash")], "rs"),
    ("tearoff_middle", "Fold line in the middle", "Tear-off", "fold half dashed", [("v", 0.5, 0.04, 0.96, "dash")], "rs"),
    ("coupons_3", "Three coupons", "Tear-off", "coupons dashed columns", [("v", 1 / 3, 0.04, 0.96, "dash"), ("v", 2 / 3, 0.04, 0.96, "dash")], "rs"),
    ("header_band_tearoff", "Black header, tear-off stub", "Tear-off", "header ticket stub dashed", [HB, ("v", 0.74, 0.31, 0.96, "dash")], "rs"),
]
_FRAMES = {"r": ("rounded", "", "", "rounded"), "s": ("square", "_square", ", square", "square corners"), "o": ("open", "_open", ", no frame", "no frame open borderless")}
for _lid, _lname, _lgroup, _ltags, _lparts, _lframes in LAYOUTS:
    for _f in _lframes:
        _frame, _suffix, _label, _ftags = _FRAMES[_f]
        _add(_lid + _suffix, _lname + _label, "Layouts", f"{_ltags} {_ftags} layout", _layout(_lparts, _frame), _lgroup)
ALIASES.update({"side_band": "left_panel", "divided_left": "left_section", "split": "two_rows", "ticket_stub": "tearoff_right"})

# ------------------------------------------------------------------ any icon, along any path

PATH_NAMES = {
    "rectangle": "Rectangle", "rounded": "Rounded rectangle", "soft": "Very rounded rectangle", "cut": "Cut corners", "notched": "Notched corners",
    **{sid: name for sid, name, _t in SHAPES},
    "top_bottom": "Top and bottom rows", "top": "Top row", "bottom": "Bottom row", "sides": "Left and right columns",
    "left": "Left column", "right": "Right column", "corners": "Four corners", "top_corners": "Top corners", "diagonal_corners": "Two opposite corners",
}


def walk(pts, spacing: float, closed: bool = True):
    """Evenly spaced points along a path (ends included when it is open)."""
    if closed:
        return [(x, y) for x, y, _nx, _ny in along(pts, spacing)[0]]
    seg = [math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
    total = sum(seg)
    n = max(1, round(total / max(1.0, spacing)))
    out, i, pos = [], 0, 0.0
    for k in range(n + 1):
        target = total * k / n
        while i < len(seg) - 1 and pos + seg[i] < target:
            pos += seg[i]
            i += 1
        t = (target - pos) / (seg[i] or 1.0)
        out.append((pts[i][0] + (pts[i + 1][0] - pts[i][0]) * t, pts[i][1] + (pts[i + 1][1] - pts[i][1]) * t))
    return out


def icon_positions(path: str, box: Box, spacing: float) -> list[tuple[float, float]]:
    x0, y0, x1, y1 = box
    key = str(path or "rectangle").strip().lower().replace("-", "_").replace(" ", "_")
    if key not in PATH_NAMES:
        raise ValueError(f"No border path {path!r}. Use one of: {', '.join(PATH_NAMES)}")
    if key == "rectangle":
        return [(x, y) for x, y, _nx, _ny in ring(box, spacing)[0]]
    open_paths = {
        "top": [[(x0, y0), (x1, y0)]], "bottom": [[(x0, y1), (x1, y1)]], "left": [[(x0, y0), (x0, y1)]], "right": [[(x1, y0), (x1, y1)]],
        "top_bottom": [[(x0, y0), (x1, y0)], [(x0, y1), (x1, y1)]], "sides": [[(x0, y0), (x0, y1)], [(x1, y0), (x1, y1)]],
    }
    if key in open_paths:
        return [p for line in open_paths[key] for p in walk(line, spacing, closed=False)]
    if key == "corners":
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    if key == "top_corners":
        return [(x0, y0), (x1, y0)]
    if key == "diagonal_corners":
        return [(x0, y0), (x1, y1)]
    return walk(_shape_points(key, box), spacing)


def draw_icon_border(tile: Image.Image, box: Box, lw: int, icon: str = "material:star", path: str = "rectangle",
                     size_px: int | None = None, gap: float = 0.25, line: bool = False):
    """Repeat any icon around the label along a named path."""
    from PIL import ImageChops

    size = int(size_px or max(10, _unit(box, lw) * 1.15))
    size = max(8, min(size, int(min(box[2] - box[0], box[3] - box[1]) / 2)))
    glyph = icons.render(icon, size)
    inner = _inset(box, size / 2)
    for x, y in icon_positions(path, inner, size * (1 + max(0.0, float(gap)))):
        px, py = int(round(x - size / 2)), int(round(y - size / 2))
        region = tile.crop((px, py, px + size, py + size))
        tile.paste(ImageChops.darker(region, glyph), (px, py))
    key = str(path).strip().lower().replace("-", "_").replace(" ", "_")
    if line and (key in {s[0] for s in SHAPES} or key in ("rectangle", "rounded", "soft", "cut", "notched")):
        if min(box[2] - box[0], box[3] - box[1]) > size * 4:  # an inner line, a little inside the icons
            shape_band(tile, _shape_points("rounded" if key == "rectangle" else key, box), size * 1.25, max(1, round(lw * 0.7)))


_add("icon", "Any icon (choose your own)", "Motifs", "custom icon own picture repeat any motif border pattern",
     lambda draw, box, lw: draw_icon_border(draw._image, box, lw), "")

# ------------------------------------------------------------------ public API


def resolve(style: str) -> Border:
    key = str(style or "").strip().lower().replace("-", "_").replace(" ", "_")
    key = ALIASES.get(key, key)
    if key not in CATALOG:
        near = ", ".join(b["id"] for b in search(key.replace("_", " "), 6)) or "line_rounded, double_square, dashed_rounded"
        raise ValueError(f"No border style {style!r}. Try: {near}")
    return CATALOG[key]


def search(query: str = "", limit: int = 1000, category: str | None = None, group: str | None = None) -> list[dict]:
    words = [w for w in str(query).lower().replace("-", " ").replace("_", " ").replace(",", " ").split() if w]
    out = []
    for b in CATALOG.values():
        if category and b.category != category:
            continue
        if group and b.group != group:
            continue
        hay = f"{b.id.replace('_', ' ')} {b.name.lower()} {b.category.lower()} {b.group.lower()} {b.tags}"
        if all(w in hay or w.rstrip("s") in hay for w in words):
            out.append({"id": b.id, "name": b.name, "category": b.category, **({"group": b.group} if b.group else {})})
    out.sort(key=lambda d: (CATEGORY_ORDER.index(d["category"]),))
    return out[:limit]


def categories() -> list[dict]:
    out = []
    for c in CATEGORY_ORDER:
        members = [b for b in CATALOG.values() if b.category == c]
        groups = list(dict.fromkeys(b.group for b in members if b.group))
        out.append({"name": c, "count": len(members), "groups": groups})
    return out


def paths() -> list[dict]:
    return [{"id": k, "name": v} for k, v in PATH_NAMES.items()]


def draw_border(tile: Image.Image, style: str, margin_px: int, lw_px: int, options: dict | None = None):
    border = resolve(style)
    box = (margin_px, margin_px, tile.width - 1 - margin_px, tile.height - 1 - margin_px)
    if box[2] - box[0] < 24 or box[3] - box[1] < 24:
        raise ValueError("border margin is too large for this label")
    o = options or {}
    if border.id == "icon":
        size_mm = o.get("icon_size")
        draw_icon_border(tile, box, max(1, lw_px), o.get("icon") or "material:star", o.get("path") or "rectangle",
                         round(float(size_mm) * 8) if size_mm else None, float(o.get("gap", 0.25) or 0), bool(o.get("line")))
        return
    border.draw(ImageDraw.Draw(tile), box, max(1, lw_px))

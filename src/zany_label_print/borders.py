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


CATALOG: dict[str, Border] = {}
ALIASES = {"plain": "line_square", "rounded": "line_rounded", "double": "thick_thin_rounded", "thick": "heavy_rounded", "dashed": "dashed_square"}
CATEGORY_ORDER = ["Simple lines", "Double & triple", "Dashed & dotted", "Patterns", "Motifs", "Corners & bars", "Layouts", "Shapes"]


def _add(id: str, name: str, category: str, tags: str, fn: Callable):
    CATALOG[id] = Border(id, name, category, tags, fn)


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

# ------------------------------------------------------------------ layouts (frames that divide the label)


def _layout(kind: str):
    def fn(draw, box, lw):
        x0, y0, x1, y1 = box
        w = max(1, round(lw))
        H, W = y1 - y0, x1 - x0
        r = 12
        if kind == "header_band":
            draw.rounded_rectangle(box, radius=r, outline=0, width=w)
            draw.rounded_rectangle((x0, y0, x1, y0 + H * 0.27), radius=r, fill=0, corners=(True, True, False, False))
        elif kind == "footer_band":
            draw.rounded_rectangle(box, radius=r, outline=0, width=w)
            draw.rounded_rectangle((x0, y1 - H * 0.24, x1, y1), radius=r, fill=0, corners=(False, False, True, True))
        elif kind == "header_footer_bands":
            draw.rectangle((x0, y0, x1, y0 + H * 0.2), fill=0)
            draw.rectangle((x0, y1 - H * 0.2, x1, y1), fill=0)
        elif kind == "side_band":
            draw.rounded_rectangle(box, radius=r, outline=0, width=w)
            draw.rounded_rectangle((x0, y0, x0 + W * 0.2, y1), radius=r, fill=0, corners=(True, False, False, True))
        elif kind == "header_line":
            draw.rounded_rectangle(box, radius=r, outline=0, width=w)
            draw.line((x0, y0 + H * 0.3, x1, y0 + H * 0.3), fill=0, width=w)
        elif kind == "divided_left":
            draw.rounded_rectangle(box, radius=r, outline=0, width=w)
            draw.line((x0 + W * 0.3, y0, x0 + W * 0.3, y1), fill=0, width=w)
        elif kind == "split":
            draw.rounded_rectangle(box, radius=r, outline=0, width=w)
            draw.line((x0, y0 + H / 2, x1, y0 + H / 2), fill=0, width=w)
        elif kind == "three_rows":
            draw.rectangle(box, outline=0, width=w)
            for k in (1, 2):
                draw.line((x0, y0 + H * k / 3, x1, y0 + H * k / 3), fill=0, width=w)
        elif kind == "ticket_stub":
            draw.rounded_rectangle(box, radius=r, outline=0, width=w)
            x = x0 + W * 0.74
            y = y0 + w * 2
            while y < y1 - w * 2:
                draw.line((x, y, x, min(y + 4 * w, y1)), fill=0, width=w)
                y += 7 * w

    return fn


_add("header_band", "Black header", "Layouts", "header title band top filled name badge", _layout("header_band"))
_add("footer_band", "Black footer", "Layouts", "footer band bottom filled", _layout("footer_band"))
_add("header_footer_bands", "Black header and footer", "Layouts", "bands top bottom filled bold", _layout("header_footer_bands"))
_add("side_band", "Black side panel", "Layouts", "side panel left filled icon", _layout("side_band"))
_add("header_line", "Frame with title line", "Layouts", "header title divider form", _layout("header_line"))
_add("divided_left", "Frame with left section", "Layouts", "divider column icon section", _layout("divided_left"))
_add("split", "Frame split in two", "Layouts", "divider half rows two", _layout("split"))
_add("three_rows", "Three rows", "Layouts", "rows table form lines", _layout("three_rows"))
_add("ticket_stub", "Tear-off stub", "Layouts", "ticket coupon stub tear dashed", _layout("ticket_stub"))

# ------------------------------------------------------------------ shapes


def _shape(kind: str):
    def fn(draw, box, lw):
        x0, y0, x1, y1 = box
        W, H = x1 - x0, y1 - y0
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        w = max(1, round(lw))
        d = H * 0.32
        o = w / 2
        b = (x0 + o, y0 + o, x1 - o, y1 - o)
        bx0, by0, bx1, by1 = b
        if kind in ("oval", "oval_double"):
            draw.ellipse(box, outline=0, width=w)
            if kind == "oval_double":
                draw.ellipse(_inset(box, w * 2.4), outline=0, width=max(1, round(w * 0.6)))
        elif kind in ("pill", "pill_double"):
            band(draw, box, "round", H / 2, 0, w)
            if kind == "pill_double":
                band(draw, box, "round", H / 2, w * 2.4, max(1, w * 0.6))
        elif kind in ("circle", "circle_double"):
            rr = min(W, H) / 2
            draw.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), outline=0, width=w)
            if kind == "circle_double":
                rr -= w * 2.4
                draw.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), outline=0, width=max(1, round(w * 0.6)))
        elif kind == "ticket":
            n = H * 0.16
            pts = [(bx0, by0), (bx1, by0)] + _arc(bx1, cy, n, 270, 90) + [(bx1, by1), (bx0, by1)] + _arc(bx0, cy, n, 90, -90)
            stroke(draw, pts, w)
        elif kind in ("tag_left", "tag_right"):
            pts = [(bx0, cy), (bx0 + d, by0), (bx1, by0), (bx1, by1), (bx0 + d, by1)]
            hx = bx0 + d * 0.85
            if kind == "tag_right":
                pts = [(2 * cx - x, y) for x, y in pts]
                hx = 2 * cx - hx
            stroke(draw, pts, w)
            hr = max(4, H * 0.07)
            draw.ellipse((hx - hr, cy - hr, hx + hr, cy + hr), outline=0, width=w)
        elif kind == "hexagon":
            stroke(draw, [(bx0, cy), (bx0 + d, by0), (bx1 - d, by0), (bx1, cy), (bx1 - d, by1), (bx0 + d, by1)], w)
        elif kind == "banner":
            stroke(draw, [(bx0, by0), (bx1, by0), (bx1 - d * 0.6, cy), (bx1, by1), (bx0, by1), (bx0 + d * 0.6, cy)], w)
        elif kind in ("arrow_right", "arrow_left"):
            pts = [(bx0, by0), (bx1 - d, by0), (bx1, cy), (bx1 - d, by1), (bx0, by1)]
            if kind == "arrow_left":
                pts = [(2 * cx - x, y) for x, y in pts]
            stroke(draw, pts, w)
        elif kind == "speech":
            t = H * 0.2
            body = (bx0, by0, bx1, by1 - t)
            r = min(H * 0.2, 24)
            pts = (
                _arc(bx1 - r, by0 + r, r, -90, 0) + _arc(bx1 - r, body[3] - r, r, 0, 90)
                + [(bx0 + W * 0.36, body[3]), (bx0 + W * 0.2, by1), (bx0 + W * 0.22, body[3])]
                + _arc(bx0 + r, body[3] - r, r, 90, 180) + _arc(bx0 + r, by0 + r, r, 180, 270)
            )
            stroke(draw, pts, w)
        elif kind == "starburst":
            n = 28
            pts = []
            for i in range(n * 2):
                k = 1.0 if i % 2 == 0 else 0.86
                a = math.pi * i / n
                pts.append((cx + (W / 2 - o) * k * math.cos(a), cy + (H / 2 - o) * k * math.sin(a)))
            stroke(draw, pts, w)
        elif kind == "folder":
            t = H * 0.16
            stroke(draw, [(bx0, by0), (bx0 + W * 0.36, by0), (bx0 + W * 0.36 + t, by0 + t), (bx1, by0 + t), (bx1, by1), (bx0, by1)], w)
        elif kind == "plaque":
            band(draw, box, "notch", H * 0.16, 0, w)
            band(draw, box, "notch", H * 0.16, w * 2.4, max(1, w * 0.6))
        elif kind == "octagon":
            band(draw, box, "chamfer", H * 0.28, 0, w * 1.6)

    return fn


for sid_, sname_, stags_ in (
    ("oval", "Oval", "ellipse round egg"),
    ("oval_double", "Oval, double", "ellipse round vintage"),
    ("pill", "Pill", "capsule stadium rounded tag"),
    ("pill_double", "Pill, double", "capsule stadium rounded"),
    ("circle", "Circle", "round dot sticker"),
    ("circle_double", "Circle, double", "round seal sticker"),
    ("ticket", "Ticket", "ticket admit coupon notch"),
    ("tag_left", "Tag, pointing left", "price tag luggage gift hole"),
    ("tag_right", "Tag, pointing right", "price tag luggage gift hole"),
    ("hexagon", "Hexagon", "hex six sides honey"),
    ("banner", "Ribbon banner", "ribbon banner flag swallowtail"),
    ("arrow_right", "Arrow sign, right", "arrow sign direction this way"),
    ("arrow_left", "Arrow sign, left", "arrow sign direction this way"),
    ("speech", "Speech bubble", "speech bubble talk comic note"),
    ("starburst", "Starburst", "burst sale seal new offer price"),
    ("folder", "Folder tab", "folder file tab office"),
    ("plaque", "Plaque", "plaque vintage ticket certificate"),
    ("octagon", "Stop-sign octagon", "octagon stop sign bold"),
):
    _add(sid_, sname_, "Shapes", stags_ + " shape", _shape(sid_))

# ------------------------------------------------------------------ public API


def resolve(style: str) -> Border:
    key = str(style or "").strip().lower().replace("-", "_").replace(" ", "_")
    key = ALIASES.get(key, key)
    if key not in CATALOG:
        near = ", ".join(b["id"] for b in search(key.replace("_", " "), 6)) or "line_rounded, double_square, dashed_rounded"
        raise ValueError(f"No border style {style!r}. Try: {near}")
    return CATALOG[key]


def search(query: str = "", limit: int = 400, category: str | None = None) -> list[dict]:
    words = [w for w in str(query).lower().replace("-", " ").replace("_", " ").split() if w]
    out = []
    for b in CATALOG.values():
        if category and b.category != category:
            continue
        hay = f"{b.id.replace('_', ' ')} {b.name.lower()} {b.category.lower()} {b.tags}"
        if all(w in hay or w.rstrip("s") in hay for w in words):
            out.append({"id": b.id, "name": b.name, "category": b.category})
    out.sort(key=lambda d: (CATEGORY_ORDER.index(d["category"]),))
    return out[:limit]


def categories() -> list[dict]:
    return [{"name": c, "count": sum(1 for b in CATALOG.values() if b.category == c)} for c in CATEGORY_ORDER]


def draw_border(tile: Image.Image, style: str, margin_px: int, lw_px: int):
    border = resolve(style)
    box = (margin_px, margin_px, tile.width - 1 - margin_px, tile.height - 1 - margin_px)
    if box[2] - box[0] < 24 or box[3] - box[1] < 24:
        raise ValueError("border margin is too large for this label")
    border.draw(ImageDraw.Draw(tile), box, max(1, lw_px))

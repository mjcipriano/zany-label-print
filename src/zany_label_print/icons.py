"""Bundled icon set: Google Material Icons (Apache 2.0), drawn from its font."""
from __future__ import annotations

import functools
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ASSETS = Path(__file__).parent / "assets"
FONT_PATH = ASSETS / "MaterialIcons-Regular.ttf"


@functools.lru_cache(maxsize=1)
def codepoints() -> dict[str, int]:
    out = {}
    for line in (ASSETS / "MaterialIcons-Regular.codepoints").read_text().splitlines():
        name, _, cp = line.partition(" ")
        if name and cp:
            out[name] = int(cp, 16)
    return out


def search(query: str = "", limit: int = 200) -> list[str]:
    """Icon names matching every word of the query; names that start with it come first."""
    words = query.lower().replace("-", "_").split()
    names = [n for n in codepoints() if all(w in n for w in words)]
    first = words[0] if words else ""
    names.sort(key=lambda n: (not n.startswith(first), len(n), n))
    return names[:limit]


@functools.lru_cache(maxsize=64)
def _font(size: int):
    return ImageFont.truetype(str(FONT_PATH), size)


def render(name: str, size: int) -> Image.Image:
    """Black icon on a white square of the given size in pixels."""
    name = name.lower().replace("-", "_").replace(" ", "_")
    cp = codepoints().get(name)
    if cp is None:
        near = ", ".join(search(name.split("_")[0], 8)) or "try list/search icons"
        raise ValueError(f"No icon named {name!r}. Similar: {near}")
    size = max(8, int(size))
    img = Image.new("L", (size, size), 255)
    ImageDraw.Draw(img).text((size / 2, size / 2), chr(cp), font=_font(size), fill=0, anchor="mm")
    return img

"""Find installed fonts by family name."""
from __future__ import annotations

import functools
import os
import sys
from pathlib import Path

from PIL import ImageFont

FALLBACK_FAMILIES = ("Arial", "Segoe UI", "Helvetica", "DejaVu Sans", "Liberation Sans", "Noto Sans")


def _font_dirs() -> list[Path]:
    home = Path.home()
    if sys.platform == "win32":
        dirs = [Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"]
        if local := os.environ.get("LOCALAPPDATA"):
            dirs.append(Path(local) / "Microsoft" / "Windows" / "Fonts")
        return dirs
    if sys.platform == "darwin":
        return [Path("/System/Library/Fonts"), Path("/Library/Fonts"), home / "Library/Fonts"]
    return [Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), home / ".fonts", home / ".local/share/fonts"]


@functools.lru_cache(maxsize=1)
def font_index() -> dict[str, dict[str, str]]:
    """{family lowercased: {"name": display name, style lowercased: path, ...}}"""
    index: dict[str, dict[str, str]] = {}
    for d in _font_dirs():
        if not d.is_dir():
            continue
        for path in sorted(d.rglob("*")):
            if path.suffix.lower() not in (".ttf", ".otf", ".ttc"):
                continue
            try:
                family, style = ImageFont.truetype(str(path), 12).getname()
            except Exception:
                continue
            if not family:
                continue
            entry = index.setdefault(family.lower(), {"name": family})
            entry.setdefault((style or "Regular").lower(), str(path))
    return index


def list_fonts() -> list[str]:
    return sorted((e["name"] for e in font_index().values()), key=str.lower)


def _pick_style(entry: dict[str, str], bold: bool, italic: bool) -> str:
    wanted = []
    if bold and italic:
        wanted += ["bold italic", "bold oblique", "bolditalic"]
    if bold:
        wanted += ["bold", "semibold", "demibold", "black"]
    if italic:
        wanted += ["italic", "oblique"]
    wanted += ["regular", "book", "normal", "roman", "medium"]
    for style in wanted:
        if style in entry:
            return entry[style]
    return next(v for k, v in entry.items() if k != "name")


@functools.lru_cache(maxsize=256)
def get_font(family: str | None, size: int, bold: bool = False, italic: bool = False):
    size = max(4, int(size))
    index = font_index()
    for name in (family, *FALLBACK_FAMILIES):
        entry = index.get((name or "").lower())
        if entry:
            try:
                return ImageFont.truetype(_pick_style(entry, bold, italic), size)
            except Exception:
                continue
    return ImageFont.load_default(size)

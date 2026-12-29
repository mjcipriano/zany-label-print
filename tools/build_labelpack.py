# /// script
# requires-python = ">=3.11"
# dependencies = ["resvg-py", "pillow"]
# ///
"""Turn the SVG sources of the label icon pack into printer-ready 1-bit PNGs.

    uv run tools/build_labelpack.py [--sheets DIR]

Reads   assets_src/labelpack/<category-folder>/<name>.svg
        assets_src/labelpack/manifest.json   [{"name", "category", "tags": [...]}, ...]
Writes  src/zany_label_print/assets/labelpack/<name>.png   (256x256, black on white, 1 bit)
        src/zany_label_print/assets/labelpack/index.json
With --sheets it also saves one contact sheet per category for checking by eye, drawn at
64 px (roughly 8 mm on a label) next to 128 px, which is how small these get printed.
"""
import io
import json
import os
import re
import sys
from pathlib import Path

import resvg_py
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
# LABELPACK_SRC / LABELPACK_OUT build a pack that is still being drawn somewhere else
# By default every assets_src/*pack folder that has a manifest.json goes into the one pack.
SRCS = [Path(os.environ["LABELPACK_SRC"])] if os.environ.get("LABELPACK_SRC") else sorted(
    p for p in (ROOT / "assets_src").glob("*pack") if (p / "manifest.json").is_file())
OUT = Path(os.environ.get("LABELPACK_OUT") or ROOT / "src" / "zany_label_print" / "assets" / "labelpack")
SIZE = 256


def rasterize(svg: Path) -> Image.Image:
    text = svg.read_text(encoding="utf-8")
    if re.search(r"<\s*(text|image|filter|linearGradient|radialGradient|foreignObject)\b", text):
        raise ValueError("uses text, image, filter or gradient")
    png = bytes(resvg_py.svg_to_bytes(svg_string=text, width=SIZE, height=SIZE, background="white"))
    img = Image.open(io.BytesIO(png)).convert("RGBA")
    flat = Image.new("RGBA", img.size, "white")
    flat.alpha_composite(img)
    mono = flat.convert("L").point(lambda v: 0 if v < 140 else 255)
    black = mono.histogram()[0] / (SIZE * SIZE)
    if not 0.04 <= black <= 0.80:
        raise ValueError(f"{black:.0%} black: nearly empty or nearly solid")
    return mono.convert("1")


def main():
    sheets = Path(sys.argv[sys.argv.index("--sheets") + 1]) if "--sheets" in sys.argv else None
    manifest, files = [], {}
    for src in SRCS:
        manifest += json.loads((src / "manifest.json").read_text(encoding="utf-8"))
        files.update({p.stem: p for p in src.rglob("*.svg")})
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.png"):
        old.unlink()
    index, problems, by_cat = [], [], {}
    seen = set()
    for entry in manifest:
        name = entry["name"]
        if not re.fullmatch(r"[a-z0-9_]+", name) or name in seen:
            problems.append(f"{name}: bad or duplicate name")
            continue
        seen.add(name)
        if name not in files:
            problems.append(f"{name}: no SVG file")
            continue
        try:
            img = rasterize(files[name])
        except Exception as e:
            problems.append(f"{name}: {e}")
            continue
        img.save(OUT / f"{name}.png", optimize=True)
        index.append({"name": name, "category": entry["category"], "tags": sorted(set(entry.get("tags", []))),
                      **({"scientific": entry["scientific"]} if entry.get("scientific") else {})})
        by_cat.setdefault(entry["category"], []).append((name, img))
    (OUT / "index.json").write_text(json.dumps(index, indent=0), encoding="utf-8")
    for extra in sorted(set(files) - seen):
        problems.append(f"{extra}: SVG not listed in manifest.json")
    if sheets:
        sheets.mkdir(parents=True, exist_ok=True)
        for cat, items in by_cat.items():
            cols = 5
            cell_w, cell_h = 220, 160
            sheet = Image.new("L", (cols * cell_w, ((len(items) + cols - 1) // cols) * cell_h), 255)
            d = ImageDraw.Draw(sheet)
            for i, (name, img) in enumerate(items):
                x, y = (i % cols) * cell_w, (i // cols) * cell_h
                g = img.convert("L")
                sheet.paste(g.resize((128, 128), Image.LANCZOS).point(lambda v: 0 if v < 128 else 255), (x + 6, y + 6))
                sheet.paste(g.resize((64, 64), Image.LANCZOS).point(lambda v: 0 if v < 128 else 255), (x + 144, y + 6))
                d.text((x + 6, y + 138), name[:34], fill=0)
            sheet.save(sheets / (re.sub(r"\W+", "_", cat.lower()) + ".png"))
    print(f"{len(index)} icons written to {OUT}")
    for p in problems:
        print("PROBLEM:", p)


if __name__ == "__main__":
    main()

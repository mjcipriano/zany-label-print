"""MCP connector: lets an AI agent design labels, preview them and drive the printer.

Run with `zany-label-print mcp` (stdio transport).
"""
from __future__ import annotations

import asyncio
import functools
import json

from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import __version__, borders, bulk, fonts, icons, protocol, render, service, store

INSTRUCTIONS = """\
Zany Label Print designs and prints labels on a Niimbot Bluetooth label printer.

Typical flow: call get_design_guide once to learn the design format, build a design, call
preview_label and LOOK at the picture, fix anything cramped or cut off, then print_label.
For many labels from a list, put {{column}} placeholders in one design and call print_bulk
(use dry_run first to see the labels). Printing uses real labels: preview before printing,
and do not reprint to "check" - ask the user how it came out instead.
Icons and borders: use search_icons / search_borders to find ids, and preview_choices to look
at candidates before choosing. Never guess an icon id.
Sizes are millimetres. The print is pure black and white at 8 dots per mm.
"""

mcp = MCPServer("zany-label-print", instructions=INSTRUCTIONS, version=__version__, log_level="WARNING")


def _friendly(fn):
    """Turn expected failures into messages the agent can read and act on."""

    def explain(e: Exception) -> ToolError:
        if isinstance(e, (render.DesignError, bulk.BulkError, service.PrinterError, ValueError)):
            return ToolError(str(e))
        if isinstance(e, KeyError):
            return ToolError(str(e.args[0]) if e.args else "not found")
        return ToolError(f"Bluetooth or system problem: {type(e).__name__}: {e}")

    if asyncio.iscoroutinefunction(fn):

        @functools.wraps(fn)
        async def wrapper(*args, **kwargs):
            try:
                return await fn(*args, **kwargs)
            except ToolError:
                raise
            except Exception as e:
                raise explain(e) from e

    else:

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except ToolError:
                raise
            except Exception as e:
                raise explain(e) from e

    return wrapper


def _resolve(design: dict | str) -> dict:
    """Accept a design object, a JSON string, or the name of a saved design/template."""
    if isinstance(design, dict):
        return design
    text = str(design).strip()
    if text.startswith("{"):
        try:
            return json.loads(text)
        except ValueError as e:
            raise ValueError(f"design is not valid JSON: {e}")
    try:
        return store.load_design(text)
    except KeyError:
        raise ValueError(
            f"No saved design or template named {text!r}. Saved: {store.list_designs()}; templates: {store.list_templates()}"
        )


def _png(image) -> Image:
    # enlarge small labels so the picture is easy to inspect
    k = 2 if max(image.size) <= 500 else 1
    if k > 1:
        image = image.resize((image.width * k, image.height * k), 0)
    return Image(data=render.png_bytes(image), format="png")


@mcp.tool()
@_friendly
def get_design_guide() -> str:
    """How to write a label design: the JSON format, element types, placeholders and tips. Read this before designing."""
    model = service.current_model()
    sizes = ", ".join(s["name"] for s in render.LABEL_SIZES)
    return (
        render.DESIGN_GUIDE
        + f"\nCurrent printer model: {model.name}, prints up to {model.head_mm:.0f} mm across."
        + f"\nCommon label sizes: {sizes}."
        + f"\nBuilt-in templates (pass the name as the design, or get_design to copy one): {', '.join(store.list_templates())}."
    )


@mcp.tool()
@_friendly
def search_icons(query: str = "", icon_set: str | None = None, category: str | None = None, limit: int = 40) -> dict:
    """Find icon ids for {"type":"icon","name":...} among 13,000+ icons. Query words match icon
    names and tags, plurals and common synonyms included, best matches first ("fridge",
    "arrow up", "washing machine", "gluten"). icon_set: label (pack drawn for labels), mdi,
    material, fa, ph. category narrows it down (the result lists the category names)."""
    found = icons.search(query, max(1, min(limit, 300)), icon_set or None, category or None)
    return {"icons": [r["id"] for r in found], "categories": [c["name"] for c in icons.categories()] if not found or not query else []}


@mcp.tool()
@_friendly
def search_borders(query: str = "", category: str | None = None, group: str | None = None, limit: int = 60) -> dict:
    """Find border style ids for {"type":"border","style":...} among 700+ frames. Query words
    match names and tags ("double", "hearts", "ticket", "header two columns", "heart shadow").
    Categories: Simple lines, Double & triple, Dashed & dotted, Patterns, Motifs, Corners & bars,
    Layouts (groups: Bands, Side panels, Stripes, Corners, Lines, Columns, Rows, Grids, Writing,
    Tear-off) and Shapes (group = the shape name, each in 12 line styles). The result also lists
    the path names for the any-icon border: {"type":"border","style":"icon","icon":"mdi:paw","path":"oval"}."""
    found = borders.search(query, max(1, min(limit, 300)), category or None, group or None)
    return {"borders": found, "icon_border_paths": [p["id"] for p in borders.paths()]}


@mcp.tool()
@_friendly
def preview_choices(icon_ids: list[str] | None = None, border_ids: list[str] | None = None) -> list:
    """See what icons and/or borders look like before using them: returns one picture with up
    to 24 of each, labelled in order. Use it to pick between search results."""
    from PIL import Image as PILImage, ImageDraw

    cells = []
    for icon_id in (icon_ids or [])[:24]:
        cells.append((icon_id, icons.render(icon_id, 96)))
    for style in (border_ids or [])[:24]:
        img, _ = render.render({"label": {"width_mm": 50, "height_mm": 30}, "elements": [{"type": "border", "style": style, "margin": 1.5}]})
        cells.append((borders.resolve(style).id, img.resize((200, 120))))
    if not cells:
        raise ValueError("Give icon_ids and/or border_ids")
    cols = min(6, len(cells))
    cw, ch = 214, 150
    sheet = PILImage.new("L", (cols * cw, ((len(cells) + cols - 1) // cols) * ch), 225)
    d = ImageDraw.Draw(sheet)
    for i, (name, img) in enumerate(cells):
        x, y = (i % cols) * cw + 7, (i // cols) * ch + 6
        sheet.paste(img, (x + (200 - img.width) // 2, y + (120 - img.height) // 2))
        d.text((x, y + 124), f"{i + 1}. {name}"[:34], fill=0)
    return ["In order: " + ", ".join(f"{i + 1}={n}" for i, (n, _) in enumerate(cells)), Image(data=render.png_bytes(sheet), format="png")]


@mcp.tool()
@_friendly
def list_fonts(query: str = "") -> list[str]:
    """Font families installed on this computer, for the "font" field of text elements."""
    q = query.lower()
    return [f for f in fonts.list_fonts() if q in f.lower()][:300]


@mcp.tool()
@_friendly
def list_designs() -> dict:
    """Names of the user's saved designs and of the built-in templates."""
    return {"saved": store.list_designs(), "templates": store.list_templates()}


@mcp.tool()
@_friendly
def get_design(name: str) -> dict:
    """The design JSON of a saved design or template, plus the placeholders it expects."""
    design = _resolve(name)
    return {"design": design, "placeholders": render.placeholders(design)}


@mcp.tool()
@_friendly
def save_design(name: str, design: dict | str) -> str:
    """Save a design under a name so the user can open it in the app or reuse it later. Overwrites the same name."""
    saved = store.save_design(name, _resolve(design))
    return f'Saved as "{saved}"'


@mcp.tool()
@_friendly
def preview_label(design: dict | str, data: dict | None = None) -> list:
    """Draw a label and return the picture without printing. `design` is a design object or the
    name of a saved design/template; `data` fills {{placeholders}}. Always check the picture."""
    d = _resolve(design)
    image, warnings = service.preview(d, data)
    notes = [f"{image.width / render.DPMM:.0f} x {image.height / render.DPMM:.0f} mm label."]
    if warnings:
        notes.append("PROBLEMS (must be fixed before printing): " + "; ".join(warnings))
    missing = [p for p in render.placeholders(d) if p.lower() not in {str(k).lower() for k in (data or {})}]
    if missing:
        notes.append("Unfilled placeholders: " + ", ".join(missing))
    return [" ".join(notes), _png(image)]


@mcp.tool()
@_friendly
async def print_label(design: dict | str, copies: int = 1, data: dict | None = None, density: int | None = None) -> str:
    """Print one label design on the printer (uses real labels). `copies` 1-500; `data` fills
    {{placeholders}}; `density` 1-5 is darkness (default: the user's setting). Preview first."""
    printed = await service.print_design(_resolve(design), copies, data, density, title=design if isinstance(design, str) and not design.strip().startswith("{") else None)
    return f"Printed {printed} label(s)."


@mcp.tool()
@_friendly
async def print_bulk(
    design: dict | str,
    rows: list[dict] | None = None,
    csv_text: str | None = None,
    file_path: str | None = None,
    copies: int = 1,
    copies_column: str | None = None,
    dry_run: bool = True,
    density: int | None = None,
) -> list:
    """Print one label per row of a table, filling the design's {{column}} placeholders.
    Give the table as `rows` (list of objects), `csv_text` (with a header line) or `file_path`
    (.csv or .xlsx). `copies_column` names a column holding the number of copies per row.
    With dry_run true (the default) nothing prints: you get a picture of the first labels and
    the totals. Check it, then call again with dry_run false."""
    d = _resolve(design)
    if rows is None:
        if csv_text:
            rows = bulk.parse_text(csv_text)
        elif file_path:
            rows = bulk.parse_file(file_path)
        else:
            raise ValueError("Give rows, csv_text or file_path")
    prepared = service.prepare(d, copies, rows=rows, copies_column=copies_column)
    jobs, total = prepared.jobs, prepared.labels
    if dry_run:
        columns = {str(k).lower() for r in rows for k in r}
        unused = [p for p in render.placeholders(d) if p.lower() not in columns]
        note = f"Dry run: {len(jobs)} different labels, {total} labels in total. Showing the first {min(9, len(jobs))}."
        if unused:
            note += f" WARNING: the design uses placeholders with no matching column: {', '.join(unused)}."
        return [note, _png(render.contact_sheet([img for img, _ in jobs[:9]]))]
    printed = await service.run(prepared, density)
    return [f"Printed {printed} label(s) from {len(rows)} rows."]


@mcp.tool()
@_friendly
async def print_image(
    path: str,
    width_mm: float = 50,
    height_mm: float = 30,
    copies: int = 1,
    fit: str = "contain",
    mode: str = "dither",
    rotate: int = 0,
    dry_run: bool = False,
) -> list:
    """Print a picture file (PNG, JPG...) filling a label of the given size. fit: contain|cover|stretch;
    mode: dither (photos) or threshold (logos, line art, pre-made label artwork); rotate 90 for
    rolls that feed sideways. dry_run returns the black-and-white result without printing."""
    design = service.image_design(path, width_mm, height_mm, fit, mode, rotate)
    if dry_run:
        return ["Dry run, nothing printed.", _png(service.render_for_print(design))]
    printed = await service.print_design(design, copies)
    return [f"Printed {printed} label(s)."]


@mcp.tool()
@_friendly
async def scan_printers() -> list[dict]:
    """Search for Niimbot printers nearby over Bluetooth (takes about 6 seconds)."""
    return await service.scan_printers()


@mcp.tool()
@_friendly
def select_printer(address: str, name: str | None = None, model: str | None = None) -> dict:
    """Choose which printer to use from scan_printers results. `model` (B1, B21, B18, D11, D110)
    is guessed from the name when omitted. Only the B1 has been tested on real hardware."""
    return service.select_printer(address, name, model)


@mcp.tool()
@_friendly
async def printer_status() -> dict:
    """Connect to the printer and report battery, lid, loaded label roll and labels left.
    Also shows the chosen printer and settings. Use it to check the printer is reachable."""
    status = await service.printer_status()
    cfg = store.load_config()
    status["settings"] = {k: cfg[k] for k in ("density", "offset_x_mm", "offset_y_mm", "counter")}
    status["tested_model"] = protocol.MODELS[status["model"]].verified
    return status


@mcp.tool()
@_friendly
def export_labels(design: dict | str, path: str, data: dict | None = None, rows: list[dict] | None = None, csv_text: str | None = None) -> str:
    """Save labels to a file instead of printing: a .png of one label, or a .pdf with one page
    per label at true size (give rows or csv_text for a whole list)."""
    from pathlib import Path

    if rows is None and csv_text:
        rows = bulk.parse_text(csv_text)
    prepared = service.prepare(_resolve(design), 1, data, rows)
    images = [img for img, _ in prepared.jobs]
    out = Path(path).expanduser()
    if out.suffix.lower() == ".pdf":
        out.write_bytes(service.export_pdf(images))
    elif out.suffix.lower() == ".png":
        images[0].save(out)
    else:
        raise ValueError("path must end in .pdf or .png")
    return f"Saved {len(images) if out.suffix.lower() == '.pdf' else 1} label(s) to {out}"


@mcp.tool()
@_friendly
def print_history(limit: int = 20) -> list[dict]:
    """Recent print jobs (newest first) with their ids, for reprint."""
    return store.list_history()[: max(1, min(limit, 60))]


@mcp.tool()
@_friendly
async def reprint(history_id: str) -> str:
    """Print a job from print_history again, exactly as before (uses real labels)."""
    return f"Printed {await service.reprint(history_id)} label(s)."


@mcp.tool()
@_friendly
def set_counter(value: int) -> str:
    """Set the next number that {{counter}} will print."""
    cfg = store.load_config()
    cfg["counter"] = max(0, int(value))
    store.save_config(cfg)
    return f"The next label with a counter will print {cfg['counter']}"


@mcp.tool()
@_friendly
async def print_alignment_test(width_mm: float = 50, height_mm: float = 30, rotate: int = 0) -> str:
    """Print one test label with a frame 1 mm from each edge and a centre cross, to check that
    prints are centred (uses one real label). Offsets are adjusted in the app's printer dialog."""
    await service.print_design(service.alignment_design(width_mm, height_mm, rotate), 1, title="Alignment test")
    return "Printed the alignment test."


def main():
    mcp.run()


if __name__ == "__main__":
    main()

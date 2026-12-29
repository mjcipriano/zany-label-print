"""MCP connector: lets an AI agent design labels, preview them and drive the printer.

Run with `zany-label-print mcp` (stdio transport).
"""
from __future__ import annotations

import asyncio
import functools
import json

from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import __version__, bulk, fonts, icons, protocol, render, service, store

INSTRUCTIONS = """\
Zany Label Print designs and prints labels on a Niimbot Bluetooth label printer.

Typical flow: call get_design_guide once to learn the design format, build a design, call
preview_label and LOOK at the picture, fix anything cramped or cut off, then print_label.
For many labels from a list, put {{column}} placeholders in one design and call print_bulk
(use dry_run first to see the labels). Printing uses real labels: preview before printing,
and do not reprint to "check" - ask the user how it came out instead.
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
def search_icons(query: str = "", limit: int = 60) -> list[str]:
    """Find icon names for {"type":"icon","name":...}. Query words must all appear in the name, e.g. "home", "battery", "arrow back"."""
    return icons.search(query, max(1, min(limit, 300)))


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
    printed = await service.print_design(_resolve(design), copies, data, density)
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
    jobs = service.bulk_bitmaps(d, rows, copies, copies_column)
    total = sum(c for _, c in jobs)
    if dry_run:
        columns = {str(k).lower() for r in rows for k in r}
        unused = [p for p in render.placeholders(d) if p.lower() not in columns]
        note = f"Dry run: {len(jobs)} different labels, {total} labels in total. Showing the first {min(9, len(jobs))}."
        if unused:
            note += f" WARNING: the design uses placeholders with no matching column: {', '.join(unused)}."
        return [note, _png(render.contact_sheet([img for img, _ in jobs[:9]]))]
    printed = await service.print_bitmaps(jobs, density)
    return [f"Printed {printed} label(s) from {len(jobs)} rows."]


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
    status["settings"] = {k: cfg[k] for k in ("density", "offset_x_mm", "offset_y_mm")}
    status["tested_model"] = protocol.MODELS[status["model"]].verified
    return status


def main():
    mcp.run()


if __name__ == "__main__":
    main()

"""What the app, the MCP connector and the command line all do: preview and print."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Callable

from PIL import Image

from . import bulk, protocol, render, store
from .printer import Printer, PrinterError, scan

_printer_lock = asyncio.Lock()


def current_model() -> protocol.Model:
    name = store.load_config()["printer"].get("model") or protocol.DEFAULT_MODEL
    return protocol.MODELS.get(name, protocol.MODELS[protocol.DEFAULT_MODEL])


async def _connect() -> Printer:
    cfg = store.load_config()["printer"]
    printer = await Printer.connect(address=cfg.get("address"), name=None, model=cfg.get("model"))
    if not cfg.get("address"):  # remember the first printer we find
        select_printer(printer.client.address, printer.name, printer.model.name)
    return printer


def select_printer(address: str | None, name: str | None = None, model: str | None = None) -> dict:
    if model and model not in protocol.MODELS:
        raise ValueError(f"Unknown model {model!r}. Known: {', '.join(protocol.MODELS)}")
    cfg = store.load_config()
    cfg["printer"] = {"address": address, "name": name, "model": model or protocol.guess_model(name)}
    store.save_config(cfg)
    return cfg["printer"]


async def scan_printers(include_unknown: bool = False) -> list[dict]:
    async with _printer_lock:
        return await scan(include_unknown=include_unknown)


async def printer_status() -> dict:
    async with _printer_lock:
        printer = await _connect()
        try:
            return await printer.status()
        finally:
            await printer.close()


def preview(design: dict, data: dict | None = None) -> tuple[Image.Image, list[str]]:
    if render.uses_counter(design) and "counter" not in {str(k).lower() for k in (data or {})}:
        data = {**(data or {}), "counter": store.load_config().get("counter", 1)}  # show the number the next label gets
    return render.render(design, data)


def render_for_print(design: dict, data: dict | None = None) -> Image.Image:
    """The exact bitmap sent to the printer; raises if the design has problems."""
    image, warnings = render.render(design, data if data is not None else {})
    if warnings:
        raise render.DesignError("Fix the design before printing: " + "; ".join(warnings))
    cfg = store.load_config()
    return render.to_print_bitmap(
        image, design, current_model().head_px, cfg.get("offset_x_mm", 0), cfg.get("offset_y_mm", 0)
    )


async def print_bitmaps(
    jobs: list[tuple[Image.Image, int]],
    density: int | None = None,
    on_progress: Callable[[int, int], None] | None = None,
) -> int:
    """Print (bitmap, copies) pairs over one connection. Returns the number of labels printed."""
    total = sum(c for _, c in jobs)
    if total == 0:
        return 0
    density = density or store.load_config().get("density", 3)
    done = 0
    async with _printer_lock:
        printer = await _connect()
        try:
            for image, copies in jobs:
                base = done
                await printer.print_image(
                    image,
                    density=density,
                    copies=copies,
                    on_progress=(lambda page, _n, base=base: on_progress(base + page, total)) if on_progress else None,
                )
                done += copies
                if on_progress:
                    on_progress(done, total)
        finally:
            await printer.close()
    return done


@dataclass
class Prepared:
    """A print job that has been checked and drawn, ready to send."""

    jobs: list  # [(bitmap, copies)]
    labels: int
    next_counter: int | None  # counter value to store after a successful print
    history: dict


def bulk_plan(rows: list[dict] | None, data: dict | None, copies: int, copies_column: str | None):
    if rows is None:
        if not 1 <= copies <= 500:
            raise ValueError("copies must be between 1 and 500")
        return [(dict(data or {}), copies)]
    plan = bulk.plan(rows, copies, copies_column)
    if not plan:
        raise bulk.BulkError("Nothing to print: no rows with copies above zero")
    return plan


def prepare(design: dict, copies: int = 1, data: dict | None = None, rows: list[dict] | None = None,
            copies_column: str | None = None, title: str | None = None) -> Prepared:
    """Draw every label up front, so a bad row stops the job before any label is used.

    A design that uses {{counter}} gets a new number on every single label, copies included.
    """
    plan = bulk_plan(rows, data, copies, copies_column)
    counting = render.uses_counter(design)
    counter = int(store.load_config().get("counter", 1) or 1)
    jobs = []
    for values, qty in plan:
        try:
            if counting:
                for _ in range(qty):
                    jobs.append((render_for_print(design, {**values, "counter": counter}), 1))
                    counter += 1
            else:
                jobs.append((render_for_print(design, values), qty))
        except render.DesignError as e:
            raise render.DesignError(f"Row {values['n']}: {e}" if rows is not None else str(e))
        if len(jobs) > 3000:
            raise bulk.BulkError("That is more than 3000 labels in one job; split it up")
    labels = sum(c for _, c in jobs)
    history = {"title": title or "", "labels": labels, "design": design, "copies": copies, "copies_column": copies_column,
               "data": data if rows is None else None, "rows": len(rows) if rows is not None else None,
               "row_data": rows if rows is not None else None}
    return Prepared(jobs, labels, counter if counting else None, history)


async def run(prepared: Prepared, density: int | None = None, on_progress=None) -> int:
    """Print a prepared job, then advance the counter and add it to the history."""
    done = await print_bitmaps(prepared.jobs, density, on_progress)
    if prepared.next_counter is not None:
        cfg = store.load_config()
        cfg["counter"] = prepared.next_counter
        store.save_config(cfg)
    try:
        thumb = prepared.jobs[0][0].copy()
        thumb.thumbnail((240, 240))
        store.add_history(prepared.history, render.png_bytes(thumb))
    except Exception:
        pass  # history is a convenience; never fail a finished print over it
    return done


async def print_design(design: dict, copies: int = 1, data: dict | None = None, density: int | None = None, on_progress=None, title=None) -> int:
    return await run(prepare(design, copies, data, title=title), density, on_progress)


def bulk_bitmaps(design: dict, rows: list[dict], copies: int = 1, copies_column: str | None = None):
    return prepare(design, copies, rows=rows, copies_column=copies_column).jobs


async def print_bulk(design, rows, copies=1, copies_column=None, density=None, on_progress=None, title=None) -> int:
    return await run(prepare(design, copies, rows=rows, copies_column=copies_column, title=title), density, on_progress)


async def reprint(entry_id: str, density: int | None = None, on_progress=None) -> int:
    e = store.load_history(entry_id)
    return await run(prepare(e["design"], e.get("copies") or 1, e.get("data"), e.get("row_data"), e.get("copies_column"), e.get("title")), density, on_progress)


def export_pdf(images: list[Image.Image]) -> bytes:
    """One label per page at true size (203 dpi)."""
    import io

    pages = [i.convert("L") for i in images]
    buf = io.BytesIO()
    pages[0].save(buf, "PDF", resolution=203.2, save_all=True, append_images=pages[1:])
    return buf.getvalue()


def alignment_design(width_mm: float, height_mm: float, rotate: int = 0) -> dict:
    """A test label: frame 1 mm from every edge, centre cross and corner letters."""
    w, h = float(width_mm), float(height_mm)
    c = min(w, h) * 0.18
    return {
        "label": {"width_mm": w, "height_mm": h, "rotate": rotate},
        "elements": [
            {"type": "rect", "x": 1, "y": 1, "w": w - 2, "h": h - 2, "line_width": 0.25},
            {"type": "line", "x": w / 2 - 4, "y": h / 2 - 0.5, "w": 8, "h": 1, "direction": "horizontal", "line_width": 0.25},
            {"type": "line", "x": w / 2 - 0.5, "y": h / 2 - 4, "w": 1, "h": 8, "direction": "vertical", "line_width": 0.25},
            {"type": "text", "text": "TOP", "x": w / 2 - 6, "y": 1.5, "w": 12, "h": c * 0.7, "bold": True},
            {"type": "text", "text": "L", "x": 1.5, "y": h / 2 - c / 2, "w": c, "h": c, "bold": True},
            {"type": "text", "text": "R", "x": w - 1.5 - c, "y": h / 2 - c / 2, "w": c, "h": c, "bold": True},
            {"type": "text", "text": "The frame should sit 1 mm from every edge", "x": 3, "y": h - 1.5 - c * 0.6, "w": w - 6, "h": c * 0.6},
        ],
    }


def image_design(src: str, width_mm: float, height_mm: float, fit="contain", mode="dither", rotate=0) -> dict:
    """A design that is just one picture filling the label."""
    return {
        "label": {"width_mm": width_mm, "height_mm": height_mm, "rotate": rotate},
        "elements": [{"type": "image", "src": src, "x": 0, "y": 0, "w": width_mm, "h": height_mm, "fit": fit, "mode": mode}],
    }


__all__ = [
    "PrinterError",
    "Prepared",
    "alignment_design",
    "export_pdf",
    "prepare",
    "reprint",
    "run",
    "bulk_bitmaps",
    "current_model",
    "image_design",
    "preview",
    "print_bulk",
    "print_design",
    "print_bitmaps",
    "printer_status",
    "render_for_print",
    "scan_printers",
    "select_printer",
]

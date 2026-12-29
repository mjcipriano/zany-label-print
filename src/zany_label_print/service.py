"""What the app, the MCP connector and the command line all do: preview and print."""
from __future__ import annotations

import asyncio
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


async def print_design(design: dict, copies: int = 1, data: dict | None = None, density: int | None = None, on_progress=None) -> int:
    if not 1 <= copies <= 500:
        raise ValueError("copies must be between 1 and 500")
    return await print_bitmaps([(render_for_print(design, data), copies)], density, on_progress)


def bulk_bitmaps(design: dict, rows: list[dict], copies: int = 1, copies_column: str | None = None):
    """Render every row up front so a bad row stops the job before any label is used."""
    jobs = []
    for values, qty in bulk.plan(rows, copies, copies_column):
        try:
            jobs.append((render_for_print(design, values), qty))
        except render.DesignError as e:
            raise render.DesignError(f"Row {values['n']}: {e}")
    if not jobs:
        raise bulk.BulkError("Nothing to print: no rows with copies above zero")
    return jobs


async def print_bulk(design, rows, copies=1, copies_column=None, density=None, on_progress=None) -> int:
    return await print_bitmaps(bulk_bitmaps(design, rows, copies, copies_column), density, on_progress)


def image_design(src: str, width_mm: float, height_mm: float, fit="contain", mode="dither", rotate=0) -> dict:
    """A design that is just one picture filling the label."""
    return {
        "label": {"width_mm": width_mm, "height_mm": height_mm, "rotate": rotate},
        "elements": [{"type": "image", "src": src, "x": 0, "y": 0, "w": width_mm, "h": height_mm, "fit": fit, "mode": mode}],
    }


__all__ = [
    "PrinterError",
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

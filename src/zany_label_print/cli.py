"""Command line: `zany-label-print` opens the designer; subcommands do the rest."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from . import __version__


def _load_design(arg: str) -> dict:
    from . import store

    path = Path(arg)
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    try:
        return store.load_design(arg)
    except KeyError:
        sys.exit(f"No design file, saved design or template called {arg!r}")


def _values(pairs: list[str]) -> dict:
    out = {}
    for pair in pairs or []:
        key, sep, value = pair.partition("=")
        if not sep:
            sys.exit(f"--set expects name=value, got {pair!r}")
        out[key] = value
    return out


def main(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(prog="zany-label-print", description="Design and print labels on Niimbot printers.")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("app", help="open the label designer (the default)")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--browser", action="store_true", help="use the web browser instead of the app window")
    p.add_argument("--no-browser", action="store_true", help="only start the local server")

    sub.add_parser("mcp", help="run the MCP connector for AI agents (stdio)")
    sub.add_parser("scan", help="look for printers nearby")
    sub.add_parser("status", help="battery, lid and label roll of the chosen printer")

    p = sub.add_parser("use", help="choose the printer to use")
    p.add_argument("address")
    p.add_argument("--name")
    p.add_argument("--model")

    p = sub.add_parser("print", help="print a design (file, saved design or template name)")
    p.add_argument("design")
    p.add_argument("--copies", type=int, default=1)
    p.add_argument("--set", action="append", metavar="NAME=VALUE", help="fill a {{placeholder}}")
    p.add_argument("--data", help="CSV or Excel file: one label per row")
    p.add_argument("--copies-column")
    p.add_argument("--density", type=int)

    p = sub.add_parser("print-image", help="print a picture file")
    p.add_argument("image")
    p.add_argument("--width-mm", type=float, default=50)
    p.add_argument("--height-mm", type=float, default=30)
    p.add_argument("--copies", type=int, default=1)
    p.add_argument("--fit", default="contain", choices=["contain", "cover", "stretch"])
    p.add_argument("--mode", default="dither", choices=["dither", "threshold"])
    p.add_argument("--rotate", type=int, default=0, choices=[0, 90, 180, 270])

    p = sub.add_parser("render", help="save a design as a PNG without printing")
    p.add_argument("design")
    p.add_argument("-o", "--out", default="label.png")
    p.add_argument("--set", action="append", metavar="NAME=VALUE")

    args = parser.parse_args(argv)
    command = args.command or "app"

    if command == "app":
        port = getattr(args, "port", 8765)
        if getattr(args, "browser", False) or getattr(args, "no_browser", False):
            from .app import run

            return run(port, not getattr(args, "no_browser", False))
        from .desktop import main as desktop_main

        return desktop_main(port)
    if command == "mcp":
        from .mcp_server import main as mcp_main

        return mcp_main()

    from . import bulk, render, service

    try:
        if command == "scan":
            found = asyncio.run(service.scan_printers())
            for d in found:
                print(f"{d['name']:<24} {d['address']}  model {d['model']}  signal {d['rssi']}")
            if not found:
                print("No printer found. Is it switched on and not connected to the phone app?")
        elif command == "status":
            print(json.dumps(asyncio.run(service.printer_status()), indent=2))
        elif command == "use":
            print(json.dumps(service.select_printer(args.address, args.name, args.model), indent=2))
        elif command == "render":
            image, warnings = service.preview(_load_design(args.design), _values(args.set) or None)
            image.save(args.out)
            print(f"Saved {args.out} ({image.width}x{image.height} dots)")
            for w in warnings:
                print("warning:", w, file=sys.stderr)
        elif command == "print":
            design = _load_design(args.design)
            show = lambda done, total: print(f"\r{done}/{total}", end="", flush=True)
            if args.data:
                n = asyncio.run(service.print_bulk(design, bulk.parse_file(args.data), args.copies, args.copies_column, args.density, show))
            else:
                n = asyncio.run(service.print_design(design, args.copies, _values(args.set), args.density, show))
            print(f"\rPrinted {n} label(s)")
        elif command == "print-image":
            design = service.image_design(str(Path(args.image).resolve()), args.width_mm, args.height_mm, args.fit, args.mode, args.rotate)
            print(f"Printed {asyncio.run(service.print_design(design, args.copies))} label(s)")
    except (service.PrinterError, render.DesignError, bulk.BulkError, ValueError) as e:
        sys.exit(f"Error: {e}")


if __name__ == "__main__":
    main()

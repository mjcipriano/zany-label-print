"""The designer app: a small local web server whose page opens in your browser."""
from __future__ import annotations

import asyncio
import base64
import itertools
import socket
import threading
import webbrowser
from pathlib import Path

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import __version__, bulk, fonts, icons, protocol, render, service, store
from .printer import PrinterError

WEB = Path(__file__).parent / "web"
USER_ERRORS = (render.DesignError, bulk.BulkError, PrinterError, ValueError, KeyError)

_jobs: dict[int, dict] = {}
_job_ids = itertools.count(1)


def _error(e: Exception, status: int = 400) -> JSONResponse:
    msg = e.args[0] if isinstance(e, KeyError) and e.args else str(e)
    return JSONResponse({"error": str(msg) or type(e).__name__}, status_code=status)


class LocalOnly(BaseHTTPMiddleware):
    """Refuse requests that come from other websites or other host names."""

    async def dispatch(self, request: Request, call_next):
        host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]")
        if host not in ("127.0.0.1", "localhost", "::1"):
            return JSONResponse({"error": "local access only"}, status_code=403)
        origin = request.headers.get("origin")
        if origin and origin.split("://", 1)[-1].rsplit(":", 1)[0].strip("[]") not in ("127.0.0.1", "localhost", "::1"):
            return JSONResponse({"error": "local access only"}, status_code=403)
        return await call_next(request)


def _state() -> dict:
    cfg = store.load_config()
    model = service.current_model()
    return {
        "version": __version__,
        "config": cfg,
        "model": {"name": model.name, "head_mm": round(model.head_mm, 1), "max_density": model.max_density, "verified": model.verified},
        "models": [{"name": m.name, "verified": m.verified, "head_mm": round(m.head_mm, 1)} for m in protocol.MODELS.values()],
        "label_sizes": render.LABEL_SIZES,
        "templates": store.list_templates(),
        "designs": store.list_designs(),
    }


async def index(request):
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})


async def api_state(request):
    return JSONResponse(_state())


async def api_fonts(request):
    return JSONResponse({"fonts": await asyncio.to_thread(fonts.list_fonts)})


async def api_config(request: Request):
    body = await request.json()
    cfg = store.load_config()
    try:
        if "density" in body:
            cfg["density"] = max(1, min(5, int(body["density"])))
        for key in ("offset_x_mm", "offset_y_mm"):
            if key in body:
                cfg[key] = max(-10.0, min(10.0, float(body[key])))
    except (TypeError, ValueError) as e:
        return _error(e)
    store.save_config(cfg)
    return JSONResponse(_state())


async def api_render(request: Request):
    body = await request.json()
    try:
        design = body.get("design") or {}
        image, warnings = await asyncio.to_thread(service.preview, design, body.get("data"))
    except USER_ERRORS as e:
        return _error(e)
    return JSONResponse(
        {
            "image": "data:image/png;base64," + base64.b64encode(render.png_bytes(image)).decode(),
            "width": image.width,
            "height": image.height,
            "warnings": warnings,
            "placeholders": render.placeholders(design),
        }
    )


async def api_icons(request: Request):
    q = request.query_params.get("q", "")
    return JSONResponse({"names": icons.search(q, 240), "total": len(icons.codepoints())})


async def api_icon(request: Request):
    try:
        img = icons.render(request.path_params["name"], int(request.query_params.get("size", 40)))
    except ValueError as e:
        return _error(e, 404)
    return Response(render.png_bytes(img), media_type="image/png", headers={"Cache-Control": "max-age=86400"})


async def api_designs(request: Request):
    if request.method == "POST":
        body = await request.json()
        try:
            name = store.save_design(body.get("name", ""), body.get("design") or {})
        except USER_ERRORS as e:
            return _error(e)
        return JSONResponse({"name": name, "designs": store.list_designs()})
    return JSONResponse({"designs": store.list_designs(), "templates": store.list_templates()})


async def api_design(request: Request):
    name = request.path_params["name"]
    try:
        if request.method == "DELETE":
            store.delete_design(name)
            return JSONResponse({"designs": store.list_designs()})
        return JSONResponse({"name": name, "design": store.load_design(name)})
    except USER_ERRORS as e:
        return _error(e, 404)


async def api_bulk_parse(request: Request):
    body = await request.json()
    try:
        if body.get("xlsx"):
            rows = bulk.parse_xlsx(base64.b64decode(body["xlsx"].split(",", 1)[-1]))
        elif body.get("sequence"):
            s = body["sequence"]
            rows = bulk.sequence(int(s.get("start", 1)), int(s.get("count", 10)), int(s.get("step", 1)), int(s.get("pad", 0)), str(s.get("prefix", "")), str(s.get("suffix", "")))
        else:
            rows = bulk.parse_text(body.get("text", ""))
    except USER_ERRORS as e:
        return _error(e)
    return JSONResponse({"columns": list(rows[0].keys()), "rows": rows})


async def api_scan(request: Request):
    try:
        found = await service.scan_printers(include_unknown=request.query_params.get("all") == "1")
    except Exception as e:
        return _error(PrinterError(f"Bluetooth scan failed: {e}. Is Bluetooth switched on?"), 500)
    return JSONResponse({"printers": found})


async def api_select(request: Request):
    body = await request.json()
    try:
        service.select_printer(body.get("address"), body.get("name"), body.get("model"))
    except USER_ERRORS as e:
        return _error(e)
    return JSONResponse(_state())


async def api_status(request: Request):
    try:
        return JSONResponse(await service.printer_status())
    except PrinterError as e:
        return _error(e, 503)
    except Exception as e:
        return _error(PrinterError(f"Bluetooth problem: {e}"), 503)


async def _run_job(job: dict, jobs):
    def progress(done, total):
        job["done"], job["total"] = done, total

    try:
        job["done"] = 0
        await service.print_bitmaps(jobs, job.get("density"), progress)
        job["state"] = "done"
    except asyncio.CancelledError:
        job["state"], job["error"] = "cancelled", "Stopped"
    except PrinterError as e:
        job["state"], job["error"] = "error", str(e)
    except Exception as e:
        job["state"], job["error"] = "error", f"Bluetooth problem: {e}"


async def api_print(request: Request):
    body = await request.json()
    design = body.get("design") or {}
    try:
        copies = int(body.get("copies", 1))
        if not 1 <= copies <= 500:
            raise ValueError("Copies must be between 1 and 500")
        if body.get("rows") is not None:
            jobs = await asyncio.to_thread(service.bulk_bitmaps, design, body["rows"], copies, body.get("copies_column") or None)
        else:
            jobs = [(await asyncio.to_thread(service.render_for_print, design, body.get("data")), copies)]
    except USER_ERRORS as e:
        return _error(e)
    if any(j["state"] == "printing" for j in _jobs.values()):
        return _error(PrinterError("A print job is already running"), 409)
    job = {"id": next(_job_ids), "state": "printing", "done": 0, "total": sum(c for _, c in jobs), "error": None, "density": body.get("density")}
    _jobs[job["id"]] = job
    job["task"] = asyncio.create_task(_run_job(job, jobs))
    return JSONResponse({k: v for k, v in job.items() if k != "task"})


async def api_job(request: Request):
    job = _jobs.get(int(request.path_params["id"]))
    if not job:
        return _error(KeyError("No such job"), 404)
    if request.method == "DELETE" and job["state"] == "printing":
        job["task"].cancel()
    return JSONResponse({k: v for k, v in job.items() if k != "task"})


def create_app() -> Starlette:
    routes = [
        Route("/", index),
        Route("/api/state", api_state),
        Route("/api/fonts", api_fonts),
        Route("/api/config", api_config, methods=["POST"]),
        Route("/api/render", api_render, methods=["POST"]),
        Route("/api/icons", api_icons),
        Route("/api/icon/{name}.png", api_icon),
        Route("/api/designs", api_designs, methods=["GET", "POST"]),
        Route("/api/designs/{name}", api_design, methods=["GET", "DELETE"]),
        Route("/api/bulk/parse", api_bulk_parse, methods=["POST"]),
        Route("/api/printers/scan", api_scan),
        Route("/api/printer/select", api_select, methods=["POST"]),
        Route("/api/printer/status", api_status),
        Route("/api/print", api_print, methods=["POST"]),
        Route("/api/jobs/{id:int}", api_job, methods=["GET", "DELETE"]),
        Mount("/static", StaticFiles(directory=WEB), name="static"),
    ]
    return Starlette(routes=routes, middleware=[Middleware(LocalOnly)])


def _free_port(preferred: int) -> int:
    for port in range(preferred, preferred + 20):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise SystemExit(f"No free port between {preferred} and {preferred + 19}")


def run(port: int = 8765, open_browser: bool = True):
    import uvicorn

    port = _free_port(port)
    url = f"http://127.0.0.1:{port}/"
    print(f"Zany Label Print is running at {url}\nKeep this window open while you use it. Press Ctrl+C to quit.", flush=True)
    if open_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    uvicorn.run(create_app(), host="127.0.0.1", port=port, log_level="warning")

"""Settings and saved designs, kept as JSON files in the user's profile."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

TEMPLATES_DIR = Path(__file__).parent / "assets" / "templates"

DEFAULT_CONFIG = {
    "printer": {"address": None, "name": None, "model": None},
    "density": 3,
    "offset_x_mm": 0.0,
    "offset_y_mm": 0.0,
    "counter": 1,
}
HISTORY_KEEP = 60


def data_dir() -> Path:
    if override := os.environ.get("ZANY_LABEL_PRINT_HOME"):
        base = Path(override)
    elif sys.platform == "win32":
        # not AppData: Windows gives packaged apps (Claude Desktop) a private copy of it,
        # so the MCP connector and the designer would not see each other's files
        base = Path.home() / ".zany-label-print"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "zany-label-print"
    (base / "designs").mkdir(parents=True, exist_ok=True)
    (base / "history").mkdir(parents=True, exist_ok=True)
    return base


def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        saved = json.loads((data_dir() / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return cfg
    for key, value in saved.items():
        if key == "printer" and isinstance(value, dict):
            cfg["printer"].update(value)
        elif key in cfg:
            cfg[key] = value
    return cfg


def save_config(cfg: dict) -> dict:
    (data_dir() / "config.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return cfg


def _slug(name: str) -> str:
    slug = re.sub(r"[^\w .()-]+", "", str(name)).strip(" .")[:80]
    if not slug:
        raise ValueError("Give the design a name (letters, numbers, spaces)")
    return slug


def _title(path: Path) -> str:
    return path.stem


def list_designs() -> list[str]:
    return sorted((_title(p) for p in (data_dir() / "designs").glob("*.json")), key=str.lower)


def list_templates() -> list[str]:
    return sorted((_title(p) for p in TEMPLATES_DIR.glob("*.json")), key=str.lower)


def load_design(name: str) -> dict:
    """A saved design by name; falls back to the built-in template of that name."""
    for folder in (data_dir() / "designs", TEMPLATES_DIR):
        path = folder / f"{_slug(name)}.json"
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
    raise KeyError(f"No design or template named {name!r}")


def save_design(name: str, design: dict) -> str:
    slug = _slug(name)
    (data_dir() / "designs" / f"{slug}.json").write_text(json.dumps(design, indent=1), encoding="utf-8")
    return slug


def delete_design(name: str) -> bool:
    path = data_dir() / "designs" / f"{_slug(name)}.json"
    if path.is_file():
        path.unlink()
        return True
    return False


# ---------------------------------------------------------------- print history


def add_history(entry: dict, thumbnail_png: bytes | None = None) -> dict:
    """Remember a finished print job so it can be printed again. Keeps the newest HISTORY_KEEP."""
    import time

    folder = data_dir() / "history"
    entry = {**entry, "id": f"{int(time.time() * 1000)}", "time": time.strftime("%Y-%m-%d %H:%M")}
    (folder / f"{entry['id']}.json").write_text(json.dumps(entry), encoding="utf-8")
    if thumbnail_png:
        (folder / f"{entry['id']}.png").write_bytes(thumbnail_png)
    for old in sorted(folder.glob("*.json"), reverse=True)[HISTORY_KEEP:]:
        old.unlink(missing_ok=True)
        old.with_suffix(".png").unlink(missing_ok=True)
    return entry


def list_history() -> list[dict]:
    """Newest first, without the designs themselves."""
    out = []
    for path in sorted((data_dir() / "history").glob("*.json"), reverse=True):
        try:
            e = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out.append({k: e.get(k) for k in ("id", "time", "title", "labels", "rows")})
    return out


def load_history(entry_id: str) -> dict:
    path = data_dir() / "history" / f"{re.sub(r'[^0-9]', '', str(entry_id))}.json"
    if not path.is_file():
        raise KeyError("That print is no longer in the history")
    return json.loads(path.read_text(encoding="utf-8"))


def history_thumbnail(entry_id: str) -> bytes | None:
    path = data_dir() / "history" / f"{re.sub(r'[^0-9]', '', str(entry_id))}.png"
    return path.read_bytes() if path.is_file() else None


def clear_history():
    for path in (data_dir() / "history").glob("*"):
        path.unlink(missing_ok=True)

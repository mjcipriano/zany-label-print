"""Bulk data: tables (CSV, pasted text, Excel) turned into one row of values per label."""
from __future__ import annotations

import csv
import io
from pathlib import Path

MAX_ROWS = 2000
COPIES_COLUMNS = ("copies", "qty", "quantity", "count")


class BulkError(ValueError):
    pass


def _clean(rows: list[list]) -> list[dict]:
    rows = [r for r in rows if any(str(c or "").strip() for c in r)]
    if not rows:
        raise BulkError("The table is empty")
    header = [str(c or "").strip() or f"column{i + 1}" for i, c in enumerate(rows[0])]
    if len(rows) == 1:
        raise BulkError("The table needs a header row followed by at least one data row")
    out = []
    for r in rows[1:]:
        cells = ["" if c is None else str(c).strip() for c in r]
        cells += [""] * (len(header) - len(cells))
        out.append(dict(zip(header, cells)))
    if len(out) > MAX_ROWS:
        raise BulkError(f"Too many rows ({len(out)}); the limit is {MAX_ROWS} per job")
    return out


def parse_text(text: str) -> list[dict]:
    """CSV, tab- or semicolon-separated text with a header row (as pasted from a spreadsheet)."""
    text = text.lstrip("\ufeff").strip("\r\n")
    if not text.strip():
        raise BulkError("The table is empty")
    first = text.splitlines()[0]
    delimiter = max(("\t", ";", ","), key=first.count)
    if first.count(delimiter) == 0:
        delimiter = ","
    return _clean(list(csv.reader(io.StringIO(text), delimiter=delimiter)))


def parse_xlsx(data: bytes) -> list[dict]:
    from openpyxl import load_workbook

    try:
        ws = load_workbook(io.BytesIO(data), read_only=True, data_only=True).active
    except Exception as e:
        raise BulkError(f"Could not read the Excel file: {e}")
    return _clean([list(r) for r in ws.iter_rows(values_only=True)])


def parse_file(path: str) -> list[dict]:
    p = Path(path).expanduser()
    if not p.is_file():
        raise BulkError(f"File not found: {path}")
    if p.suffix.lower() in (".xlsx", ".xlsm"):
        return parse_xlsx(p.read_bytes())
    return parse_text(p.read_text(encoding="utf-8-sig", errors="replace"))


def sequence(start: int = 1, count: int = 10, step: int = 1, pad: int = 0, prefix: str = "", suffix: str = "") -> list[dict]:
    """Rows with a single 'value' column, e.g. BOX-001, BOX-002, ..."""
    if not 1 <= count <= MAX_ROWS:
        raise BulkError(f"count must be between 1 and {MAX_ROWS}")
    return [{"value": f"{prefix}{start + i * step:0{max(0, pad)}d}{suffix}"} for i in range(count)]


def plan(rows: list[dict], copies: int = 1, copies_column: str | None = None) -> list[tuple[dict, int]]:
    """(values, copies) per label; values gain 'n', the row number from 1."""
    out = []
    for n, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise BulkError("Each row must be an object of column name to value")
        qty = copies
        if copies_column:
            raw = next((v for k, v in row.items() if str(k).strip().lower() == copies_column.strip().lower()), "")
            if str(raw).strip():
                try:
                    qty = int(float(raw))
                except ValueError:
                    raise BulkError(f"Row {n}: {copies_column} is {raw!r}, expected a number")
        if qty < 0 or qty > 500:
            raise BulkError(f"Row {n}: copies must be between 0 and 500")
        if qty:
            out.append(({"n": n, **row}, qty))
    return out

"""Niimbot wire protocol: packet framing, printer models and image row encoding.

Packet layout: 55 55 <type> <len> <data...> <xor checksum> AA AA.
Sequences follow AndBondStyle/niimprint ("classic") and MultiMote/niimbluelib ("b1").
"""
from __future__ import annotations

import re
import struct
from dataclasses import dataclass

from PIL import Image

# request codes
GET_INFO = 0x40
GET_RFID = 0x1A
HEARTBEAT = 0xDC
SET_LABEL_TYPE = 0x23
SET_DENSITY = 0x21
PRINT_START = 0x01
PRINT_END = 0xF3
PAGE_START = 0x03
PAGE_END = 0xE3
SET_PAGE_SIZE = 0x13
PRINT_STATUS = 0xA3
ROW_EMPTY = 0x84
ROW_BITMAP = 0x85
ERROR_REPLY = 0xDB


@dataclass(frozen=True)
class Model:
    name: str
    head_px: int  # printable dots across the print head
    dpi: int
    protocol: str  # "b1" or "classic"
    max_density: int
    verified: bool  # tested on real hardware by this project

    @property
    def head_mm(self) -> float:
        return self.head_px / (self.dpi / 25.4)


MODELS: dict[str, Model] = {
    m.name: m
    for m in (
        Model("B1", 384, 203, "b1", 5, True),
        Model("B21", 384, 203, "classic", 5, False),
        Model("B18", 96, 203, "classic", 3, False),
        Model("D11", 96, 203, "classic", 3, False),
        Model("D110", 96, 203, "classic", 3, False),
    )
}
DEFAULT_MODEL = "B1"
_NAME_RE = re.compile(r"^(B1|B21|B18|D110|D11)(?![0-9])", re.I)


def guess_model(bluetooth_name: str | None) -> str | None:
    """Model name from a Bluetooth name such as 'B1-I704121681'."""
    m = _NAME_RE.match(bluetooth_name or "")
    return m.group(1).upper() if m else None


def packet(kind: int, data: bytes = b"\x01") -> bytes:
    if len(data) > 255:
        raise ValueError("packet payload too long")
    checksum = kind ^ len(data)
    for b in data:
        checksum ^= b
    return bytes((0x55, 0x55, kind, len(data), *data, checksum, 0xAA, 0xAA))


def take_packets(buf: bytearray) -> list[tuple[int, bytes]]:
    """Remove and return every complete packet at the front of buf."""
    out = []
    while True:
        start = buf.find(b"\x55\x55")
        if start < 0:
            # keep a trailing 0x55 that may be the first half of a header
            del buf[: len(buf) - 1 if buf.endswith(b"\x55") else len(buf)]
            return out
        del buf[:start]
        if len(buf) < 4 or len(buf) < buf[3] + 7:
            return out
        n = buf[3] + 7
        raw = bytes(buf[:n])
        del buf[:n]
        out.append((raw[2], raw[4:-3]))


def to_rows(image: Image.Image) -> tuple[int, int, list[bytes]]:
    """(width, height, rows) with one packed byte string per row; set bit = black dot."""
    mono = image.convert("L").point(lambda v: 255 if v < 128 else 0).convert("1")
    width_bytes = (mono.width + 7) // 8
    raw = mono.tobytes()
    rows = [raw[i * width_bytes : (i + 1) * width_bytes] for i in range(mono.height)]
    return mono.width, mono.height, rows


def row_packets(rows: list[bytes], head_px: int) -> list[bytes]:
    """Encode rows, merging identical consecutive rows and skipping blank ones."""
    third = max(1, head_px // 8 // 3)
    out = []
    y = 0
    while y < len(rows):
        row = rows[y]
        repeat = 1
        while y + repeat < len(rows) and rows[y + repeat] == row and repeat < 255:
            repeat += 1
        if not any(row):
            out.append(packet(ROW_EMPTY, struct.pack(">HB", y, repeat)))
        else:
            if len(row) <= third * 3:
                counts = [
                    min(255, sum(b.bit_count() for b in row[i * third : (i + 1) * third])) for i in range(3)
                ]
            else:  # does not split into thirds: send the total instead
                total = sum(b.bit_count() for b in row)
                counts = [0, total & 0xFF, (total >> 8) & 0xFF]
            out.append(packet(ROW_BITMAP, struct.pack(">H3BB", y, *counts, repeat) + row))
        y += repeat
    return out


def parse_rfid(d: bytes) -> dict | None:
    """Label roll tag: None when the printer sees no tagged roll."""
    if not d or d[0] == 0:
        return None
    try:
        i = 8
        n = d[i]
        barcode = d[i + 1 : i + 1 + n].decode()
        i += 1 + n
        n = d[i]
        serial = d[i + 1 : i + 1 + n].decode()
        i += 1 + n
        total, used, kind = struct.unpack(">HHB", d[i : i + 5])
        return {
            "barcode": barcode,
            "serial": serial,
            "labels_total": total,
            "labels_used": used,
            "labels_left": max(0, total - used),
            "type": kind,
        }
    except Exception:
        return {"raw": d.hex(":")}


def parse_heartbeat(d: bytes) -> dict:
    lid = power = paper = None
    if len(d) == 20:
        paper = d[18]
    elif len(d) == 13:
        lid, power, paper = d[9], d[10], d[11]
    elif len(d) == 19:
        lid, power, paper = d[15], d[16], d[17]
    elif len(d) == 10:
        lid, power = d[8], d[9]
    elif len(d) == 9:
        lid = d[8]
    out = {}
    if lid is not None:
        out["lid_closed"] = lid == 0
    if power is not None:
        out["battery_level"] = power  # 0-4
    if paper is not None:
        out["paper_loaded"] = paper == 0
    return out

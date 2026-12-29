"""Bluetooth LE connection to a Niimbot printer."""
from __future__ import annotations

import asyncio
import struct
from typing import Callable

from bleak import BleakClient, BleakScanner
from PIL import Image

from . import protocol as p


class PrinterError(RuntimeError):
    pass


async def scan(timeout: float = 6.0, include_unknown: bool = False) -> list[dict]:
    """Nearby printers, strongest signal first."""
    found = await BleakScanner.discover(timeout=timeout, return_adv=True)
    out = []
    for device, adv in found.values():
        name = device.name or adv.local_name
        if not name:
            continue
        model = p.guess_model(name)
        if model or include_unknown:
            out.append({"name": name, "address": device.address, "model": model, "rssi": adv.rssi})
    return sorted(out, key=lambda d: -(d["rssi"] or -999))


class Printer:
    def __init__(self, client: BleakClient, char, model: p.Model, name: str):
        self.client = client
        self.char = char
        self.model = model
        self.name = name
        self._buf = bytearray()
        self._packets: asyncio.Queue = asyncio.Queue()

    @classmethod
    async def connect(
        cls, address: str | None = None, name: str | None = None, model: str | None = None, timeout: float = 20.0
    ) -> "Printer":
        """Connect by address, by exact name, or to the first printer that looks like a Niimbot."""

        def match(device, adv):
            dev_name = device.name or adv.local_name or ""
            if address:
                return device.address.upper() == address.upper()
            if name:
                return dev_name == name
            return p.guess_model(dev_name) is not None

        device = await BleakScanner.find_device_by_filter(match, timeout=timeout)
        if device is None:
            raise PrinterError(
                "Printer not found. Check that it is switched on, in range, and not connected "
                "to the phone app or another program."
            )
        client = BleakClient(device)
        try:
            await client.connect()
        except Exception as e:
            raise PrinterError(f"Could not connect to {device.name or device.address}: {e}") from e
        char = next(
            (
                c
                for s in client.services
                for c in s.characteristics
                if "notify" in c.properties and "write-without-response" in c.properties
            ),
            None,
        )
        if char is None:
            await client.disconnect()
            raise PrinterError("Connected, but this device does not look like a Niimbot printer.")
        model_name = model or p.guess_model(device.name) or p.DEFAULT_MODEL
        if model_name not in p.MODELS:
            await client.disconnect()
            raise PrinterError(f"Unknown printer model {model_name!r}. Known: {', '.join(p.MODELS)}")
        self = cls(client, char, p.MODELS[model_name], device.name or device.address)
        await client.start_notify(char, self._on_data)
        return self

    async def close(self):
        try:
            await self.client.disconnect()
        except Exception:
            pass

    def _on_data(self, _, data: bytearray):
        self._buf.extend(data)
        for item in p.take_packets(self._buf):
            self._packets.put_nowait(item)

    async def _write(self, raw: bytes):
        chunk = max(20, self.client.mtu_size - 3)
        for i in range(0, len(raw), chunk):
            await self.client.write_gatt_char(self.char, raw[i : i + chunk], response=False)

    async def ask(self, kind: int, data: bytes = b"\x01", resp_offset: int = 1, timeout: float = 2.0):
        """Send a command and return its reply payload, or None on timeout."""
        while not self._packets.empty():
            self._packets.get_nowait()
        await self._write(p.packet(kind, data))
        want = kind + resp_offset
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while (left := deadline - loop.time()) > 0:
            try:
                got, payload = await asyncio.wait_for(self._packets.get(), left)
            except asyncio.TimeoutError:
                return None
            if got == p.ERROR_REPLY:
                raise PrinterError(f"Printer rejected command 0x{kind:02x}")
            if got == want:
                return payload
        return None

    async def _must(self, what: str, kind: int, data: bytes = b"\x01", resp_offset: int = 1) -> bytes:
        r = await self.ask(kind, data, resp_offset)
        if r is None:
            raise PrinterError(f"The printer did not answer ({what})")
        return r

    async def status(self) -> dict:
        out: dict = {"name": self.name, "address": self.client.address, "model": self.model.name}
        for key, field in ((9, "firmware"), (10, "battery_level"), (12, "hardware")):
            r = await self.ask(p.GET_INFO, bytes((key,)), key)
            if r is not None:
                v = int.from_bytes(r, "big")
                out[field] = v / 100 if field != "battery_level" else v
        hb = await self.ask(p.HEARTBEAT)
        if hb is not None:
            out.update(p.parse_heartbeat(hb))
        rfid = await self.ask(p.GET_RFID)
        if rfid is not None:
            out["label_roll"] = p.parse_rfid(rfid)
        if "battery_level" in out:
            out["battery_percent"] = min(100, out["battery_level"] * 25)
        return out

    async def print_image(
        self,
        image: Image.Image,
        density: int = 3,
        copies: int = 1,
        on_progress: Callable[[int, int], None] | None = None,
    ):
        """Print a monochrome image; its width runs across the print head."""
        if image.width > self.model.head_px:
            raise PrinterError(
                f"Image is {image.width} dots wide but the {self.model.name} prints at most {self.model.head_px}."
            )
        if copies < 1:
            return
        density = max(1, min(self.model.max_density, int(density)))
        width, height, rows = p.to_rows(image)
        packets = p.row_packets(rows, self.model.head_px)
        if self.model.protocol == "b1":
            await self._print_b1(width, height, packets, density, copies, on_progress)
        else:
            for n in range(copies):
                await self._print_classic(width, height, packets, density)
                if on_progress:
                    on_progress(n + 1, copies)

    async def _send_rows(self, packets: list[bytes]):
        for i, raw in enumerate(packets, 1):
            await self._write(raw)
            if i % 8 == 0:
                await asyncio.sleep(0.01)

    async def _end_page(self):
        for _ in range(50):
            r = await self.ask(p.PAGE_END)
            if r and r[0]:
                return
            await asyncio.sleep(0.1)
        raise PrinterError("The printer did not accept the label data")

    async def _wait_printed(self, pages: int, on_progress=None):
        """Poll status (page number, print %, feed %) until every page is out."""
        last = 0
        silent = 0
        for _ in range(200 * pages):
            st = await self.ask(p.PRINT_STATUS, resp_offset=16)
            if st is None or len(st) < 4:
                silent += 1
                if silent > 10:
                    raise PrinterError("Lost contact with the printer while printing")
            else:
                silent = 0
                page, printed, fed = struct.unpack(">HBB", st[:4])
                if on_progress and page != last:
                    on_progress(min(page, pages), pages)
                    last = page
                if page >= pages and printed == 100 and fed == 100:
                    return
            await asyncio.sleep(0.2)
        raise PrinterError("Timed out waiting for the printer to finish (out of labels, or lid open?)")

    async def _print_b1(self, width, height, packets, density, copies, on_progress):
        await self._must("set density", p.SET_DENSITY, bytes((density,)), 16)
        await self._must("set label type", p.SET_LABEL_TYPE, b"\x01", 16)
        await self._must("start print", p.PRINT_START, struct.pack(">H4xB", copies, 0))
        try:
            await self._must("start page", p.PAGE_START)
            await self._must("set page size", p.SET_PAGE_SIZE, struct.pack(">HHH", height, width, copies))
            await self._send_rows(packets)
            await self._end_page()
            await self._wait_printed(copies, on_progress)
        finally:
            await self.ask(p.PRINT_END)

    async def _print_classic(self, width, height, packets, density):
        await self._must("set density", p.SET_DENSITY, bytes((density,)), 16)
        await self._must("set label type", p.SET_LABEL_TYPE, b"\x01", 16)
        await self._must("start print", p.PRINT_START)
        await self._must("start page", p.PAGE_START)
        await self._must("set page size", p.SET_PAGE_SIZE, struct.pack(">HH", height, width))
        await self._send_rows(packets)
        await self._end_page()
        await asyncio.sleep(0.3)
        for _ in range(100):
            r = await self.ask(p.PRINT_END)
            if r and r[0]:
                return
            await asyncio.sleep(0.1)
        raise PrinterError("The printer did not confirm the end of the print")

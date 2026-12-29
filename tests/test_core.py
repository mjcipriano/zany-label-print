import asyncio
import struct

import pytest
from PIL import Image

from zany_label_print import bulk, icons, protocol, render, service, store


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("ZANY_LABEL_PRINT_HOME", str(tmp_path))


def test_packet_matches_b1_capture():
    # 7-byte print start for one page, as sent to a real B1
    assert protocol.packet(0x01, struct.pack(">H4xB", 1, 0)).hex(":") == "55:55:01:07:00:01:00:00:00:00:00:07:aa:aa"
    assert protocol.packet(0xDC).hex(":") == "55:55:dc:01:01:dc:aa:aa"


def test_take_packets_handles_split_and_joined_data():
    buf = bytearray(protocol.packet(0x02) + protocol.packet(0xB3, b"\x00\x01\x64\x64")[:5])
    assert protocol.take_packets(buf) == [(0x02, b"\x01")]
    buf.extend(protocol.packet(0xB3, b"\x00\x01\x64\x64")[5:])
    assert protocol.take_packets(buf) == [(0xB3, b"\x00\x01\x64\x64")]
    assert not buf


def test_rows_merge_repeats_and_skip_blank():
    img = Image.new("L", (384, 20), 255)
    img.paste(0, (0, 5, 16, 10))  # 5 identical rows with 16 black dots at the left
    width, height, rows = protocol.to_rows(img)
    assert (width, height, len(rows[0])) == (384, 20, 48)
    packets = protocol.row_packets(rows, 384)
    assert [p[2] for p in packets] == [protocol.ROW_EMPTY, protocol.ROW_BITMAP, protocol.ROW_EMPTY]
    assert packets[0][4:7] == struct.pack(">HB", 0, 5)
    y, c1, c2, c3, repeat = struct.unpack(">H3BB", packets[1][4:10])
    assert (y, c1, c2, c3, repeat) == (5, 16, 0, 0, 5)
    assert packets[1][10:12] == b"\xff\xff"
    assert packets[2][4:7] == struct.pack(">HB", 10, 10)


def test_guess_model():
    assert protocol.guess_model("B1-I704121681") == "B1"
    assert protocol.guess_model("D110-ABC") == "D110"
    assert protocol.guess_model("D11-ABC") == "D11"
    assert protocol.guess_model("B21-X") == "B21"
    assert protocol.guess_model("MX Master 3") is None


def test_rfid_and_heartbeat_from_real_printer():
    rfid = bytes.fromhex(
        "881d4d3f7e141080" "09303631363235313038" "10505a31493431333330363031313933350060000501"
    )
    roll = protocol.parse_rfid(rfid)
    assert roll["barcode"] == "061625108" and roll["labels_total"] == 96 and roll["labels_left"] == 91
    hb = protocol.parse_heartbeat(bytes.fromhex("1dc1005d005d00004600010001"))
    assert hb == {"lid_closed": True, "battery_level": 1, "paper_loaded": True}


def test_every_template_renders_cleanly():
    data = {"name": "Ada Lovelace", "url": "https://example.com", "title": "Wi-Fi", "contents": "Screws M4",
            "item": "Coffee", "price": "$4.50", "sku": "SKU-0042", "street": "1 Main St", "city": "Springfield",
            "owner": "ACME", "asset_id": "A-000123"}
    assert len(store.list_templates()) >= 6
    for name in store.list_templates():
        image, warnings = render.render(store.load_design(name), data)
        assert warnings == [], name
        assert image.size == (400, 240)
        assert image.getextrema() == (0, 255), name  # something was drawn, and only black/white


def test_all_element_types(tmp_path):
    pic = tmp_path / "pic.png"
    Image.linear_gradient("L").save(pic)
    design = {"label": {"width_mm": 50, "height_mm": 50}, "elements": [
        {"type": "border", "style": s, "margin": 1 + i} for i, s in enumerate(["plain", "rounded", "double", "thick", "dashed"])
    ] + [
        {"type": "text", "text": "Hi {{who}}", "x": 8, "y": 8, "w": 20, "h": 6, "size": 10, "rotate": 0},
        {"type": "text", "text": "side", "x": 40, "y": 8, "w": 5, "h": 20, "rotate": 90, "invert": True},
        {"type": "icon", "name": "home", "x": 8, "y": 15, "w": 8, "h": 8},
        {"type": "image", "src": str(pic), "x": 18, "y": 15, "w": 10, "h": 10},
        {"type": "image", "src": str(pic), "x": 29, "y": 15, "w": 10, "h": 10, "mode": "threshold", "fit": "cover"},
        {"type": "qr", "data": "hello", "x": 8, "y": 26, "w": 12, "h": 12},
        {"type": "barcode", "data": "12345", "x": 8, "y": 39, "w": 34, "h": 6},
        {"type": "rect", "x": 22, "y": 27, "w": 8, "h": 8, "radius": 1},
        {"type": "ellipse", "x": 31, "y": 27, "w": 8, "h": 8, "fill": True},
        {"type": "line", "x": 22, "y": 36, "w": 18, "h": 2},
    ]}
    image, warnings = render.render(design, {"who": "you"})
    assert warnings == []
    assert image.size == (400, 400)


def test_bad_elements_become_warnings_not_crashes():
    design = {"label": {"width_mm": 50, "height_mm": 30}, "elements": [
        {"type": "icon", "name": "definitely_not_an_icon"},
        {"type": "wobble"},
        {"type": "image", "src": "/no/such/file.png"},
        {"type": "barcode", "data": "ABC", "symbology": "ean13"},
        {"type": "text", "text": "fine"},
    ]}
    image, warnings = render.render(design)
    assert len(warnings) == 4
    with pytest.raises(render.DesignError):
        service.render_for_print(design)


def test_placeholders():
    assert render.substitute("{{ Name }} / {{missing}}", {"name": "Ada"}) == "Ada / "
    assert render.substitute("{{name}}", None) == "{{name}}"  # preview keeps unknown ones visible
    assert render.substitute("{{date}}", None) != "{{date}}"
    design = {"elements": [{"type": "text", "text": "{{a}} {{date}} {{n}}"}, {"type": "qr", "data": "{{b}}{{a}}"}]}
    assert render.placeholders(design) == ["a", "b"]


def test_print_bitmap_fits_head_and_rotates():
    design = {"label": {"width_mm": 50, "height_mm": 30}, "elements": [{"type": "text", "text": "X"}]}
    assert service.render_for_print(design).size == (384, 240)  # 1 mm trimmed from each side
    sideways = {"label": {"width_mm": 70, "height_mm": 40, "rotate": 90}, "elements": [{"type": "text", "text": "X"}]}
    assert service.render_for_print(sideways).size == (320, 560)
    too_wide = {"label": {"width_mm": 70, "height_mm": 40}, "elements": []}
    with pytest.raises(render.DesignError, match="rotate"):
        service.render_for_print(too_wide)


def test_bulk_parsing_and_plan():
    rows = bulk.parse_text("name;qty\nAda;2\n\nGrace;0\nLin;\n")
    assert rows == [{"name": "Ada", "qty": "2"}, {"name": "Grace", "qty": "0"}, {"name": "Lin", "qty": ""}]
    assert bulk.parse_text("a\tb\n1\t2")[0] == {"a": "1", "b": "2"}
    plan = bulk.plan(rows, copies=1, copies_column="qty")
    assert [(v["name"], v["n"], c) for v, c in plan] == [("Ada", 1, 2), ("Lin", 3, 1)]
    assert [r["value"] for r in bulk.sequence(8, 3, pad=3, prefix="BOX-")] == ["BOX-008", "BOX-009", "BOX-010"]
    with pytest.raises(bulk.BulkError):
        bulk.parse_text("only a header")
    with pytest.raises(bulk.BulkError):
        bulk.plan([{"qty": "lots"}], copies_column="qty")


def test_bulk_bitmaps_fill_each_row():
    design = store.load_design("Name badge")
    jobs = service.bulk_bitmaps(design, [{"name": "Ada"}, {"name": "Grace Hopper"}], copies=2)
    assert [c for _, c in jobs] == [2, 2]
    assert jobs[0][0].tobytes() != jobs[1][0].tobytes()


def test_xlsx(tmp_path):
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.append(["name", "room"])
    wb.active.append(["Ada", 101])
    path = tmp_path / "list.xlsx"
    wb.save(path)
    assert bulk.parse_file(str(path)) == [{"name": "Ada", "room": "101"}]


def test_icons():
    assert "home" in icons.search("home")[:3]
    assert len(icons.codepoints()) > 2000
    assert icons.render("home", 40).getextrema()[0] == 0
    with pytest.raises(ValueError, match="Similar"):
        icons.render("homee", 40)


def test_store_roundtrip():
    design = {"label": {"width_mm": 40, "height_mm": 30}, "elements": []}
    assert store.save_design("My: label?", design) == "My label"
    assert store.list_designs() == ["My label"]
    assert store.load_design("My label") == design
    assert store.delete_design("My label") and store.list_designs() == []
    with pytest.raises(KeyError):
        store.load_design("nope")
    cfg = store.load_config()
    cfg["density"] = 4
    store.save_config(cfg)
    assert store.load_config()["density"] == 4


def test_web_api():
    from starlette.testclient import TestClient

    from zany_label_print.app import create_app

    c = TestClient(create_app(), base_url="http://127.0.0.1:8765")
    state = c.get("/api/state").json()
    assert state["model"]["name"] == "B1" and state["model"]["head_mm"] == 48.0
    assert "<title>Zany Label Print</title>" in c.get("/").text
    assert c.get("/static/app.js").status_code == 200

    design = c.get("/api/designs/Simple text").json()["design"]
    r = c.post("/api/render", json={"design": design}).json()
    assert r["image"].startswith("data:image/png;base64,") and (r["width"], r["height"]) == (400, 240)
    assert c.post("/api/render", json={"design": {"label": {"width_mm": 1}}}).status_code == 400

    assert "home" in c.get("/api/icons?q=home").json()["names"]
    assert c.get("/api/icon/home.png").headers["content-type"] == "image/png"
    assert c.get("/api/icon/nope_nope.png").status_code == 404

    assert c.post("/api/bulk/parse", json={"text": "a,b\n1,2"}).json() == {"columns": ["a", "b"], "rows": [{"a": "1", "b": "2"}]}
    assert c.post("/api/bulk/parse", json={"text": ""}).status_code == 400
    assert len(c.post("/api/bulk/parse", json={"sequence": {"count": 4}}).json()["rows"]) == 4

    assert c.post("/api/designs", json={"name": "Mine", "design": design}).json()["designs"] == ["Mine"]
    assert c.delete("/api/designs/Mine").json()["designs"] == []
    assert c.post("/api/config", json={"density": 9, "offset_x_mm": 1.5}).json()["config"]["density"] == 5

    # other websites and other host names are refused
    assert c.get("/api/state", headers={"origin": "https://evil.example"}).status_code == 403
    assert c.get("/api/state", headers={"host": "evil.example"}).status_code == 403


def test_mcp_tools():
    from zany_label_print import mcp_server as m

    names = {t.name for t in asyncio.run(m.mcp.list_tools())}
    assert {"get_design_guide", "preview_label", "print_label", "print_bulk", "print_image", "search_icons",
            "scan_printers", "select_printer", "printer_status", "save_design", "get_design", "list_designs"} <= names
    assert "width_mm" in m.get_design_guide()
    note, image = m.preview_label("Name badge", {"name": "Ada"})
    assert "50 x 30 mm" in note and image.data[:4] == b"\x89PNG"
    note, sheet = asyncio.run(m.print_bulk("Name badge", csv_text="name\nAda\nGrace", dry_run=True))
    assert "2 different labels, 2 labels in total" in note
    with pytest.raises(m.ToolError, match="templates"):
        m.preview_label("No such design")

# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""Build src/zany_label_print/assets/icons/index.json from the icon fonts' own metadata.

    uv run tools/build_icon_index.py <folder with the downloaded sources>

Sources (see THIRD_PARTY.md for licences), saved under these names:
  mdi.ttf, mdi_meta.json            Pictogrammers Material Design Icons
  fa-solid.ttf, fa_icons.json, fa_categories.yml   Font Awesome Free (solid)
  ph-fill.ttf, ph_selection.json, ph_core.ts       Phosphor Icons (fill)
  material_meta.txt                 Google Material Icons metadata (the font is already in assets)
"""
import json
import re
import shutil
import sys
from pathlib import Path

import yaml

SRC = Path(sys.argv[1])
ASSETS = Path(__file__).resolve().parent.parent / "src" / "zany_label_print" / "assets"
OUT = ASSETS / "icons"

# (category, words looked for in the set's own category names, words looked for in name/tags)
RULES = [
    ("Brands", ["brand", "logo", "social media"], []),
    ("Arrows", ["arrow"], ["arrow", "chevron", "caret"]),
    ("Animals", ["animal"], ["animal", "dog", "cat", "bird", "fish", "paw", "horse", "cow", "bug", "insect", "pet"]),
    ("Food & drink", ["food", "drink", "beverage"], ["food", "drink", "fruit", "vegetable", "coffee", "tea", "pizza", "cake", "bottle", "cup", "glass", "kitchen", "cook", "meal", "restaurant", "beer", "wine"]),
    ("Holidays & events", ["holiday", "halloween", "christmas"], ["holiday", "christmas", "halloween", "party", "gift", "birthday", "celebration", "easter", "firework"]),
    ("Health & medical", ["medical", "hospital", "health", "beauty", "disaster", "humanitarian"], ["medical", "hospital", "health", "pill", "medicine", "doctor", "first", "aid", "bandage", "tooth", "heart_pulse", "virus", "syringe"]),
    ("Signs & warnings", ["alert", "error", "security", "accessibility", "lock"], ["alert", "warning", "danger", "caution", "hazard", "prohibited", "forbidden", "lock", "shield", "fire", "biohazard", "radioactive"]),
    ("Clothing & laundry", ["clothing", "fashion"], ["shirt", "shoe", "hat", "clothes", "clothing", "laundry", "washing", "hanger", "sock", "glove", "dress", "jacket", "iron"]),
    ("Tools & hardware", ["hardware", "tools", "construction", "agriculture", "printer"], ["tool", "wrench", "hammer", "screw", "screwdriver", "drill", "saw", "nail", "ruler", "paint", "brush", "ladder", "bolt"]),
    ("Home & furniture", ["home", "household", "furniture"], ["home", "house", "bed", "sofa", "chair", "table", "lamp", "door", "window", "bath", "toilet", "shower", "fridge", "furniture", "garage", "room", "light", "bulb"]),
    ("Transport & travel", ["transport", "automotive", "travel", "maps", "navigation", "geographic", "vehicle"], ["car", "bus", "train", "plane", "airplane", "bike", "bicycle", "truck", "boat", "ship", "map", "compass", "fuel", "road", "travel", "luggage", "rocket"]),
    ("Nature & weather", ["nature", "weather", "outdoors", "camping"], ["tree", "flower", "leaf", "plant", "sun", "moon", "cloud", "rain", "snow", "weather", "mountain", "water", "garden", "seed", "star"]),
    ("Sports & games", ["sport", "gaming", "games", "fitness", "toggle"], ["sport", "ball", "game", "dice", "chess", "football", "soccer", "basketball", "tennis", "golf", "swim", "run", "gym", "controller", "puzzle", "toy"]),
    ("Music & media", ["music", "audio", "video", "movie", "photo", "film", "av", "image", "media"], ["music", "note", "speaker", "volume", "video", "camera", "film", "play", "pause", "microphone", "headphone", "photo", "image", "radio", "tv"]),
    ("Money & shopping", ["shopping", "bank", "currency", "money", "commerce", "finance"], ["money", "cash", "coin", "dollar", "euro", "cart", "shop", "store", "price", "tag", "sale", "wallet", "credit", "receipt", "bag", "basket"]),
    ("Shipping & storage", ["logistics", "moving"], ["box", "package", "parcel", "shipping", "delivery", "warehouse", "pallet", "archive", "inventory", "storage", "barcode", "qrcode"]),
    ("People & body", ["account", "user", "people", "family", "users", "hands", "emoji", "childhood", "gender", "social"], ["person", "people", "user", "account", "face", "hand", "baby", "child", "family", "human", "emoji", "smile", "eye", "body"]),
    ("Tech & devices", ["device", "tech", "cellphone", "phone", "battery", "computer", "connectivity", "database", "developer", "coding", "cloud", "hardware"], ["phone", "computer", "laptop", "tablet", "wifi", "bluetooth", "usb", "battery", "cable", "plug", "server", "router", "printer", "keyboard", "mouse", "chip", "memory", "network", "power"]),
    ("Office & files", ["file", "folder", "business", "office", "form", "content", "editor", "text", "writing", "design", "drawing"], ["file", "folder", "document", "paper", "pen", "pencil", "book", "note", "clipboard", "calendar", "mail", "envelope", "stamp", "scissors", "paperclip", "briefcase", "office", "print"]),
    ("Science & education", ["science", "education", "math", "astronomy", "religion", "school"], ["school", "science", "flask", "atom", "microscope", "graduation", "math", "calculator", "telescope", "dna", "magnet", "globe"]),
    ("Time & date", ["date", "time"], ["clock", "time", "timer", "calendar", "alarm", "watch", "hourglass", "schedule"]),
    ("Places & buildings", ["places", "buildings", "building"], ["building", "city", "factory", "church", "castle", "tent", "bridge", "tower", "hotel", "school", "bank", "office"]),
    ("Communication", ["communication", "notification", "chat", "tooltip"], ["chat", "message", "comment", "bell", "notification", "call", "speech", "bubble", "send", "share", "at", "rss"]),
    ("Shapes & symbols", ["shape", "vector", "alpha", "numeric", "alphabet", "numbers", "punctuation", "symbols", "spinners", "charts", "diagrams", "view", "arrange", "color", "settings", "action"], ["circle", "square", "triangle", "hexagon", "diamond", "star", "heart", "check", "cross", "plus", "minus", "number", "letter", "dot", "line", "shape"]),
]
CATEGORIES = [r[0] for r in RULES] + ["Other"]


def words(text: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9]+", text.lower()) if w]


def categorize(name: str, tags: list[str], native: list[str]) -> list[int]:
    """Up to three categories: the set's own grouping first, then keywords in the name and tags."""
    native_text = " ".join(native).lower()
    have = set(words(name)) | {w for t in tags for w in words(t)}
    found = [i for i, (_, native_words, _) in enumerate(RULES) if native_text and any(w in native_text for w in native_words)]
    found += [i for i, (_, _, keys) in enumerate(RULES) if i not in found and have & set(keys)]
    return found[:3] or [len(RULES)]


def clean_tags(name: str, tags) -> str:
    own = set(words(name))
    out = []
    for t in tags:
        for w in words(str(t)):
            if w not in own and w not in out and len(w) > 1 and not w.isdigit():
                out.append(w)
    return " ".join(out[:14])


def norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


icons = []  # [set, name, codepoint hex, tags, [category indexes]]


def add(set_id, name, cp, tags, native):
    name = norm(name)
    icons.append([set_id, name, f"{cp:x}", clean_tags(name, tags), categorize(name, list(tags), native)])


# Google Material Icons (font already bundled)
meta = json.loads(SRC.joinpath("material_meta.txt").read_text(encoding="utf-8").split("\n", 1)[1])
material_meta = {i["name"]: i for i in meta["icons"]}
for line in (ASSETS / "MaterialIcons-Regular.codepoints").read_text().splitlines():
    name, _, cp = line.partition(" ")
    m = material_meta.get(name, {})
    add("material", name, int(cp, 16), m.get("tags", []), m.get("categories", []))

# Pictogrammers MDI
for i in json.loads(SRC.joinpath("mdi_meta.json").read_text(encoding="utf-8")):
    if not i.get("deprecated"):
        add("mdi", i["name"], int(i["codepoint"], 16), i.get("aliases", []), i.get("tags", []))

# Font Awesome Free, solid style
fa_cats: dict[str, list[str]] = {}
for cat in yaml.safe_load(SRC.joinpath("fa_categories.yml").read_text(encoding="utf-8")).values():
    for icon in cat["icons"]:
        fa_cats.setdefault(icon, []).append(cat["label"])
for name, i in json.loads(SRC.joinpath("fa_icons.json").read_text(encoding="utf-8")).items():
    if "solid" in i.get("free", []):
        add("fa", name, int(i["unicode"], 16), i.get("search", {}).get("terms", []) + [i.get("label", "")], fa_cats.get(name, []))

# Phosphor, fill style
core = SRC.joinpath("ph_core.ts").read_text(encoding="utf-8")
ph_meta = {}
for block in re.finditer(r'\{\s*name: "([^"]+)",.*?categories: \[([^\]]*)\],.*?tags: \[([^\]]*)\]', core, re.S):
    cats = re.findall(r"IconCategory\.(\w+)", block.group(2))
    tags = [t for t in re.findall(r'"([^"]+)"', block.group(3)) if "*" not in t]
    ph_meta[block.group(1)] = (cats, tags)
for i in json.loads(SRC.joinpath("ph_selection.json").read_text(encoding="utf-8"))["icons"]:
    name = i["properties"]["name"].removesuffix("-fill")
    cats, tags = ph_meta.get(name, ([], []))
    add("ph", name, i["properties"]["code"], tags, cats)

OUT.mkdir(parents=True, exist_ok=True)
for src, dst in (("mdi.ttf", "mdi.ttf"), ("fa-solid.ttf", "fa-solid.ttf"), ("ph-fill.ttf", "ph-fill.ttf")):
    shutil.copyfile(SRC / src, OUT / dst)
sets = {
    "material": {"label": "Material", "font": "../MaterialIcons-Regular.ttf"},
    "mdi": {"label": "Material Design Community", "font": "mdi.ttf"},
    "fa": {"label": "Font Awesome", "font": "fa-solid.ttf"},
    "ph": {"label": "Phosphor", "font": "ph-fill.ttf"},
}
for s in sets:
    sets[s]["count"] = sum(1 for i in icons if i[0] == s)
(OUT / "index.json").write_text(json.dumps({"sets": sets, "categories": CATEGORIES, "icons": icons}, separators=(",", ":")), encoding="utf-8")
print({s: v["count"] for s, v in sets.items()}, "total", len(icons))
from collections import Counter

for idx, n in sorted(Counter(c for i in icons for c in i[4]).items(), key=lambda kv: -kv[1]):
    print(f"  {CATEGORIES[idx]:<22} {n}")

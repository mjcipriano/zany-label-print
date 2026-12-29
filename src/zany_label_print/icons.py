"""Icons: four icon fonts plus the hand-made label pack, with tagged search.

An icon id is "set:name" (for example "mdi:fridge" or "label:fragile_glass"); a bare name
means the original Google Material set, which keeps old designs working.

  material  Google Material Icons            Apache 2.0
  mdi       Pictogrammers Material Design    Apache 2.0
  fa        Font Awesome Free, solid         SIL OFL 1.1 (font) / CC BY 4.0 (icons)
  ph        Phosphor, fill                   MIT
  label     Zany label pack (PNG bitmaps made for small thermal prints)
"""
from __future__ import annotations

import functools
import json
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ASSETS = Path(__file__).parent / "assets"
ICON_DIR = ASSETS / "icons"
PACK_DIR = ASSETS / "labelpack"
DEFAULT_SET = "material"
SET_ORDER = ("label", "mdi", "material", "fa", "ph")

# words people type -> words the icon sets use
SYNONYMS = {
    "trash": ["delete", "bin", "waste"], "bin": ["trash", "delete", "waste"], "rubbish": ["trash", "delete", "waste"],
    "bike": ["bicycle"], "bicycle": ["bike"], "phone": ["cellphone", "smartphone", "mobile"], "mobile": ["cellphone", "phone"],
    "tv": ["television"], "television": ["tv"], "fridge": ["refrigerator"], "refrigerator": ["fridge"],
    "picture": ["image", "photo"], "photo": ["image", "camera"], "email": ["mail", "envelope"], "mail": ["email", "envelope"],
    "wrench": ["spanner"], "spanner": ["wrench"], "plane": ["airplane"], "airplane": ["plane", "flight"],
    "tick": ["check"], "check": ["tick"], "cross": ["close", "times", "xmark"], "close": ["cross", "xmark"],
    "warning": ["alert", "caution"], "caution": ["warning", "alert"], "danger": ["warning", "alert", "hazard"],
    "pet": ["paw", "dog", "cat"], "doctor": ["medical", "stethoscope"], "medicine": ["pill", "medical", "pharmacy"],
    "pills": ["pill", "medication"], "money": ["cash", "currency", "dollar"], "shop": ["store", "cart", "shopping"],
    "box": ["package", "parcel", "inventory"], "parcel": ["package", "box"], "package": ["box", "parcel"],
    "cable": ["usb", "ethernet", "plug"], "plug": ["power", "outlet", "socket"], "socket": ["outlet", "plug"],
    "light": ["lightbulb", "lamp", "bulb"], "bulb": ["lightbulb", "light"], "lamp": ["light", "lightbulb"],
    "clothes": ["shirt", "tshirt", "hanger"], "laundry": ["washing", "wash"], "kid": ["child", "baby"], "kids": ["child", "baby", "toy"],
    "child": ["baby", "kid"], "car": ["vehicle", "automobile"], "home": ["house"], "house": ["home"],
    "food": ["restaurant", "meal", "utensils"], "drink": ["glass", "cup", "beverage"], "tool": ["tools", "wrench", "hammer"],
    "tools": ["tool", "wrench", "hammer"], "garden": ["plant", "flower", "sprout"], "plant": ["sprout", "leaf", "flower"],
    "xmas": ["christmas"], "christmas": ["snowflake", "gift", "tree"], "present": ["gift"], "freezer": ["snowflake", "frozen", "fridge"],
    "screw": ["screwdriver", "bolt"], "hot": ["fire", "flame", "temperature"], "cold": ["snowflake", "temperature"],
    "wifi": ["wireless", "signal"], "printer": ["print"], "3d": ["printer", "cube"], "book": ["books", "library"],
    "smile": ["emoticon", "face", "happy"], "happy": ["smile", "emoticon"], "love": ["heart"], "music": ["note", "audio"],
    "bathroom": ["toilet", "shower", "bath"], "kitchen": ["utensils", "stove", "silverware"], "bedroom": ["bed"],
    "office": ["briefcase", "desk"], "school": ["graduation", "book", "backpack"], "bug": ["insect", "ladybug"],
    "lab": ["flask", "beaker", "microscope"], "laboratory": ["flask", "beaker", "microscope"], "science": ["flask", "atom", "microscope"],
    "biology": ["dna", "microscope", "bacteria"], "chemistry": ["flask", "beaker", "molecule"], "chemical": ["flask", "molecule", "beaker"],
    "pipette": ["eyedropper", "dropper"], "drug": ["pill", "medication", "capsule"], "drugs": ["pill", "medication", "capsule"],
    "therapeutic": ["pill", "medication", "syringe"], "therapeutics": ["pill", "medication", "syringe"], "pharma": ["pill", "medication", "pharmacy"],
    "vaccine": ["syringe", "needle"], "injection": ["syringe", "needle"], "gene": ["dna"], "genetics": ["dna"], "genome": ["dna"],
    "germ": ["bacteria", "virus"], "microbe": ["bacteria", "virus"], "sample": ["vial", "test"], "specimen": ["vial", "test"],
    "reagent": ["flask", "bottle", "vial"], "toxic": ["skull", "poison"], "poison": ["skull"], "radiation": ["radioactive"],
    "fragile": ["glass", "broken"], "recycle": ["recycling"], "recycling": ["recycle"], "spice": ["shaker", "pepper", "salt"],
}


@functools.lru_cache(maxsize=1)
def _index() -> dict:
    """{"sets": {...}, "categories": [...], "icons": [(set, name, codepoint|None, tags, [cats])], "by_id": {...}}"""
    raw = json.loads((ICON_DIR / "index.json").read_text(encoding="utf-8"))
    categories = list(raw["categories"])
    sets = dict(raw["sets"])
    icons = [(s, n, int(cp, 16), t, c) for s, n, cp, t, c in raw["icons"]]
    scientific: dict[str, str] = {}
    pack_file = PACK_DIR / "index.json"
    if pack_file.is_file():
        pack = json.loads(pack_file.read_text(encoding="utf-8"))
        pack = [e for e in pack if (PACK_DIR / f"{e['name']}.png").is_file()]
        for e in pack:
            if e["category"] not in categories:
                categories.insert(max(0, len(categories) - 1), e["category"])  # keep "Other" last
        other = len(categories) - 1 if "Other" in categories else None
        # earlier category indexes may have shifted only if "Other" moved; remap it
        if other is not None and other != raw["categories"].index("Other"):
            old_other = raw["categories"].index("Other")
            icons = [(s, n, cp, t, [other if c == old_other else c for c in cs]) for s, n, cp, t, cs in icons]
        for e in pack:
            sci = str(e.get("scientific", ""))
            if sci:
                scientific[e["name"]] = sci
            words = e.get("tags", []) + re.findall(r"[a-z]{3,}", sci.lower())
            icons.append(("label", e["name"], None, " ".join(words), [categories.index(e["category"])]))
        if pack:
            sets["label"] = {"label": "Label pack", "count": len(pack)}
    by_id = {f"{s}:{n}": i for i, (s, n, *_rest) in enumerate(icons)}
    # split once so searching does not redo it on every keystroke
    parts = [(n.split("_"), frozenset(t.split())) for _s, n, _cp, t, _c in icons]
    return {"sets": sets, "categories": categories, "icons": icons, "by_id": by_id, "parts": parts, "scientific": scientific}


def normalize(name: str) -> str:
    """Canonical "set:name" id for whatever the user or a design wrote."""
    name = str(name or "").strip().lower()
    set_id, sep, rest = name.partition(":")
    if not sep:
        set_id, rest = DEFAULT_SET, name
    rest = re.sub(r"[^a-z0-9]+", "_", rest).strip("_")
    return f"{set_id}:{rest}"


def total() -> int:
    return len(_index()["icons"])


def sets() -> list[dict]:
    idx = _index()
    return [{"id": s, "label": idx["sets"][s]["label"], "count": idx["sets"][s]["count"]} for s in SET_ORDER if s in idx["sets"]]


def categories() -> list[dict]:
    idx = _index()
    counts = [0] * len(idx["categories"])
    for *_x, cats in idx["icons"]:
        for c in cats:
            counts[c] += 1
    return [{"name": n, "count": counts[i]} for i, n in enumerate(idx["categories"]) if counts[i]]


def _tokens(text: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9]+", text.lower()) if w]


def _stem(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("es") and word[-3] in "sxz":
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _word_score(word: str, name: str, name_words: list[str], tag_words: set[str]) -> int:
    """How well one query word matches one icon (0 = not at all)."""
    if word in name_words:
        return 60 if name_words[0] == word else 50
    if word in tag_words:
        return 34
    if any(w.startswith(word) for w in name_words):
        return 30
    if len(word) >= 3 and word in name:
        return 20
    if len(word) >= 3 and any(t.startswith(word) for t in tag_words):
        return 14
    return 0


def search(query: str = "", limit: int = 200, set_id: str | None = None, category: str | None = None) -> list[dict]:
    """Best matches first. Every query word must match the name or a tag (plurals and common
    synonyms count). With no query, lists the chosen set/category, label pack first."""
    idx = _index()
    cat_index = idx["categories"].index(category) if category in idx["categories"] else None
    if category and cat_index is None:
        return []
    q = _tokens(query)
    order = {s: i for i, s in enumerate(SET_ORDER)}
    scored = []
    stems = [_stem(w) for w in q]
    alts_for = [SYNONYMS.get(w, []) + (SYNONYMS.get(st, []) if st != w else []) for w, st in zip(q, stems)]
    parts = idx["parts"]
    for pos, (set_name, name, _cp, _tags, cats) in enumerate(idx["icons"]):
        if set_id and set_name != set_id:
            continue
        if cat_index is not None and cat_index not in cats:
            continue
        score = 0
        if q:
            name_words, tag_words = parts[pos]
            for word, stem, alts in zip(q, stems, alts_for):
                best = _word_score(word, name, name_words, tag_words)
                if stem != word:
                    best = max(best, _word_score(stem, name, name_words, tag_words))
                if not best:
                    best = max((_word_score(a, name, name_words, tag_words) for a in alts), default=0) // 2
                if not best:
                    score = 0
                    break
                score += best
            else:
                if name == "_".join(q):
                    score += 60
                score -= min(len(name_words), 6) * 2  # plain icons before decorated variants
            if score <= 0:
                continue
        scored.append((-score, order.get(set_name, 9), len(name), name, set_name))
    if not scored and len(q) > 1:  # nothing has every word: fall back to the best single-word matches
        merged: dict[str, dict] = {}
        for word in sorted(q, key=len, reverse=True):
            for r in search(word, limit, set_id, category):
                merged.setdefault(r["id"], r)
        return list(merged.values())[: max(1, limit)]
    scored.sort()
    sci = idx["scientific"]
    return [
        {"id": f"{s}:{n}", "name": n, "set": s, **({"scientific": sci[n]} if s == "label" and n in sci else {})}
        for _score, _o, _l, n, s in scored[: max(1, limit)]
    ]


def scientific_name(name: str) -> str | None:
    """Latin name of a plant icon from the label pack, if it has one."""
    set_id, _, rest = normalize(name).partition(":")
    return _index()["scientific"].get(rest) if set_id == "label" else None


def exists(name: str) -> bool:
    return normalize(name) in _index()["by_id"]


@functools.lru_cache(maxsize=128)
def _font(file: str, size: int):
    return ImageFont.truetype(str((ICON_DIR / file).resolve()), size)


@functools.lru_cache(maxsize=256)
def _pack_image(name: str) -> Image.Image:
    return Image.open(PACK_DIR / f"{name}.png").convert("L")


def render(name: str, size: int) -> Image.Image:
    """Black icon on a white square of the given size in pixels."""
    idx = _index()
    icon_id = normalize(name)
    pos = idx["by_id"].get(icon_id)
    if pos is None:
        plain = icon_id.split(":", 1)[1]
        near = ", ".join(r["id"] for r in search(plain.replace("_", " "), 8)) or ", ".join(
            r["id"] for r in search(plain.split("_")[0], 8)
        )
        if not near:
            import difflib

            names = {n for _s, n, *_r in idx["icons"]}
            near = ", ".join(difflib.get_close_matches(plain, names, 6, 0.75))
        raise ValueError(f"No icon named {name!r}." + (f" Similar: {near}" if near else " Use icon search to find one."))
    set_name, plain, cp, _tags, _cats = idx["icons"][pos]
    size = max(8, int(size))
    if set_name == "label":
        return _pack_image(plain).resize((size, size), Image.LANCZOS).point(lambda v: 0 if v < 128 else 255)
    file = idx["sets"][set_name]["font"]
    ch = chr(cp)
    px = size
    font = _font(file, px)
    l, t, r, b = font.getbbox(ch)
    biggest = max(r - l, b - t)
    if biggest > size:  # some sets draw glyphs wider than the nominal size
        px = max(6, int(px * size / biggest))
        font = _font(file, px)
        l, t, r, b = font.getbbox(ch)
    img = Image.new("L", (size, size), 255)
    ImageDraw.Draw(img).text(((size - (r - l)) / 2 - l, (size - (b - t)) / 2 - t), ch, font=font, fill=0)
    return img

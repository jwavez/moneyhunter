"""Sealed Pokemon TCG product identities (title-derived research identities, not reviewed facts).

Exact identity = product type (ETB, booster bundle, booster box, ...) + set name words, with
Pokemon Center exclusives kept separate. Singles, opened/empty, code cards, foreign-language
and multi-quantity listings never match.
"""
import re
import unicodedata
from types import SimpleNamespace

TYPES = (
    ("elite trainer box", r"\belite trainer box(?:es)?\b|\betb\b"),
    ("booster bundle", r"\bbooster bundle\b"),
    ("booster box", r"\bbooster (?:box|display)\b|\b36 (?:booster )?packs?\b"),
    ("ultra premium collection", r"\bultra[- ]premium collection\b|\bupc\b"),
    ("premium collection", r"(?<!ultra )(?<!ultra-)\bpremium collection\b"),
    ("build battle box", r"\bbuild (?:&|and)? ?battle (?:box|stadium)\b"),
    ("tin", r"\btins?\b"),
    ("blister", r"\b(?:3|three)[- ]pack blister\b|\bblister\b"),
    ("booster pack", r"\bbooster pack\b|\bsingle booster\b"),
)
NOISE = set("""pokemon tcg trading card cards game the and of a new sealed brand factory official english eng uk version
w code with free c delivery click collect sold by at amazon argos smyths very currys game zavvi box boxes collection
scarlet violet sword shield sun moon mega evolution sv series expansion set edition exclusive center centre pokemon""".split())
_QTY = re.compile(r"(?<![a-z0-9])(?:\d+\s?x|x\s?\d+)(?![a-z0-9])|\b(?:case of|lot of|bundle of|set of \d|joblot|job lot|wholesale)\b")
_FOREIGN = re.compile(r"\b(?:japanese|japan|korean|chinese|german|french|italian|spanish|thai|indonesian)\b")


def _ascii(text):
    t = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode().lower().replace("&amp;", "&")
    return " " + re.sub(r"[^a-z0-9&]+", " ", t.replace("'", "")).strip() + " "


def parse(title):
    t = _ascii(title)
    if " pokemon " not in t: return None
    found = [name for name, rx in TYPES if re.search(rx, t)]
    if not found: return None
    kind = found[0]
    if kind == "premium collection" and "ultra premium collection" in found: kind = "ultra premium collection"
    rest = t
    for _, rx in TYPES: rest = re.sub(rx, " ", rest)
    pc = bool(re.search(r"\bpokemon cent(?:er|re)\b", t))
    words = [w for w in rest.split() if w not in NOISE and len(w) > 1 and not w.startswith("£")]
    words = [w for w in words if not re.fullmatch(r"\d+(?:p|ml|pcs)?", w) or w in ("151",)]
    if not words: return None
    return {"type": kind, "set": words[:4], "pokemon_center": pc, "quantity": bool(_QTY.search(t)), "foreign": bool(_FOREIGN.search(t))}


def identity(title):
    p = parse(title)
    if not p or p["quantity"] or p["foreign"]: return None
    query = "Pokemon " + " ".join(p["set"]) + " " + p["type"] + (" Pokemon Center" if p["pokemon_center"] else "")
    return SimpleNamespace(match=query, category="tcg", identity={"condition": "new", "type": p["type"], "pokemon_center": str(p["pokemon_center"]).lower()},
                           name_terms=p["set"], tcg=p)


def matches(title, ident):
    p = parse(title)
    want = getattr(ident, "tcg", None) or parse(getattr(ident, "match", ""))
    if not p or not want or p["quantity"] or p["foreign"]: return False
    if p["type"] != want["type"] or p["pokemon_center"] != want["pokemon_center"]: return False
    t = _ascii(title)
    return all(f" {w} " in t for w in want["set"])

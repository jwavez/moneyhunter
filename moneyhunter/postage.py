"""Outbound postage by parcel size and sale value. Prices/sources live in config.PARCEL_BANDS [S].

The parcel band comes from the product type (LEGO by stated piece count, else by sale value as a
box-size proxy); the service is the cheapest one whose included cover reaches the sale value:
Evri (<=£20), Royal Mail Tracked 48 (to config.POSTAGE_FULL_COVER_ABOVE, £75 cover), Royal Mail Special Delivery 1pm (<=£750 / <=£1,000).
"""
import re
from . import config as C

_PIECES = re.compile(r"\b(\d{1,2}[,.]?\d{3}|\d{2,4})\s*(?:pcs|pieces|piece|pc)\b", re.I)
# Explicit console wording only: a game title such as "Resident Evil Requiem Xbox Series X" is a game.
_CONSOLE = re.compile(r"\b(?:console|ps5 pro|ps5 slim|playstation 5 (?:pro|slim|digital)|digital edition|(?:xbox series [xs]|ps5|playstation 5)\s+\d+\s?(?:tb|gb))\b", re.I)
_NOT_CONSOLE = re.compile(r"\b(?:controller|game|headset|case|stand|skin|cover|charging)\b", re.I)
_HANDHELD = re.compile(r"\b(?:switch 2|switch oled|switch lite|steam deck|rog ally|legion go|ps portal|playstation portal)\b", re.I)
_CONTROLLER = re.compile(r"\b(?:controller|dualsense|joy-?con|gamepad|headset)\b", re.I)
_EARBUDS = re.compile(r"\b(?:ear ?buds?|airpods|in-ear|galaxy buds|pixel buds|earphones|smart ?watch|apple watch|garmin|fitbit|kindle|tracker)\b", re.I)
_BIG_TECH = re.compile(r"\b(?:ipad|tablet|laptop|macbook|chromebook|monitor|soundbar|speaker|projector|drone|gopro)\b", re.I)
_TOOL_KIT = re.compile(r"\b(?:kit|twin pack|combo|tool ?box|tstak|packout|systainer|mitre|table saw|mower|strimmer|\d+\s*x\s*\d(?:\.\d)?\s*ah)\b", re.I)
_TOOL_SMALL = re.compile(r"\b(?:battery|batteries|charger|bit set|drill bits|blade)\b", re.I)


def lego_pieces(title):
    m = _PIECES.search(title or "")
    if not m: return None
    try: return int(re.sub(r"[,.]", "", m.group(1)))
    except ValueError: return None


def band(category, title="", sale=0.0):
    """(band key, basis) for the product. Never smaller than the category default for unknown types."""
    t = title or ""
    if category == "gaming":
        if _HANDHELD.search(t) and not _NOT_CONSOLE.search(t): return "medium", "handheld console (boxed <2kg)"
        if _CONSOLE.search(t) and not _NOT_CONSOLE.search(t): return "xl", "home console (boxed ~4-5kg)"
        if _CONTROLLER.search(t): return "small", "controller / headset"
        return "letter", "boxed game (large letter)"
    if category == "lego":
        pieces = lego_pieces(t)
        if pieces is not None:
            key = "small" if pieces < 300 else "medium" if pieces < 1000 else "large" if pieces < 2500 else "xl"
            return key, f"LEGO {pieces} pieces"
        key = "small" if sale <= 25 else "medium" if sale <= 60 else "large" if sale <= 150 else "xl"
        return key, "LEGO box size estimated from price (piece count not stated)"
    if category == "tech":
        if _BIG_TECH.search(t): return "large", "tablet / laptop / speaker"
        if _EARBUDS.search(t): return "small", "earbuds / wearable"
        return "medium", "headphones / boxed tech"
    if category == "tools":
        if _TOOL_KIT.search(t): return "xl", "tool kit / case"
        if _TOOL_SMALL.search(t): return "medium", "battery / charger / accessory"
        return "large", "body-only power tool"
    if category in ("trainers", "sportswear"):
        return ("medium", "boxed trainers") if category == "trainers" else ("small", "clothing")
    if category == "tcg":
        return ("medium", "booster box / display") if re.search(r"\b(?:booster box|display|ultra premium)\b", t, re.I) else ("small", "sealed TCG product")
    key = C.CATEGORY_DEFAULT_BAND.get(category, C.DEFAULT_BAND)
    return key, "category default"


def quote(category, title="", sale=0.0):
    """Cheapest covered service for this parcel band and sale value (incl VAT where charged)."""
    key, why = band(category, title, sale)
    label, size, evri, t48, sd750, sd1000 = C.PARCEL_BANDS[key]
    value = float(sale or 0)
    if value <= C.POSTAGE_COVER_LIMITS[0]: cost, service, src = evri, "Evri home delivery (cover £20)", "evri"
    elif value <= max(C.POSTAGE_COVER_LIMITS[1], C.POSTAGE_FULL_COVER_ABOVE):
        cost, src = t48, "rm_tracked48"
        service = "Royal Mail Tracked 48 (cover £75)" + ("" if value <= C.POSTAGE_COVER_LIMITS[1] else "; value above £75 uninsured")
    elif value <= C.POSTAGE_COVER_LIMITS[2]: cost, service, src = sd750, "Royal Mail Special Delivery 1pm (cover £750)", "rm_special"
    else: cost, service, src = sd1000, "Royal Mail Special Delivery 1pm (cover £1,000)", "rm_special"
    return {"band": key, "band_label": label, "size": size, "why": why, "cost": cost, "service": service,
            "source": C.POSTAGE_SOURCES[src], "checked": C.POSTAGE_CHECKED}


def label(q):
    return f"{q['band_label']} · {q['service']} £{q['cost']:.2f}"

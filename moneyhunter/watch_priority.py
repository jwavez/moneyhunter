"""High-demand watchlist (config.HIGH_DEMAND_WATCHLIST / RETIRING_LEGO): research priority only.

A match makes the offer be priced first; it never creates a buy signal or loosens any gate.
"""
import re
from . import config as C

_RX = [(name, cat, re.compile(rx, re.I)) for name, cat, rx in C.HIGH_DEMAND_WATCHLIST]


def match(raw):
    """Watchlist label for this offer, or None."""
    title, cat = str(raw.get("title") or ""), raw.get("category")
    if cat == "lego":
        ids = set(re.findall(r"(?<!\d)\d{5}(?!\d)", title))
        hit = sorted(ids & set(C.RETIRING_LEGO))
        if hit: return f"Retiring LEGO {hit[0]} (estimated exit)"
    for name, wcat, rx in _RX:
        if wcat == cat and rx.search(title): return name
    return None

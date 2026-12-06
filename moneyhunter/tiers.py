"""Flippers Hub budget tiers. Thresholds live in config.BUDGET_TIERS [H]; no flat ROI rule.

A deal belongs to exactly one tier, chosen by its LANDED cost (item + real inbound delivery).
"""
import math
from collections import namedtuple
from . import config as C

Tier = namedtuple("Tier", "key channel label max_cost min_profit min_roi")
TIERS = tuple(Tier(*t) for t in C.BUDGET_TIERS)


def tier_for(cost):
    """The single tier whose band holds this landed cost, or None above MAX_PURCHASE / invalid."""
    if not isinstance(cost, (int, float)) or isinstance(cost, bool) or not math.isfinite(cost) or cost <= 0:
        return None
    if cost > C.MAX_PURCHASE: return None
    for t in TIERS:
        if cost <= t.max_cost: return t
    return None


def passes(net, cost):
    t = tier_for(cost)
    return bool(t and isinstance(net, (int, float)) and net >= t.min_profit and net / cost >= t.min_roi)


def rule_text(t):
    return f"£{t.min_profit:g}+ profit and {t.min_roi*100:g}%+ ROI"


def shortfall(net, cost):
    """(profit gap £, ROI gap %) against this cost's tier; zeros when it passes."""
    t = tier_for(cost)
    if not t or not isinstance(net, (int, float)): return None
    return (round(max(0.0, t.min_profit - net), 2), round(max(0.0, t.min_roi * 100 - net / cost * 100), 1))


def near_miss(net, cost):
    """Real positive profit, close to (but below) its tier rule."""
    t = tier_for(cost)
    if not t or not isinstance(net, (int, float)) or passes(net, cost): return False
    if net < C.NEAR_MISS_MIN_PROFIT: return False
    return net >= t.min_profit * C.NEAR_MISS_MIN_SHARE or net / cost >= t.min_roi * C.NEAR_MISS_MIN_SHARE


def max_landed_buy(proceeds):
    """Highest landed cost that still passes its own tier for a sale with these net proceeds
    (sale minus fees, postage, packaging and returns). 0 when nothing passes."""
    best = 0.0
    lower = 0.0
    for t in TIERS:
        c = min(proceeds - t.min_profit, proceeds / (1 + t.min_roi), t.max_cost)
        if c > lower:
            best = max(best, math.floor(c * 100) / 100)
        lower = t.max_cost
    return max(0.0, best)


def summary():
    return [{"key": t.key, "channel": t.channel, "label": t.label, "max_cost": t.max_cost,
             "min_profit": t.min_profit, "min_roi_pct": t.min_roi * 100} for t in TIERS]

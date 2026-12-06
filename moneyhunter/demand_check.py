"""Demand check for rows that pass or nearly pass their budget tier.

Uses the documented Browse getItem on the cheapest comparable NEW UK listing and reads
estimatedAvailabilities[].estimatedSoldQuantity. Bounded per scan (config.DEMAND_CHECKS_PER_SCAN),
cached for config.DEMAND_TTL_HOURS, counted against the shared daily Browse cap ('demand').
"""
import datetime as dt
from . import config as C, publication, research_budget
from .scanners import ebay


def _fresh(entry, when):
    try: return 0 <= (when - dt.datetime.fromisoformat(entry["observed_at"])).total_seconds() / 3600 < C.DEMAND_TTL_HOURS
    except (KeyError, TypeError, ValueError): return False


def run(review, raw_by_url, state, when):
    from . import asking
    cache = state.setdefault("demand_cache", {})
    for k in [k for k, v in cache.items() if not _fresh(v, when)]: cache.pop(k, None)
    health = {"checked": 0, "cached": 0, "errors": [], "candidates": 0, "limit": C.DEMAND_CHECKS_PER_SCAN}
    rows = []
    for entry in review:
        m = entry.get("ask_estimate") or {}
        raw = raw_by_url.get(entry["url"]) or {}
        if not m or not m.get("delivery_known") or m.get("stale_research_only") or m.get("transport_validated") is False: continue
        if not (m.get("tier_passed") or m.get("near_miss")): continue
        if (m.get("demand") or {}).get("sold_quantity") is not None: continue
        if not publication.allowed(raw): continue
        src = (m.get("sources") or [{}])[0]
        if not str(src.get("item_id", "")).startswith("v1|"): continue
        rows.append((not m.get("tier_passed"), -(m.get("net") or 0), entry, raw, src["item_id"]))
    rows.sort(key=lambda x: x[:2])
    health["candidates"] = len(rows)
    for _, _, entry, raw, item_id in rows:
        detail = cache.get(item_id)
        if detail: health["cached"] += 1
        elif health["checked"] >= C.DEMAND_CHECKS_PER_SCAN or not ebay.available(): continue
        else:
            if not research_budget.reserve(state, when, "demand"): health["errors"].append("daily_budget_exhausted"); break
            health["checked"] += 1
            try:
                data = ebay.item_details(item_id)
                detail = {"availability": [{k: a.get(k) for k in ("estimatedSoldQuantity", "estimatedAvailableQuantity", "estimatedAvailabilityStatus")}
                                           for a in data.get("estimatedAvailabilities", []) or [] if isinstance(a, dict)],
                          "observed_at": when.isoformat(timespec="seconds"), "item_id": item_id}
                cache[item_id] = detail
            except Exception as exc:
                health["errors"].append(type(exc).__name__ + (f" HTTP {getattr(exc, 'code', '')}" if getattr(exc, "code", None) else ""))
                continue
        ctx = {**entry.get("ask_context", {}), "demand_detail": detail}
        model = asking.estimate(raw, ctx, when)
        if model:
            entry["ask_context"] = ctx
            entry["ask_estimate"] = raw["ask_estimate"] = model
    return health

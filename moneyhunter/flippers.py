"""Flippers Hub: routing and premium cards for qualified flips, near-misses and price drops.

Rules (never relaxed here):
- Only rows with a supported, fresh eBay price (publication.allowed) and a passing LEGO image gate.
- A qualified deal passes its own budget tier (tiers.passes) with KNOWN inbound delivery and
  non-low demand, and goes to exactly ONE budget channel (+ optional category / fast-mover mirrors).
- Near-misses have real positive profit (known delivery) below the tier rule. Loss / SKIP rows are
  never posted anywhere; they appear only as counts in #diagnostics.
- Every product is expiry-checked on its HUKD page right before posting ("unknown" = retry later).
"""
import datetime as dt
import os
import urllib.parse
from zoneinfo import ZoneInfo

from . import config as C, images, publication, routing, tiers as T
from .fees import net_profit

UK = ZoneInfo("Europe/London")
CHANNELS = {k: {"category": cat, "name": name, "purpose": why, "fallbacks": fb} for k, cat, name, why, fb in C.HUB_CHANNELS}
CATEGORY_CHANNEL = {"lego": "lego", "gaming": "games-consoles", "trainers": "trainers", "sportswear": "trainers",
                    "tech": "tech", "tools": "tools", "tcg": "pokemon-tcg", "fragrance": "fragrance"}
CATEGORY_BADGE = {"lego": "🧱 LEGO", "gaming": "🎮 Games & consoles", "trainers": "👟 Trainers", "sportswear": "👕 Sportswear",
                  "tech": "🎧 Tech", "tools": "🛠️ Tools", "tcg": "🃏 Pokémon TCG", "fragrance": "🧴 Fragrance"}
WOULD_POST = []


# ---------- routing ----------
def hooks():
    from . import hub
    return hub.hooks()


def resolve(key, h=None):
    """(webhook key actually used, is_fallback) or (None, False). Category mirrors never fall back."""
    h = hooks() if h is None else h
    if h.get(key): return key, False
    for fb in CHANNELS.get(key, {}).get("fallbacks", ()):
        if h.get(fb): return fb, True
    if key == "diagnostics" and os.getenv("MONEYHUNTER_DISCORD_WEBHOOK"): return "bot-status", True
    return None, False


def route_table(h=None):
    h = hooks() if h is None else h
    out = {}
    for key, meta in CHANNELS.items():
        used, fb = resolve(key, h)
        from . import guild_hooks
        out[key] = {"discord_category": meta["category"], "channel": "#" + meta["name"], "configured": bool(h.get(key)),
                    "source": guild_hooks.SOURCES.get(key, "secret" if h.get(key) else "missing"),
                    "posts_to": ("#" + used) if used else None, "fallback": fb}
    return out


# ---------- facts ----------
def _num(x): return isinstance(x, (int, float)) and not isinstance(x, bool)


def maths(row):
    """Exact reconciliation of the card numbers (pennies), from the same fee engine as the model."""
    m = row.get("ask_estimate") or {}
    sale, cost = m.get("suggested_listing"), m.get("landed_cost")
    if not (_num(sale) and _num(cost)): return None
    post = m.get("outbound_postage") if _num(m.get("outbound_postage")) else C.postage_for(row.get("category"), row.get("title", ""), sale)
    b = net_profit(sale, cost, "ebay_business", m.get("fee_category") or row.get("category"), post, C.PACKAGING, C.RETURNS_ALLOWANCE)
    return {"sale": round(sale, 2), "fee": b.platform_fee, "postage": b.postage, "packaging": b.packaging, "returns": b.returns_allowance,
            "buy": round(row.get("price", m.get("item_price")) or 0, 2), "delivery": round(m.get("inbound_delivery") or 0, 2),
            "cost": round(cost, 2), "net": b.net, "roi": round(b.net / cost * 100, 1) if cost else None}


def kind(row):
    """'deal' | 'near' | None (never a loss / SKIP / unsupported row)."""
    m = row.get("ask_estimate") or {}
    if not m or not publication.allowed(row) or not images.publishable(row): return None
    # Never source from eBay sellers: eBay is the sell-side price reference only (this includes
    # HUKD deals whose merchant is eBay, e.g. a retailer's eBay outlet).
    if not C.EBAY_ACQUISITION_ENABLED and (row.get("source") == "ebay_browse" or str(row.get("merchant") or "").strip().casefold().startswith("ebay")): return None
    if m.get("transport_validated") is False or not m.get("delivery_known") or not _num(m.get("net")) or m["net"] <= 0: return None
    if (m.get("demand") or {}).get("level") == "low": return None
    if routing.opportunity(row) and m.get("tier_passed"): return "deal"
    if m.get("near_miss"): return "near"
    return None


GATE_LABELS = {
    "qualifies": "qualifies", "near_miss": "near-miss", "below_tier_rule": "profit below its tier rule",
    "loss": "loss after fees/postage", "delivery_unknown": "inbound delivery unknown", "low_demand": "low eBay demand",
    "spread_or_undercut": "wide comp spread or a 3% undercut wipes the profit", "image_gate": "LEGO image not verified",
    "ebay_merchant": "eBay seller (never sourced)", "no_costed_profit": "costs not verified (fragrance/transport)",
}


def gate(row, now=None):
    """The first gate that stops this modelled row (same order as kind()); None without a model."""
    m = row.get("ask_estimate") or {}
    if not m: return None
    pr = publication.proof(row, now)
    if not pr.get("ok"): return "evidence:" + pr.get("reason", "unknown")
    if not images.publishable(row, now): return "image_gate"
    if not C.EBAY_ACQUISITION_ENABLED and (row.get("source") == "ebay_browse" or str(row.get("merchant") or "").strip().casefold().startswith("ebay")): return "ebay_merchant"
    if m.get("transport_validated") is False: return "no_costed_profit"
    if not m.get("delivery_known"): return "delivery_unknown"
    if not _num(m.get("net")) or m["net"] <= 0: return "loss"
    if (m.get("demand") or {}).get("level") == "low": return "low_demand"
    if m.get("tier_passed"): return "qualifies" if routing.opportunity(row) else "spread_or_undercut"
    if m.get("near_miss"): return "near_miss"
    return "below_tier_rule"


def gate_audit(rows, now=None, top=8):
    """Aggregate + best-profit rows with the gate that stopped each (no URLs needed to read it)."""
    out, counts = [], {}
    for r in rows:
        g = gate(r, now)
        if g is None: continue
        counts[g] = counts.get(g, 0) + 1
        m = r["ask_estimate"]
        net = m.get("net") if _num(m.get("net")) else m.get("net_before_unknown_delivery")
        if not _num(net): continue
        t = T.tier_for(m.get("landed_cost") if _num(m.get("landed_cost")) else m.get("item_price"))
        out.append({"title": str(r.get("title", ""))[:90], "category": r.get("category"), "merchant": r.get("merchant"),
                    "cost": m.get("landed_cost") if _num(m.get("landed_cost")) else m.get("item_price"), "cost_is_item_only": not m.get("delivery_known"),
                    "sale": m.get("suggested_listing"), "net": round(net, 2), "roi_pct": m.get("roi"), "tier": t.key if t else None,
                    "tier_rule": T.rule_text(t) if t else None, "tier_passed": bool(m.get("tier_passed")), "sellers": m.get("seller_count"),
                    "demand": (m.get("demand") or {}).get("level"), "gate": g, "url": r.get("url")})
    out.sort(key=lambda x: -x["net"])
    return {"modelled": sum(counts.values()), "by_gate": dict(sorted(counts.items(), key=lambda kv: -kv[1])),
            "tier_passed_any_gate": sum(1 for x in out if x["tier_passed"]), "best": out[:top]}


def gate_text(audit, gates=True, best=True):
    """Plain English: what stopped the priced items (gates) and the best-profit rows (best)."""
    if not audit or not audit.get("modelled"): return "No priced research models this scan."
    def lab(g): return GATE_LABELS.get(g, g.replace("evidence:", "evidence: ").replace("_", " "))
    rows = []
    for x in audit["best"][:3]:
        cost = f"£{x['cost']:.2f}" + (" item only" if x["cost_is_item_only"] else "")
        rows.append(f"{x['title'][:48]} {cost}, profit £{x['net']:.2f} ({x['tier_rule'] or 'above £1,000 max'}) → {lab(x['gate'])}")
    top = ", ".join(f"{v} {lab(k)}" for k, v in list(audit["by_gate"].items())[:5])
    head = f"{audit['modelled']} priced · {audit['tier_passed_any_gate']} meet a tier's profit+ROI before evidence gates."
    parts = ([head + f" Stopped by: {top}."] if gates else []) + (["Best profit: " + (" · ".join(rows) or "none positive")] if best else [])
    return " ".join(parts)[:1000]


def _age_text(m, now):
    try:
        mins = int((now - dt.datetime.fromisoformat(m["observed_at"])).total_seconds() // 60)
        return f"{mins} min old" if mins < 90 else f"{mins // 60}h {mins % 60:02d}m old"
    except (KeyError, TypeError, ValueError): return "age unknown"


def _cross_border(row):
    from .scanners.hotukdeals import cross_border
    return row.get("cross_border") or cross_border(row.get("title", ""), row.get("merchant", ""))


def _delivery_text(row, m):
    d = m.get("inbound_delivery")
    basis = row.get("inbound_delivery_basis") or m.get("inbound_delivery_basis") or "stated in the deal"
    txt = ("Free" if d == 0 else f"£{d:.2f}") + " · " + basis.split(";")[0][:70]
    if row.get("click_collect") and not C.CLICK_AND_COLLECT_REALISTIC: txt += " · C&C not assumed"
    if _cross_border(row): txt = f"🌍 Ships from {_cross_border(row)} · " + txt
    return txt[:200]


def _sold_url(title):
    from .embeds import ebay_sold_url, short_query
    return ebay_sold_url(short_query(title))


def buttons(row):
    b = lambda label, url, emoji: {"type": 2, "style": 5, "label": label, "url": url[:512], "emoji": {"name": emoji}}
    out = [b("Open deal", row["url"], "🛒"), b("eBay sold", _sold_url(row["title"]), "📊")]
    src = ((row.get("ask_estimate") or {}).get("sources") or [{}])[0].get("url")
    if src: out.append(b("Cheapest eBay", src, "🏷️"))
    base = os.getenv("MH_DETAILS_PAGE_BASE", "").rstrip("/")
    if base.startswith("https://"):
        out.append(b("Full maths", base + "/deal/" + routing.policy_key(row["url"]), "🔎"))
    return [{"type": 1, "components": out[:5]}]


def card(row, kind_, now=None, drop=None):
    """One premium embed. kind_: 'deal' | 'near' | 'drop'. Raises if the maths cannot be shown."""
    now = now or dt.datetime.now(dt.timezone.utc)
    m = row["ask_estimate"]; x = maths(row)
    tier = T.tier_for(x["cost"]); cat = row.get("category")
    badge = C.HUB_TIER_BADGE.get(tier.key, "⚪") + " " + tier.label.upper()
    head = {"deal": "QUALIFIED FLIP", "near": "NEAR MISS", "drop": "PRICE DROP"}[kind_]
    colour = {"deal": C.HUB_TIER_COLOURS.get(tier.key, C.HUB_BRAND_COLOUR), "near": C.HUB_NEAR_MISS_COLOUR, "drop": C.HUB_DROP_COLOUR}[kind_]
    dem = m.get("demand") or {}
    sign = "+" if x["net"] >= 0 else "−"
    big = f"### 🛒 BUY £{x['cost']:.2f}  →  💰 SELL £{x['sale']:.2f}\n### 📈 PROFIT {sign}£{abs(x['net']):.2f}  ·  ROI {x['roi']:.1f}%"
    low, sellers = m.get("competition_low"), m.get("seller_count")
    why = (f"💡 Cheapest **new** UK eBay listing is £{low:.2f} across {sellers} sellers; this lands at £{x['cost']:.2f} delivered "
           f"from {row.get('merchant') or 'the retailer'} — {T.rule_text(tier)} needed for {tier.label}.")
    lines = [big, why]
    if kind_ == "near":
        gap = T.shortfall(x["net"], x["cost"]) or (0, 0)
        lines.append(f"📏 Needs " + " and ".join(p for p in ((f"+£{gap[0]:.2f} profit" if gap[0] else ""), (f"+{gap[1]:.1f}pts ROI" if gap[1] else "")) if p)
                     + " to qualify. Not a buy yet — watch for a price drop.")
    if kind_ == "drop" and drop:
        lines.insert(0, f"**📉 £{drop['was']:.2f} → £{row['price']:.2f}** (−{drop['pct']:.0f}%) since {drop['since']}")
    fields = [
        {"name": "🎯 Budget tier", "value": f"{tier.label}\n{T.rule_text(tier)}", "inline": True},
        {"name": "🔥 Demand", "value": f"{str(dem.get('level', 'medium')).title()}\n{dem.get('sellers', sellers)} sellers" + (f" · {dem['sold_quantity']} sold" if dem.get("sold_quantity") is not None else ""), "inline": True},
        {"name": "🛡️ Confidence", "value": f"{str(m.get('confidence', 'limited')).title()}\nComps {_age_text(m, now)}", "inline": True},
        {"name": "🚚 Inbound delivery", "value": _delivery_text(row, m), "inline": True},
        {"name": "🏬 Retailer", "value": (row.get("merchant") or "Retailer")[:60] + (" · " + row["watchlist"] if row.get("watchlist") else ""), "inline": True},
        {"name": "📦 Ship it", "value": f"{m.get('postage_service', 'Tracked parcel')}\n£{x['postage']:.2f} ({str(m.get('postage_band', '')).replace('xl', 'extra-large')})"[:200], "inline": True},
    ]
    comps = " ".join(f"[£{o['listed_total']:.2f}]({o['url']})" for o in (m.get("sources") or [])[:5] if o.get("url"))
    detail = (f"Sell £{x['sale']:.2f} − eBay fee £{x['fee']:.2f} − postage £{x['postage']:.2f} − packaging £{x['packaging']:.2f} "
              f"− returns £{x['returns']:.2f} − landed buy £{x['cost']:.2f} (item £{x['buy']:.2f} + delivery £{x['delivery']:.2f}) = **{sign}£{abs(x['net']):.2f}**.\n"
              + (f"Downside: undercut 3% (£{m['estimated_resale']:.2f}) → £{m['net_conservative']:.2f}.\n" if _num(m.get("net_conservative")) else "")
              + f"Comps (new, UK, delivered): {comps or 'n/a'}\nFee row {m.get('fee_category')}; eBay business fees incl. 20% VAT.")
    fields.append({"name": "🔎 Full maths & comps (tap to reveal)", "value": ("||" + detail[:990] + "||"), "inline": False})
    e = {"author": {"name": f"{badge} · {CATEGORY_BADGE.get(cat, cat)} · {head}"},
         "title": row["title"][:250], "url": row["url"], "color": colour, "description": "\n".join(lines)[:4000], "fields": fields,
         "footer": {"text": "Flippers Hub · eBay UK new asking prices, not sold · verify stock, exact item and checkout before buying"
                    + (" · 🌍 cross-border: check import charges and returns" if _cross_border(row) else "")},
         "timestamp": now.isoformat(timespec="seconds")}
    from .images import safe, metadata
    # Large verified product photo (same field the LEGO photo gate in discord.build_payload checks).
    if safe(row.get("thumb")): e["image"] = {"url": safe(row["thumb"])}
    e.update(metadata(row))
    e["_mh_hub_kind"] = kind_
    return e


def summary_line(r):
    m = r.get("ask_estimate") or {}
    x = maths(r) or {"net": m.get("net") or 0, "roi": m.get("roi") or 0, "cost": m.get("landed_cost") or 0, "sale": m.get("suggested_listing") or 0}
    return {"title": r["title"][:90], "url": r["url"], "tier": (T.tier_for(x["cost"]) or T.TIERS[-1]).key, "category": r.get("category"),
            "net": x["net"], "roi": x["roi"], "cost": x["cost"], "sale": x["sale"], "merchant": r.get("merchant")}


# ---------- daily summaries ----------
def _uk_now(now): return now.astimezone(UK)


def log_scan(state, rows, kinds, stats, now):
    """Rolling 24h log of what qualified (state only; never seen.json)."""
    if state is None: return {}
    log = state.setdefault("hub_log", {"deals": {}, "near": {}, "scans": []})
    cutoff = (now - dt.timedelta(hours=C.HUB_LOG_HOURS + 12)).isoformat()
    for k in ("deals", "near"):
        log[k] = {u: v for u, v in log[k].items() if v.get("at", "") >= cutoff}
    for r in rows:
        k = kinds.get(r["url"])
        if k in ("deal", "near"):
            log["deals" if k == "deal" else "near"][r["url"]] = {**summary_line(r), "at": now.isoformat(timespec="seconds")}
    log["scans"] = [s for s in log.get("scans", []) if s.get("at", "") >= cutoff][-80:] + [{
        "at": now.isoformat(timespec="seconds"), "offers": stats.get("scanned"), "supported": (stats.get("publication_stages") or {}).get("supported_market_estimates"),
        "errors": len(stats.get("errors") or [])}]
    return log


def daily_due(seen, now):
    uk = _uk_now(now)
    return uk.hour >= C.HUB_DAILY_SUMMARY_HOUR_UK and f"hubday:{uk.date().isoformat()}" not in seen


def _recent(log, k, now):
    cutoff = (now - dt.timedelta(hours=C.HUB_LOG_HOURS)).isoformat()
    return sorted([v for v in (log or {}).get(k, {}).values() if v.get("at", "") >= cutoff], key=lambda v: -v["net"])


def hub_summary(log, stats, now, tables=None):
    deals, near = _recent(log, "deals", now), _recent(log, "near", now)
    scans = [s for s in (log or {}).get("scans", []) if s.get("at", "") >= (now - dt.timedelta(hours=24)).isoformat()]
    per = {t.key: sum(d["tier"] == t.key for d in deals) for t in T.TIERS}
    tier_lines = "\n".join(f"{C.HUB_TIER_BADGE[t.key]} **{t.label}** — {per[t.key]} flip{'s' if per[t.key] != 1 else ''} · #{t.channel}" for t in T.TIERS)
    best = deals[0] if deals else None
    best_txt = (f"🏆 **Best flip:** [{best['title'][:70]}]({best['url']}) — +£{best['net']:.2f} ({best['roi']:.0f}% ROI), buy £{best['cost']:.2f}" if best
                else "🏆 **Best flip:** none qualified in the last 24h — the scanner never forces a bad buy.")
    sup = [s.get("supported") for s in scans if isinstance(s.get("supported"), int)]
    pl = lambda n, w: f"{n} {w}{'' if n == 1 else 's'}"
    health = (f"🩺 {pl(len(scans), 'scan')} in 24h · supported prices now {sup[-1] if sup else stats.get('publication_stages', {}).get('supported_market_estimates', '?')}"
              f" (24h low {min(sup) if sup else '?'}) · {stats.get('scanned', '?')} offers last scan · errors {sum(s.get('errors', 0) for s in scans)}")
    desc = "\n".join([f"**{pl(len(deals), 'qualified flip')}** and **{len(near)} near-miss{'' if len(near) == 1 else 'es'}** in the last 24 hours.", "", tier_lines, "", best_txt,
                      f"🎯 Near-misses: {len(near)} in #near-misses (positive profit, below the tier rule)", health, "",
                      "New here? Read **#how-it-works** — every card shows BUY → SELL → PROFIT after fees, postage and delivery."])
    return {"author": {"name": "FLIPPERS HUB · DAILY BRIEFING"}, "title": f"☀️ {_uk_now(now):%A %d %B}", "color": C.HUB_BRAND_COLOUR,
            "description": desc[:4000], "footer": {"text": "Flippers Hub · counts from live scans · asking prices, not sold · not financial advice"},
            "timestamp": now.isoformat(timespec="seconds")}


def tier_summary(t, log, now):
    deals = [d for d in _recent(log, "deals", now) if d["tier"] == t.key]
    near = [d for d in _recent(log, "near", now) if d["tier"] == t.key]
    lines = [f"`{i+1}.` [{d['title'][:60]}]({d['url']}) — **+£{d['net']:.2f}** · {d['roi']:.0f}% · buy £{d['cost']:.2f}" for i, d in enumerate(deals[:6])]
    body = ("\n".join(lines) if lines else "No qualifying flips in this budget in the last 24 hours.")
    body += f"\n\nRule: {T.rule_text(t)} after fees, postage, packaging, returns and delivery."
    if near: body += f"\n🎯 Closest near-miss: [{near[0]['title'][:55]}]({near[0]['url']}) +£{near[0]['net']:.2f} — see #near-misses."
    return {"author": {"name": f"{C.HUB_TIER_BADGE[t.key]} {t.label.upper()} · DAILY SUMMARY"}, "title": f"{len(deals)} qualified flip{'s' if len(deals) != 1 else ''} · last 24h",
            "color": C.HUB_TIER_COLOURS[t.key], "description": body[:4000],
            "footer": {"text": "Flippers Hub · one summary per budget channel per day"}, "timestamp": now.isoformat(timespec="seconds")}


# ---------- the router ----------
def route(rows, stats, seen, send, ok, dry=False, max_cards=None, state=None, now=None, live_status=None, drops=None):
    """Post qualified flips / near-misses / price drops + the daily summaries. Returns seen keys."""
    from .scanners import hotukdeals
    now = now or dt.datetime.now(dt.timezone.utc)
    live_status = live_status or (lambda r: hotukdeals.live_status(r["url"]) if "hotukdeals.com/deals/" in str(r.get("url")) else "live")
    WOULD_POST.clear()
    new = set()
    max_cards = C.HUB_MAX_DEALS_PER_SCAN if max_cards is None else max_cards
    if dry and not max_cards: max_cards = C.HUB_MAX_DEALS_PER_SCAN   # a no-send run simulates the live per-scan cap
    kinds = {r["url"]: kind(r) for r in rows}
    counts = {"qualified": 0, "near_miss": 0, "loss_or_skip_held": 0, "posted_deals": 0, "posted_near": 0, "posted_drops": 0,
              "expired_skipped": 0, "unknown_expiry_retry": 0, "low_demand_research": 0, "per_tier": {t.key: 0 for t in T.TIERS}}
    for r in rows:
        m = r.get("ask_estimate") or {}
        if kinds[r["url"]] == "deal": counts["qualified"] += 1; counts["per_tier"][(T.tier_for(m["landed_cost"]) or T.TIERS[-1]).key] += 1
        elif kinds[r["url"]] == "near": counts["near_miss"] += 1
        elif publication.allowed(r) and _num(m.get("net")) and m["net"] <= 0: counts["loss_or_skip_held"] += 1
        if (m.get("demand") or {}).get("level") == "low" and publication.allowed(r): counts["low_demand_research"] += 1
    from .scanners.hotukdeals import dedupe_key

    def post(key, embeds, comps, kind_, row):
        used, fb = resolve(key)
        st = send(used or key, embeds, comps, dry)
        WOULD_POST.append({"channel": "#" + key, "delivered_via": ("#" + used) if used else None, "fallback": fb, "kind": kind_,
                           "title": row.get("title") if row else embeds[0].get("title"), "url": row.get("url") if row else None,
                           "tier": (row or {}).get("_tier"), "profit": (row or {}).get("_net"), "status": st or ("dry-run" if dry else 0)})
        return st

    def live(r):
        status = live_status(r)
        if status == "expired": counts["expired_skipped"] += 1
        elif status != "live": counts["unknown_expiry_retry"] += 1
        return status == "live"

    ranked = sorted([r for r in rows if kinds[r["url"]]], key=lambda r: (kinds[r["url"]] != "deal", -(r["ask_estimate"]["net"])))
    planned = []
    for r in ranked:   # every candidate with its target channels, before caps / seen / expiry
        x = maths(r); t = T.tier_for(x["cost"]) or T.TIERS[-1]; k_ = kinds[r["url"]]
        targets = [t.channel] if k_ == "deal" else ["near-misses"]
        if k_ == "deal" and CATEGORY_CHANNEL.get(r.get("category")): targets.append(CATEGORY_CHANNEL[r["category"]])
        if k_ == "deal" and ((r["ask_estimate"].get("demand") or {}).get("level") == "high"): targets.append("fast-movers")
        planned.append({"kind": k_, "title": r["title"], "url": r["url"], "merchant": r.get("merchant"), "category": r.get("category"), "tier": t.key,
                        "targets": targets, "resolved": {c: resolve(c)[0] for c in targets}, **{k: x[k] for k in ("cost", "sale", "net", "roi")},
                        "demand": (r["ask_estimate"].get("demand") or {}).get("level"), "confidence": r["ask_estimate"].get("confidence")})
    near_posted = 0
    for r in ranked:
        k_ = kinds[r["url"]]; m = r["ask_estimate"]; x = maths(r)
        r["_tier"], r["_net"] = (T.tier_for(x["cost"]) or T.TIERS[-1]).key, x["net"]
        key = ("deal:v2:" if k_ == "deal" else "nm:v1:") + dedupe_key(r["title"], r["price"])
        if key in seen: continue
        if k_ == "deal" and counts["posted_deals"] >= max_cards: continue
        if k_ == "near" and near_posted >= C.HUB_MAX_NEAR_MISSES_PER_SCAN: continue
        if not live(r): continue
        e = card(r, k_, now)
        if k_ == "deal":
            st = post(r["_tier"], [e], buttons(r), "deal", r)
            if ok(st) or dry:
                new.add(key); counts["posted_deals"] += 1
                mirror = CATEGORY_CHANNEL.get(r.get("category"))
                if mirror and resolve(mirror)[0]: post(mirror, [card(r, "deal", now)], buttons(r), "category-mirror", r)
                if (m.get("demand") or {}).get("level") == "high" and resolve("fast-movers")[0]:
                    post("fast-movers", [card(r, "deal", now)], buttons(r), "fast-mover-mirror", r)
        else:
            st = post("near-misses", [e], buttons(r), "near-miss", r)
            if ok(st) or dry: new.add(key); near_posted += 1; counts["posted_near"] += 1
    # Price drops: only items that qualify or are near-misses right now.
    for r, prev in (drops or [])[:20]:
        if counts["posted_drops"] >= C.HUB_MAX_PRICE_DROPS_PER_SCAN: break
        if kinds.get(r["url"]) not in ("deal", "near"): continue
        key = f"pd:{r['url']}:{r['price']}"
        if key in seen or not live(r): continue
        x = maths(r); r["_tier"], r["_net"] = (T.tier_for(x["cost"]) or T.TIERS[-1]).key, x["net"]
        info = {"was": prev["price"], "pct": (1 - r["price"] / prev["price"]) * 100, "since": str(prev.get("ts", ""))[:10]}
        st = post("price-drops", [card(r, "drop", now, info)], buttons(r), "price-drop", r)
        if ok(st) or dry: new.add(key); counts["posted_drops"] += 1
    log = log_scan(state, rows, kinds, stats, now)
    if state is not None and daily_due(seen, now):
        sent = post("daily-briefing", [hub_summary(log, stats, now)], None, "daily-briefing", None)
        briefing_target = resolve("daily-briefing")[0]
        for t in T.TIERS:
            used, fb = resolve(t.channel)
            # One summary per budget channel; never stack four copies into a shared fallback channel.
            if fb and used == briefing_target: continue
            post(t.channel, [tier_summary(t, log, now)], None, "tier-daily-summary", None)
        if ok(sent) or dry: new.add(f"hubday:{_uk_now(now).date().isoformat()}")
    counts["expiry"] = dict(hotukdeals.EXPIRY)
    counts["routes"] = route_table()
    from . import guild_hooks
    counts["webhook_lookup"] = dict(guild_hooks.STATUS)
    counts["would_post"] = list(WOULD_POST)
    counts["planned"] = planned
    counts["gate_audit"] = gate_audit(rows, now)
    stats["flippers_hub"] = counts
    stats["expiry_check"] = dict(hotukdeals.EXPIRY)
    return new

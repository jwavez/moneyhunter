"""Once-per-UK-day digest for every deal channel, built from the current scan.

Why: since 8 Nov 2026 (PR #22 mandatory supported resale price, PR #24 research-watch
split) the per-scan WATCH cards only reach #research-watch, and only when an item is
new or its buy price moved >=10%. Category channels, #trending, #price-drops and
#price-errors only fire for opportunity signals, which have been zero. This module
adds ONE daily summary per channel so no channel goes silent, without changing any
per-scan alert gate.

Rules kept:
- Only publication.allowed items (exact_priced) with a passing LEGO image gate are named.
- Unpriced / research_model_only offers are never named; they appear only as counts.
- Research items are labelled NOT a buy. Nothing is routed to #opportunities unless
  routing.opportunity() is true. Fragrance never gets a buy label here.
- Daily keys (daily:<UK date>:<channel>) are separate from product seen keys, so the
  per-item dedupe / Task 17 price-change logic is untouched and nothing is reset.
"""
import datetime as dt
from zoneinfo import ZoneInfo

from . import images, publication, routing
from .policy import current

UK = ZoneInfo("Europe/London")

# Discord channel (webhook key) -> scanner categories shown there.
CATEGORY_CHANNELS = {
    "lego": ("lego",),
    "games-consoles": ("gaming",),
    "trainers": ("trainers", "sportswear"),
    "tools": ("tools",),
    "fragrance": ("fragrance",),
    "tech": ("tech",),
}
SIGNAL_CHANNELS = ("opportunities", "fast-movers", "trending", "price-drops", "price-errors")
RESEARCH_CHANNEL = "research-watch"
ALL_DAILY_CHANNELS = tuple(CATEGORY_CHANNELS) + (RESEARCH_CHANNEL,) + SIGNAL_CHANNELS
TOP_N = 5

CHANNEL_LABEL = {
    "lego": "🧱 Bricks & sets", "games-consoles": "🎮 Games & consoles", "trainers": "👟 Trainers",
    "tools": "🛠️ Tools", "fragrance": "🧴 Fragrance", "tech": "🎧 Tech",
    "research-watch": "🔎 Research watch", "opportunities": "✅ Opportunities",
    "fast-movers": "⚡ Fast movers", "trending": "🔥 Trending", "price-drops": "📉 Price drops",
    "price-errors": "⚡ Price errors",
}


def uk_date(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    return now.astimezone(UK).date()


def daily_key(channel, now=None):
    return f"daily:{uk_date(now).isoformat()}:{channel}"


def buy_price(row):
    for k in ("price", "item_price", "buy"):
        v = row.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return float(v)
    return None


def publishable_priced(rows):
    """exact_priced and image-gate passing, de-duplicated by URL."""
    out, seen_urls = [], set()
    for r in rows:
        url = r.get("url")
        if not url or url in seen_urls:
            continue
        if not publication.allowed(r) or not images.publishable(r):
            continue
        seen_urls.add(url)
        out.append(r)
    return out


def _rank(row):
    m = row.get("ask_estimate") or {}
    v = m.get("net") if m.get("delivery_known") else m.get("net_before_unknown_delivery")
    opp = 1 if routing.opportunity(row) else 0
    return (-opp, -(v if isinstance(v, (int, float)) else -1e9))


def label(row):
    if routing.opportunity(row):
        return "CHECK — verify stock, exact item and checkout costs; not a verified BUY"
    m = row.get("ask_estimate") or {}
    if row.get("category") == "fragrance":
        return "RESEARCH ONLY — fragrance cannot create a buy signal"
    if m.get("above_budget"):
        return "ABOVE BUDGET — watch only, not an opportunity"
    v = m.get("net") if m.get("delivery_known") else m.get("net_before_unknown_delivery")
    if isinstance(v, (int, float)) and v < 0:
        return "SKIP — estimated loss, not an opportunity"
    return "NOT A BUY — small margin or evidence/cost gaps"


def _primary_net(row):
    """Net at the card's starting listing (same number as the card header)."""
    m = row.get("ask_estimate") or {}
    v = m.get("net") if m.get("delivery_known") else m.get("net_before_unknown_delivery")
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and row.get("category") != "fragrance" else None


def _money(row, sale):
    m = row.get("ask_estimate") or {}
    net = _primary_net(row)
    if net is None:
        return ""
    known = m.get("delivery_known")
    roi = m.get("roi") if known else None
    return (f" · profit {('+' if net >= 0 else '−')}£{abs(net):.2f}" + ("" if known else " before unknown delivery")
            + (f" ({roi:.0f}% ROI)" if isinstance(roi, (int, float)) else "") + " after eBay fees/postage/pack/returns")


def line(row):
    p = publication.proof(row)
    buy = buy_price(row)
    buy_txt = f"£{buy:.2f}" if buy is not None else "unknown"
    merchant = row.get("merchant") or "retailer"
    rb = p.get("robust") or {}
    est = p.get("est_sell_robust")
    sell = f"sell £{p['listing']:.2f} (1p under cheapest NEW UK ask)" + _money(row, p['listing'])
    if isinstance(est, (int, float)):
        sell += f" · typical ask P30 £{est:.2f} ({rb.get('comp_count', '?')} asks; reference only)"
    return (f"• [{(row.get('title') or '')[:60]}]({row['url']}) · buy {buy_txt} at {merchant} · "
            f"{sell} · {label(row)}")


def _net_at(row, sale):
    from . import config as C
    from .fees import net_profit, fee_category
    buy = buy_price(row)
    if buy is None or row.get("category") == "fragrance" or not isinstance(sale, (int, float)):
        return None
    delivery = row.get("inbound_delivery")
    if not isinstance(delivery, (int, float)) or isinstance(delivery, bool):
        delivery = row.get("landed_cost")
        if isinstance(delivery, (int, float)) and not isinstance(delivery, bool):
            buy = delivery
        else:
            return None
    else:
        buy = buy + delivery
    cat = row.get("category", "default")
    return net_profit(sale, buy, "ebay_business", fee_category(cat, row.get("title", "")), C.postage_for(cat), C.PACKAGING, C.RETURNS_ALLOWANCE).net


def _counts(rows, cats=None):
    sel = [r for r in rows if cats is None or r.get("category") in cats]
    priced = publishable_priced(sel)
    models = [r for r in sel if r.get("ask_estimate") and r not in priced]
    return {"offers": len(sel), "priced": len(priced), "research_model_only": len(models),
            "unpriced": len(sel) - len(priced) - len(models)}


def research_model_rows(rows, cats=None):
    """research_model_only rows with a robust P30 estimate (>=5 matched sellers, tight IQR).

    Shown in category digests as RESEARCH ONLY: never a supported price, never CHECK/BUY.
    """
    out, seen_urls = [], set()
    for r in rows:
        url = r.get("url")
        if not url or url in seen_urls or (cats is not None and r.get("category") not in cats):
            continue
        m = r.get("ask_estimate") or {}
        rb = m.get("robust") or {}
        if not m or publication.allowed(r) or not rb.get("robust_ok"):
            continue
        if not isinstance(rb.get("est_sell"), (int, float)):
            continue
        seen_urls.add(url)
        out.append(r)
    return out


def research_line(row):
    m = row.get("ask_estimate") or {}
    rb = m.get("robust") or {}
    est = rb.get("est_sell")
    buy = buy_price(row)
    buy_txt = f"£{buy:.2f}" if buy is not None else "unknown"
    why = (row.get("publication_proof") or {}).get("reason")
    if m.get("stale_research_only"):
        why = f"comps {m.get('observation_age_hours', '?')}h old (>6h)"
    label_txt = "RESEARCH ONLY — fragrance cannot create a buy signal" if row.get("category") == "fragrance" else \
        "RESEARCH ONLY — not a supported price" + (f" ({why})" if why else "")
    listing = m.get("suggested_listing")
    sell_txt = f"lowest-ask listing £{listing:.2f}" + _money(row, listing) + " · " if isinstance(listing, (int, float)) else ""
    return (f"• [{(row.get('title') or '')[:60]}]({row['url']}) · buy {buy_txt} at {row.get('merchant') or 'retailer'} · "
            f"{sell_txt}typical ask P30 £{est:.2f} ({rb.get('comp_count', '?')} asks; "
            f"£{rb.get('low', 0):.2f}–£{rb.get('high', 0):.2f}) · {label_txt}")


def _research_rank(row):
    net = _primary_net(row)
    return -(net if isinstance(net, (int, float)) else -1e9)


def _footer():
    return {"text": "MONEYHUNTER · daily digest · supported competitor asks are not sold prices · estimates only, not advice"}


def category_embed(channel, rows):
    cats = CATEGORY_CHANNELS[channel]
    priced = sorted(publishable_priced([r for r in rows if r.get("category") in cats]), key=_rank)
    top = priced[:TOP_N]
    c = _counts(rows, cats)
    day = uk_date().strftime("%a %d %b")
    head = f"{CHANNEL_LABEL[channel]} · daily digest · {day}"
    summary = (f"Scanned {c['offers']} {CHANNEL_LABEL[channel]} offers · {c['priced']} with a supported resale price · "
               f"{c['research_model_only']} research-model only · {c['unpriced']} unpriced (held in background research, not shown).")
    research = sorted(research_model_rows(rows, cats), key=_research_rank)[:3]
    research_block = ""
    if research:
        research_block = ("\n\nResearch-model estimates (robust P30 of matched NEW UK asks; NOT supported prices, "
                          "NOT buy signals):\n" + "\n".join(research_line(r) for r in research))
    if top:
        desc = ("Best priced prospects today. These are supported research prices, NOT buy signals unless marked CHECK.\n\n"
                + "\n".join(line(r) for r in top) + research_block + "\n\n" + summary)
    else:
        desc = ("No qualifying priced deals today for this channel." + research_block + "\n\n" + summary +
                "\nA supported resale price needs 5+ independent UK NEW eBay sellers with known delivery. "
                "No price is invented to fill this channel.")
    e = {"title": head, "color": 0x3B82F6 if (top or research) else 0x64748B, "description": desc[:4000], "footer": _footer()}
    if top:
        e["_mh_product_rows"] = top
    e["_mh_research_rows"] = research
    return e, top


def research_embed(rows):
    priced = sorted(publishable_priced(rows), key=_rank)
    top = priced[:TOP_N * 2]
    c = _counts(rows)
    day = uk_date().strftime("%a %d %b")
    summary = (f"Scanned {c['offers']} offers · {c['priced']} supported-price · {c['research_model_only']} research-model only · "
               f"{c['unpriced']} unpriced (held).")
    if top:
        desc = "Top priced research items today across all categories (NOT buy signals unless marked CHECK):\n\n" + \
               "\n".join(line(r) for r in top) + "\n\n" + summary
    else:
        desc = "No qualifying priced research items today.\n\n" + summary
    e = {"title": f"🔎 Research watch · daily digest · {day}", "color": 0xF59E0B, "description": desc[:4000], "footer": _footer()}
    if top:
        e["_mh_product_rows"] = [r for r in top if r.get("category") != "lego"]
    return e, top


def signal_embed(channel, rows):
    signals = sorted([r for r in publishable_priced(rows) if routing.opportunity(r)], key=_rank)
    c = _counts(rows)
    day = uk_date().strftime("%a %d %b")
    near = sorted([r for r in publishable_priced(rows) if not routing.opportunity(r)], key=_rank)[:3]
    if signals:
        desc = "Qualifying CHECK / manual-review signals today (verify before buying):\n\n" + "\n".join(line(r) for r in signals[:TOP_N])
        shown = signals[:TOP_N]
    elif channel == "opportunities":
        # Evidence-state routing: #opportunities only carries CHECK / manual-review / supported positives.
        shown = []
        desc = ("No qualifying opportunity signals today for ✅ Opportunities.\n"
                f"Scanned {c['offers']} offers · {c['priced']} supported-price · 0 opportunity signals. "
                "An opportunity needs a supported price, known inbound delivery and positive net within the "
                f"£{current()['cap']:.0f} cap. Priced research near-misses are in the daily category digests and #research-watch.")
    else:
        shown = near
        desc = (f"No qualifying {'opportunity' if channel == 'opportunities' else 'buy'} signals today for {CHANNEL_LABEL[channel]}.\n"
                f"Scanned {c['offers']} offers · {c['priced']} supported-price · 0 opportunity signals. "
                "An opportunity needs a supported price, known inbound delivery and positive net within the "
                f"£{current()['cap']:.0f} cap.")
        if near:
            desc += "\n\nTop priced near-misses today (research only, NOT buys):\n" + "\n".join(line(r) for r in near)
    e = {"title": f"{CHANNEL_LABEL[channel]} · daily digest · {day}", "color": 0x22C55E if signals else 0x64748B,
         "description": desc[:4000], "footer": _footer()}
    rows_meta = [r for r in shown if r.get("category") != "lego"]
    if rows_meta:
        e["_mh_product_rows"] = rows_meta
    return e, shown, near


def build(rows):
    """Return {channel: (embed, items)} for every daily channel."""
    plan = {}
    for ch in CATEGORY_CHANNELS:
        plan[ch] = category_embed(ch, rows)
    plan[RESEARCH_CHANNEL] = research_embed(rows)
    for ch in SIGNAL_CHANNELS:
        e, sig, _near = signal_embed(ch, rows)
        plan[ch] = (e, sig)
    return plan


def _item(row):
    p = publication.proof(row)
    return {"title": row.get("title"), "url": row.get("url"), "category": row.get("category"),
            "merchant": row.get("merchant"), "buy_price": buy_price(row),
            "supported_sell_listing": p.get("listing"), "est_sell_robust_p30": p.get("est_sell_robust"),
            "robust_comps": (p.get("robust") or {}).get("comp_count"), "label": label(row),
            "pricing_label": "exact_priced"}


def _research_item(row):
    m = row.get("ask_estimate") or {}
    rb = m.get("robust") or {}
    return {"title": row.get("title"), "url": row.get("url"), "category": row.get("category"),
            "merchant": row.get("merchant"), "buy_price": buy_price(row),
            "research_est_sell_p30": rb.get("est_sell"), "robust_comps": rb.get("comp_count"),
            "comp_range": [rb.get("low"), rb.get("high")], "iqr_ratio": rb.get("iqr_ratio"),
            "stale_research_only": bool(m.get("stale_research_only")),
            "observation_age_hours": m.get("observation_age_hours"),
            "net_at_p30": _net_at(row, rb.get("est_sell")),
            "net_at_listing": _primary_net(row),
            "not_supported_reason": (row.get("publication_proof") or {}).get("reason"),
            "pricing_label": "research_model_only"}


def lego_cards(items, card_fn, limit=3):
    """Individual LEGO cards so each carries its verified product image (image gate stays)."""
    cards = []
    for r in items:
        if r.get("category") != "lego" or not images.publishable(r):
            continue
        row = dict(r)
        if row.get("price") is None:
            row["price"] = buy_price(r)
        if row.get("price") is None:
            continue
        cards.append(card_fn(row))
        if len(cards) >= limit:
            break
    return cards


def configured(channel):
    """True when a webhook exists for this channel (including evidence-route aliases)."""
    from . import hub
    h = hub.hooks()
    alias = {"opportunities": "verify", "research-watch": "near-misses", "diagnostics": "bot-status"}.get(channel, "")
    return bool(h.get(channel) or (alias and h.get(alias)))


def post_daily(rows, seen, send, ok, dry=False, now=None, card_fn=None):
    """Post one digest per channel per UK day. Returns (new_seen_keys, report)."""
    new = set()
    report = {"uk_date": uk_date(now).isoformat(), "channels": {}}
    plan = build(rows)
    for ch in ALL_DAILY_CHANNELS:
        key = daily_key(ch, now)
        embed, items = plan[ch]
        embed["_mh_daily_digest"] = True
        embeds = [embed]
        if card_fn is not None and ch in ("lego", RESEARCH_CHANNEL):
            embeds += lego_cards(items, card_fn)
        entry = {"items": [_item(r) for r in items], "count": len(items),
                 "title": embed.get("title"), "description": embed.get("description"),
                 "lego_image_cards": len(embeds) - 1,
                 "research_model_items": [_research_item(r) for r in embed.get("_mh_research_rows", [])]}
        if key in seen:
            entry["status"] = "already_posted_today"
            report["channels"][ch] = entry
            continue
        if not dry and not configured(ch):
            entry["status"] = "no_webhook_configured"
            report["channels"][ch] = entry
            continue
        from . import discord as D
        if D.build_payload(embeds) is None:
            # Final serializer would hold this message (price proof / LEGO image); do not count it.
            entry["status"] = "held_by_serializer"
            report["channels"][ch] = entry
            continue
        st = None
        for part in D.split_messages(embeds):
            st = send(ch, part, None, dry)
            if not (ok(st) or dry):
                break
        if ok(st) or dry:
            new.add(key)
            entry["status"] = "would_post" if dry else "posted"
        else:
            entry["status"] = f"not_delivered ({st or 'no webhook/network'})"
        report["channels"][ch] = entry
    return new, report

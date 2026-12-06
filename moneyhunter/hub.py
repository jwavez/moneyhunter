"""Routes scanner output to the community hub channels. Community-safe: deal data only.
Webhook URLs come from env MONEYHUNTER_WEBHOOKS (JSON {channel: url}); never printed."""
import datetime as dt, json, os, re, urllib.request
from . import discord as D, embeds as E, sell as S
from .scanners import hotukdeals
from . import product_format as PF, presentation, publication, routing

DATA = os.path.join(os.path.dirname(__file__), "..", "data")
PRICES = os.path.join(DATA, "prices.json")
CAT_CHANNEL = {"trainers": "trainers", "sportswear": "trainers", "lego": "lego", "gaming": "games-consoles",
               "tools": "tools", "fragrance": "fragrance", "tech": "tech", "tcg": "pokemon-tcg"}
PRICE_ERROR_RE = re.compile(r"price (error|glitch|mistake)|pricing error|glitch|mispric", re.I)   # [H]
HOT_HEAT, ERROR_HEAT, DROP_PCT = 200, 500, 10   # [H] hot ≥200° to category channels, very hot ≥500° to #price-errors, drop ≥10%
GROCERY_RE = re.compile(r"\b(tesco|asda|sainsbury|iceland|morrisons|aldi|lidl|co-?op|ocado|waitrose|clubcard|nectar|"
                        r"farmfoods|heron|b&m|home bargains|poundland|fuel|petrol|takeaway|just eat|deliveroo|uber eats|"
                        r"greggs|mcdonald|kfc|subway|costa|starbucks|burger king|nando)\b", re.I)   # not flippable
NOT_RESELLABLE_RE = re.compile(
    r"\b(steam|pc game|pc code|cd ?key|game key|digital|download|dlc|season pass|code in a box|e-?gift|gift card|voucher|"
    r"subscription|membership|game pass|ps plus|playstation plus|nintendo online|prime video|to buy prime|to rent|rental|"
    r"rent |streaming|ebook|kindle edition|audible|audiobook|app store|in-app|vpn|broadband|sim only|sim card|insurance|"
    r"soy sauce|sauce|coffee|tea bags|snack|chocolate|crisps|biscuit|cereal|drink|bottle of|wine|beer|lager|gin|vodka|whisky|"
    r"water|juice|protein|vitamin|food|munch|meal|pizza|"
    r"dishwasher|detergent|laundry|washing (up|liquid|powder|capsules|pods)|fabric|toilet|kitchen roll|bin bags|cleaner|"
    r"bleach|shampoo|conditioner|toothpaste|razor blades|nappies|wipes|tablets|capsules|pods|batteries|light ?bulb|"
    r"thermo bottle|flask|food storage|container|tupperware|plant|compost|pet food|cat litter|"
    r"pre-?order|preorder|blu-?ray|dvd|4k uhd|box ?set|film collection|movie collection|"
    r"e-?scooter|electric scooter|scooter|e-?bike)\b", re.I)   # [H] digital, pre-orders, discs, scooters never flip fast
CAT_LABEL = {"trainers": "👟 Trainers", "sportswear": "👕 Sportswear", "lego": "🧱 LEGO", "gaming": "🎮 Games & consoles",
             "tools": "🛠️ Tools", "fragrance": "🧴 Fragrance", "tech": "🎧 Tech", "tcg": "🃏 Pokémon TCG"}
DELIVERY_FAILURES = []
DELIVERY_COUNTS = {}
WATCH_PER_CHANNEL = 3   # [H] max WATCH cards per category channel per run

DIGITAL_STOREFRONTS = {"eneba", "loaded", "cdkeys", "cdkeys.com", "steam", "gog", "gog.com", "xbox", "microsoft", "nintendo eshop", "playstation store"}

def digital_store_risk(it):
    """Conservative source/format risk, not an assertion that every store item is digital.

    Explicit hardware can still be a physical research candidate. A game sold by a
    code/storefront source is not promoted merely because its title omitted 'digital'.
    """
    title = it.get("title", "")
    hardware = re.search(r"\b(controller|headset|keyboard|mouse|console|racing wheel)\b", title, re.I)
    return bool(PF.reason(it))

def resellable(it) -> bool:
    """Physical goods in a category we price; never food, household, consumables, digital or rentals."""
    return it.get("category") in CAT_LABEL and it.get("online_eligible", hotukdeals.online_status(it.get("title", ""))) and not digital_store_risk(it) and not NOT_RESELLABLE_RE.search(it.get("title") or "")

def sell_needed(buy: float, category: str, postage=None):
    """From the fee engine at this landed buy price: breakeven sell price, and the sell price that meets
    the budget-tier rule for that buy (e.g. under £100 needs £10 and 20%)."""
    from . import config as C
    from .fees import net_profit
    post = C.postage_for(category) if postage is None else postage
    net = lambda p: net_profit(p, buy, "ebay_business", category, post, C.PACKAGING, C.RETURNS_ALLOWANCE).net
    def solve(goal):
        lo, hi = 0.0, buy * 4 + 50
        for _ in range(50):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if net(mid) < goal else (lo, mid)
        import math; return math.ceil(hi * 100) / 100
    from . import tiers as T
    t = T.tier_for(buy) or T.TIERS[-1]
    return solve(0.0), solve(max(t.min_profit, buy * t.min_roi)), post

def watch_card(it, prices):
    from . import intel as I
    from . import matching as M
    from .policy import current
    policy = current()
    if PF.reason(it):return PF.research_card(it)
    it=PF.normalize(it)
    be, tgt, post = sell_needed(it["price"] + (it.get("inbound_delivery") or 0), it["category"])
    t = M.norm(it["title"] + " " + it.get("desc", ""))
    kids = it["category"] in ("trainers", "sportswear") and any(M.has(t, w) for w in M.KIDS)
    heat = f" · HUKD heat {it['heat']}° (not resale evidence)" if it.get("heat") is not None else ""
    e = {"author": {"name": f"{CAT_LABEL[it['category']]} · WATCH · not priced"},
         "title": ("👀 " + it["title"])[:250], "url": it["url"], "color": 0x64748B,
         "description": f"**£{it['price']:.2f}** at {it.get('merchant') or 'retailer'}{heat}\n"
                        "Competitor-based estimates are not sold prices or a verified BUY. Check exact variant, retailer stock and delivery."
                        + (" Inbound delivery unknown: required resale targets are minimums; any profit figure is an upper bound before delivery." if it.get("inbound_delivery") is None else " Delivery included in calculations.")
                        + ("\n⚠️ Kids' sizes: adult sold prices do not apply." if kids else ""),
         "fields": [{"name": "Breakeven sell price", "value": f"£{be:.2f}", "inline": True},
                    {"name": "Minimum sale needed for policy — NOT market price", "value": f"£{tgt:.2f}+", "inline": True},
                    {"name": "Price history", "value": I.price_history(title_key(it["title"]), it["price"], prices), "inline": True},
                    {"name": "Days to sell", "value": S.dts_label(it["category"], it.get("days_to_sell")), "inline": True},
                    {"name": "Sell on", "value": S.sell_on_value(it["category"], tgt), "inline": True},
                    {"name": "Max hold", "value": S.HOLD_TIP, "inline": False}]
                   + ([{"name": "Quick-cash floor", "value": "Exact CeX CASH/bank quote only, subject to testing. Voucher value is not cash; online payout is not same-day guaranteed.", "inline": False}]
                      if it["category"] in S.CEX_FLOOR else [])
                   + [{"name": "Retailer", "value": I.retailer(it.get("merchant", ""), it["title"])["label"][:200], "inline": False}],
         "footer": {"text": f"Fee/postage assumptions used for policy math: eBay business fees incl 20% VAT, £{post:.2f} postage, £0.50 packaging, 3% returns · strong = £{policy['strong_net']:g} net and {policy['strong_roi']*100:g}% ROI"}}
    if it['category']=='fragrance':
        from .transport import scenario
        sc=scenario(it)
        p=sc['profile']
        qualifier='conditional tariff scenario' + ('; excluding UNKNOWN inbound delivery' if not sc.get('inbound_known') else '')
        e['fields'][0]={'name':'Breakeven required resale — NOT market value','value':f"£{sc['breakeven']:.2f}+ ({qualifier})" if sc['breakeven'] is not None else p['reason'],'inline':False}
        e['fields'][1]={'name':'Strong-policy required resale — NOT valuation','value':f"£{sc['required_resale']:.2f}+ ({qualifier})" if sc['required_resale'] is not None else 'Unknown until an applicable compliant transport profile and costs are established','inline':False}
        e['fields'].append({'name':'Bottle-specific CONDITIONAL delivery scenario','value':transport_text(sc)[:1000],'inline':False})
        e['footer']['text']='Market sell estimate is independent of postage. Tariff scenario is NOT a parcel quote, insurance guarantee or buying approval. Evri prohibits perfume.'
        if not it.get('ask_estimate'):
            e['fields'].insert(0,{'name':'Estimated sell price — competitor asks','value':'Not established: '+it.get('ask_status','exact bottle type/concentration/ml comparable offers not yet available')+'. A required resale target is NOT an estimated selling price.','inline':False})
    model = it.get("ask_estimate")
    if not model and it["price"] + (it.get("inbound_delivery") or 0) > policy["cap"]:
        e["author"]["name"] = "ABOVE BUDGET — WATCH ONLY · not valued"
    if model:
        e["author"]["name"] = CAT_LABEL[it["category"]] + " · " + model["signal"]
        e["fields"] = estimate_fields(model) + e["fields"]
        if model.get("card_summary"):
            top = "**" + model["card_summary"] + "**"
            if model.get("channels_summary"): top += "\nChannels: " + model["channels_summary"]
            e["description"] = top + "\n" + e["description"]
    if (it.get("image_basis") or "").startswith("Reference"):
        e["description"] += "\nImage: exact-set reference; check actual listing condition."
    if it.get("thumb"):
        from .images import safe
        if safe(it["thumb"]):e["image"] = {"url":safe(it["thumb"])}
    from .images import metadata
    e.update(metadata(it))
    e["fields"]=presentation.fields(it,model)+[f for f in e["fields"] if not any(t in f['name'].lower() for t in ('breakeven','minimum sale','strong-policy required','max landed buy','conditional profit scenario'))]
    if publication.allowed(it) and not routing.opportunity(it):
        e['author']['name']='Supported research — NOT an opportunity'
        if model and model.get('transport_validated') is False:e['author']['name']='Transport blocked — no buy signal'
        elif model and model.get('above_budget'):e['author']['name']='ABOVE BUDGET — WATCH ONLY, not an opportunity'
        elif 'SKIP' in e['fields'][2]['value']:e['author']['name']='Supported negative — SKIP, not an opportunity'
    e["fields"].append({"name":"Policy math — hidden by default","value":"Use /menu → Resale Estimates → Policy calculation (not market). Required sale prices are not valuations.","inline":False})
    if it.get('secondary_offer_note'):e['fields'].append({'name':'Optional accessory — NOT postage or included bundle','value':str(it['secondary_offer_note'])[:1000],'inline':False})
    return e


def estimate_fields(m):
    if m.get('transport_validated') is False:
        sc=m.get('transport_scenario',{})
        value='Unknown: no applicable verified outbound quote. Market estimate above remains available.'
        if sc.get('status')=='conditional_tariff_scenario':
            value=(f"£{sc['net']:.2f} / {sc['roi']:.1f}% ROI" if sc.get('net') is not None else f"Up to £{sc['net_before_unknown_delivery']:.2f} BEFORE unknown inbound delivery" if sc.get('net_before_unknown_delivery') is not None else 'Unknown')+' — CONDITIONAL tariff/packaging scenario only; actual net/ROI not established.'
        return [
            {'name':'Market estimate — supported comparators only','value':f"£{m['estimated_resale']:.2f}; suggested listing £{m['suggested_listing']:.2f}. Model range £{m['estimated_range'][0]:.2f}–£{m['estimated_range'][1]:.2f}. {m['seller_count']} independent sellers / {m['sample_count']} samples; {m['confidence']} confidence. NOT sold or guaranteed.",'inline':False},
            {'name':'Conditional profit scenario / actual net UNKNOWN','value':value,'inline':False},
            {'name':'Exact variant and provenance checks','value':' · '.join(m['checks'])[:1000],'inline':False},
            {'name':'Competitor sources','value':' · '.join(f"[Offer {i+1}]({o['url']})" for i,o in enumerate(m['sources'][:3])),'inline':False}]
    stress = (f"10% under listing (£{m['review_stress_sale']:.2f}): net £{m['review_stress_net']:.2f}, {m['review_stress_roi']:.1f}% ROI" if m.get('review_stress_net') is not None else "Stress economics unknown (inbound delivery unknown)")
    pol = m.get('policy', {})
    return [
        {"name":"Downside, stress & max buy (not forecasts)","value":(stress + f" — manual review needs £5 AND 10% ROI here. Max landed buy £{m['max_landed_buy']:.2f} for strong (£{pol.get('strong_net',8):g} + {pol.get('strong_roi',.4)*100:g}% ROI); review ceiling £{m.get('review_max_landed_buy',m['max_landed_buy']):.2f}.")[:1000],"inline":False},
        {"name":"Competition / confidence — asks, NOT sold or guaranteed", "value":f"{m['sample_count']} asks · {m['seller_count']} sellers · {m['confidence']} confidence · observed {m['observed_at'][:16]}Z. Lowest delivered £{m['competition_low']:.2f}; range £{m['estimated_range'][0]:.2f}–£{m['estimated_range'][1]:.2f}. {m['discount_note']}"[:1000],"inline":False},
        {"name":"Competitor sources", "value":" · ".join(f"[Offer {i+1}]({o['url']})" for i,o in enumerate(m["sources"][:3]))[:1000],"inline":False}]


def transport_text(sc):
    p=sc['profile']
    price=f"£{p['postage']:.2f} incl VAT" if p.get('postage') is not None else 'No applicable tariff'
    return f"{p['ml'] or 'Unknown'}ml · {price}; {p['reason']} Online UK small parcel <=2kg /45x35x16cm, original retail pack, protective/leakproof outer, ID8000 and return address; Post Office COUNTER only, not collection/postbox. Packaging £{p['packaging_assumption']:.2f} is only an allowance. Cover/exclusions must be checked, not guaranteed. Tariff checked {p['checked_at']}: [carrier]({p['rate_source']}) · [restrictions]({p['rules_source']})"


def market_pulse(raws, stats) -> str:
    cats = {}
    for it in raws:
        if resellable(it): cats[it["category"]] = cats.get(it["category"], 0) + 1
    top = sorted(cats.items(), key=lambda x: -x[1])
    hot = max((it for it in raws if publication.allowed(it) and resellable(it) and it.get("heat") is not None), key=lambda x: x["heat"], default=None)
    s = " · ".join(f"{CAT_LABEL[c]} {n}" for c, n in top) or "no category deals"
    # Health/pulse stays aggregate-only; product details require full priced cards.
    return s

TREND_MIN = 100                                   # [H] minimum heat to list in #trending

def hooks() -> dict:
    """MONEYHUNTER_WEBHOOKS, plus Flippers Hub channels found in the guild (secret entries win)."""
    try: h = json.loads(os.getenv("MONEYHUNTER_WEBHOOKS") or "{}")
    except ValueError: h = {}
    from . import guild_hooks
    return guild_hooks.merged(h if isinstance(h, dict) else {})

def send(ch, embeds, components=None, dry=False, content=""):
    """Post to one webhook key. Flippers Hub keys resolve through flippers.resolve() first."""
    from . import flippers
    if ch in flippers.CHANNELS:
        used, _ = flippers.resolve(ch)
        ch = used or ch
    h = hooks()
    url = h.get(ch) or h.get({"opportunities":"verify","research-watch":"near-misses","diagnostics":"bot-status"}.get(ch,"")) or (os.getenv(D.ENV) if ch in ("bot-status","diagnostics") else None)
    if not url and not dry:
        print(f"[hub] no webhook for #{ch}; skipped")
        if ch in ("buy-now", "verify", "bot-status", "opportunities", "research-watch", "diagnostics"): DELIVERY_FAILURES.append(f"No delivery endpoint configured for #{ch}")
        return 0
    st = D.post(embeds, content=content, dry_run=dry or not url, components=components, url=url)
    if url and not dry and ok(st) and any(e.get("_mh_product_card") or e.get("_mh_product_rows") for e in embeds):
        DELIVERY_COUNTS[ch]=DELIVERY_COUNTS.get(ch,0)+1
    if url and not dry and not ok(st): DELIVERY_FAILURES.append(f"Delivery to #{ch} failed (HTTP {st or 'network/disabled'})")
    print(f"[hub] #{ch}: {st or 'dry-run'}"); return st

def ok(st): return bool(st) and 200 <= st < 300

def title_key(title): return hotukdeals.dedupe_key(title, 0)

def mini(it, color, prefix=""):
    """Compact supported-price card (trending / price error / drop)."""
    if PF.reason(it):return PF.research_card(it)
    it=PF.normalize(it)
    q = E.short_query(it["title"])
    heat = f"HUKD heat {it['heat']}° (not resale evidence)" if it.get("heat") is not None else ""
    e = {"title": (prefix + it["title"])[:250], "url": it["url"], "color": color,
         "description": f"**£{it['price']:.2f}** · {it.get('merchant') or 'retailer'} {('· ' + heat) if heat else ''}\n"
                        + (f"Estimated resale £{it['ask_estimate']['estimated_resale']:.2f} (competitor asks; NOT a BUY). Check stock, exact variant and all costs." if it.get("ask_estimate") else "Resale estimate not established: exact comparator research required; do not confuse the required resale target with market value."),
         "footer": {"text": f"MONEYHUNTER · {E.SCHEDULE}"}}
    if it.get("thumb"):
        from .images import safe
        if safe(it["thumb"]):e["image"] = {"url":safe(it["thumb"])}
    from .images import metadata
    from . import presentation
    e["fields"]=presentation.fields(it,legacy=it)
    e.update(metadata(it))
    return e

def buttons(it):
    q = E.short_query(it["title"])
    b = lambda l, u, em: {"type": 2, "style": 5, "label": l, "url": u[:512], "emoji": {"name": em}}
    row = [b("Open deal", it["url"], "🛒"), b("eBay sold", E.ebay_sold_url(q), "📊")]
    c = it.get("category")
    if c in S.CLOTHING: row.append(b("Vinted", E.vinted_url(q), "👕"))
    elif c in S.CEX_FLOOR: row.append(b("CeX price", S.cex_url(q), "💷"))
    return [{"type": 1, "components": row}]

def read_prices():
    if not os.path.exists(PRICES): return {}
    with open(PRICES) as f: prices = json.load(f)
    if not isinstance(prices, dict): raise ValueError("invalid price history; refusing reset")
    return prices

def price_drops(raws, now=None):
    """Compare to prices seen in earlier scans (state branch prices.json)."""
    now = now or dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    old = read_prices()
    drops = []
    for it in raws:
        k = title_key(it["title"]); prev = old.get(k)
        if prev and it["price"] <= prev["price"] * (1 - DROP_PCT / 100):
            drops.append((it, prev))
        low = min(it["price"], prev.get("low", prev["price"])) if prev else it["price"]
        old[k] = {"price": it["price"], "low": low, "ts": now, "url": it["url"]}
    cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=45)).isoformat()
    old = {k: v for k, v in old.items() if v.get("ts", "") >= cutoff}   # keep 45 days
    return drops, old

def acquisition_status(raw):
    if raw.get('source') == 'ebay_browse':
        from .scanners.discovery import status
        return status(raw)
    return hotukdeals.live_status(raw['url'])


def route(raws, graded, stats, near, seen, dry=False, max_cards=5, state=None):
    """Flippers Hub routing (see flippers.py). Returns keys to add to seen.

    Loss / SKIP / unpriced rows are never posted; #diagnostics carries the counts."""
    DELIVERY_FAILURES.clear()
    DELIVERY_COUNTS.clear()
    new = set()
    from .seen_state import coerce_seen
    seen = coerce_seen(seen)
    from .images import publishable
    from . import flippers, tiers as T
    raws,_=PF.partition(raws)
    graded=[(d,r) for d,r in graded if not PF.reason(vars(d))]
    original_raws=raws
    # 1) Reviewed SOLD-evidence grades (rare): same tier channels, never above the max purchase.
    n = 0
    for d, r in graded:
        g = r.grade[0]
        if g not in "AB" or r.ev_net <= 0 or not T.tier_for(r.cost): continue
        if not (publishable(vars(d)) and publication.allowed(vars(d))): continue
        if getattr(d,"ask_estimate",None): continue   # ask-model rows route through flippers below
        k = "alert:" + g + ":" + hotukdeals.dedupe_key(d.title, d.buy_price)
        if k in seen or n >= max_cards: continue
        if acquisition_status({"url": d.url, "source": d.source}) != "live": continue
        tier = T.tier_for(r.cost)
        used, _ = flippers.resolve(tier.channel)
        st = send(used or tier.channel, E.deal_card(d, r), E.link_buttons(d), dry)
        if ok(st) or dry: new.add(k); n += 1
    # 2) Qualified flips, near-misses, price drops, daily summaries.
    drops, prices = price_drops(original_raws)
    new |= flippers.route(original_raws, stats, seen, send, ok, dry=dry, max_cards=max(0, max_cards - n), state=state, drops=drops, live_status=lambda r: acquisition_status({'url': r['url'], 'source': r.get('source')}))
    hubc = stats.get("flippers_hub", {})
    stats["seen_price_change"] = {"reposts_allowed": 0, "report_line": "re-posts: deal keys include the price, so a new price is a new card", "items": []}
    print(f"[hub] flips {hubc.get('posted_deals', 0)} · near-misses {hubc.get('posted_near', 0)} · drops {hubc.get('posted_drops', 0)} · loss/skip held {hubc.get('loss_or_skip_held', 0)}")
    # 3) quiet-market note (admin only), at most hourly
    n_drops = hubc.get("posted_drops", 0)
    if not hubc.get("posted_deals") and not stats.get("A") and not stats.get("B"):
        qk = E.quiet_key()
        if qk not in seen and not (stats.get("errors") and not stats.get("scanned")):
            if ok(send("diagnostics", [E.quiet_card(stats, market_pulse(original_raws, stats).split(chr(10))[0][:300])], None, dry)) or dry: new.add(qk)
    if not dry:
        from .evidence import atomic_write
        atomic_write(PRICES, prices)
    # 5) #bot-status: errors immediately, otherwise one summary per hour (the :07 run) [H]
    stats["errors"] = list(dict.fromkeys((stats.get("errors") or []) + DELIVERY_FAILURES))[:20]
    errs = stats["errors"]
    if errs or dt.datetime.now(dt.timezone.utc).minute < 30 or os.getenv("MONEYHUNTER_FORCE_STATUS") == "1":
        e = E.scan_summary(stats, near)
        hubc = stats.get("flippers_hub", {})
        e["fields"].insert(0, {"name": "🏁 Flippers Hub this scan", "value": (f"Qualified {hubc.get('qualified', 0)} (" + ", ".join(f"{k} {v}" for k, v in hubc.get('per_tier', {}).items()) + f") · near-misses {hubc.get('near_miss', 0)} · loss/SKIP held internally {hubc.get('loss_or_skip_held', 0)} · low-demand research {hubc.get('low_demand_research', 0)} · expiry checks {stats.get('expiry_check', {})}")[:1024], "inline": False})
        from . import flippers
        e["fields"].insert(1, {"name": "🚦 Why priced items did not qualify", "value": flippers.gate_text(hubc.get("gate_audit"), best=False)[:1024], "inline": False})
        e["fields"].insert(0, {"name":"Evidence-state counts — NOT messages delivered", "value":routing.counts_text(stats.get('publication_stages') or routing.stages(original_raws,graded))[:1024],"inline":False})
        e["fields"].append({"name": "📉 price-drops", "value": f"{n_drops} new this scan" + ("" if n_drops or os.path.exists(PRICES) else " · fills after a few days of price history"), "inline": True})
        e["fields"].insert(0, {"name": "📈 Market pulse (deals this scan)", "value": market_pulse(original_raws, stats)[:1000], "inline": False})
        if stats.get('source_coverage'):
            e['fields'].append({'name':'Retail feeds retained + complementary eBay acquisition',
                'value':' · '.join(f"{src}: {v['offers']} offers / {v['new']} new / {v['estimated']} research models / {v['actionable']} model CHECK/review flags (before publication)" for src,v in stats['source_coverage'].items())[:1000],'inline':False})
        if stats.get('value_watchlist'):
            w=stats['value_watchlist'];a=stats.get('sources',{}).get('ebay_acquisition',{})
            e['fields'].append({'name':'Value-led watchlist (not buy approval)',
                'value':f"{w['products']} exact identities / {w['usable_targets']} fresh configured-cost targets; {a.get('price_led_queries',0)} price-targeted + {a.get('research_discovery_queries',0)} discovery searches. getItem {stats.get('item_details',{}).get('calls',0)}/{__import__('moneyhunter.details',fromlist=['LIMIT']).LIMIT}; shared {stats.get('browse_daily_cap','?')}/day cap.",'inline':False})
        if stats.get('publication_holds'):
            e['fields'].append({'name':'Price-required publication gate','value':f"{stats['publication_holds']['eligible']} source-supported market prices / {stats['publication_holds']['held']} held in background research; unpriced product cards are not sent.",'inline':False})
        if stats.get('pricing_coverage'):
            e['fields'].append({'name':'Research-model coverage (offers / models / distinct products)',
                'value':' · '.join(f"{cat}: {x['offers']}/{x['estimated_offers']}/{x['estimated_products']}" for cat,x in stats['pricing_coverage'].items())[:1000],'inline':False})
        if stats.get('warnings'):
            e['fields'].insert(0,{'name':'Warnings — scan continued safely','value':'\n'.join(stats['warnings'])[:1000],'inline':False})
        stage=stats.get('publication_stages') or routing.stages(original_raws,graded)
        e['fields'].append({'name':'Research hold reasons — aggregate only','value':' · '.join(f"{k}: {v}" for k,v in stage['hold_reasons'].items())[:1000] or 'No publication holds','inline':False})
        e['fields'].append({'name':'Publication stages by category (offers / supported / publishable / held)','value':' · '.join(f"{c}: {v['offers']}/{v['supported']}/{v['publication_qualified']}/{v['holds']}" for c,v in stage['by_category'].items())[:1000],'inline':False})
        if errs:
            e["color"] = 0xEF4444; e["title"] = "⚠️ Scan problem · " + e["title"]
            e["fields"].insert(0, {"name": "Errors", "value": "\n".join(errs)[:1000], "inline": False})
        send("diagnostics", [e], None, dry)
    stats["notification_delivery"]={"mode":"preview" if dry else "live","product_messages_delivered":sum(DELIVERY_COUNTS.values()),"by_route":dict(DELIVERY_COUNTS)}
    stats["delivery_failures"] = len(DELIVERY_FAILURES)
    stats["errors"] = list(dict.fromkeys(stats["errors"] + DELIVERY_FAILURES))[:20]
    return new

def digest(deals_path, dry=False):
    """Daily 8am near-miss digest from the published deals.json."""
    d = json.load(open(deals_path))
    near = [x for x in d["deals"] if x["grade"] == "R"][:10]
    from .images import publishable
    near=[x for x in near if publishable(x) and publication.allowed(x)]
    lego_cards=[mini({**x,"price":x["buy"]},0xF59E0B,"🟠 ") for x in near if x.get("category")=="lego"]
    lines = [f"[{x['title'][:60]}]({x['url']}) · {publication.summary(x)}" for x in near if x.get('category')!='lego']
    s = d["stats"]
    digest_embeds=([{"title": f"🟠 Daily near-miss digest · {dt.date.today():%a %d %b}", "color": 0xF59E0B,
        "description": ("Research candidates (may have major evidence blockers). The financial ceiling is not approval: exact evidence, delivery, availability and exit checks must also pass.\n\n" + "\n".join(lines))[:4000] if lines else "No priced near-misses in the last scan.",
        "_mh_product_rows":[x for x in near if x.get("category")!="lego"],
        "footer": {"text": f"{s['scanned']} scanned · {s['priced']} priced · {s['A']} buy · {s['B']} verify"}}] if lines or not lego_cards else [])+lego_cards
    return send("research-watch",digest_embeds,None,dry)

def leaderboard(api_url, dry=False):
    with urllib.request.urlopen(urllib.request.Request(api_url, headers={"User-Agent": "moneyhunter"}), timeout=20) as r:
        lb = json.load(r)
    medals = ["🥇", "🥈", "🥉"]
    lines = [f"{medals[i] if i < 3 else f'`{i+1}.`'} **{u['name'][:32]}** · {u['xp']} XP · {u['flips']} flips" for i, u in enumerate(lb.get("top", [])[:15])]
    return send("leaderboard", [{"title": f"🏆 Weekly leaderboard · w/c {dt.date.today():%d %b %Y}", "color": 0xEAB308,
        "description": "\n".join(lines) if lines else "No flips logged yet. Be first: use **Log a flip** in #flip-log.",
        "footer": {"text": "XP: 10 per logged flip + 1 per £ profit (max 200 per flip)"}}], None, dry)


def destination_roles():
    h=hooks();aliases={'opportunities':'verify','research-watch':'near-misses','diagnostics':'bot-status'}
    return {k:{'configured_route':k if h.get(k) else v if h.get(v) or (v=='bot-status' and os.getenv(D.ENV)) else None,
               'new_channel_created':False} for k,v in aliases.items()}

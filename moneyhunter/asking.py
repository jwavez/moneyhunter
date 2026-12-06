"""Competitor-ask resale estimates. Not sold observations, cash exits or BUY grades.

Current cheapest credible competition caps the model even when it is discounted.
No low-priced offer is removed just because it weakens our acquisition edge.
"""
import datetime as dt
import math
import re
from urllib.parse import urlsplit
from . import config as C
from .fees import net_profit, fee_category

MODEL = "competitor-asks-v2"  # v2: primary sale = starting listing (no stacked 3% undercut)
STALE_RESEARCH_HOURS = 48


def item_id(value):
    value = str(value or "")
    m = re.search(r"(?:^v1\|)(\d+)\|", value) or re.search(r"/itm/(?:[^/?]+/)?(\d+)", value)
    return m.group(1) if m else value if value.isdigit() else None


def canon(value):
    if not value: return None
    u = urlsplit(str(value))
    return (u.hostname or "").lower().removeprefix("www.") + u.path.rstrip("/")


def max_cost(sale, category, fee_cat=None, title=""):
    """Highest landed buy that passes its own budget tier at this sale price."""
    from . import tiers, postage
    proceeds = net_profit(sale, 0, "ebay_business", fee_cat or category, postage.quote(category, title, sale)["cost"], C.PACKAGING, C.RETURNS_ALLOWANCE).net
    return tiers.max_landed_buy(proceeds)


def demand(seller_count, snapshot):
    """Demand from the comp set's seller count plus eBay's estimatedSoldQuantity (getItem) when known.

    Returns {'level': high|medium|low, 'sellers', 'sold_quantity', 'basis'}. Low demand = research only."""
    sold = None
    for src in ((snapshot or {}).get("lowest_detail") or {}, (snapshot or {}).get("demand_detail") or {}):
        for a in src.get("availability") or []:
            q = a.get("estimatedSoldQuantity") if isinstance(a, dict) else None
            if isinstance(q, int) and not isinstance(q, bool) and q >= 0:
                sold = max(sold or 0, q)
    if seller_count < C.DEMAND_MIN_SELLERS: level = "low"
    elif seller_count >= C.DEMAND_HIGH_SELLERS or (sold is not None and sold >= C.DEMAND_HIGH_SOLD): level = "high"
    elif sold == 0 and seller_count < C.DEMAND_HIGH_SELLERS - 2: level = "low"
    else: level = "medium"
    basis = f"{seller_count} independent NEW UK sellers" + (f"; cheapest listing has sold {sold}" if sold is not None else "; sold quantity not checked")
    return {"level": level, "sellers": seller_count, "sold_quantity": sold, "basis": basis}


def estimate(raw, snapshot, when=None):
    from . import policy
    p = policy.current()
    when = when or dt.datetime.now(dt.timezone.utc)
    try: age = (when-dt.datetime.fromisoformat(snapshot["observed_at"])).total_seconds()/3600
    except (KeyError, ValueError, TypeError): return None
    # Fresh (<6h) observations can be supported prices. Older real observations (6-24h) are
    # attached only as a STALE research model: publication denies them (stale_or_future_estimate),
    # they are never exact_priced, never posted as a supported price and never a buy signal.
    if snapshot.get("kind") != "active_ask" or not 0 <= age < STALE_RESEARCH_HOURS: return None
    stale_research = age >= 6
    acquisition_urls = [raw.get(k) for k in ("url", "retailer_url", "acquisition_url")] + list(raw.get("acquisition_urls") or [])
    urls = {canon(v) for v in acquisition_urls if v}
    ids = {item_id(v) for v in acquisition_urls + [raw.get("ebay_item_id")] if item_id(v)}
    own_seller = str(raw.get("acquisition_seller") or "").casefold()
    seen, sellers, unknown, excluded, promos = set(), {}, [], 0, 0
    promotion_id = raw.get("promotion_id")
    for offer in snapshot.get("offers", [])[:50]:
        if not isinstance(offer, dict): continue
        key = item_id(offer.get("item_id")) or canon(offer.get("url"))
        seller = str(offer.get("seller") or "").casefold()
        if canon(offer.get("url")) in urls or item_id(offer.get("item_id")) in ids or item_id(offer.get("url")) in ids or (own_seller and seller == own_seller):
            excluded += 1; continue
        if key in seen: continue
        seen.add(key)
        total = offer.get("listed_total")
        if not isinstance(total, (int,float)) or isinstance(total,bool) or not math.isfinite(total) or total <= 0: continue
        if offer.get("declared_condition") != "new" or offer.get("country") != "GB" or offer.get("currency") != "GBP": continue
        if not isinstance(offer.get("shipping"),(int,float)) or offer["shipping"] < 0: continue
        if abs(offer.get("item_price", -1) + offer["shipping"] - total) > .005: continue
        same_promo = bool(promotion_id and promotion_id == offer.get("promotion_id"))
        if same_promo: promos += 1
        value = {**offer, "same_acquisition_promotion": same_promo}
        # Cheapest listing per seller: no multi-quantity or duplicate-seller inflation.
        if seller:
            if seller not in sellers or total < sellers[seller]["listed_total"]: sellers[seller] = value
        else: unknown.append(value)
    offers = sorted([*sellers.values(), *unknown], key=lambda o:o["listed_total"])
    if not offers: return None
    xs = sorted(o["listed_total"] for o in offers)
    count, seller_count = len(offers), len(sellers)
    spread = xs[-1] / xs[0]
    low_support = sum(o["listed_total"] <= xs[0]*1.1 for o in sellers.values())
    adequate = seller_count >= 5 and low_support >= 2
    confidence = "moderate" if adequate and spread <= 1.5 else "limited" if adequate else "low"
    target = math.floor(xs[0] * .97 * 100)/100
    quick = math.floor(xs[0] * .90 * 100)/100
    listing = max(.01, round(xs[0]-.01,2))
    category = raw.get("category", snapshot.get("category", "default"))
    buy = raw.get("price")
    if not isinstance(buy,(int,float)) or isinstance(buy,bool) or not math.isfinite(buy) or buy <= 0: return None
    delivery = raw.get("inbound_delivery")
    known = isinstance(delivery,(int,float)) and not isinstance(delivery,bool) and math.isfinite(delivery) and delivery >= 0
    cost = round(buy + delivery, 2) if known else None
    fcat = fee_category(category, raw.get("title", ""))
    from . import postage as PO, tiers as TI
    title = raw.get("title", "")
    def _np(sale, c): return net_profit(sale, c, "ebay_business", fcat, PO.quote(category, title, sale)["cost"], C.PACKAGING, C.RETURNS_ALLOWANCE)
    post_quote = PO.quote(category, title, listing)
    post = post_quote["cost"]
    # Primary sale price = the starting listing (1p under the cheapest delivered NEW UK competitor).
    # The 3%-under (target) and 10%-under (quick) prices are DOWNSIDE scenarios, not stacked on top.
    upper = _np(listing, buy)
    breakdown = _np(listing, cost) if known else None
    downside = _np(target, cost if known else buy)
    maximum = max_cost(listing, category, fcat, title)
    overlap = promos > 0 or any(o["listed_total"] <= buy+(delivery if known else 0) for o in offers)
    above = buy + (delivery if known else 0) > p['cap']
    tier = TI.tier_for(cost if known else buy)
    money_ok = bool(known and TI.passes(breakdown.net, cost))
    stress_sale = math.floor(listing*(1-p['review_stress_drop'])*100)/100
    stress = _np(stress_sale,cost) if known else None
    stress_ok = bool(stress and stress.net >= p['review_stress_net'] and stress.net/cost >= p['review_stress_roi'])
    review_ok = False  # Flippers Hub: one rule per budget tier; the separate manual-review tier is retired
    acquisition_resolved = str(raw.get("merchant", "")).casefold() != "ebay" or bool(ids or own_seller)
    coupon_unknown = any(o.get("available_coupons") and o["listed_total"] <= xs[0]*1.1 for o in offers)
    detail_ok=not snapshot.get("detail_required") or (snapshot.get("detail_status")=="verified_fields" and item_id(snapshot.get("lowest_detail",{}).get("item_id"))==item_id(offers[0].get("item_id")) and snapshot.get("lowest_detail",{}).get("checked_item_price")==offers[0].get("item_price"))
    supported = detail_ok and not coupon_unknown and adequate and raw.get("online_eligible") is True and acquisition_resolved
    dem = demand(seller_count, snapshot)
    # Capital protection: a qualified flip also needs a tight comp spread (moderate confidence) and
    # must still make money if you have to undercut the cheapest listing by 3%.
    downside_ok = bool(known and downside.net > 0)
    opportunity = supported and money_ok and dem["level"] != "low" and confidence == "moderate" and downside_ok
    worth_reviewing = supported and review_ok and not opportunity
    watch_only = above
    blockers = ([] if adequate else ["Fewer than five independent sellers or fewer than two supporting the low price"])
    if not detail_ok:blockers.append("Lowest comparator details unverified/conflicting: "+snapshot.get("detail_status","pending")+"; cheap observation retained, no buying signal")
    if coupon_unknown: blockers.append("Low competing offers advertise coupons; check effective competition before buying")
    if not acquisition_resolved: blockers.append("eBay acquisition listing identity missing; self-exclusion not confirmed")
    if not known: blockers.append("Inbound delivery unknown; profit is only an upper bound")
    if raw.get("cross_border"): blockers.append(f"Cross-border retailer ({raw['cross_border']}): delivery " + ("included" if known else "must be confirmed") + "; check import charges at checkout")
    if not money_ok: blockers.append((f"{tier.label} tier needs {TI.rule_text(tier)}" if tier else f"Above the £{p['cap']:g} maximum purchase") + " — not demonstrated at the starting listing")
    if dem["level"] == "low": blockers.append("Low demand (" + dem["basis"] + "): research only")
    if money_ok and confidence != "moderate": blockers.append("Wide spread between eBay asks; the cheap end is not yet trustworthy")
    if money_ok and known and not downside_ok: blockers.append("A 3% undercut would wipe out the profit")
    if above: blockers.append("ABOVE BUDGET — WATCH ONLY; no purchase approval")
    if not raw.get("online_eligible"): blockers.append("Online physical acquisition not confirmed")
    if raw.get("offer_verified") is not True: blockers.append("Check current retailer stock, checkout price and exact variant before buying")
    advertised = [o["advertised_original_total"] for o in offers if o.get("advertised_original_total") and not o.get("same_acquisition_promotion")]
    model = {"model":MODEL,"category":category,"detail_status":snapshot.get("detail_status","not_required"),"competitor_coupon_unknown":coupon_unknown,"basis":"Current competitor asking totals incl fixed shipping; estimated, NOT sold or guaranteed", "query":snapshot["query"],
        "observed_at":snapshot["observed_at"],"condition":"new (seller declared)","region":"GB","sample_count":count,"seller_count":seller_count,
        "unknown_seller_samples":len(unknown),"low_price_supporting_sellers":low_support,"confidence":confidence,"wide_spread":spread>1.5,
        "competition_low":xs[0],"competition_high":xs[-1],"estimated_resale":target,"estimated_range":[quick,xs[0]],
        "suggested_listing":listing,"quick_sale_model":quick,"quick_sale_basis":"90% of lowest competing ask; no sales speed measured",
        "regular_price_reference":None,"regular_price_status":"Not established; unmarked offers may also be discounted",
        "advertised_original_range":[min(advertised),max(advertised)] if advertised else None,
        "discount_overlap":overlap,"discount_note":"Same promotion or equally cheap competition exists; no exclusive edge implied" if overlap else "No exclusive discount advantage verified",
        "advertised_discount_competitors":sum(o.get("discount_status")=="advertised_discount" for o in offers),
        "same_promotion_references_excluded":promos,"acquisition_excluded":excluded,
        "acquisition_identity_status":"Exact known listing/seller IDs excluded; missing acquisition links/seller cannot be resolved from RSS",
        "item_price":buy,"delivery_known":known,"landed_cost":cost,"net":breakdown.net if breakdown else None,
        "roi":round(breakdown.net/cost*100,1) if breakdown and cost else None,
        "net_before_unknown_delivery":upper.net if not known else None,
        "max_landed_buy":maximum,"max_item_buy":round(maximum-delivery,2) if known else None,
        "delivery_headroom":round(maximum-buy,2),"fees":upper.platform_fee,"outbound_postage":upper.postage,
        "packaging":upper.packaging,"returns_allowance":upper.returns_allowance,
        "estimated_opportunity":opportunity,"worth_reviewing":worth_reviewing,"above_budget":watch_only,"policy":p,
        "budget_tier":tier.key if tier else None,"tier_label":tier.label if tier else None,"tier_rule":TI.rule_text(tier) if tier else None,
        "tier_passed":money_ok,"tier_shortfall":TI.shortfall(breakdown.net, cost) if known else None,
        "near_miss":bool(known and supported and dem["level"] != "low" and confidence == "moderate" and TI.near_miss(breakdown.net, cost)),
        "demand":dem,"postage_band":post_quote["band"],"postage_service":post_quote["service"],"postage_basis":post_quote["why"],
        "postage_source":post_quote["source"],"cross_border":raw.get("cross_border"),
        "review_stress_sale":stress_sale,"review_stress_net":stress.net if stress else None,"review_stress_roi":round(stress.net/cost*100,1) if stress else None,
        "review_stress_passed":stress_ok,"review_stress_basis":"Illustrative 10% drop from the starting listing, not a forecast or measured turnover; £5 net AND 10% ROI required",
        "review_max_landed_buy":min(policy.ceiling(buy + upper.net,p['review_net'],p['review_roi'],p['cap']),policy.ceiling(_np(stress_sale,0).net,p['review_stress_net'],p['review_stress_roi'],p['cap'])),
        "fee_category":fcat,"sale_basis":"Starting listing = cheapest delivered NEW UK competitor ask − £0.01 (eBay business fees on item+postage)",
        "net_conservative":downside.net if known else None,"net_conservative_before_unknown_delivery":downside.net if not known else None,
        "conservative_basis":"Downside only: 3% under the cheapest competitor; not stacked into net or gates",
        "inbound_delivery":delivery if known else None,"inbound_delivery_basis":raw.get("inbound_delivery_basis"),
        "signal":"ABOVE BUDGET — WATCH ONLY" if watch_only else "QUALIFIED FLIP — CHECK BEFORE BUYING" if opportunity else "ASK-BASED RESALE ESTIMATE — NOT A BUY",
        "checks":blockers,"sources":offers[:50]}
    from . import channels as CH
    model["channel_nets"]=CH.nets(offers[0],listing,cost if known else buy,fcat,category,known,post)
    model["card_summary"]=CH.summary_line(model)
    model["channels_summary"]=CH.channels_line(model)
    from . import robust
    rb=robust.assess([o["listed_total"] for o in offers])
    model["robust"]=rb
    model["est_sell_robust"]=rb["est_sell"]
    if stale_research:
        model["stale_research_only"]=True
        model["observation_age_hours"]=round(age,1)
        model["estimated_opportunity"]=False
        model["worth_reviewing"]=False
        model["near_miss"]=False
        model["signal"]="STALE RESEARCH MODEL — comps older than 6h, NOT a supported price"
        model["checks"].insert(0,f"Comparator snapshot is {age:.1f}h old (supported prices need <6h); research only")
    if category=='fragrance':
        from .transport import scenario
        sc=scenario(raw,target,when)
        model['transport_scenario']=sc
        # Market value and a conditional published-tariff scenario are separate from verified costs.
        model.update({k:None for k in ('channel_nets','card_summary','channels_summary','net_conservative','net_conservative_before_unknown_delivery','net','roi','net_before_unknown_delivery','max_landed_buy','max_item_buy','delivery_headroom','fees','outbound_postage','packaging','returns_allowance','review_stress_net','review_stress_roi','review_max_landed_buy')})
        model.update(transport_validated=False,estimated_opportunity=False,worth_reviewing=False,review_stress_passed=False,near_miss=False,tier_passed=False,tier_shortfall=None,
            signal='ABOVE BUDGET — WATCH ONLY' if above else 'ASK-BASED RESALE ESTIMATE — CHECK COSTS')
        model['checks'].insert(0,sc['profile']['reason'])
        model['checks'].insert(1,'Actual parcel/carrier and protective packaging costs unverified; conditional tariff scenario cannot create a buying signal')
        if snapshot.get('identity',{}).get('bottle_format')=='not stated':
            model['checks'].insert(1,'Bottle refillability/GTIN not stated: verify exact bottle revision; known refillable listings kept separate')
    return model

"""Per-channel net for one priced item. Only eBay business uses real comparators.

Fee sources [S], checked 5 Dec 2026:
- eBay UK business: help 4809 (FVF on item+postage, per-order £0.30/£0.40, 0.35% regulatory, rates excl VAT).
- eBay UK private: help 4822 "free for UK-based private sellers ... You won't pay final value fees or
  regulatory operating fees"; buyers pay a Buyer Protection fee (help 5595). Not offered for resale stock:
  an owner buying to resell is trading and must sell as a business seller.
- Vinted UK: /pricelist + help 1653 "There are no selling fees on Vinted"; the buyer pays the Vinted fee
  (3–8% + £0.30–£0.80) and postage.
- Facebook Marketplace local collection: no Meta selling fee on in-person cash/local sales (Meta's own help
  page could not be fetched by the scanner; secondary sources only, see audit).

Vinted and Facebook have NO free comparator feed here. Their nets use an explicit ASSUMPTION: the buyer pays
the same ITEM price as the cheapest eBay competitor (excluding that competitor's postage). They are labelled
as assumptions and can never create a buy signal; buying gates use eBay business only.
"""
from . import config as C
from .fees import net_profit

ASSUMPTION = ("ASSUMPTION — no Vinted/Facebook comparators: assumes the buyer pays the cheapest eBay "
              "competitor's item price (excl. its postage); not market evidence, never a buy signal")


def nets(lowest_offer, listing, cost, fee_cat, category, known, post=None):
    """Return {channel: {...}} plus best channel. cost is landed (known) or item-only (upper bound)."""
    post = C.postage_for(category, "", listing) if post is None else post
    out = {}
    b = net_profit(listing, cost, "ebay_business", fee_cat, post, C.PACKAGING, C.RETURNS_ALLOWANCE)
    out["ebay_business"] = {"sale": listing, "sale_basis": "buyer's delivered total (real NEW UK comps)",
                            "fees": b.platform_fee, "postage_pack": round(b.postage + b.packaging, 2),
                            "returns": b.returns_allowance, "net": b.net,
                            "roi": round(b.net / cost * 100, 1) if cost else None, "evidence": "comparators"}
    item = lowest_offer.get("item_price") if isinstance(lowest_offer, dict) else None
    if isinstance(item, (int, float)) and item > 0.01:
        sale = round(item - 0.01, 2)
        v = net_profit(sale, cost, "vinted", category, post, C.PACKAGING, C.RETURNS_ALLOWANCE)
        out["vinted"] = {"sale": sale, "sale_basis": "item price; buyer pays postage + Vinted fee",
                         "fees": 0.0, "postage_pack": round(C.PACKAGING, 2), "returns": v.returns_allowance,
                         "net": v.net, "roi": round(v.net / cost * 100, 1) if cost else None, "evidence": "assumption"}
        f = net_profit(sale, cost, "fb_cash", category, 0.0, 0.0, 0.0)
        out["fb_local"] = {"sale": sale, "sale_basis": "item price, local collection, cash/in person",
                           "fees": 0.0, "postage_pack": 0.0, "returns": 0.0, "net": f.net,
                           "roi": round(f.net / cost * 100, 1) if cost else None, "evidence": "assumption"}
    best = max(out, key=lambda k: out[k]["net"])
    return {"channels": out, "best_channel": best, "best_is_assumption": out[best]["evidence"] != "comparators",
            "delivery_known": bool(known), "assumption": ASSUMPTION,
            "ebay_private": "Not modelled for stock bought to resell: a sole trader must sell as an eBay business seller (help 4822/4809)."}


def summary_line(model):
    """One-line card header: BUY · SELL (channel) · FEES · POSTAGE+PACK · PROFIT · ROI (eBay business, real comps)."""
    c = (model.get("channel_nets") or {}).get("channels", {}).get("ebay_business")
    if not c:
        return None
    known = model.get("delivery_known")
    buy = model.get("landed_cost") if known else model.get("item_price")
    basis = model.get("inbound_delivery_basis")
    buy_txt = f"BUY £{buy:.2f}" + ((" incl. delivery" + (f" ({basis})" if basis else "")) if known else " + delivery UNKNOWN")
    profit = c["net"]
    sign = "+" if profit >= 0 else "−"
    roi = f"{c['roi']:.0f}%" if c.get("roi") is not None else "?"
    return (f"{buy_txt} · SELL £{c['sale']:.2f} (eBay, business fees) · FEES £{c['fees']:.2f} · "
            f"POSTAGE+PACK £{c['postage_pack']:.2f} · RETURNS £{c['returns']:.2f} · "
            f"PROFIT {sign}£{abs(profit):.2f}{'' if known else ' (upper bound)'} · ROI {roi}")


def channels_line(model):
    cn = model.get("channel_nets") or {}
    ch = cn.get("channels") or {}
    if len(ch) < 2:
        return None
    names = {"ebay_business": "eBay", "vinted": "Vinted*", "fb_local": "FB local*"}
    parts = [f"{names[k]} {'+' if v['net'] >= 0 else '−'}£{abs(v['net']):.2f}" for k, v in ch.items()]
    best = cn.get("best_channel")
    return (" · ".join(parts) + f" · best: {names.get(best, best)}" +
            (" (*assumed price = eBay item ask; no Vinted/FB comps)" if any(v["evidence"] == "assumption" for v in ch.values()) else ""))

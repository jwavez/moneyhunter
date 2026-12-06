"""Fee and cost engine. Rates [S] re-checked 5 Dec 2026 (help 4809 "Last updated on 1 December, 2026"); first checked 7 Nov 2026: official eBay business fees help 4809 (all published rates exclusive of VAT).
Scanner adds 20% fee VAT conservatively; promoted listings/account surcharges not modelled.
- eBay UK private: no final value fee (ebay.co.uk help 4822)
- eBay UK business: category FVF on item+postage, +£0.30 (<=£10) / £0.40 (>£10) per order, +0.35% regulatory (help 4809)
- eBay UK private buyers pay Buyer Protection £0.10 + 7% to £20, 4% £20-300, 2% £300-4000 (help 5595)
- PayPal UK goods & services (e.g. Facebook Marketplace shipped): 2.9% + £0.30
- Vinted: no seller fee (vinted.co.uk/pricelist)
- Depop UK: 2.9% + £0.30 processing on item+postage (Depop help 360001791127)
- StockX L1: 9% (min £4.50) + 3% processing, £4 UK seller shipping
"""
from dataclasses import dataclass
from .config import EBAY_FEE_VAT

EBAY_BUSINESS_FVF = {  # [S] eBay UK business seller rate card (subset), help 4809, rates excl VAT
    "trainers": [(100, 0.119), (None, 0.07)],   # #15709/#95672: 11.9%; 7% if ITEM price (excl postage) >= £100
    "sportswear": [(None, 0.119)],
    "lego": [(None, 0.109)],                    # Toys & Games #220
    "tcg": [(None, 0.109)],                     # Toys & Games #220 (CCG sealed product; only CCG NFTs differ)
    "fragrance": [(None, 0.109)],               # Health & Beauty
    "gaming": [(None, 0.099)],                  # Video Games & Consoles #1249
    "gaming_console": [(400, 0.069), (None, 0.02)],   # Video Game Consoles #139971
    "tech": [(None, 0.099)],                    # Sound & Vision #293 / Computers #58058 / Mobile #15032 defaults
    "tech_6_9": [(1000, 0.069), (None, 0.03)],  # Headphones #112529, Home Audio, TVs, Tablets, Laptops, Smart Phones
    "tools": [(750, 0.069), (None, 0.03)],      # power tools 6.9% to £750 then 3%
    "default": [(None, 0.129)],                 # Everything Else #99 (conservative fallback)
}

import re as _re
_TECH_6_9 = _re.compile(r"\b(head ?phones?|ear ?buds?|ear ?phones?|airpods|in[- ]ear|over[- ]ear|on[- ]ear|noise[- ]cancell?ing (?:wireless )?(?:head|ear)|wh-?1000|wf-?1000|galaxy buds|pixel buds|soundbar|sound bar|av receiver|hifi|hi-fi|turntable|televisions?|\btv\b|oled tv|qled|ipad|tablet|kindle|e-?reader|laptop|macbook|chromebook|notebook pc|iphone|smartphone|galaxy s\d+|pixel \d+[a ]?(?:pro)?)\b", _re.I)
_CONSOLE = _re.compile(r"\b(console|steam deck|rog ally|legion go)\b", _re.I)
_NOT_CONSOLE = _re.compile(r"\b(controller|game ?pad|headset|charging|stand|case|skin|cover|game\b)", _re.I)

def fee_category(category: str, title: str = "") -> str:
    """Map a scanner category + title to the eBay UK fee row actually charged (help 4809)."""
    t = title or ""
    if category == "tech":
        return "tech_6_9" if _TECH_6_9.search(t) else "tech"
    if category == "gaming" and _CONSOLE.search(t) and not _NOT_CONSOLE.search(t):
        return "gaming_console"
    return category

def ebay_business_fee(price: float, category: str, postage_charged: float = 0.0, vat: float = EBAY_FEE_VAT) -> float:
    total = price + postage_charged
    bands = EBAY_BUSINESS_FVF.get(category, EBAY_BUSINESS_FVF["default"])
    if category == "trainers":
        # 7% applies when the ITEM selling price (excluding postage) is >= £100 [S] help 4809.
        pct = 0.07 if price >= 100 else 0.119
        fvf = total * pct
    else:
        fvf, prev = 0.0, 0.0
        for cap, pct in bands:
            top = total if cap is None else min(total, cap)
            if top > prev:
                fvf += (top - prev) * pct
            if cap is None or total <= cap:
                break
            prev = cap
    per_order = 0.30 if total <= 10 else 0.40
    return round((fvf + per_order + total * 0.0035) * (1 + vat), 2)

def platform_fee(platform: str, price: float, category: str = "default", postage_charged: float = 0.0) -> float:
    if platform in ("ebay_private", "vinted", "fb_cash"):
        return 0.0
    if platform in ("fb", "paypal"):
        return round(price * 0.029 + 0.30, 2)
    if platform == "ebay_business":
        return ebay_business_fee(price, category, postage_charged)
    if platform == "depop":
        return round((price + postage_charged) * 0.029 + 0.30, 2)
    if platform == "stockx":
        return round(max(4.50, price * 0.09) + price * 0.03 + 4.0, 2)
    raise ValueError(f"unknown platform {platform}")

@dataclass
class CostBreakdown:
    sale_price: float
    platform_fee: float
    postage: float
    packaging: float
    returns_allowance: float
    buy_cost: float
    net: float

def net_profit(sale_price: float, buy_cost: float, platform: str, category: str,
               postage: float, packaging: float, returns_pct: float) -> CostBreakdown:
    import math
    if not all(math.isfinite(x) and x >= 0 for x in (sale_price, buy_cost, postage, packaging, returns_pct)) or returns_pct >= 1:
        raise ValueError("invalid cost input")
    if platform == "ebay_business":
        # sale_price is the buyer's delivered total. eBay charges FVF on the total (item+postage),
        # but band thresholds such as trainers' £100 test the ITEM price excluding postage.
        item = max(0.0, sale_price - postage)
        fee = ebay_business_fee(item, category, sale_price - item)
    else:
        fee = platform_fee(platform, sale_price, category)
    post = 0.0 if platform in ("vinted", "fb_cash") else postage   # Vinted buyer pays postage [S]
    # Every displayed component is rounded to the penny first, so a card's maths line reconciles exactly.
    ret = round(sale_price * returns_pct, 2)
    net = sale_price - fee - post - packaging - ret - buy_cost
    return CostBreakdown(sale_price, fee, post, packaging, ret, buy_cost, round(net, 2))

def ebay_buyer_protection(price: float) -> float:
    """Fee eBay adds ON TOP for UK private-seller listings (buyer pays). [S] help 5595."""
    bands = [(20, 0.07), (300, 0.04), (4000, 0.02)]
    fee, prev = 0.10, 0.0
    for cap, pct in bands:
        if price > prev: fee += (min(price, cap) - prev) * pct
        prev = cap
    return round(fee, 2)

def private_list_price(buyer_total: float) -> float:
    """Item price a private seller must set so the buyer sees buyer_total (sold comps show the buyer price)."""
    lo, hi = 0.0, buyer_total
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if mid + ebay_buyer_protection(mid) < buyer_total else (lo, mid)
    return round(lo, 2)

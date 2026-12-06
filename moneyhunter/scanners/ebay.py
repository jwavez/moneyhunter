"""eBay Browse API (active listings) for competition checks. Needs EBAY_CLIENT_ID and
EBAY_CLIENT_SECRET (free developer keys). Skipped when keys are missing.
Note: Browse returns ACTIVE listings only, not sold prices [S]."""
import base64, json, os, statistics, time, urllib.parse, urllib.request

def available() -> bool:
    return bool(os.getenv("EBAY_CLIENT_ID") and os.getenv("EBAY_CLIENT_SECRET"))

_token = None
_token_expires = 0.0
def _auth() -> str:
    global _token, _token_expires
    if _token and time.monotonic() < _token_expires: return _token
    cred = base64.b64encode(f"{os.environ['EBAY_CLIENT_ID']}:{os.environ['EBAY_CLIENT_SECRET']}".encode()).decode()
    data = urllib.parse.urlencode({"grant_type": "client_credentials", "scope": "https://api.ebay.com/oauth/api_scope"}).encode()
    req = urllib.request.Request("https://api.ebay.com/identity/v1/oauth2/token", data=data,
                                 headers={"Authorization": "Basic " + cred, "Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.load(r)
        _token = data["access_token"]
        _token_expires = time.monotonic() + max(0, int(data.get("expires_in", 7200)) - 60)
    return _token

def active_stats(query: str) -> dict:
    q = urllib.parse.urlencode({"q": query, "limit": 50, "filter": "buyingOptions:{FIXED_PRICE},itemLocationCountry:GB"})
    req = urllib.request.Request("https://api.ebay.com/buy/browse/v1/item_summary/search?" + q,
                                 headers={"Authorization": "Bearer " + _auth(), "X-EBAY-C-MARKETPLACE-ID": "EBAY_GB"})
    with urllib.request.urlopen(req, timeout=20) as r:
        js = json.load(r)
    prices = [float(i["price"]["value"]) for i in js.get("itemSummaries", []) if i.get("price", {}).get("currency") == "GBP"]
    return {"active": js.get("total", 0), "median_ask": statistics.median(prices) if prices else None}


# ---- Live active-listing comps (used only when a stored sold comp is stale) ----
INSIGHTS_SCOPE = "https://api.ebay.com/oauth/api_scope/buy.marketplace.insights"
ASK_HAIRCUT = 0.95      # asking prices sit above sale prices; take 5% off [H]
MIN_ACTIVE = 5          # need at least this many strictly-matched listings

def insights_available() -> bool:
    """True only if eBay granted Marketplace Insights (sold data) to this keyset. Never logs secrets."""
    cred = base64.b64encode(f"{os.environ['EBAY_CLIENT_ID']}:{os.environ['EBAY_CLIENT_SECRET']}".encode()).decode()
    data = urllib.parse.urlencode({"grant_type": "client_credentials", "scope": INSIGHTS_SCOPE}).encode()
    req = urllib.request.Request("https://api.ebay.com/identity/v1/oauth2/token", data=data,
                                 headers={"Authorization": "Basic " + cred, "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return "access_token" in json.load(r)
    except Exception:
        return False

def _pct(xs, p):
    xs = sorted(xs); k = (len(xs) - 1) * p; f = int(k)
    return xs[f] if f + 1 >= len(xs) else xs[f] + (xs[f + 1] - xs[f]) * (k - f)

def search_new_gb(query: str, limit: int = 100) -> list:
    q = urllib.parse.urlencode({"q": query, "limit": limit,
                                "filter": "buyingOptions:{FIXED_PRICE},itemLocationCountry:GB,deliveryCountry:GB,conditionIds:{1000},priceCurrency:GBP"})
    req = urllib.request.Request("https://api.ebay.com/buy/browse/v1/item_summary/search?" + q,
                                 headers={"Authorization": "Bearer " + _auth(), "X-EBAY-C-MARKETPLACE-ID": "EBAY_GB"})
    with urllib.request.urlopen(req, timeout=20) as r:
        js = json.load(r)
    return [{"title": i.get("title", ""), "price": float(i["price"]["value"])}
            for i in js.get("itemSummaries", []) if i.get("price", {}).get("currency") == "GBP"]

def active_comp(comp, items: list, check, today=None):
    """Conservative comp from active asks. Strict matching (check) is applied to every listing title.
    Returns a new Comp or None. sold_90d stays None, so it can never pass the sold-comps gate (no grade A)."""
    import datetime as dt, dataclasses
    prices = [it["price"] for it in items if it["price"] > 0 and check(it["title"], "", comp) == ""]
    if len(prices) >= 3:   # drop likely fakes/errors (way under) and collabs/rarities (way over) [H]
        med = statistics.median(prices); prices = [p for p in prices if 0.6 * med <= p <= 1.8 * med]
    if len(prices) < MIN_ACTIVE: return None
    p25, p50 = _pct(prices, 0.25), _pct(prices, 0.50)
    low = round(min(p25 * ASK_HAIRCUT, comp.low), 2)
    high = round(max(low, min(p50 * ASK_HAIRCUT, comp.high)), 2)
    return dataclasses.replace(comp, low=low, high=high,
        evidence=f"{len(prices)} matched new UK listings, 25th pct ask £{p25:.2f} (ACTIVE asks, not sold)",
        source=f"eBay UK active listings (live) {(today or dt.date.today()).isoformat()}",
        sold_90d=None, sell_through=None, evidence_type="active_ask", days_to_sell=None)


def active_items(query: str, business_only: bool = False, sort: str = "price", max_item_price=None) -> dict:
    """Documented Browse search of current NEW UK offers. Never a sold-data call.

    Do not use this endpoint to retry challenged completed-item pages. It is the
    application's separately authorised active competition integration only.
    No retry/proxy fallback; permission and rate-limit failures are visible upstream.
    """
    filters = "buyingOptions:{FIXED_PRICE},itemLocationCountry:GB,deliveryCountry:GB,conditionIds:{1000},priceCurrency:GBP"
    if business_only: filters += ",sellerAccountTypes:{BUSINESS}"
    if sort not in ('price','newlyListed'):raise ValueError('unsupported Browse sort')
    if max_item_price is not None:
        import math
        if isinstance(max_item_price,bool) or not isinstance(max_item_price,(int,float)) or not math.isfinite(max_item_price) or max_item_price<=0:raise ValueError('invalid item-price ceiling')
        filters+=f",price:[..{max_item_price:.2f}]"
    q = urllib.parse.urlencode({"q":query,"limit":50,"filter":filters,"sort":sort})
    req = urllib.request.Request("https://api.ebay.com/buy/browse/v1/item_summary/search?" + q,
        headers={"Authorization": "Bearer " + _auth(), "X-EBAY-C-MARKETPLACE-ID": "EBAY_GB"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def item_details(item_id: str) -> dict:
    """Documented single-item Browse getItem, same existing application scope."""
    import re
    if not re.fullmatch(r'v1\|\d+\|\d+',str(item_id)):raise ValueError('invalid Browse item id')
    url='https://api.ebay.com/buy/browse/v1/item/'+urllib.parse.quote(item_id,safe='')
    req=urllib.request.Request(url,headers={'Authorization':'Bearer '+_auth(),'X-EBAY-C-MARKETPLACE-ID':'EBAY_GB'})
    with urllib.request.urlopen(req,timeout=15) as r:return json.load(r)


def rate_limits(api_name: str = "browse", api_context: str = "buy") -> dict:
    """Developer Analytics getRateLimits for this application (documented, same application token).

    Returns only counts {'limit','remaining','count','reset','time_window','resource'} for the
    Browse search resource; never tokens or credentials. Raises on HTTP/network errors.
    developer.ebay.com/api-docs/developer/analytics/resources/rate_limit/methods/getRateLimits
    """
    q = urllib.parse.urlencode({"api_name": api_name, "api_context": api_context})
    req = urllib.request.Request("https://api.ebay.com/developer/analytics/v1_beta/rate_limit/?" + q,
                                 headers={"Authorization": "Bearer " + _auth()})
    with urllib.request.urlopen(req, timeout=15) as r:
        js = json.load(r)
    return parse_rate_limits(js)


def parse_rate_limits(js: dict) -> dict:
    """Pick the daily (86400 s) Browse item_summary/search quota from a getRateLimits payload."""
    best = None
    for api in (js or {}).get("rateLimits", []) or []:
        for res in api.get("resources", []) or []:
            name = str(res.get("name") or "")
            for rate in res.get("rates", []) or []:
                limit = rate.get("limit")
                if not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0: continue
                row = {"resource": name, "limit": limit, "remaining": rate.get("remaining"), "count": rate.get("count"),
                       "reset": rate.get("reset"), "time_window": rate.get("timeWindow")}
                daily = rate.get("timeWindow") == 86400
                search = "search" in name.lower() or name.lower() in ("buy.browse", "browse")
                score = (daily, search)
                if best is None or score > best[0]: best = (score, row)
    return best[1] if best else {}

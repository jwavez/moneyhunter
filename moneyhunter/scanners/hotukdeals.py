"""hotukdeals public RSS scanner (tag feeds + trending/new)."""
import re, urllib.request, xml.etree.ElementTree as ET
import datetime as dt
from email.utils import parsedate_to_datetime
from .. import config as C

NS = {"pepper": "http://www.pepper.com/rss", "media": "http://search.yahoo.com/mrss/"}

def _fetch(path: str) -> bytes:
    req = urllib.request.Request(C.HUKD + path, headers={"User-Agent": C.USER_AGENT})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()

def _price(s: str):
    # Independently implemented ambiguity rule inspired by changedetection.io;
    # see docs/OPEN_SOURCE_RESEARCH.md. Never mistake a "was" price for today's offer.
    import html
    text = html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    amounts = {float(v.replace(",", "")) for v in re.findall(r"£\s*([\d,]+(?:\.\d{1,2})?)(?![\d.])", text)}
    return amounts.pop() if len(amounts) == 1 else None

def classify(title: str, hint: str):
    from .. import product_format as PF
    if PF.reason({'title':title}):return 'digital'
    norm=PF.normalize({'title':title,'category':hint})
    if PF.computer(title):return 'tech'
    if norm.get('category')=='gaming' and re.search(r'\blego\b',title,re.I):return 'gaming'
    t = title.lower()
    for cat, kws in C.CATEGORY_KEYWORDS.items():
        if any(k in t for k in kws):
            return cat
    return None if hint == "any" else hint

def delivery_speed(title: str, merchant: str) -> str:
    t = (title + " " + merchant).lower()
    if "in store" in t or "instore" in t: return "In-store only (no car: skip unless walkable)"
    if "c&c" in t or "click & collect" in t or "click and collect" in t: return "Click & collect / delivery option (check)"
    if "amazon" in t: return "Next day likely (Prime) [H]"
    return "Retailer delivery, check ETA"

def dedupe_key(title: str, price: float) -> str:
    t = re.sub(r"[^a-z0-9 ]", " ", title.lower())
    t = re.sub(r"\b(w ?code|with code|free c ?c|sold by.*|fba)\b", " ", t)
    import hashlib
    return hashlib.sha256(" ".join(t.split()).encode()).hexdigest()[:24] + f"|{price:.2f}"

LAST_DIAGNOSTICS = {}
_STATUS = {}
CHECK_BUDGET = 60  # shared expiry + page-shipping check budget per scan (one HUKD page read per deal) [H]
EXPIRY = {"checked": 0, "live": 0, "expired": 0, "unknown": 0}

def online_status(title, description=""):
    from .. import product_format as PF
    if PF.reason({'title':title}):return False
    t = (title + " " + description).lower()
    if re.search(r"in.?store only|instore|in store|collection only|c&c only|click (?:&|and) collect only|limited stores|local only|pre.?order|coming soon|out of stock|sold out|tester", t):
        return False
    return True

_AMT = r'£\s*(\d+(?:\.\d{1,2})?)'
_CONDITIONAL = r'over|spend|prime|members|minimum|orders of'

def delivery_info(title, description="", price=None):
    """Return (inbound delivery £, basis) or (None, None) when the feed does not state it.

    Never concatenate title/description: an optional £29.99 battery followed by the
    description heading "Delivery" used to become £29.99 shipping.
    """
    for text in (title,description):
        t=(text or "").lower()
        if re.search(r'free (?:delivery|shipping|postage)|(?:delivery|shipping|postage) free',t) and not re.search(_CONDITIONAL,t):return 0.0,"free delivery stated"
        m=re.search(r'\b(?:delivery|shipping|postage)(?: cost| charge)?\s*[:=]?\s*'+_AMT,t)
        if m:return float(m[1]),"delivery charge stated"
        m=re.search(r'(?:^|[+;(])\s*'+_AMT+r'\s+(?:delivery|shipping|postage)\b',t)
        if m:return float(m[1]),"delivery charge stated"
        # "Now £18.34 including delivery" / "£35.99 inc. delivery" / "£20 delivered": the stated
        # amount already contains delivery. Only accepted when it matches the deal price (or no price given).
        m=re.search(_AMT+r'\s*(?:\(|,)?\s*(?:including|incl\.?|inc\.?|with)\s+(?:free\s+)?(?:delivery|shipping|postage|p\s*&\s*p)\b|'+_AMT+r'\s+delivered\b',t)
        if m:
            amt=float(m[1] or m[2])
            if price is None or abs(amt-float(price))<.005:return 0.0,"price stated as including delivery"
        # Click & collect needs a trip to a store. Unless config says C&C is realistic, a C&C price is
        # recorded separately (click_collect_info) and home delivery is resolved from the retailer
        # rate table or the deal page instead.
        if C.CLICK_AND_COLLECT_REALISTIC:
            cc=click_collect_info(text)
            if cc:return cc
    return None,None

def click_collect_info(text):
    """(cost, basis) when the text states a click & collect price, else None."""
    t=(text or "").lower()
    if re.search(r'free\s*(?:c\s*&\s*c|c\s*and\s*c|click\s*(?:&|and|\+)\s*collect|collection)\b',t) and not re.search(_CONDITIONAL,t):
        return 0.0,"free click & collect, collection required"
    m=re.search(r'(?:^|[+;(,]|\bor\s)\s*'+_AMT+r'\s*(?:c\s*&\s*c|click\s*(?:&|and)\s*collect)\b',t)
    if m:return float(m[1]),"click & collect charge stated, collection required"
    return None

def resolve_delivery(title, desc, price, merchant):
    """((delivery £ or None, basis), click & collect or None, cross-border label or None).

    Stated home delivery wins; when only click & collect is stated, a known retailer standard
    home-delivery charge is used (C&C is never assumed for a reseller)."""
    dl = delivery_info(title, desc, price)
    cc = click_collect_info(title) or click_collect_info(desc)
    foreign = cross_border(title, merchant)
    if dl[0] is None and cc and not foreign:
        home = retailer_home_delivery(merchant)
        if home is not None: dl = (home, f"{merchant} standard home delivery £{home:.2f} (C&C not assumed); confirm at checkout")
    return dl, cc, foreign

def retailer_home_delivery(merchant):
    """Known standard home-delivery charge for a retailer (config.RETAILER_HOME_DELIVERY), else None."""
    key=(merchant or "").strip().casefold()
    for name,cost in C.RETAILER_HOME_DELIVERY.items():
        if key==name or key.startswith(name+" "):return cost
    return None

def cross_border(title, merchant):
    """Country/retailer label for foreign retailers (e.g. Amazon France), else None."""
    m=re.search(C.CROSS_BORDER_RE,f"{merchant} {title}",re.I)
    if not m:return None
    v=m.group(0).lower()
    for k,label in (("fr","France"),("de","Germany"),("es","Spain"),("it","Italy"),("nl","Netherlands"),("eu","EU"),("com","US/International")):
        if v.endswith(k) or {"fr":"france","de":"germany","es":"spain","it":"italy","nl":"netherlands"}.get(k,"~") in v:return label
    return "outside the UK"

def delivery_cost(title, description="", price=None):
    return delivery_info(title, description, price)[0]


def scan(log=print) -> list:
    global LAST_DIAGNOSTICS
    _STATUS.clear(); _SHIP.clear(); EXPIRY.update(checked=0, live=0, expired=0, unknown=0)
    LAST_DIAGNOSTICS = {"feeds_ok": 0, "feeds_failed": 0, "feed_items": 0, "duplicates": 0, "old_dropped": 0, "age_unknown": 0, "missing_price_or_category": 0, "ambiguous_price": 0}
    out, seen, keys, by_link = [], set(), set(), {}
    for hint, paths in C.FEEDS.items():
        for p in paths:
            try:
                root = ET.fromstring(_fetch(p))
            except Exception as e:
                log(f"[hotukdeals] {p}: {type(e).__name__}")
                LAST_DIAGNOSTICS["feeds_failed"] += 1
                continue
            LAST_DIAGNOSTICS["feeds_ok"] += 1
            for it in root.iter("item"):
                LAST_DIAGNOSTICS["feed_items"] += 1
                link = (it.findtext("link") or "").strip()
                if link in seen:
                    LAST_DIAGNOSTICS["duplicates"] += 1
                    m0 = re.match(r"(-?\d+)°", (it.findtext("title") or "").strip())
                    if m0 and link in by_link: by_link[link]["heat"] = int(m0.group(1))   # heat only shows in trending
                    continue
                seen.add(link)
                title = (it.findtext("title") or "").strip()
                heat = None
                m = re.match(r"(-?\d+)°\s*-\s*(.*)", title)
                if m: heat, title = int(m.group(1)), m.group(2)
                mer = it.find("pepper:merchant", NS)
                merchant = mer.get("name", "") if mer is not None else ""
                price = _price(mer.get("price", "")) if mer is not None else None
                price_basis="rss_merchant_price" if price is not None else "rss_description_unique_price"
                desc_html = it.findtext("description") or ""
                if price is None:
                    price = _price(desc_html)
                    if price is None and len(set(re.findall(r"£\s*([\d,]+(?:\.\d{1,2})?)", desc_html))) > 1:
                        LAST_DIAGNOSTICS["ambiguous_price"] += 1
                # Retain direct item links solely for acquisition exclusion; never follow redirects.
                acquisition_urls = []
                for u in re.findall(r'https://[^\s<>"\x27]+', desc_html):
                    direct = u.replace("&amp;", "&")
                    if re.match(r"https://(?:www\.)?ebay\.(?:co\.uk|com)/itm/", direct):
                        acquisition_urls.append(direct.split("?")[0].split("#")[0])
                full_desc = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", desc_html[:65536])).strip()
                desc = full_desc[:800]
                from .. import images
                thumb = images.feed(it,NS)
                cat = classify(title, hint)
                if cat is None and heat is not None: cat = "other"   # keep trending items for #trending / #price-errors
                if price is None or cat is None:
                    LAST_DIAGNOSTICS["missing_price_or_category"] += 1
                    continue
                k = dedupe_key(title, price)
                if k in keys:
                    LAST_DIAGNOSTICS["duplicates"] += 1
                    continue
                pub = (it.findtext("pubDate") or "").strip()
                try:
                    age = (dt.datetime.now(dt.timezone.utc) - parsedate_to_datetime(pub).astimezone(dt.timezone.utc)).total_seconds() / 86400
                    if age > C.MAX_FEED_AGE_DAYS or age < -1:
                        LAST_DIAGNOSTICS["old_dropped"] += 1
                        continue
                except (TypeError, ValueError, OverflowError):
                    LAST_DIAGNOSTICS["age_unknown"] += 1
                keys.add(k)
                _dl, cc, foreign = resolve_delivery(title, desc, price, merchant)
                by_link[link] = {}; out.append(by_link[link])
                by_link[link].update({"title": title, "url": link, "price": price, "merchant": merchant,
                            "category": cat, "acquisition_urls": sorted(set(acquisition_urls)), "heat": heat, "thumb": thumb, "feed": p,
                            "delivery": delivery_speed(title, merchant), "desc": desc,
                            "price_basis":price_basis,"inbound_delivery": _dl[0], "inbound_delivery_basis": _dl[1], "online_eligible": online_status(title, desc),
                            "click_collect": {"cost": cc[0], "basis": cc[1]} if cc else None, "cross_border": foreign,
                            "pub": (it.findtext("pubDate") or "").strip()})
                # Extract a bounded labelled identity BEFORE prose truncation.
                # Keep original delivery/price parsing and the public body bound.
                from .. import variants
                identity_row=variants.attach_source_identity({**by_link[link],"desc":full_desc})
                if variants.identity(identity_row) and identity_row.get("identity_evidence"):
                    by_link[link]["identity_evidence"]=identity_row["identity_evidence"]
    from ..offer_integrity import primary
    return [primary(r) for r in out]

def live_status(url: str) -> str:
    """Three-state expiry check. Errors/unrecognised pages never count as live."""
    if url in _STATUS: return _STATUS[url]
    if len(_STATUS) >= CHECK_BUDGET: return "unknown"
    LAST_DIAGNOSTICS["page_requests"] = LAST_DIAGNOSTICS.get("page_requests", 0) + 1
    try:
        req = urllib.request.Request(url, headers={"User-Agent": C.USER_AGENT})
        with urllib.request.urlopen(req, timeout=8) as r:
            html = r.read(400000).decode("utf-8", "replace")
        _SHIP[url] = page_shipping_from_html(html, url)
        status = expiry_from_html(html, url)
    except Exception:
        status = "unknown"
    _STATUS[url] = status
    EXPIRY["checked"] += 1; EXPIRY[status] = EXPIRY.get(status, 0) + 1
    return status

def _thread_tail(html, url):
    """Page text belonging to this deal thread only (related-deal widgets carry other thread ids)."""
    m = re.search(r'-(\d{5,})/?(?:[?#].*)?$', url or "")
    if not m: return None
    tid = m.group(1)
    hits = [x.end() for x in re.finditer(r'"threadId"\s*:\s*"?%s"?' % tid, html)]
    if not hits: return None
    tail = html[hits[-1]:]
    other = re.search(r'"threadId"\s*:\s*"?(?!%s\b)\d+"?' % tid, tail)
    return tail[:other.start()] if other else tail

def expiry_from_html(html, url):
    """live / expired / unknown from THIS thread's isExpired flag (falls back to the first flag)."""
    for text in (_thread_tail(html, url), html):
        if not text: continue
        m = re.search(r'"isExpired"\s*:\s*(true|false)', text)
        if m: return "expired" if m.group(1) == "true" else "live"
    return "unknown"

_SHIP = {}

def page_shipping_from_html(html, url):
    """The deal thread's own shipping object, e.g. "shipping":{"price":0,"isFree":true}.

    Only the object that follows the LAST occurrence of this thread's id and precedes any
    other thread id is accepted (related-deal widgets carry other threads)."""
    m = re.search(r'-(\d{5,})/?(?:[?#].*)?$', url or "")
    if not m: return None
    tid = m.group(1)
    hits = [x.end() for x in re.finditer(r'"threadId"\s*:\s*"?%s"?' % tid, html)]
    if not hits: return None
    tail = html[hits[-1]:]
    other = re.search(r'"threadId"\s*:\s*"?(?!%s\b)\d+"?' % tid, tail)
    if other: tail = tail[:other.start()]
    sm = re.search(r'"shipping"\s*:\s*\{([^{}]*)\}', tail)
    if not sm: return None
    body = sm.group(1)
    if re.search(r'"isFree"\s*:\s*true', body): return 0.0
    pm = re.search(r'"price"\s*:\s*(\d+(?:\.\d{1,2})?)', body)
    if not pm: return None
    v = float(pm.group(1))
    return v if 0 <= v <= 50 else None

def page_shipping(url):
    """Inbound delivery from the HUKD deal page, sharing the bounded page-check budget/cache."""
    if url not in _STATUS: live_status(url)
    return _SHIP.get(url)

def is_live(url: str) -> bool:
    return live_status(url) == "live"

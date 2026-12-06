"""Automatic indicative ACTIVE asks, isolated from all sold/evidence/grading inputs.

Original implementation of identity-keyed caching/explicit capability concepts
reviewed in listing-monitor and ebay-sniper; see docs/OPEN_SOURCE_RESEARCH.md.
"""
import datetime as dt
import math
import hashlib
import json
import unicodedata
import re
from collections import Counter
from types import SimpleNamespace
from urllib.parse import urlsplit, urlunsplit
from . import matching as M
from .scanners import ebay
from . import variants, research_budget

TTL_HOURS = 6
GAMING_NOT_GAME = ("controller", "controllers", "joy con", "joy-con", "psvr2", "jumper", "jumpers", "knitted", "t shirt", "hoodie", "mug", "charging dock", "charging station",
                  "hdmi", "cable", "headset", "controller holder", "stand", "case", "skin")
PLATFORM_WORDS = {"ps4", "ps5", "xbox", "series", "x", "s", "nintendo", "switch", "pc",
                  "game", "games", "console", "new", "sealed", "playstation", "video"}
CALL_BUDGET = 12
# Set numbers also occur on instruction sheets, stickers and individual components.
# Name anchors reduce that ambiguity; they are research filters, never sold evidence.
LEGO_NOISE = set("lego new sealed brand boxed box genuine original official complete set sets building build toy toys free delivery click collect c code voucher discount checkout at and the of with inc incl includes including star wars technic ideas speed champions smart play super car pokemon".split())


def _whole_set_named_minifigure(title, ident):
    """True when a 'minifigure' listing is the boxed set: same single set number and set evidence."""
    t = M.norm(title)
    want = set(re.findall(r"(?<!\d)\d{5,6}(?!\d)", getattr(ident, "match", "")))
    got = set(re.findall(r"(?<!\d)\d{5,6}(?!\d)", t))
    if not want or got != want:
        return False
    if re.search(r"\b(?:from|out of)\s+(?:(?:the|a|lego)\s+)*(?:(?:set|sets)\s+)?\d{5,6}\b", t):
        return False
    if M.has(t, "only", "loose", "single minifigure", "individual"):
        return False
    included = re.search(r"(?:\+|&|\band\b|\bincl\b|\bincludes\b|\bwith\b)\s+(?:[a-z0-9]+\s+){0,3}minifig", t)
    named_product = re.search(r"minifigures?\s+(?:vending|building|display set)|(?:up scaled|brick built|buildable)\s+(?:[a-z0-9]+\s+){0,3}minifigures?", t)
    pieces = re.search(r"(?<![a-z0-9])\d{2,5}\s?(?:pcs|pieces|piece)\b", t)
    return bool(included or named_product or pieces)


def _join_hyphen_models(text):
    """Hyphenated model names (AT-AT, X-Wing) are product anchors, not the preposition "at"."""
    return re.sub(r"\b([A-Za-z]{1,3})-([A-Za-z]{1,4})\b", lambda m: m.group(1) + m.group(2) if m.group(1).lower() in ("at", "x") or m.group(2).lower() == "at" else m.group(0), text)


def lego_terms(title):
    text = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    text = _join_hyphen_models(text)
    return sorted({w for w in M.norm(text).split() if w not in LEGO_NOISE and
                   not re.fullmatch(r"\d{5,6}", w) and len(w) > 1})


def coverage_mark():
    from . import coverage
    return coverage.COVERAGE_MARK


def cache_key(ident):
    # A contradictory name attached to the same numeric SKU cannot inherit context.
    basis = getattr(ident, "variant", getattr(ident, "name_terms", []))
    if getattr(ident, "coverage", False):
        # Separate namespace: coverage identities never inherit reviewed-whitelist snapshots.
        basis = {"coverage": coverage_mark(), "variant": basis}
    fingerprint = hashlib.sha256(json.dumps(basis,sort_keys=True).encode()).hexdigest()[:12]
    return "browse-asks-v5:" + ident.category + ":" + ident.match.lower() + ":" + fingerprint


def canonical_game(title):
    t=re.split(r"\s(?:@|at)\s|\s+with code|\s+w/",title,maxsplit=1,flags=re.I)[0]
    t=re.sub(r"[£]\s?\d+(?:\.\d{1,2})?",'',t)
    t=re.sub(r"\b(?:brand new(?: and)? sealed|new and sealed|brand new|new sealed|physical copy|in stock)\b|free (?:shipping|delivery|c&c|click (?:and|&) collect|p\s*&\s*p)",'',t,flags=re.I)
    # Seller/retailer and loyalty tails are offer metadata, not part of the game identity.
    t=re.split(r"\s*[-–|,(]?\s*\b(?:sold\s*(?:&|and)?\s*(?:shipped\s*)?by|shipped by|dispatched by)\b",t,maxsplit=1,flags=re.I)[0]
    t=re.sub(r"\s\+\s*(?:free\b.*)?$", "", t, flags=re.I)
    t=re.sub(r"\b\d+\s?x\s+(?:nectar|clubcard)\s+points?\b|\bmembers? price\b|\bphysical (?:disc|media)\b|\busing code\b|\bc&c\b",' ',t,flags=re.I)
    t=M.norm(t)
    t=re.sub(r'\bplaystation ([45])\b',r'ps\1',t)
    # Descriptor adjacent to a platform, never an arbitrary word in the game name.
    t=re.sub(r'\b(ps[45]|xbox series x s|xbox series x|nintendo switch 2|nintendo switch) game\b',r'\1',t)
    # "Marvel's Wolverine" and "Wolverine" are the same PS5 game (publisher prefix only).
    t=re.sub(r"^\s*marvels\s+wolverine\b", "wolverine", t)
    platforms=re.findall(r'\bps[45]\b|\bxbox series x s\b|\bxbox series x\b|\bxbox one\b|\bnintendo switch 2\b|\bnintendo switch\b',t)
    if len(set(platforms))==1:
        platform=platforms[0];t=re.sub(r'\b'+re.escape(platform)+r'\b','',t)
        t=' '.join(t.split())+' '+platform
    return ' '.join(t.split())


CONTROLLER_COLOURS = ('midnight black', 'starlight blue', 'galactic purple', 'cosmic red', 'nova pink', 'grey camouflage',
                      'gray camouflage', 'volcanic red', 'chroma indigo', 'chroma pearl', 'chroma teal', 'sterling silver',
                      'white', 'black', 'pink', 'purple', 'red', 'blue', 'green', 'grey', 'gray', 'silver', 'camo', 'camouflage')
CONTROLLER_THIRD_PARTY = ('powera', 'hori', 'gamrombo', 'turtle beach', 'pdp', 'nacon', '8bitdo', 'thrustmaster', 'victrix',
                          'charging', 'charger', 'dock', 'station', 'case', 'skin', 'cover', 'holder', 'stand', 'grip',
                          'thumbstick', 'thumb stick', 'shell', 'replacement', 'edge', 'limited edition', 'special edition',
                          'bundle', 'with game')


def _is_controller_identity(ident):
    m = (getattr(ident, 'match', '') or '').lower()
    return m.startswith('playstation dualsense wireless controller') or m.startswith('xbox wireless controller')


def _controller_identity(title):
    """Official first-party DualSense (PS5) / Xbox Wireless Controller with ONE stated colour.

    Controllers were excluded from gaming identities entirely; official controllers with a
    pinned colour are exact products. Third-party pads, accessories, Edge and special editions
    stay unsupported. Research identity only; robust comp rules still apply.
    """
    t = M.norm(title)
    if M.has(t, *CONTROLLER_THIRD_PARTY) or M.has(t, *M.CONDITION, *M.BUNDLE) or re.search(r'\bgrade\b', t):
        return None
    if M.has(t, 'dualsense'):
        family, platform = 'playstation dualsense wireless controller', 'ps5'
    elif M.has(t, 'xbox wireless controller') or (M.has(t, 'xbox') and M.has(t, 'controller')):
        family, platform = 'xbox wireless controller', ''
    else:
        return None
    colours = [c for c in CONTROLLER_COLOURS if M.has(t, c)]
    # Drop colours contained in a longer colour phrase ("black" inside "midnight black").
    colours = [c for c in colours if not any(c != o and c in o for o in colours)]
    if len(colours) != 1:
        return None
    colour = colours[0].replace('gray', 'grey')
    query = ' '.join(x for x in (family, colour, platform) if x)
    c = SimpleNamespace(match=query, category='gaming', identity={'condition': 'new'}, name_terms=[])
    return c


def identity(raw):
    """Bounded, title-derived research identities, not human-reviewed product facts."""
    from . import product_format as PF
    if PF.reason(raw):return None
    raw=PF.normalize(raw)
    title, cat = raw.get("title", ""), raw.get("category")
    t = M.norm(title)
    if cat == "tcg":
        # Sealed TCG products: "booster bundle" is a product type, not a multi-item bundle.
        if M.has(t, *M.CONDITION, *M.PREORDER, "digital", "code card", "online code"): return None
        from . import tcg
        return tcg.identity(title)
    if M.has(t, *M.CONDITION, *M.BUNDLE, *M.PREORDER, "digital", "download", "code in a box", "dlc", "compatible", "replica", "moc"):
        return None
    if M._multipack(t):
        # Tool battery multipacks ("2 x DeWalt DCB182") are their own quantity-specific coverage identity.
        from . import coverage as _cov
        if cat == 'tools':
            covered = _cov.identity(raw)
            if covered and covered.variant.get('quantity', 1) > 1:
                return covered
        return None
    if cat == 'gaming' and M.has(t,'key','keycode','activation','steam','account','digital code','cd key','download code'):
        return None  # actual first live acquisition probe surfaced an Xbox digital key
    extra = variants.identity(raw)
    if extra: return extra
    # Coverage identities widen trainers/tech/tools/fragrance research beyond the reviewed
    # whitelists; they only apply when the reviewed parser found nothing.
    from . import coverage
    covered = coverage.identity(raw)
    if covered: return covered
    # A structured model rejected for ambiguous colour/condition must not fall back
    # to the older less-specific model matcher (e.g. Pink OR Black XM5).
    if cat=='tech' and re.search(r'\b(?:wh[ -]?(?:ch[ -]?520|1000xm[45])|wf[ -]?c[ -]?(?:510|710n))\b',title,re.I):return None
    name_terms = []
    if cat == "lego":
        # Gift-with-purchase promotions ("Free LEGO ... When Spending £45") are not a buyable set:
        # the listed price is a spend threshold, not the set's price.
        if re.search(r"\bfree\b.*\b(?:lego|sets?)\b.*\bspend", title, re.I) or re.search(r"\bwhen (?:you )?spend(?:ing)?\b", title, re.I):
            return None
        # "Assortment e.g. <one set>" offers list one of several sets at one price; which set is
        # shipped is not verified, so it is not an exact set identity.
        if re.search(r"\bassort(?:ment|ed)\b", title, re.I):
            return None
        name_terms = lego_terms(title)
        if not name_terms: return None   # bare set number without a product-name anchor stays unsupported
        ids = set(re.findall(r"(?<!\d)\d{5,6}(?!\d)", title))
        if len(ids) != 1 or not M.has(t, "lego"): return None
        set_number=next(iter(ids))
        # Reviewed same-set anchor: promotional title wording must not fragment Munchlax.
        if set_number=='72150' and M.has(t,'munchlax'):name_terms=['munchlax']
        query = "LEGO " + set_number
    elif cat == "gaming":
        # Preserve platform/edition. Too much promotional noise means no lookup,
        # rather than over-aggressively deleting words from the actual game name.
        query = canonical_game(title)
        platforms = [p for p in ("ps4", "ps5", "xbox", "switch", "pc") if M.has(M.norm(query), p)]
        # Short game names ("Dead Space PS5", "ASTRO BOT PS5") are exact identities too:
        # one non-platform title word plus exactly one console platform is enough.
        name_words = [w for w in query.split() if w not in PLATFORM_WORDS and not (w == "2" and "switch" in query.split())]
        if len(platforms) != 1 or platforms[0] == "pc" or len(name_words) < 1 or len(query) > 100:
            return _controller_identity(title)
        if M.has(t, *GAMING_NOT_GAME) or len(re.findall(r"\b(?:ps[45]|xbox|switch)\b", M.norm(title))) > 1 and "/" in title:
            # Official first-party controllers with one stated colour are exact products.
            return _controller_identity(title)
        if M.has(M.norm(query), "german", "french", "spanish", "italian", "japanese", "sold", "jumper", "jumpers", "disc very good", "very good disc", "grade"):
            return None
    elif cat == 'tech':
        # Deliberately narrow exact model + explicit colour, never a generic headphone search.
        code = re.search(r'\bwh[ -]?1000xm[45]\b', title, re.I)
        colours = [v for v in ('black','silver','blue') if M.has(t,v)]
        if not code or not M.has(t,'sony') or len(colours) != 1: return None
        query = 'Sony ' + re.sub('[ -]', '',code.group()).upper() + ' ' + colours[0]
    else:
        return None  # unreviewed bottle/tool/clothing variants are not guessed
    c = SimpleNamespace(match=query, category=cat, identity={"condition": "new"}, name_terms=name_terms)
    if not matches(title, c): return None
    return c


# Accessory / part / sample listings that share a product name but are not the product [H].
# Applied to every identity before the category matcher, and to retained snapshots via revalidate().
JUNK_ANY = re.compile(r"\b(?:box only|empty box|for parts|spares or repair|spares/repair|faulty|not working|dummy|replica|"
                      r"display model|ex[- ]display|read description|no box|unboxed|pre[- ]?owned|refurb(?:ished)?|renewed)\b", re.I)
JUNK_BY_CATEGORY = {
    "tech": re.compile(r"\b(?:ear ?tips?|eartips|silicone tips|tips only|replacement|left (?:ear ?bud|side|only)|right (?:ear ?bud|side|only)|"
                       r"single (?:ear ?bud|bud)|(?:ear ?bud|bud) only|charging case only|case only|case cover|cover case|skin|"
                       r"screen protector|strap only|band only|cable only|charger only|ear ?pads?|ear ?cushions?|headband|dock only|"
                       r"compatible with|for (?:apple|sony|samsung|bose|google))\b", re.I),
    "fragrance": re.compile(r"\b(?:tester|testers|sample|samples|decant|decants|vial|vials|miniature|mini|travel size|travel spray|"
                            r"refill(?! bottle)|atomi[sz]er|inspired by|dupe|impression of|body mist|body spray|shower gel|deodorant)\b", re.I),
    "gaming": re.compile(r"\b(?:case only|disc only|cover art only|no game|code only|skin|stand only|charging dock|faceplate|replacement shell)\b", re.I),
    "tcg": re.compile(r"\b(?:empty|opened|single card|singles|code card|online code|proxy|custom|resealed|japanese|korean|chinese|"
                      r"sleeves only|binder|deck box only|art only|graded|psa)\b", re.I),
    "tools": re.compile(r"\b(?:case only|box only|inlay|insert only|replacement (?:chuck|switch|brush|motor)|brushes only|parts)\b", re.I),
    "trainers": re.compile(r"\b(?:laces only|insoles?|box only|replacement laces|kids|junior|infant|toddler|youth|gs)\b", re.I),
}


def junk_comparator(title, ident):
    """True when an eBay listing is an accessory/part/sample/used item, never the sealed product."""
    t = str(title or "")
    own = " ".join([str(getattr(ident, "match", "") or "")] + [str(x) for x in getattr(ident, "name_terms", []) or []])
    if JUNK_ANY.search(t) and not JUNK_ANY.search(own): return True
    rx = JUNK_BY_CATEGORY.get(getattr(ident, "category", None))
    return bool(rx and rx.search(t) and not rx.search(own))


def matches(title, ident):
    from . import product_format as PF
    if PF.reason({'title':title}):return False
    if junk_comparator(title, ident):return False
    if getattr(ident, "category", None) == "tcg":
        from . import tcg
        return tcg.matches(title, ident)
    if getattr(ident, "coverage", False):
        from . import coverage
        return coverage.matches(title, ident)
    if hasattr(ident,"variant"): return variants.matches(title,ident)
    t = M.norm(title)
    if ident.category=='gaming' and _is_controller_identity(ident):
        comp = _controller_identity(title)
        return comp is not None and comp.match == ident.match
    if ident.category=='gaming':
        wanted=canonical_game(ident.match)
        if canonical_game(title)!=wanted:return False
        checked=SimpleNamespace(match=wanted,category=ident.category,identity=ident.identity)
        # Compare guard words on the canonical form so "PlayStation 5" equals "PS5".
        return M.check(canonical_game(title),'',checked)==''
    if ident.category == 'tech':
        wanted = re.sub(r'[^a-z0-9]', '',ident.match.lower())
        actual = re.sub(r'[^a-z0-9]', '',title.lower())
        if not all(word in actual for word in re.findall(r'sony|wh1000xm[45]|black|silver|blue',wanted)): return False
        if M.has(t,'case','cover','earpad','ear pads','replacement','headband','charger','charging','dock','cable','earcups','parts','repair','broken','spares','compatible','used','refurbished','renewed','open box'): return False
        if sum(M.has(t,c) for c in ('black','silver','blue')) != 1: return False
        return not M.has(t,*M.CONDITION,*M.BUNDLE,*M.PREORDER)
    if M.has(t, "instructions", "manual only", "box only", "empty box", "light kit", "lighting kit", "led kit", "display case", "parts only", "spares", "stickers", "compatible", "replica", "moc"):
        return False
    if ident.category == "lego":
        # Real Browse examples: "Minecraft Baby Pig From Set 21268 Item ...".
        # Number and franchise/name words do not make a component the whole set.
        if re.search(r"\b(?:from|out of)\s+(?:(?:the|a|lego)\s+)*(?:(?:set|sets)\s+)?\d{5,6}\b", t) or M.has(t, "taken from", "removed from"):
            return False
        # "LEGO Plate 1x4 3710 From Iron Man Mark 3 Collectors' Edition 76344": a component
        # "from <set name> <set number>" later in the title.
        if re.search(r"\b(?:from|out of)\b(?:\s+[a-z0-9'’]+){1,8}\s+\d{5,6}\b", t):
            return False
        if M.has(t, "plate", "plates", "brick", "bricks", "tile", "tiles", "piece", "slope", "wedge") and not M.has(getattr(ident, "match", "").lower() + " " + " ".join(getattr(ident, "name_terms", [])), "plate", "brick", "tile"):
            if re.search(r"\b(?:plate|plates|brick|bricks|tile|tiles|slope|wedge)\b\s+\d+\s?x\s?\d+", t):
                return False
        if M.has(t, "instruction", "manual", "manuals", "booklet", "booklets", "sticker", "stickers", "sheet", "sheets", "parts", "spare", "replacement", "bag", "bags", "missing", "without", "incomplete", "for lego", "display stand", "display base", "display mount", "wall mount", "wall bracket", "mounting bracket", "display plinth", "acrylic", "light", "lights", "lighting", "led", "tag", "tags"):
            return False
        # Many whole sets are named "... Minifigure" (40875 Up-Scaled Mrs. Claus Minifigure) or
        # mention an included driver minifigure. Reject only listings that sell the figure itself.
        if M.has(t, "minifigure", "minifig", "minifigures", "minifigs") and not _whole_set_named_minifigure(title, ident):
            return False
        if _lego_component_listing(title, ident):
            return False
        terms = getattr(ident, "name_terms", [])
        if terms:
            normalized = M.norm(_join_hyphen_models(unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()))
            if sum(M.has(normalized, word) for word in terms) < min(2, len(terms)):
                return False
    return M.check(title, "", ident) == ""


_LEGO_COMPONENT = re.compile(
    r"\bmini ?figures?\b(?!\s*(?:building|construction)\s+(?:toy|set|playset))"   # "Mini figures Only", "Mini Figure Super Battle Droid"
    r"|\b(?:figure|figures|fig)\s+only\b|\bonly\b.*\bno figures\b|\bno figures\b"
    r"|\bno box\b|\bmini wig\b|\bwig\b|\bvisors?\b|\brangefinders?\b|\bprinted tile\b"
    r"|\bmini clothing\b|\bminifig(?:ure)? (?:clothing|accessories|accessory|parts?)\b|\blego genuine \d{6,7}\b"
    r"|\bsw\d{3,4}[a-z]?\b"                                                     # minifigure catalogue codes (SW1321)
    r"|\b\d+x\d+\s+(?:printed\s+)?(?:tile|plate|brick)\b",
    re.I)


def _lego_component_listing(title, ident):
    """Minifigure-, part- or incomplete-set listings that carry the set number but are not the set."""
    text = str(title or '')
    if not _LEGO_COMPONENT.search(text):
        return False
    # Sets whose own name is a minifigure (BrickHeadz/Up-Scaled figures) stay accepted.
    own = ' '.join(getattr(ident, 'name_terms', []) or []).lower()
    if re.search(r"mini ?fig", own) and not re.search(r"\bonly\b|\bno box\b", text, re.I):
        return False
    # "Inc Mini Figure" / "& 3 Mini Figure" describes set contents, not a figure-only listing.
    if re.search(r"(?:\b(?:inc|incl|includes?|with)\b|&|\+)\s*(?:\d+\s+)?mini ?figures?\b", text, re.I) and \
            not re.search(r"\bonly\b|\bno box\b|\bno figures\b", text, re.I):
        return False
    return True


def money(value):
    if not isinstance(value, dict) or value.get("currency") != "GBP": return None
    try:
        n = float(value["value"])
        return n if math.isfinite(n) and n >= 0 else None
    except (KeyError, TypeError, ValueError): return None


def summary(payload, ident, when):
    rejected, seen, offers = Counter(), set(), []
    for item in payload.get("itemSummaries", [])[:50]:
        key = item.get("itemId")
        if not key or key in seen:
            rejected["duplicate_or_missing_id"] += 1; continue
        seen.add(key)
        if str(item.get("conditionId")) != "1000" or not matches(item.get("title", ""), ident):
            rejected["identity_or_condition"] += 1; continue
        if item.get("lotSize") not in (None, 1, "1") or item.get("itemGroupHref") or item.get("itemGroupType"):
            rejected["multi_variant_listing"] += 1; continue
        if item.get("itemLocation", {}).get("country") != "GB":
            rejected["location_unknown_or_non_gb"] += 1; continue
        end = item.get("itemEndDate")
        if end:
            try:
                if dt.datetime.fromisoformat(end.replace("Z", "+00:00")) <= when:
                    rejected["ended"] += 1; continue
            except (ValueError, TypeError):
                rejected["invalid_end_date"] += 1; continue
        price = money(item.get("price"))
        shipping = [money(s.get("shippingCost")) for s in item.get("shippingOptions", []) if s.get("shippingCostType") == "FIXED"]
        shipping = [v for v in shipping if v is not None]
        if price is None or price <= 0 or not shipping:
            rejected["price_currency_or_shipping_unknown"] += 1; continue
        url = urlsplit(item.get("itemWebUrl", ""))
        if url.scheme != "https" or url.username or url.password or url.hostname not in ("www.ebay.co.uk", "www.ebay.com") or not url.path.startswith("/itm/"):
            rejected["source_url_unknown"] += 1; continue
        from .images import safe
        image = safe((item.get("image") or {}).get("imageUrl"))
        seller = (item.get("seller") or {}).get("username")
        marketing = item.get("marketingPrice") or {}
        original = money(marketing.get("originalPrice"))
        try: percentage = float(marketing.get("discountPercentage") or 0)
        except (ValueError, TypeError): percentage = 0
        discounted = (original is not None and original > price) or percentage > 0 or (money(marketing.get("discountAmount")) or 0) > 0
        offers.append({"item_id": str(key), "seller": str(seller)[:100] if seller else None,
            "image":image,"country": "GB", "currency": "GBP", "condition_id": "1000", "discount_status": "advertised_discount" if discounted else "unknown",
            "advertised_original_total": round(original + min(shipping), 2) if original is not None and original > price else None,
            "available_coupons": item.get("availableCoupons") is True,
            "buying_options":item.get("buyingOptions",[]),"end_at":end,"promotion_id": None, "url": urlunsplit((url.scheme, url.netloc, url.path, "", "")), "title": item.get("title", "")[:200],
            "declared_condition": "new", "item_price": price, "shipping": min(shipping), "listed_total": round(price + min(shipping), 2)})
    xs = sorted(o["listed_total"] for o in offers)
    q = lambda p: round(ebay._pct(xs, p), 2) if xs else None
    spread = bool(xs and xs[-1] > xs[0] * 1.5)
    return {"kind": "active_ask", "query": ident.match, "category": ident.category, "name_terms": getattr(ident, "name_terms", []),
        "identity":ident.identity,"observed_at": when.isoformat(timespec="seconds"), "date": when.date().isoformat(), "sample_count": len(xs),
        "listed_total_low": xs[0] if xs else None, "listed_total_p25": q(.25),
        "listed_total_median": q(.5), "listed_total_p75": q(.75), "listed_total_high": xs[-1] if xs else None,
        "status": "no_exact_shipped_samples" if not xs else "small_sample" if len(xs) < 3 else "wide_spread" if spread else "indicative_only",
        "warnings": ["Active asking totals, NOT sold prices or a resale prediction. Buyer-only fees may be additional.",
                     "Title-derived identity with product-name filters, not independently reviewed. No demand, velocity or cash floor inferred."] + (["Wide spread: variants/outliers may remain; no values silently discarded."] if spread else []),
        "offers": sorted(offers, key=lambda x: x["listed_total"])[:50], "rejected": dict(rejected)}


def revalidate(snapshot, ident, when):
    """Reclassify retained real observations after matcher repairs, without refreshing their clock."""
    if snapshot.get("kind") != "active_ask" or not snapshot.get("offers"): return snapshot
    good = [o for o in snapshot["offers"] if matches(o.get("title", ""), ident)]
    removed = [o for o in snapshot["offers"] if not matches(o.get("title", ""), ident)]
    if not removed: return snapshot
    xs = sorted(o["listed_total"] for o in good)
    q = lambda p: round(ebay._pct(xs, p), 2) if xs else None
    spread = bool(xs and xs[-1] > xs[0]*1.5)
    rejected = dict(snapshot.get("rejected", {}))
    rejected["accessory_reclassified"] = rejected.get("accessory_reclassified", 0)+len(removed)
    return {**snapshot, "offers":good, "sample_count":len(good), "rejected":rejected,
        "excluded_after_review":(snapshot.get("excluded_after_review", [])+removed)[:50],
        "reclassified_at":when.isoformat(timespec="seconds"),
        "listed_total_low":xs[0] if xs else None,"listed_total_p25":q(.25),"listed_total_median":q(.5),
        "listed_total_p75":q(.75),"listed_total_high":xs[-1] if xs else None,
        "status":"no_exact_shipped_samples" if not xs else "small_sample" if len(xs)<3 else "wide_spread" if spread else "indicative_only"}


def _fresh_snapshot(snapshot, when):
    try:
        hours = (when - dt.datetime.fromisoformat(snapshot["observed_at"])).total_seconds() / 3600
    except (KeyError, TypeError, ValueError):
        return False
    return snapshot.get("kind") == "active_ask" and 0 <= hours < TTL_HOURS


def freshest_same_query(cache, key, ident, when, max_hours=None):
    """Reuse a fresh snapshot of the same LEGO set stored under another name-term fingerprint.

    The Browse query is "LEGO <set number>" for every fingerprint, so the observations are the
    same search. Offers are re-filtered with this identity's matcher by ``revalidate``.
    """
    prefix = "browse-asks-v5:" + ident.category + ":" + ident.match.lower() + ":"
    best = None
    for other, snap in cache.items():
        if other == key or not other.startswith(prefix) or not isinstance(snap, dict):
            continue
        if max_hours is None:
            if not _fresh_snapshot(snap, when) or not snap.get("offers"):
                continue
        else:
            try:
                hours = (when - dt.datetime.fromisoformat(snap["observed_at"])).total_seconds() / 3600
            except (KeyError, TypeError, ValueError):
                continue
            if snap.get("kind") != "active_ask" or not 0 <= hours < max_hours or not snap.get("offers"):
                continue
        if best is None or snap["observed_at"] > best["observed_at"]:
            best = snap
    return best


REFRESH_AFTER_HOURS = 4.0   # [H] proactive refresh so supported estimates do not lapse at 6h


def enrich(candidates, raws, state, when=None, budget=CALL_BUDGET, lane="asking", refresh_after_hours=None):
    """Rotate absent/oldest research keys, reuse six-hour snapshots, never alter grades.

    Watchlist products go first. With ``refresh_after_hours`` a still-fresh snapshot older than
    that is re-queried while budget remains (it stays usable when budget runs out)."""
    when = when or dt.datetime.now(dt.timezone.utc)
    cache = state["ask_cache"]
    health = {"purpose": "indicative current asks only; not sold valuation", "queries": 0, "cached": 0,
              "query_budget":budget,"queries_by_category":{},"candidates_with_samples": 0, "status": "ready" if ebay.available() else "unavailable_no_keys", "errors": []}
    by_url = {r["url"]: r for r in raws}
    pending = {}
    for c in candidates:
        ident = identity(by_url.get(c["url"], {}))
        if ident:
            c["ask_status"] = "awaiting_query_budget" if ebay.available() else "unavailable_no_keys"
            k = cache_key(ident)
            pending.setdefault(k, (ident, []))[1].append(c)
        else: c["ask_status"] = "exact_identity_not_supported"
    def age(entry):
        try: return (when-dt.datetime.fromisoformat(entry["observed_at"])).total_seconds()/3600
        except (KeyError, TypeError, ValueError): return float("inf")
    rotation=state.setdefault('research_rotation',{})
    ordered=research_budget.fair_order(pending.items(),lambda kv:kv[1][0].category,
        lambda kv:(-int(any(r.get('watchlist') for r in kv[1][1])),-int(any(by_url.get(r['url'],{}).get('source')!='ebay_browse' for r in kv[1][1])),-age(cache.get(kv[0],{})),-max(r.get('priority',0) for r in kv[1][1]),
                   min((r.get('item_price') for r in kv[1][1] if isinstance(r.get('item_price'),(int,float))),default=1e9),kv[0]),rotation.get(lane,0))
    for k, (ident, rows) in ordered:
        snapshot = cache.get(k, {})
        if not _fresh_snapshot(snapshot, when):
            sibling = freshest_same_query(cache, k, ident, when)
            if sibling is not None:
                snapshot = sibling
                health['sibling_cache_reuse'] = health.get('sibling_cache_reuse', 0) + 1
        if not _fresh_snapshot(snapshot, when):
            # No fresh snapshot anywhere: reuse the newest real same-query sibling within the
            # stale research window (research-only; publication still requires <6h).
            sibling = freshest_same_query(cache, k, ident, when, max_hours=asking_stale_hours())
            if sibling is not None and (not snapshot.get('offers') or sibling['observed_at'] > snapshot.get('observed_at', '')):
                snapshot = sibling
                health['sibling_stale_reuse'] = health.get('sibling_stale_reuse', 0) + 1
        checked = revalidate(snapshot, ident, when)
        if checked is not snapshot: cache[k] = checked; snapshot = checked
        hours = age(snapshot)
        fresh = snapshot.get("kind") == "active_ask" and 0 <= hours < TTL_HOURS
        # A newly acquired candidate cannot rely on a pre-existing competition snapshot:
        # refresh ALL sellers, not just the business-only acquisition response.
        acquisition_rows = [by_url.get(c['url'],{}) for c in rows]
        newer_acquisition = any(r.get('source') == 'ebay_browse' and r.get('source_observed_at','') > snapshot.get('observed_at','') for r in acquisition_rows)
        if newer_acquisition: fresh = False
        if (fresh and refresh_after_hours is not None and hours >= refresh_after_hours and ebay.available()
                and health["queries"] < budget and not cache.get("browse-blocked")):
            fresh = False   # proactive refresh; falls back to the cached snapshot if the call is refused
            health["proactive_refresh"] = health.get("proactive_refresh", 0) + 1
            proactive = snapshot
        else:
            proactive = None
        if fresh: health["cached"] += 1
        blocked = cache.get("browse-blocked")
        if not fresh and blocked:
            health["status"] = "paused_operator_review_required"
            for c in rows: c["ask_status"] = health["status"]
        elif not fresh and ebay.available() and health["queries"] < budget:
            # Failure cache prevents repeated query storms; permanent permission failures
            # stop ALL subsequent calls until an operator explicitly clears the marker.
            if snapshot.get("kind") == "ask_error" and 0 <= hours < .25: continue
            if not research_budget.reserve(state,when,lane):
                health['status']='daily_budget_exhausted'
                if proactive is None:continue
                snapshot,fresh=proactive,True
            else:
                proactive=None
            health['queries'] += 1
            health['queries_by_category'][ident.category]=health['queries_by_category'].get(ident.category,0)+1
            rotation[lane]=rotation.get(lane,0)+1
            try:
                snapshot = summary(ebay.active_items(ident.match), ident, when)
                cache[k] = snapshot
                fresh = True
            except Exception as exc:
                code = getattr(exc, "code", None)
                error = f"Active ask lookup failed: {type(exc).__name__}" + (f" HTTP {code}" if code else "")
                health["errors"].append(error)
                cache[k] = {"kind": "ask_error", "observed_at": when.isoformat(), "date": when.date().isoformat(), "error": error}
                if code in (401, 403, 429):
                    cache["browse-blocked"] = {"kind": "source_paused", "date": when.date().isoformat(), "status": code}
                    health["status"] = "paused_operator_review_required"
                if proactive is not None:   # keep the still-fresh observation after a failed refresh
                    cache[k] = snapshot = proactive; fresh = True
        if fresh:
            from . import details
            details.record_enrich_group(lane, ident, [c.get("url") for c in rows])
            snapshot=details.inspect_snapshot(snapshot,ident,state,when)
            cache[k]=snapshot
            for c in rows:
                c["ask_context"] = {**details.for_acquisition(snapshot,by_url.get(c["url"],{}),ident,state,when),"query_aliases":sorted({by_url[r["url"]]["title"] for r in rows})}
                c["ask_status"] = snapshot["status"]
                if snapshot["sample_count"]: health["candidates_with_samples"] += 1
        elif (snapshot.get("kind") == "active_ask" and snapshot.get("offers")
              and TTL_HOURS <= hours < asking_stale_hours() and not newer_acquisition):
            # Real but older observations: research-only model (publication denies stale estimates).
            for c in rows:
                if not c.get("ask_context"):
                    c["ask_context"] = {**snapshot, "query_aliases": sorted({by_url[r["url"]]["title"] for r in rows if r["url"] in by_url}),
                                        "stale_research_only": True}
                    c["ask_status"] = "stale_research_" + str(snapshot.get("status"))
                    health["stale_research_attached"] = health.get("stale_research_attached", 0) + 1
    if health["errors"] and health["status"] == "ready": health["status"] = "partial_failure"
    return health


def asking_stale_hours():
    from . import asking
    return asking.STALE_RESEARCH_HOURS

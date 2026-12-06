"""Title-derived research identities for categories the reviewed whitelists did not cover.

These identities widen eBay Browse ACTIVE-ask research (NEW, UK, Buy It Now, GBP) to
trainers, tech, tools and fragrance offers whose titles name one exact product.
They are research filters, not reviewed product facts and never sold evidence.

Design rules
- One brand and one product/model per title. Multi-product, gift-set, bundle, sale
  roundup, kids', used/refurbished/open-box and accessory listings get no identity.
- Missing attributes are not guessed. When a colour/size is not stated once, the
  identity is colour/size agnostic and says so in ``variant['scope']``.
- Comp matching re-parses the comp title with the same parser and compares the
  structured variant, so a comp must state the same product.
"""
import re
import unicodedata
from types import SimpleNamespace
from . import matching as M

COVERAGE_CATEGORIES = ('trainers', 'sportswear', 'tech', 'tools', 'fragrance')


def C_norm(title):
    return norm(title)


def norm(title):
    return M.norm(unicodedata.normalize('NFKD', title or '').encode('ascii', 'ignore').decode())


COVERAGE_MARK = 'coverage-v1'


def _make(cat, query, variant):
    # The marker lives in ``identity`` so persisted watchlist snapshots rebuild the same
    # coverage identity (and cache key) through watchlist.ident.
    # Persist the structured variant next to the marker so a snapshot rebuilt through
    # watchlist.ident keeps the same variant (detail checks and comp matching compare variants).
    return SimpleNamespace(category=cat, match=query,
                           identity={'condition': 'new', 'coverage': COVERAGE_MARK, 'coverage_variant': dict(variant)},
                           name_terms=[], variant=variant, coverage=True)


def _brand(t, brands):
    found = []
    for canon, aliases in brands:
        if any(M.has(t, norm(a).strip()) for a in aliases):
            found.append(canon)
    return list(dict.fromkeys(found))


# ---------------------------------------------------------------- fragrance
FRAGRANCE_BRANDS = [
    ('yves saint laurent', ['yves saint laurent', 'ysl']), ('dolce gabbana', ['dolce gabbana', 'd&g']),
    ('hugo boss', ['hugo boss', 'boss']), ('calvin klein', ['calvin klein']), ('giorgio armani', ['emporio armani', 'giorgio armani', 'armani']),
    ('paco rabanne', ['paco rabanne', 'rabanne']), ('narciso rodriguez', ['narciso rodriguez']), ('carolina herrera', ['carolina herrera']),
    ('jean paul gaultier', ['jean paul gaultier']), ('issey miyake', ['issey miyake']), ('ariana grande', ['ariana grande']),
    ('ralph lauren', ['ralph lauren']), ('viktor rolf', ['viktor rolf']), ('montblanc', ['montblanc', 'mont blanc']),
    ('dior', ['dior']), ('chanel', ['chanel']), ('versace', ['versace']), ('joop', ['joop']), ('davidoff', ['davidoff']),
    ('gucci', ['gucci']), ('ghost', ['ghost']), ('ted baker', ['ted baker']), ('michael kors', ['michael kors']),
    ('lacoste', ['lacoste']), ('azzaro', ['azzaro']), ('mugler', ['mugler', 'thierry mugler']), ('givenchy', ['givenchy']),
    ('burberry', ['burberry']), ('jimmy choo', ['jimmy choo']), ('diesel', ['diesel']), ('hermes', ['hermes']),
    ('prada', ['prada']), ('valentino', ['valentino']), ('tom ford', ['tom ford']), ('armaf', ['armaf']), ('lattafa', ['lattafa']),
    ('elizabeth arden', ['elizabeth arden']), ('chloe', ['chloe']), ('lancome', ['lancome']), ('dkny', ['dkny']),
]
FRAGRANCE_BAD = ('gift set', 'giftset', 'coffret', 'set', 'sets', 'refill', 'refills', 'body spray', 'body mist', 'hair',
                 'tester', 'testers', 'decant', 'sample', 'samples', 'miniature', 'mini', 'travel', 'bundle', 'multipack',
                 'replica', 'dupe', 'inspired', 'aftershave balm', 'after shave balm', 'shower', 'deodorant', 'lotion',
                 'used', 'unboxed', 'no box', 'damaged', 'empty', 'oil', 'attar',
                 'free gift', 'fragrance gift', 'with gift', 'gift included', 'plus gift', 'free pouch', 'free bag')


def fragrance_concentration(t):
    t = re.sub(r'\beau de parfum\b', 'edp', t)
    t = re.sub(r'\beau de toilette\b', 'edt', t)
    t = re.sub(r'\beau de cologne\b', 'edc', t)
    found = {k for k in ('edp', 'edt', 'edc', 'parfum', 'extrait') if M.has(t, k)}
    if 'parfum' in found and found & {'edp', 'edt'}:
        found.discard('parfum')
    return found.pop() if len(found) == 1 else None


def fragrance(title):
    t = norm(title)
    if M.has(t, *FRAGRANCE_BAD):
        return None
    mls = set(re.findall(r'(?<!\d)(\d{1,3}(?:\.\d)?)\s*ml\b', t))
    if len(mls) != 1:
        return None
    # Multi-offer listings: several products/sizes separated by "/" or "|" with prices.
    # "Explorer EDP 100ml / Montblanc Legend EDP 100ml" lists two products. A price such as
    # "(£25.00 / £23.75 max S&S)" is one product with a subscriber price.
    segments = [seg for seg in re.split(r'\s[/|]\s|\s[/|]|[/|]\s', title) if seg.strip()]
    if len(segments) > 1:
        product_segments = [seg for seg in segments if not re.fullmatch(r'\s*\(?£\s?\d+(?:\.\d+)?\)?(?:\s*(?:max\s*)?(?:s&s|subscribe[^)]*))?\s*\)?\s*', seg, re.I)]
        if len(product_segments) > 1 and any(re.search(r'\b(?:edp|edt|parfum|eau de|ml)\b', C_norm(seg)) for seg in product_segments[1:]):
            return None
    ml = float(next(iter(mls)))
    if not 20 <= ml <= 250:
        return None
    conc = fragrance_concentration(t)
    if not conc:
        return None
    brands = _brand(t, FRAGRANCE_BRANDS)
    if len(brands) != 1:
        return None
    brand = brands[0]
    aliases = [norm(a).strip() for b, al in FRAGRANCE_BRANDS if b == brand for a in al]
    positions = [(m.start(), m.end()) for a in aliases for m in re.finditer(r'\b' + re.escape(a) + r'\b', t)]
    start = min(positions)[0]
    rest = t[min(positions)[1]:]
    prefix = t[:start]
    # Drop a repeated brand word ("Hugo Boss BOSS Bottled").
    for a in sorted(aliases, key=len, reverse=True):
        rest = re.sub(r'^\s*' + re.escape(a) + r'\b', ' ', rest)
    rest = re.split(r'\b(?:eau|edp|edt|edc|parfum|extrait|\d+(?:\.\d)?\s*ml|w ?code|spray|perfume|fragrance|aftershave|after shave)\b', rest, maxsplit=1)[0]
    rest = re.sub(r'\b(?:for him|for her|for men|for women|pour homme|pour femme|mens|men|womens|women)\b', ' ', rest)
    name = ' '.join(rest.split())
    if not name:
        # "CKIN2U Calvin Klein 100ml EDT": the product name precedes the brand.
        pre = re.split(r'\b(?:eau|edp|edt|edc|parfum|extrait|\d+(?:\.\d)?\s*ml|spray|perfume|fragrance)\b', prefix, maxsplit=1)[0]
        pre = re.sub(r'\b(?:for him|for her|for men|for women|pour homme|pour femme|mens|men|womens|women)\b', ' ', pre)
        name = ' '.join(w for w in pre.split() if w not in FRAGRANCE_PREFIX_NOISE)
    # Numbers that are part of a product name ("1 Million") are fine; a bare size-like number is not.
    if not name or len(name.split()) > 6 or not re.search(r'[a-z]', name):
        return None
    ml_txt = f'{ml:g}'
    query = f'{brand} {name} {conc.upper()} {ml_txt}ml'
    return _make('fragrance', query, {'brand': brand, 'name': name, 'concentration': conc, 'ml': ml_txt,
                                      'audience': fragrance_audience(t), 'scope': 'single bottle'})


FRAGRANCE_PREFIX_NOISE = set('''new brand sealed genuine original authentic sale deal cheap free delivery postage p
    rrp uk bnib nib boxed uk seller fast dispatch stock clearance reduced offer best price'''.split())


def fragrance_audience(t):
    """him / her / not stated, from explicit wording anywhere in the title."""
    him = bool(re.search(r'\b(?:for him|for men|pour homme|mens|men|homme)\b', t))
    her = bool(re.search(r'\b(?:for her|for women|pour femme|womens|women|femme)\b', t))
    if him and not her:
        return 'him'
    if her and not him:
        return 'her'
    return 'not stated'


# ---------------------------------------------------------------- trainers
TRAINER_BRANDS = [
    ('nike', ['nike']), ('jordan', ['jordan', 'air jordan']), ('adidas', ['adidas']), ('puma', ['puma']),
    ('new balance', ['new balance']), ('asics', ['asics']), ('reebok', ['reebok']), ('converse', ['converse']),
    ('on', ['on running', 'on']), ('hoka', ['hoka']), ('skechers', ['skechers']), ('saucony', ['saucony']),
    ('brooks', ['brooks']), ('under armour', ['under armour']), ('vans', ['vans']), ('salomon', ['salomon']), ('mizuno', ['mizuno']),
]
SHOE_WORDS = ('trainers', 'trainer', 'shoes', 'shoe', 'sneaker', 'sneakers', 'running')
NON_SHOE = ('socks', 'sock', 'jacket', 'shirt', 't shirt', 'tee', 'hoodie', 'hoody', 'shorts', 'joggers', 'cap', 'backpack',
            'football', 'ball', 'jersey', 'leggings', 'tracksuit', 'gift card', 'bonus', 'opt ins', 'sale', 'puffer',
            'jogger', 'gilet', 'sweatshirt', 'leggings')
TRAINER_BAD = ('used', 'refurbished', 'defects', 'defect', 'damaged', 'custom', 'replica', 'kids', 'kid', 'junior',
               'infant', 'infants', 'toddler', 'toddlers', 'nursery', 'gs', 'grade school', 'boys', 'boy', 'girls', 'girl',
               'child', 'children', 'football boots', 'fg', 'sg', 'sg pro', 'spikes', 'golf', 'sliders', 'sandals', 'flip flops')
TRAINER_STOP = set('''ss27 ss26 ss25 aw25 aw26 fw25 fw26 mens men womens women unisex ladies trainers trainer shoes shoe sneaker sneakers running road with code
    w code free delivery cc c click collect sold by shipped new sizes size uk in only colour colours colors various
    more options the and for of a using further off gift cards nectar points days deals day available to most all
    originals sportswear neutral memory rubber trimmed mesh hiking'''.split())
TRAINER_COLOURS = set('''black white grey gray navy blue red green pink sail muslin brown olive cream beige silver gold
    orange purple yellow gum volt crimson iron lavender fuchsia dream metallic charcoal midnight sol ice two core
    night indigo cloud true charred denim'''.split())
MODEL_MARKERS = ('air max', 'dn8', 'air force', 'pegasus', 'vomero', 'revolution', 'downshifter', 'dunk', 'cortez', 'galaxy',
                 'duramo', 'campus', 'hoops', 'samba', 'gazelle', 'cloudflow', 'gel', 'fresh foam', 'chuck', 'suede',
                 '574', '530', '9060', 'superstar', 'stan smith', 'ultraboost', 'adizero', 'boston', 'clifton', 'bondi')


def _trainer_norm(title):
    title = re.sub(r'(?<=\d)\.(?=\d)', 'DOT', title or '')
    return norm(title).replace('dot', '.')


def _join_letter_digit(model):
    """'sl 72' and 'sl72' are the same model; 'pegasus 41' -> 'pegasus41' consistently."""
    return re.sub(r'\b([a-z]+)\s+(\d)', r'\1\2', model)


def trainer(title):
    t = _trainer_norm(title)
    brands = _brand(t, TRAINER_BRANDS)
    if 'jordan' in brands and 'nike' in brands:
        brands.remove('nike')
    if len(brands) != 1:
        return None
    if not M.has(t, *SHOE_WORDS) and not any(M.has(t, m) for m in MODEL_MARKERS):
        return None
    if M.has(t, 'comme des garcons', 'cdg') or re.search(r'\bdragon ball\b', t):
        return None  # collaboration colourways price differently from the base model
    if M.has(t, *NON_SHOE) or M.has(t, *TRAINER_BAD) or M.has(t, *M.KIDS):
        return None
    # Multi-model listings ("Nike Pegasus ... / Nike Vomero Plus") cannot be priced as one shoe.
    markers = [m for m in MODEL_MARKERS if M.has(t, m)]
    if re.search(r'\s/\s|\|', title) and len(markers) > 1:
        return None
    brand = brands[0]
    aliases = [norm(a).strip() for b, al in TRAINER_BRANDS if b == brand for a in al]
    # Longest brand alias first: "On Running Womens Cloudcore" must not start the model at "running".
    spans = [(m.start(), m.end()) for a in sorted(aliases, key=len, reverse=True) for m in re.finditer(r'\b' + re.escape(a) + r'\b', t)]
    if not spans:
        return None
    first_start = min(a for a, _ in spans)
    rest = t[max(b for a, b in spans if a == first_start):]
    rest = re.split(r'\(|\bw code\b|\bfree\b|\bsold by\b|\bsizes?\b|\buk\b|\bin \d|\bin [a-z]+ colours?\b', rest, maxsplit=1)[0]
    rest = re.split(r'\s[-–]\s', rest, maxsplit=1)[0]
    rest = re.split(r'\b(?:trainers?|shoes?|sneakers?|running)\b', rest, maxsplit=1)[0]
    toks = []
    for w in rest.split():
        if w in TRAINER_STOP or w in TRAINER_COLOURS or w == brand:
            continue
        if re.fullmatch(r'[a-z]{2}\d{4}', w):
            continue
        toks.append(w)
    # "Converse Hi" or a bare number is not a model; require a name word plus more, or a model number.
    if not toks or len(toks) > 6 or (len(toks) == 1 and not re.search(r'\d', toks[0]) and len(toks[0]) < 5):
        return None
    if len(toks) == 1 and toks[0] in ('hi', 'low', 'mid', 'classic', 'court'):
        return None
    model = _join_letter_digit(' '.join(toks))
    genders = [g for g, terms in (('women', ('women', 'womens', 'woman', 'ladies')), ('men', ('men', 'mens')),
                                  ('unisex', ('unisex',))) if M.has(t, *terms)]
    gender = genders[0] if len(genders) == 1 else None
    codes = {c.upper() for c in re.findall(r'\b[A-Z]{2}\d{4}-\d{3}\b', title)}
    variant = {'brand': brand, 'model': model, 'department': gender or 'not stated',
               'scope': 'size-agnostic model family; colourway not pinned unless style code present'}
    if len(codes) == 1:
        variant['style_code'] = next(iter(codes))
    query = f'{brand} {model}' + (f' {gender}' if gender in ('women', 'men') else '')
    return _make('trainers', query, variant)


# ---------------------------------------------------------------- tech
TECH_MODELS = [
    ('shokz', ['shokz'], r'\bopenrun pro 2\b', 'openrun pro 2'),
    ('shokz', ['shokz'], r'\bopenrun pro\b(?! 2)', 'openrun pro'),
    ('shokz', ['shokz'], r'\bopenrun\b(?! pro)', 'openrun'),
    ('shokz', ['shokz'], r'\bopenswim pro\b', 'openswim pro'),
    ('shokz', ['shokz'], r'\bopenfit 2\b', 'openfit 2'),
    ('soundcore', ['soundcore'], r'\br50i\b(?! nc)', 'r50i'),
    ('soundcore', ['soundcore'], r'\bp40i\b', 'p40i'),
    ('soundcore', ['soundcore'], r'\bspace q45\b', 'space q45'),
    ('soundcore', ['soundcore'], r'\bliberty 4 nc\b', 'liberty 4 nc'),
    ('jlab', ['jlab'], r'\bjbuds anc 3\b', 'jbuds anc 3'),
    ('sennheiser', ['sennheiser'], r'\bhd 560s\b', 'hd 560s'),
    ('sennheiser', ['sennheiser'], r'\bhd 600\b', 'hd 600'),
    ('sennheiser', ['sennheiser'], r'\bhd 650\b', 'hd 650'),
    ('sennheiser', ['sennheiser'], r'\baccentum plus\b', 'accentum plus'),
    ('sennheiser', ['sennheiser'], r'\baccentum\b(?! plus)', 'accentum'),
    ('sennheiser', ['sennheiser'], r'\bmomentum 4\b', 'momentum 4'),
    ('beats', ['beats'], r'\bsolo 4\b', 'solo 4'),
    ('beats', ['beats'], r'\bsolo buds\b', 'solo buds'),
    ('beats', ['beats'], r'\bstudio pro\b', 'studio pro'),
    ('beats', ['beats'], r'\bpowerbeats fit\b', 'powerbeats fit'),
    ('beats', ['beats'], r'\bpowerbeats pro 2\b', 'powerbeats pro 2'),
    ('marshall', ['marshall'], r'\bmajor v\b', 'major v'),
    ('marshall', ['marshall'], r'\bminor iv\b', 'minor iv'),
    ('sony', ['sony'], r'\bwf 1000xm5\b', 'wf-1000xm5'),
    ('sony', ['sony'], r'\bwh 1000xm6\b', 'wh-1000xm6'),
    ('samsung', ['samsung'], r'\bgalaxy buds ?4 pro\b', 'galaxy buds4 pro'),
    ('samsung', ['samsung'], r'\bgalaxy buds ?4\b(?! pro)', 'galaxy buds4'),
    ('samsung', ['samsung'], r'\bgalaxy buds ?3 pro\b', 'galaxy buds3 pro'),
    ('google', ['google'], r'\bpixel buds pro 2\b', 'pixel buds pro 2'),
    ('apple', ['apple'], r'\bairpods pro 3\b', 'airpods pro 3'),
    ('apple', ['apple'], r'\bairpods pro 2\b', 'airpods pro 2'),
    ('apple', ['apple'], r'\bairpods 4\b', 'airpods 4'),
    ('apple', ['apple'], r'\bairpods 5\b(?! pro)', 'airpods 5'),
    ('honor', ['honor'], r'\bearbuds 4\b', 'earbuds 4'),
    ('huawei', ['huawei'], r'\bfreebuds se 4\b', 'freebuds se 4'),
    # Retailer titles often omit the JLab brand ("JBuds Mini ANC ..."); JBuds is JLab's own line.
    ('jlab', ['jlab', 'jbuds'], r'\bjbuds mini anc\b', 'jbuds mini anc'),
    # MON-5: exact single-model lines seen in live HUKD feeds (generation pinned where it changes the price).
    ('bose', ['bose'], r'\bquietcomfort ultra earbuds\b.*\b(?:2nd gen|gen 2)\b', 'quietcomfort ultra earbuds 2nd gen'),
    ('bose', ['bose'], r'\bquietcomfort ultra headphones\b.*\b(?:2nd gen|gen 2)\b', 'quietcomfort ultra headphones 2nd gen'),
    ('bose', ['bose'], r'\bsoundlink flex\b.*\b(?:2nd gen|gen 2)\b', 'soundlink flex 2nd gen'),
    ('bose', ['bose'], r'\bultra open (?:bluetooth )?earbuds\b', 'ultra open earbuds'),
    ('bose', ['bose'], r'\bsoundlink max\b', 'soundlink max'),
    ('bose', ['bose'], r'\bsoundlink plus\b', 'soundlink plus'),
    ('jbl', ['jbl'], r'\btour pro 3\b', 'tour pro 3'),
    ('samsung', ['samsung'], r'\bgalaxy buds ?fe\b(?! ?2)', 'galaxy buds fe'),
    ('bowers wilkins', ['bowers wilkins'], r'\bpi6\b', 'pi6'),
    ('bowers wilkins', ['bowers wilkins'], r'\bpx8 s2\b', 'px8 s2'),
    ('bowers wilkins', ['bowers wilkins'], r'\bpx8\b(?! s2)(?!.*\b007\b)', 'px8'),
    ('dyson', ['dyson'], r'\bontrac\b', 'ontrac'),
    ('fitbit', ['fitbit'], r'\bcharge 6\b', 'charge 6'),
    ('garmin', ['garmin'], r'\bvivoactive 5\b', 'vivoactive 5'),
    ('garmin', ['garmin'], r'\bvenu 3\b', 'venu 3'),
    ('sony', ['sony'], r'\bult field 1\b', 'ult field 1'),
]
TECH_BAD = ('used', 'refurbished', 'refurb', 'renewed', 'open box', 'as new', 'opened', 'never used', 'ex display', 'damaged',
            'case only', 'charging case', 'replacement', 'compatible', 'grade', 'spares', 'parts', 'for parts', 'ear pads', 'earpads',
            'skin', 'skins', 'silicone case', 'protective case', 'holder', 'stand')
# Variant / quantity conflicts per tech model. Soundcore R50i (A3949, no ANC) and R50i NC
# (A3959, = P30i, adaptive ANC) are different products; some NC listings drop the "NC" suffix
# but keep the A3959 code or say "Noise Cancelling". "Non Noise Cancelling" is the plain R50i.
TECH_VARIANT_CONFLICT = {
    'r50i': re.compile(r'\ba3959\w*\b|(?<!non )(?<!non-)\bnoise[- ]?cancell?(?:ing|ation)\b|\banc\b', re.I),
}
# Multi-unit / trade listings are not one retail unit.
TECH_MULTI_UNIT = re.compile(r'\((?:double|twin|pair of 2)\)|\b(?:double|twin) pack\b|\b2\s*x\b|\bx\s*2\b|\bb2b\b|\bwholesale\b|\bbulk\b|\blot of\b', re.I)


TECH_ACCESSORY = re.compile(
    r'\b(?:case|cover|skin|stand|holder|strap|charger|cable|tips|ear ?caps?|ear ?tips?|ear ?hooks?|battery|batteries|'
    r'carrying case|storage bag|pouch|head[- ]?band|ear ?pads?|ear ?cushions?|charging lead|adapter)\s+(?:\w+\s+){0,3}?for\b'
    r'|\bfor\s+(?:apple|sony|samsung|bose|beats|shokz|marshall|sennheiser|jlab|huawei|honor)\b'
    r'|^\s*(?:battery|batteries|charger|charging cable|cable|case|cover|ear ?caps?|replacement)\b'
    r'|\bbattery for\b|\b(?:usb[- ]?c )?(?:charger|charging) (?:cable|lead)\b'
    r'|\bhead[- ]?band\b(?!\s*(?:phones?|set))|\bconnector\b|\breplacement\b', re.I)


def tech(title):
    t = norm(title)
    # "AirPods 5 with Wireless Charging Case" describes the included case, not a case-only listing.
    bad_text = re.sub(r'\bwith (?:a |the )?(?:wireless |magsafe )?charging case\b', ' ', t)
    if M.has(bad_text, *TECH_BAD) or TECH_ACCESSORY.search(t):
        return None
    found = []
    for brand, aliases, rx, model in TECH_MODELS:
        if any(M.has(t, a) for a in aliases) and re.search(rx, t):
            found.append((brand, model))
    found = list(dict.fromkeys(found))
    if len(found) != 1:
        return None
    brand, model = found[0]
    pack = re.search(r'\b(\d)\s*(?:pack|pk)\b', t)
    if pack and int(pack.group(1)) > 1:
        return None
    if TECH_MULTI_UNIT.search(title or ''):
        return None
    conflict = TECH_VARIANT_CONFLICT.get(model)
    if conflict and conflict.search(title or ''):
        return None
    # Size variants that price differently: Shokz OpenRun Pro 2 vs OpenRun Pro 2 Mini.
    # A model whose own name contains Mini (JLab JBuds Mini ANC) is not a Mini size variant.
    size_variant = 'mini' if M.has(t, 'mini') and 'mini' not in model.split() else 'standard'
    query = f'{brand} {model}' + (' mini' if size_variant == 'mini' else '')
    return _make('tech', query, {'brand': brand, 'model': model, 'size_variant': size_variant,
                                 'scope': 'exact model; colour agnostic; size variant pinned'})


# ---------------------------------------------------------------- tools
TOOL_BRANDS = [('dewalt', ['dewalt']), ('makita', ['makita']), ('milwaukee', ['milwaukee']), ('bosch', ['bosch']),
               ('ryobi', ['ryobi']), ('hikoki', ['hikoki'])]
TOOL_CODE = {
    # Kit suffixes such as P2/D2/T2 (DCD796P2) are part of the code; split later into base + kit.
    'dewalt': r'\b(?:dc[a-z]\d{3,4}(?:[a-z]\d|[a-z]{1,2})?|dw[a-z]?\d{3,4}[a-z]{0,2}|dws\d{6})\b',
    'makita': r'\b(?:[a-z]{2,4}\d{3,4}[a-z]{0,2}|bl\d{4}[a-z]?)\b',
    'milwaukee': r'\bm\d{2}[a-z]{2,4}-?\d{0,4}[a-z]{0,2}\b',
    'bosch': r'\b(?:g[a-z]{2}\s?\d{1,2}-?\d{0,3}[a-z]{0,2})\b',
    'ryobi': r'\b(?:r[a-z]{2,3}\d{2,4}[a-z]{0,2}|r18[a-z]{1,4}\d{0,2})\b',   # R18JS-0, R18PD3
    'hikoki': r'\b(?:[a-z]{2}\d{2,3}[a-z]{0,3})\b',
}
BATTERY_CODE = re.compile(r'^(?:dcb\d{3}[a-z]?|bl\d{4}[a-z]?)$')
TOOL_BAD = ('used', 'refurbished', 'refurb', 'renewed', 'open box', 'damaged', 'spares', 'for parts', 'compatible',
            'boots', 'boot', 'bit set', 'bits', 'accessory set', 'housing', 'housing only', 'case', 'bag', 'bit holder',
            'charger only')


def _canon_code(code):
    # BL1850 and BL1850B are the same 5.0Ah battery family in UK listings; keep the base code.
    m = re.fullmatch(r'(bl\d{4})[a-z]', code)
    return m.group(1) if m else code


def tools(title):
    t = norm(title)
    brands = _brand(t, TOOL_BRANDS)
    if len(brands) != 1:
        return None
    if M.has(t, *TOOL_BAD) or M.has(t, *M.CONDITION):
        return None
    brand = brands[0]
    volts = {int(v) for v in re.findall(r'(?<!\d)(\d{1,2})\s*v\b', t)}
    if volts and volts != {18}:
        return None
    codes = [_canon_code(c) for c in re.findall(TOOL_CODE[brand], t) if re.search(r'\d', c) and not re.fullmatch(r'\d+v', c)]
    codes = list(dict.fromkeys(codes))
    if len(codes) != 1:
        return None
    code = codes[0]
    kit_suffix = False
    m_kit = re.fullmatch(r'(d[a-z]{2}\d{3,4})([pdt]\d)', code)
    if brand == 'dewalt' and m_kit:
        code, kit_suffix = m_kit.group(1), True
    qty_m = re.match(r'\s*(\d+)\s*x\b', t)
    qty = int(qty_m.group(1)) if qty_m else 1
    if qty > 4:
        return None
    is_battery = bool(BATTERY_CODE.match(code))
    contents = 'battery' if is_battery else None
    if not is_battery:
        battery_text = re.sub(r'\b(?:no|without) batter(?:y|ies)\b|\bbatter(?:y|ies) (?:not included|sold separately)\b', ' ', t)
        if M.has(t, 'body only', 'bare', 'bare unit', 'tool only', 'naked', 'no battery', 'without battery'):
            contents = 'bare tool'
        elif kit_suffix or M.has(battery_text, 'battery', 'batteries', 'kit') or re.search(r'\d+(?:\.\d+)?\s*ah\b', battery_text):
            contents = 'kit with battery'
        else:
            contents = 'contents not stated'
    # M.norm strips decimal points ("4.0Ah" -> "40ah"); read Ah from the raw title instead.
    raw_ah = unicodedata.normalize('NFKD', title or '').encode('ascii', 'ignore').decode().lower()
    ah = {f'{float(v):g}' for v in re.findall(r'(?<![\d.])(\d+(?:\.\d+)?)\s*ah\b', raw_ah)}
    variant = {'brand': brand, 'code': code, 'contents': contents, 'quantity': qty}
    if len(ah) == 1:
        variant['ah'] = next(iter(ah))
    query = f'{brand} {code}' + ('' if contents in ('battery', 'contents not stated') else f' {contents}')
    if qty > 1:
        query = f'{qty} x ' + query
    return _make('tools', query, variant)


PARSERS = {'fragrance': fragrance, 'trainers': trainer, 'sportswear': trainer, 'tech': tech, 'tools': tools}


def identity(raw):
    cat = raw.get('category')
    parser = PARSERS.get(cat)
    if not parser:
        return None
    title = raw.get('title', '')
    if M.has(norm(title), *M.PREORDER):
        return None
    ident = parser(title)
    if ident and cat == 'sportswear':
        ident.category = 'sportswear'
    return ident


def matches(title, ident):
    """Comp title must re-parse to the same structured product."""
    got = PARSERS.get('trainers' if ident.category == 'sportswear' else ident.category)(title)
    if not got:
        return False
    want = dict(ident.variant)
    have = dict(got.variant)
    if ident.category in ('trainers', 'sportswear'):
        # Gender: a comp that states the other department is not the same product.
        wd, hd = want.get('department'), have.get('department')
        if wd in ('men', 'women') and hd in ('men', 'women') and wd != hd:
            return False
        if want.get('style_code') and have.get('style_code') and want['style_code'] != have['style_code']:
            return False
        return want.get('brand') == have.get('brand') and want.get('model') == have.get('model')
    if ident.category == 'fragrance':
        scope = want.pop('scope', None); have.pop('scope', None)
        wa, ha = want.pop('audience', 'not stated'), have.pop('audience', 'not stated')
        if wa != 'not stated' and ha != 'not stated' and wa != ha:
            return False  # CKIN2U for Him vs for Her are different fragrances
        return want == have
    return want == have

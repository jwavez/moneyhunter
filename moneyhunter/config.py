"""Settings. [S] = sourced (see README), [H] = house rule to tune."""
from dataclasses import dataclass

# ---- Tiers by bankroll [H] ----
@dataclass(frozen=True)
class Tier:
    name: str
    min_bankroll: float
    max_pct: float      # max cost per item as % of bankroll
    min_net: float      # min expected net profit, GBP
    min_roi: float      # min expected ROI %
    max_dts: int        # max days-to-sell
    max_items: int
    reinvest: int
    reserve_pct: float

TIERS = [
    Tier("T1 Scout", 0, 30, 8, 40, 10, 8, 100, 10),
    Tier("T2 Hustler", 500, 25, 12, 35, 14, 15, 100, 10),
    Tier("T3 Trader", 1000, 20, 15, 30, 14, 25, 90, 15),
    Tier("T4 Operator", 2500, 15, 20, 25, 21, 40, 80, 15),
    Tier("T5 Merchant", 5000, 12, 30, 25, 21, 60, 75, 20),
    Tier("T6 Tycoon", 10000, 10, 50, 20, 30, 100, 70, 20),
]

def tier_for(bankroll: float) -> Tier:
    t = TIERS[0]
    for x in TIERS:
        if bankroll >= x.min_bankroll:
            t = x
    return t

# ---- Gates [H] ----
MIN_SELL_THROUGH = 80.0
MIN_COMPS = 5
MIN_CONFIDENCE = 60.0
KELLY_FRACTION = 0.25

# ---- Outcome probabilities when uncalibrated [H] ----
P_STRETCH, P_TARGET, P_QUICK = 0.15, 0.60, 0.20   # remainder = floor exit
QUICK_FACTOR = 0.90          # quick-sale = 90% of target
UNVERIFIED_FLOOR_FACTOR = 0.50  # floor guess when no CeX/floor price known
PACKAGING = 0.50
RETURNS_ALLOWANCE = 0.03

MAX_COMP_AGE_DAYS = 30       # comps older than this never give BUY/VERIFY
MIN_COMPS_FOR_A = MIN_COMPS

# ---- Postage out by parcel size [S] re-checked 6 Dec 2026 (replaces the 2 Nov 2026 flat category rates) ----
# Evri home delivery, drop-off, online prices: evri.com/our-services/our-prices (cover £20 included).
# Royal Mail Tracked 48 online prices (cover up to £75): royalmail.com/sending/uk/tracked-48
# Royal Mail Special Delivery Guaranteed by 1pm online (cover £750 / £1,000): royalmail.com/sending/uk/special-delivery-guaranteed-1pm
# Rule [H]: the cheapest service whose included cover reaches the sale value, so a lost parcel is covered.
POSTAGE_CHECKED = "2026-12-06"
POSTAGE_SOURCES = {"evri": "https://www.evri.com/our-services/our-prices",
                   "rm_tracked48": "https://www.royalmail.com/sending/uk/tracked-48",
                   "rm_special": "https://www.royalmail.com/sending/uk/special-delivery-guaranteed-1pm"}
# band -> (label, size rule, Evri <=£20 cover, RM Tracked 48 <=£75 cover, RM Special Delivery <=£750, <=£1,000)
PARCEL_BANDS = {
    "letter": ("Large letter", "<=1kg, 35x25x2.5cm (game case)", 2.70, 2.90, 11.95, 14.95),
    "small":  ("Small parcel", "<=1kg, 45x35x16cm", 3.04, 3.75, 11.95, 14.95),
    "medium": ("Medium parcel", "1-2kg, 45x35x16cm", 3.52, 3.75, 16.05, 19.05),
    "large":  ("Large parcel", "<=2kg, bigger than 45x35x16cm", 4.79, 5.70, 16.05, 19.05),
    "xl":     ("Extra-large parcel", "2-10kg, up to 61x46x46cm", 6.68, 7.55, 22.95, 25.95),
}
POSTAGE_COVER_LIMITS = (20.0, 75.0, 750.0, 1000.0)
# [H] Sales up to £250 ship Tracked 48 (£75 cover; the remainder is an uninsured, stated risk); above £250
# use Special Delivery so a loss is covered. Raise/lower to change the risk appetite.
POSTAGE_FULL_COVER_ABOVE = 250.0
# Legacy flat category rates kept only as the band prices at low value (see postage.py).
POSTAGE = {"evri_postable": 2.70, "evri_small_1kg": 3.04, "evri_small_2kg": 3.52, "evri_std_2kg": 4.79,
           "evri_2_5kg": 6.59, "rm2_small": 4.40, "inpost_locker": 1.99, "inpost_home_small": 2.89, "collect": 0.0}
CATEGORY_DEFAULT_BAND = {"gaming": "letter", "fragrance": "small", "tech": "medium", "trainers": "medium",
                         "sportswear": "small", "lego": "medium", "tools": "xl", "tcg": "small"}
DEFAULT_BAND = "medium"

def postage_for(category: str, title: str = "", sale: float = 0.0) -> float:
    from . import postage
    return postage.quote(category, title, sale)["cost"]

# ---- Flippers Hub budget tiers [H] (user direction 6 Dec 2026) ----
# Profit is after the category eBay business fee (incl VAT), outbound postage by parcel size,
# packaging, returns allowance and real inbound delivery. No flat 40% ROI anywhere.
MAX_PURCHASE = 1000.0
BUDGET_TIERS = (
    # key, channel, label, max landed cost, min profit £, min ROI
    ("under-100", "under-100", "Under £100", 100.0, 10.0, 0.20),
    ("under-250", "under-250", "£100–£250", 250.0, 20.0, 0.15),
    ("under-500", "under-500", "£250–£500", 500.0, 35.0, 0.12),
    ("under-1000", "under-1000", "£500–£1,000", 1000.0, 60.0, 0.10),
)
# Near-miss: supported price, known delivery, real positive profit, but below the tier rule [H]
NEAR_MISS_MIN_PROFIT = 2.0
NEAR_MISS_MIN_SHARE = 0.4    # profit >= 40% of the tier's profit floor OR ROI >= 40% of its ROI floor
# Demand [H]: seller count from the comp set + eBay getItem estimatedSoldQuantity when available.
DEMAND_HIGH_SELLERS = 10
DEMAND_HIGH_SOLD = 10
DEMAND_MIN_SELLERS = 5
DEMAND_CHECKS_PER_SCAN = 8
DEMAND_TTL_HOURS = 12
# Sourcing [user direction]: sealed brand-new retail stock only. No eBay sellers as buy sources.
EBAY_ACQUISITION_ENABLED = False
# Click & collect needs a trip; the hub assumes home delivery unless this is True [H].
CLICK_AND_COLLECT_REALISTIC = False
# Retailer home-delivery charges when a feed only states free click & collect [S user-confirmed 6 Dec 2026].
RETAILER_HOME_DELIVERY = {"very": 3.99}

# ---- hotukdeals feeds (public RSS) mapped to target categories ----
HUKD = "https://www.hotukdeals.com/rss/"
FEEDS = {
    # Specific hints first; general feeds last. Verified 6 Dec 2026: every tag returns a live RSS feed.
    "tcg": ["tag/pokemon"],
    "trainers": ["tag/trainers", "tag/nike", "tag/adidas", "tag/new-balance", "tag/asics", "tag/jordan"],
    "lego": ["tag/lego", "tag/lego-star-wars", "tag/lego-technic"],
    "tools": ["tag/dewalt", "tag/makita", "tag/milwaukee", "tag/ryobi"],
    "gaming": ["tag/gaming", "tag/ps5", "tag/playstation", "tag/nintendo", "tag/nintendo-switch", "tag/nintendo-switch-2",
               "tag/xbox", "tag/xbox-series-x", "tag/steam-deck", "tag/vr"],
    "fragrance": ["tag/perfume", "tag/aftershave"],
    "tech": ["tag/headphones", "tag/apple", "tag/tech", "tag/ipad", "tag/samsung", "tag/sony", "tag/bose", "tag/kindle",
             "tag/smartwatch", "tag/apple-watch", "tag/garmin", "tag/gopro"],
    "any": ["hot", "trending", "new", "tag/clearance", "tag/sale", "tag/price-glitch", "tag/toy", "tag/dyson", "tag/kitchen"],
}

# Category keywords used to keep only target categories from the general feeds
CATEGORY_KEYWORDS = {
    # Order matters: "Elite Trainer Box" is a Pokemon TCG product, not trainers.
    "tcg": ["elite trainer box", "booster box", "booster bundle", "booster pack", "pokemon tcg", "pokémon tcg",
            "trading card game", "pokemon cards", "pokémon cards", "premium collection", "booster display"],
    "trainers": ["trainer", "samba", "air force", "gel-kayano", "sneaker", "air max", "dunk", "gazelle", "spezial", "new balance", "jordan 1", "jordan 4"],
    "lego": ["lego"],
    "tools": ["dewalt", "makita", "milwaukee", "ryobi", "body only", "tool only"],
    "gaming": ["controller", "switch", "ps5", "playstation", "xbox", "dualsense", "steam deck"],
    "fragrance": ["eau de parfum", "eau de toilette", "edp", "edt", "aftershave", "perfume"],
    "tech": ["airpods", "headphones", "earbuds", "ipad", "macbook", "iphone", "apple watch", "sony wh-", "bose", "kindle", "galaxy buds"],
    "sportswear": ["sweatshirt", "hoodie", "football shirt", "umbro"],
}

# ---- High-demand watchlist [H] (research priority only; never a buy signal by itself) ----
# Retiring LEGO: estimated December 2026 exits, brickidfinder.com/lego-set-retirements (checked 7 Nov 2026;
# LEGO does not publish dates, all estimates). Other entries are curated demand patterns.
WATCHLIST_SOURCE = "https://www.brickidfinder.com/lego-set-retirements"
RETIRING_LEGO = ("75192", "75367", "75397", "42215", "21323", "21348", "21356", "21353", "76294", "10326", "43263", "10335",
                 "10341", "76437", "77078", "42177", "71814", "75382", "42171", "42202", "10302", "75389", "42176", "21333",
                 "75435", "75413", "40955", "71500", "71847", "75428", "76324", "76325", "42673", "43267", "10351", "75430",
                 "42154", "31216", "71846", "42209", "10345", "80119", "77077", "76786", "10315", "71836", "76323", "76304",
                 "76450", "60469", "42674", "71499", "42671", "60419", "76452", "21279", "75684", "71834", "60423", "80118",
                 "76451", "42170", "77056", "71508", "76447", "21345", "21278", "75415", "75406", "76329", "43010", "75399",
                 "77006", "75328", "21360", "40894")
HIGH_DEMAND_WATCHLIST = (
    # name, category, regex (case-insensitive, matched on the offer title)
    ("Consoles", "gaming", r"\b(?:ps5(?: pro)?|playstation 5(?: pro)?|xbox series [xs]|nintendo switch 2|switch 2 console|switch oled|steam deck)\b.*\bconsole\b|\bconsole\b.*\b(?:ps5|xbox series|switch 2)\b"),
    ("Hyped games", "gaming", r"\b(?:grand theft auto|gta vi|gta 6|pok[eé]mon legends|mario kart world|donkey kong bananza|zelda|elden ring|call of duty|ea sports fc|astro bot|ghost of y[oō]tei|metroid prime 4)\b"),
    ("Hyped trainers", "trainers", r"\b(?:samba|gazelle|spezial|sl ?72|campus 00s|jordan (?:1|4)|dunk low|air force 1|550|530|9060|2002r|1906r|gel[- ]1130|gel[- ]kayano 14|xt[- ]6|speedcat)\b"),
    ("Pokemon TCG sealed", "tcg", r"\b(?:elite trainer box|booster bundle|booster box|booster display|ultra premium collection|prismatic evolutions|151|destined rivals|journey together|mega evolution|black bolt|white flare|surging sparks)\b"),
    ("Premium audio", "tech", r"\b(?:airpods pro|airpods 4|wh-?1000xm[56]|quietcomfort ultra|sony ult)\b"),
    ("Pro tools", "tools", r"\b(?:dcd\d{3}|dcf\d{3}|dhp\d{3}|dtd\d{3}|m18 ?f?pd|m18 ?fid)\b"),
)

# Cross-border retailers: flagged on cards and always need a stated or page-read delivery charge.
CROSS_BORDER_RE = r"\bamazon[ .]?(?:fr|de|es|it|nl|france|germany|spain|italy|netherlands|eu)\b|\bamazon\.(?:fr|de|es|it|nl|com)\b|\b(?:fnac|mediamarkt|bol\.com|zalando\.(?:fr|de)|cdiscount)\b"

USER_AGENT = "moneyhunter/0.1 (+personal deal scanner)"

# Evidence/operational limits [H]; independent clocks, never refreshed by asking prices.
MAX_FLOOR_AGE_DAYS = 1
MAX_VELOCITY_AGE_DAYS = 7
MAX_OFFER_AGE_DAYS = 1
MAX_FEED_AGE_DAYS = 7
MAX_SCAN_GAP_MINUTES = 90
EBAY_FEE_VAT = 0.20   # published rates exclude VAT; conservative non-reclaiming seller

# Public community policy: representative rule sets, NOT personal balances or promotion thresholds.
# Legacy (pre Flippers Hub) caps kept for the sold-evidence grader only; the hub uses BUDGET_TIERS.
COMMUNITY_CAPS = (60., 120., 300., 600., 1200.)
COMMUNITY_RULE_BANKROLLS = (200., 500., 1500., 4000., 12000.)


# ---- Flippers Hub Discord layout [H] ----
# key = webhook key inside the MONEYHUNTER_WEBHOOKS secret (JSON {key: url}). A channel posts once its
# key exists; until then it falls back to the first configured legacy key, so nothing breaks.
# Category mirrors never fall back (that would duplicate a deal in one channel).
HUB_CHANNELS = (
    # key, Discord category, channel name, purpose, fallbacks
    ("daily-briefing", "🏁 START HERE", "daily-briefing", "Daily hub summary: deals per tier, best flip, scan health", ("opportunities", "verify")),
    ("under-100", "💷 DEALS BY BUDGET", "under-100", "Qualified flips landing under £100 (needs £10 + 20%)", ("opportunities", "verify")),
    ("under-250", "💷 DEALS BY BUDGET", "under-250", "Qualified flips £100–£250 (needs £20 + 15%)", ("opportunities", "verify")),
    ("under-500", "💷 DEALS BY BUDGET", "under-500", "Qualified flips £250–£500 (needs £35 + 12%)", ("opportunities", "verify")),
    ("under-1000", "💷 DEALS BY BUDGET", "under-1000", "Qualified flips £500–£1,000 (needs £60 + 10%)", ("opportunities", "verify")),
    ("near-misses", "🎯 SIGNALS", "near-misses", "Close but not yet: positive profit, below the tier rule", ("research-watch",)),
    ("price-drops", "🎯 SIGNALS", "price-drops", "Qualified or near-miss items whose retail price fell 10%+", ()),
    ("fast-movers", "🎯 SIGNALS", "fast-movers", "Qualified flips with high eBay demand", ()),
    ("lego", "🗂️ BY CATEGORY", "lego", "Mirror of qualified LEGO flips", ()),
    ("games-consoles", "🗂️ BY CATEGORY", "games-consoles", "Mirror of qualified games & consoles flips", ()),
    ("trainers", "🗂️ BY CATEGORY", "trainers", "Mirror of qualified trainer flips", ()),
    ("tech", "🗂️ BY CATEGORY", "tech", "Mirror of qualified tech flips", ()),
    ("tools", "🗂️ BY CATEGORY", "tools", "Mirror of qualified tool flips", ()),
    ("pokemon-tcg", "🗂️ BY CATEGORY", "pokemon-tcg", "Mirror of qualified sealed Pokémon TCG flips", ()),
    ("fragrance", "🗂️ BY CATEGORY", "fragrance", "Fragrance research (never a buy signal)", ()),
    ("diagnostics", "🔧 ADMIN", "diagnostics", "Scan health and counts (admin only)", ("bot-status",)),
)
HUB_MAX_DEALS_PER_SCAN = 5
HUB_MAX_NEAR_MISSES_PER_SCAN = 3
HUB_MAX_PRICE_DROPS_PER_SCAN = 3
HUB_DAILY_SUMMARY_HOUR_UK = 8      # first scan at/after 08:00 UK posts the daily summaries
HUB_LOG_HOURS = 24
HUB_TIER_COLOURS = {"under-100": 0x22C55E, "under-250": 0x06B6D4, "under-500": 0x8B5CF6, "under-1000": 0xF59E0B}
HUB_TIER_BADGE = {"under-100": "🟢", "under-250": "🔵", "under-500": "🟣", "under-1000": "🟡"}
HUB_NEAR_MISS_COLOUR = 0xF97316
HUB_DROP_COLOUR = 0x14B8A6
HUB_BRAND_COLOUR = 0xEAB308

# Discord server for the Flippers Hub runtime webhook resolver (guild_hooks) and tools/flippers_hub_setup.py
HUB_GUILD_ID = "1566899035883970691"
HUB_CHANNEL_NAMES = {}   # webhook key -> Discord channel name when they differ (none for bot channels)

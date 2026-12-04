# Pricing coverage and robust estimates

## Identity
`moneyhunter/coverage.py` adds title-derived research identities when the reviewed
whitelists in `variants.py` find nothing, for trainers, tech, tools and fragrance.
Each identity is one brand plus one product (model / style code / concentration + ml).
Gift sets, multi-product listings, sale roundups, kids' items, clothing, used,
refurbished and open-box offers get no identity. Coverage identities carry
`identity.coverage = coverage-v1`, which is part of the cache key, so they never
reuse reviewed-whitelist snapshots.

Gaming: short single-platform titles ("Dead Space PS5") are identities; loyalty-point
"2x Nectar Points" and seller tails are stripped. Controllers, docks, cables, clothing
and multi-platform listings stay unsupported.
LEGO: hyphenated model names (AT-AT) are name anchors; components sold "from <set>" are
rejected as comps; whole sets whose name includes "minifigure" are allowed when the
set number and set evidence are present.

## Budget
Asking lanes per scan: coverage categories (tools/fragrance/tech/trainers) 4,
affordable 5, above-budget watch 2. Shared cap stays 800/day (`research_budget`).
Fresh LEGO snapshots stored under another name-term fingerprint of the same set are
reused (same Browse query "LEGO <set>").

## Robust estimate
`moneyhunter/robust.py`: est_sell = P30 of matched independent-seller delivered
asking totals, after dropping low outliers below 50% of the median.
Supported (exact_priced) requires >= 5 distinct-seller matched comps and
P75/P25 <= 1.5, plus the existing freshness (<6h), coupon and detail checks.
Active asks are an upper bound on sold prices; no sold data is used or claimed.
Size-agnostic trainer coverage identities are research-only (never exact_priced).
Fragrance never creates a buy signal.

## Follow-up: stale research tier, adaptive budget, parser fixes

- **Stale research tier (6–24h).** Real cached Browse observations older than 6h but under 24h are
  attached as a research model (`stale_research_only: true`). `publication.proof` still denies
  anything ≥6h (`stale_or_future_estimate`), so these are `research_model_only`, never
  `exact_priced`, never a supported price and never a buy signal. Older than 24h: not attached.
  Same-query LEGO/gaming sibling snapshots are reused within this window too.
- **Adaptive coverage lane (`asking-coverage`).** Extra asking queries per scan =
  unused share of the shared 800/day cap after reserving 10 calls/scan for the other lanes and a
  40-call safety reserve, capped at 30 per scan. Categories rotate fairly; within a category the
  never-queried/oldest snapshot goes first, then the lower buy price (value signal, not HUKD heat).
- **Detail slots.** Fragrance now shares the primary getItem rotation (after the tools floor),
  because fragrance needs the same detail check to become a supported price.
- **Parser fixes.** Tools Ah read from the raw title (4.0Ah = 4Ah); DeWalt kit suffixes
  (P2/D2/T2) → kit with battery, separate from bare; trainer model spacing normalised
  (SL 72 = SL72) and "On Running" brand alias; fragrance opposite audience (him/her) rejected,
  free-gift bundles rejected, product name allowed before the brand; official DualSense / Xbox
  Wireless Controller with one stated colour is a gaming identity.
- **Category digests** list up to 3 robust research-model items labelled RESEARCH ONLY when the
  channel has few supported prices. They are not in `_mh_product_rows`, so the serializer's
  supported-price rule is unchanged.

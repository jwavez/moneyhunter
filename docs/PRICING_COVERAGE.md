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

# Flippers Hub (Dec 2026)

Buy sealed, brand-new, high-demand products from UK retailers at a discount and resell them on eBay
at close to the price new items sell for. eBay is only the sell-side price reference. Nothing is
sourced from eBay sellers (`EBAY_ACQUISITION_ENABLED = False`), and nothing used, refurbished,
open-box or B-grade is ever sourced.

## Budget tiers (config.BUDGET_TIERS) — replaces the £60 cap and the flat 40% ROI rule
| Landed cost (item + real delivery) | Min profit | Min ROI | Channel |
|---|---|---|---|
| up to £100 | £10 | 20% | #under-100 |
| £100.01–£250 | £20 | 15% | #under-250 |
| £250.01–£500 | £35 | 12% | #under-500 |
| £500.01–£1,000 | £60 | 10% | #under-1000 |

Max purchase is £1,000 (`MAX_PURCHASE`). Profit is calculated after the category eBay business fee
(including 20% VAT), postage by parcel size, £0.50 packaging, a 3% returns allowance and the real
inbound delivery. A **qualified flip** also needs: 5+ NEW UK sellers, 2+ supporting the low price,
fresh comps, a verified cheapest listing, moderate confidence (a tight spread), non-low demand, and
profit that survives a 3% undercut. A **near-miss** has real positive profit (£2+) but sits below its
tier rule. Loss and SKIP rows are never posted; #diagnostics only counts them.

## Postage (config.PARCEL_BANDS, checked 6 Dec 2026)
Bands are letter, small, medium, large and XL. LEGO is banded by piece count (or by price when the
title has no count). Other categories are banded by product type: console, handheld, controller,
game, kit, body-only tool and so on. The service is chosen by sale value:
- up to £20: Evri (£20 cover);
- up to £250: Royal Mail Tracked 48 (£75 cover; any value above £75 is uninsured, and the card says so);
- up to £750: Special Delivery 1pm (£750 cover);
- above £750: Special Delivery 1pm (£1,000 cover).

Sources are in `config.POSTAGE_SOURCES`.

## Delivery basis
- Click & collect is recorded (`click_collect`) but is not assumed to be a reseller's delivery
  (`CLICK_AND_COLLECT_REALISTIC = False`).
- Very home delivery is £3.99 (`RETAILER_HOME_DELIVERY`).
- Cross-border retailers (Amazon FR/DE/ES/IT/NL, Fnac, MediaMarkt, Zalando FR/DE and others) are
  flagged on the card, and their stated delivery is used.

## Freshness and demand
- Detail TTL is 90 minutes, with 10 getItem slots per scan.
- Comps are refreshed proactively after 4 hours, watchlist items first.
- The Browse cap is min(4,500, 85% of the allotment eBay reports through getRateLimits). It defaults
  to 800 until the allotment is confirmed, and calls are refused once the reported remaining quota
  falls to 5%.
- Demand comes from the seller count plus `estimatedSoldQuantity` from getItem on the cheapest comp
  (8 checks per scan, cached for 12 hours). Low demand means research only.

## Channels (config.HUB_CHANNELS)
Each channel is a key inside the `MONEYHUNTER_WEBHOOKS` JSON secret. A channel posts once its key
exists. Until then, tier channels and #daily-briefing fall back to `opportunities` → `verify`,
#near-misses falls back to `research-watch`, and #diagnostics falls back to `bot-status`. Category
mirrors and #fast-movers never fall back, so a deal is never posted twice into one channel. When the
four tier channels share a fallback with #daily-briefing, only the hub summary is posted (no stacked
copies).

Retired channels:
- `buy-now`: sold-evidence grades now go to their tier channel.
- `trending`: heat is not evidence.
- `price-errors`: merged into the tier channels.
- `research-watch`: replaced by #near-misses.
- `opportunities` / `verify`: kept as fallbacks only.
- The 08:00 digest workflow: the scan posts the daily summaries once per UK day.

## Expandable details
Every card carries a spoiler field, "Full maths & comps (tap to reveal)". When the repository
variable or secret `MH_DETAILS_PAGE_BASE` (for example `https://moneyhunter-bot.<account>.workers.dev`)
is set, cards also get a "Full maths" link button to the Worker's read-only `/deal/<policy_key>` page.
The Worker is deployed by hand (`cd worker && npx wrangler deploy`); there is no CI deploy.

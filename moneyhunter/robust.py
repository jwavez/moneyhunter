"""Robust resale estimate from matched NEW UK active eBay asking totals.

Active asking prices sit above sold prices, so the estimate uses the lower part of the
matched distribution rather than the median:

    est_sell = P30 of matched independent-seller delivered asking totals
               (after removing low outliers below 50% of the median)

Rules for a supported ("exact_priced") estimate:
- at least MIN_COMPS (5) matched comps from distinct sellers after strict identity filters
- interquartile ratio P75/P25 <= MAX_IQR_RATIO (1.5): otherwise variants/outliers remain
- snapshot fresh (< 6h) and comparator details verified where the category requires it

Nothing here is sold evidence. The percentile and thresholds are documented in
docs/PRICING_COVERAGE.md.
"""
import math

MIN_COMPS = 5
PERCENTILE = 0.30
MAX_IQR_RATIO = 1.5
LOW_OUTLIER_FRACTION = 0.5


def percentile(xs, p):
    xs = sorted(xs)
    if not xs:
        return None
    k = (len(xs) - 1) * p
    f = math.floor(k)
    c = min(f + 1, len(xs) - 1)
    return xs[f] + (xs[c] - xs[f]) * (k - f)


def clean(values):
    """Drop low outliers (likely parts/accessories that slipped through) below half the median."""
    xs = sorted(v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0)
    if len(xs) < 3:
        return xs, []
    med = percentile(xs, 0.5)
    kept = [v for v in xs if v >= LOW_OUTLIER_FRACTION * med]
    removed = [v for v in xs if v < LOW_OUTLIER_FRACTION * med]
    return kept, removed


def assess(values):
    """Return robust stats for matched independent-seller delivered totals."""
    kept, removed = clean(values)
    n = len(kept)
    p25 = percentile(kept, 0.25)
    p30 = percentile(kept, PERCENTILE)
    p50 = percentile(kept, 0.5)
    p75 = percentile(kept, 0.75)
    iqr_ratio = round(p75 / p25, 3) if p25 else None
    reasons = []
    if n < MIN_COMPS:
        reasons.append(f'fewer than {MIN_COMPS} matched independent comps ({n})')
    if iqr_ratio is not None and iqr_ratio > MAX_IQR_RATIO:
        reasons.append(f'wide spread: P75/P25 {iqr_ratio:.2f} > {MAX_IQR_RATIO}')
    return {
        'robust_model': 'matched-asks-p30-v1',
        'percentile': PERCENTILE,
        'comp_count': n,
        'low_outliers_removed': removed,
        'low': kept[0] if kept else None,
        'p25': round(p25, 2) if p25 is not None else None,
        'p30': round(p30, 2) if p30 is not None else None,
        'median': round(p50, 2) if p50 is not None else None,
        'p75': round(p75, 2) if p75 is not None else None,
        'high': kept[-1] if kept else None,
        'iqr_ratio': iqr_ratio,
        'est_sell': round(p30, 2) if p30 is not None else None,
        'robust_ok': not reasons,
        'robust_reasons': reasons,
        'basis': ('P30 of matched NEW UK Buy It Now delivered asking totals from distinct sellers; active asks '
                  'are an upper bound on sold prices. Not sold evidence.'),
    }

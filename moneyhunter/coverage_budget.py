"""Adaptive per-scan asking-research budget inside the shared daily Browse cap (research_budget.DAILY_LIMIT).

Why: the fixed asking lanes (4 + 5 + 2 queries per scan) could not keep ~170 distinct
review-queue identities fresh within the 6h TTL, so most offers stayed
``awaiting_query_budget``. This module spends only the *unused* share of the daily cap:

    scans_left   = max(1, hours_left_in_UTC_day / SCAN_INTERVAL_HOURS)
    spendable    = DAILY_LIMIT - SAFETY_RESERVE - used_today - NON_ASKING_PER_SCAN * scans_left
    per_scan     = clamp(spendable / scans_left, 0, MAX_PER_SCAN)

NON_ASKING_PER_SCAN reserves the other lanes' calls (acquisition 4, item details 4,
persistent research 2). SAFETY_RESERVE keeps headroom for delayed scans. No paid feed.
"""
import datetime as dt
from . import research_budget

SCAN_INTERVAL_HOURS = 0.5
SAFETY_RESERVE = 100
NON_ASKING_PER_SCAN = 20   # details 10 + demand 8 + persistent 2 (acquisition lane disabled)
MAX_PER_SCAN = 90


def used_today(state, when):
    usage = (state or {}).get('browse_usage') or {}
    if usage.get('date') != when.date().isoformat():
        return 0
    n = usage.get('calls')
    return n if isinstance(n, int) and n >= 0 else 0


def scans_left_today(when):
    end = dt.datetime.combine(when.date() + dt.timedelta(days=1), dt.time(0), tzinfo=when.tzinfo)
    hours = (end - when).total_seconds() / 3600
    return max(1.0, hours / SCAN_INTERVAL_HOURS)


def adaptive_asking_budget(state, when, maximum=MAX_PER_SCAN):
    left = research_budget.DAILY_LIMIT - SAFETY_RESERVE - used_today(state, when)
    scans = scans_left_today(when)
    spendable = left - NON_ASKING_PER_SCAN * scans
    if spendable <= 0:
        return 0
    return int(max(0, min(maximum, spendable // scans if spendable >= scans else 1)))

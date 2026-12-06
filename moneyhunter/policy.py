"""One public estimate policy; no account balances or automatic tier promotion.

Flippers Hub (6 Dec 2026): the single £60 cap / £8 + 40% ROI rule is replaced by budget tiers
(config.BUDGET_TIERS) up to config.MAX_PURCHASE. ``strong_net``/``strong_roi`` describe the
entry tier for legacy text only; buying decisions use tiers.passes().
"""
import math
import os
from . import config as C


def current():
    try: index = int(os.getenv('MH_TIER', '0'))
    except (ValueError, TypeError): index = 0
    if not 0 <= index < len(C.COMMUNITY_CAPS) or os.getenv('MH_TIER_WARNING'): index = 0
    entry = C.BUDGET_TIERS[0]
    return {'community_index': index, 'cap': C.MAX_PURCHASE, 'strong_net': entry[4], 'strong_roi': entry[5],
            'review_net': entry[4], 'review_roi': entry[5], 'review_stress_drop': .1, 'review_stress_net': 5., 'review_stress_roi': .1,
            'watch_ceiling': C.MAX_PURCHASE, 'tiers': 'budget'}


def ceiling(proceeds, minimum, roi, cap):
    return max(0, math.floor(min(proceeds-minimum, proceeds/(1+roi), cap)*100)/100)

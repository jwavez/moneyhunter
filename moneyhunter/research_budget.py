"""Durable app-wide Browse search cap; cache reuse is free.

Flippers Hub (6 Dec 2026): the self-imposed 800/day cap is raised toward eBay's published default
(5,000 Browse calls/day). The effective cap is SAFETY_SHARE of the allotment eBay reports for this
application through Developer Analytics getRateLimits (recorded in scan_state ``ebay_rate_limit``),
never above CONFIGURED_MAX. Until an allotment has been confirmed the old conservative cap applies.
"""
DEFAULT_DAILY_LIMIT = 800          # used only while the real allotment is unconfirmed
CONFIGURED_MAX = 4500              # [H] never plan more than this per day
SAFETY_SHARE = 0.85                # [H] keep 15% of the confirmed allotment unused
DAILY_LIMIT = DEFAULT_DAILY_LIMIT  # effective value for this scan (set by configure())
CATEGORY_ORDER=('trainers','tech','tools','tcg','lego','gaming','fragrance')  # buy-capable categories first


def effective_limit(state):
    """Daily search cap from the confirmed eBay allotment (with margin), else the safe default."""
    rl = (state or {}).get('ebay_rate_limit') or {}
    limit = rl.get('limit')
    if isinstance(limit, int) and not isinstance(limit, bool) and limit > 0 and rl.get('time_window') in (86400, None):
        return max(DEFAULT_DAILY_LIMIT if limit >= DEFAULT_DAILY_LIMIT else 0, min(CONFIGURED_MAX, int(limit * SAFETY_SHARE)))
    return DEFAULT_DAILY_LIMIT


def configure(state):
    global DAILY_LIMIT
    DAILY_LIMIT = effective_limit(state)
    return DAILY_LIMIT


def reserve(state,when,purpose):
    day=when.date().isoformat()
    usage=state.setdefault('browse_usage',{'date':day,'calls':0,'by_purpose':{}})
    if usage.get('date')!=day:
        usage={'date':day,'calls':0,'by_purpose':{}};state['browse_usage']=usage
    count=usage.get('calls')
    if not isinstance(count,int) or count<0 or count>=DAILY_LIMIT:return False
    # eBay's own window may reset at a different hour: never run the reported remaining quota
    # below 5% of the allotment, whatever our UTC-day counter says.
    rl=state.get('ebay_rate_limit') or {}
    if isinstance(rl.get('remaining'),int) and isinstance(rl.get('limit'),int) and isinstance(rl.get('calls_at_probe'),int):
        since=count-rl['calls_at_probe'] if rl.get('probe_day')==day else count
        if rl['remaining']-max(0,since)<=rl['limit']*0.05:return False
    usage['calls']+=1
    usage.setdefault('by_purpose',{})[purpose]=usage.get('by_purpose',{}).get(purpose,0)+1
    return True

def fair_order(entries,category,key,cursor=0):
    groups={}
    for x in sorted(entries,key=key):groups.setdefault(category(x),[]).append(x)
    cats=[c for c in CATEGORY_ORDER if c in groups]+sorted(set(groups)-set(CATEGORY_ORDER))
    if not cats:return []
    offset=cursor%len(cats);cats=cats[offset:]+cats[:offset]
    out=[]
    while any(groups.values()):
        for c in cats:
            if groups[c]:out.append(groups[c].pop(0))
    return out

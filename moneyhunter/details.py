"""Bounded official getItem checks. Missing/conflicting detail is NOT authentication.
Lowest asks remain visible: detail uncertainty cannot inflate a resale estimate.
"""
import datetime as dt
import re
from . import research_budget, variants
from .scanners import ebay
LIMIT=25  # MON-5: was 10; 38 supported-price candidates sat in detail_check_pending with ~80% of the daily cap unused
TTL_MINUTES=90  # must exceed the ~34-minute scan cadence, or verifications expire before reuse

# Read-only slot allocation log for diagnostics. Never drives decisions.

SLOT_EVENTS=[]
ENRICH_GROUPS=[]

# Primary rotation order for Option B refined. Fragrance is Phase-3 leftover only.
PRIMARY_ROTATION=('tools','trainers','tech')  # fragrance cannot create buy signals: leftover only
LEFTOVER_ROTATION=('fragrance','lego','gaming','other')
TOOL_SLOTS_RESERVED_DEFAULT=2

def reset_slot_log():
    SLOT_EVENTS.clear(); ENRICH_GROUPS.clear()

def record_enrich_group(lane, ident, offer_urls):
    """Capture enrich identity grouping (dedup before detail). Read-only."""
    try:
        ENRICH_GROUPS.append({
            'lane': lane,
            'category': getattr(ident, 'category', None),
            'identity': getattr(ident, 'match', None),
            'offer_urls': list(offer_urls or []),
            'offer_count': len(offer_urls or []),
            'deduplicated': len(offer_urls or []) > 1,
        })
    except Exception:
        pass

def _budget_remaining(state, when):
    day = when.date().isoformat()
    usage = state.get('browse_usage') or {}
    if usage.get('date') != day:
        return research_budget.DAILY_LIMIT
    count = usage.get('calls')
    if not isinstance(count, int) or count < 0:
        return 0
    return max(0, research_budget.DAILY_LIMIT - count)

def _record_slot_event(event):
    try:
        SLOT_EVENTS.append(event)
    except Exception:
        pass

def _near_publish_pending(snapshot):
    """True when a research model is already viable and only the detail check is missing."""
    if not isinstance(snapshot, dict):
        return False
    if snapshot.get('ask_estimate'):
        return True
    # Enough independent asks to build competitor-asks-v1; detail not yet verified.
    return (snapshot.get('sample_count') or 0) >= 3

def _demand_key(ident, low):
    return (getattr(ident, 'match', None) or '') + '::' + str((low or {}).get('item_id') or '')

def _queue_demand(state, ident, low, snapshot, when, cache_key):
    """Register a demanding identity for deferred rotation allocation. Dedup by identity."""
    demands = state.setdefault('detail_demands', {})
    identity = getattr(ident, 'match', None)
    if not identity:
        return
    # Last register wins (for_acquisition runs after inspect and uses independent low).
    demands[identity] = {
        'ident': ident,
        'low': low,
        'snapshot': snapshot,
        'when': when,
        'cache_key': cache_key,
        'category': getattr(ident, 'category', None) or 'other',
        'near_publish': _near_publish_pending(snapshot),
        'identity': identity,
    }

NON_TOOL_ORDER = ('trainers', 'tech')


def plan_slot_grants(demands, limit=None, tool_floor=None, non_tool_floor=None, rotation=0):
    """Pure Option B allocator. demands: iterable of dicts with category/identity/near_publish.
    Returns ordered list of demand dicts to grant (length <= limit).

    Floors (tool_slots_reserved / non_tool_slot_cap) are minimums within the 4-slot cap:
    tools get up to tool_floor first, then trainers+tech share up to non_tool_floor via
    round-robin, then remaining slots continue tools→trainers→tech round-robin (so either
    floor can be exceeded). Leftover slots go to fragrance (then lego/gaming/other) in
    existing order — never primary rotation.
    """
    from collections import deque
    limit = LIMIT if limit is None else limit
    tool_floor = TOOL_SLOTS_RESERVED_DEFAULT if tool_floor is None else tool_floor
    non_tool_floor = (LIMIT - TOOL_SLOTS_RESERVED_DEFAULT) if non_tool_floor is None else non_tool_floor

    by_cat = {}
    for d in demands or []:
        cat = d.get('category') or 'other'
        by_cat.setdefault(cat, []).append(d)

    queues = {}
    for cat, rows in by_cat.items():
        # Phase 1 near-publish priority within each primary category; else existing order.
        if cat in PRIMARY_ROTATION:
            pending = [r for r in rows if r.get('near_publish')]
            rest = [r for r in rows if not r.get('near_publish')]
            queues[cat] = deque(pending + rest)
        else:
            queues[cat] = deque(rows)

    allocated = []
    remaining = limit

    def take(cat):
        nonlocal remaining
        if remaining <= 0 or not queues.get(cat):
            return False
        allocated.append(queues[cat].popleft())
        remaining -= 1
        return True

    # Floor: tools minimum.
    for _ in range(tool_floor):
        if not take('tools'):
            break

    # Floor: non-tool primary minimum (trainers/tech/fragrance round-robin). The starting
    # category rotates per scan so a category that is last in the fixed order (fragrance)
    # is not starved whenever the first two categories both have demand.
    non_tool_order = NON_TOOL_ORDER[rotation % len(NON_TOOL_ORDER):] + NON_TOOL_ORDER[:rotation % len(NON_TOOL_ORDER)]
    non_tool_granted = 0
    while remaining > 0 and non_tool_granted < non_tool_floor:
        progressed = False
        for cat in non_tool_order:
            if non_tool_granted >= non_tool_floor or remaining <= 0:
                break
            if take(cat):
                non_tool_granted += 1
                progressed = True
        if not progressed:
            break

    # Phase 2: round-robin tools → trainers → tech until full or exhausted.
    while remaining > 0:
        progressed = False
        for cat in PRIMARY_ROTATION:
            if remaining <= 0:
                break
            if take(cat):
                progressed = True
        if not progressed:
            break

    # Phase 3: leftover categories (fragrance first; lego/gaming/other if they ever demand).
    leftover = [c for c in LEFTOVER_ROTATION if c in queues] + sorted(
        c for c in queues if c not in PRIMARY_ROTATION and c not in LEFTOVER_ROTATION
    )
    for cat in leftover:
        while remaining > 0 and take(cat):
            pass

    return allocated

def _execute_getitem(state, ident, low, when, cache_key, run, slot_index):
    """Perform one reserved getItem; write item_detail_cache; return cached row + event fields."""
    cache = state.setdefault('item_detail_cache', {})
    event_note = None
    try:
        cached = assess(ebay.item_details(low['item_id']), low, ident, when)
        cache[cache_key] = cached
    except Exception as exc:
        code = getattr(exc, 'code', None)
        cached = {
            'status': 'error',
            'item_id': low['item_id'],
            'observed_at': when.isoformat(timespec='seconds'),
            'reasons': [type(exc).__name__ + (f' HTTP {code}' if code else '')],
            'sub_checks': [{
                'sub_check_failed': SUB_OTHER,
                'expected': None,
                'observed': None,
                'reason': type(exc).__name__ + (f' HTTP {code}' if code else ''),
                'note': 'getItem error; no extra retry',
            }],
        }
        cache[cache_key] = cached
        run['errors'].append(cached['reasons'][0])
        event_note = f'getItem error {type(exc).__name__}' + (f' HTTP {code}' if code else '')
        if code in (401, 403, 429):
            state['browse_details_blocked'] = {'status': code, 'observed_at': when.isoformat()}
    return cached, event_note

def flush_slot_allocation(state, when):
    """Grant deferred detail demands via Option B rotation. Safe to call with empty queue."""
    demands = state.pop('detail_demands', None) or {}
    if not demands:
        state['detail_demands_closed'] = True
        return []
    run = state.setdefault('detail_run', {'calls': 0, 'cached': 0, 'errors': [], 'reserved_tools': TOOL_SLOTS_RESERVED_DEFAULT})
    tool_floor = run.get('reserved_tools', TOOL_SLOTS_RESERVED_DEFAULT)
    non_tool_floor = max(0, LIMIT - (tool_floor or 0))
    # Already-consumed calls this scan reduce remaining capacity.
    already = run.get('calls', 0) if isinstance(run.get('calls'), int) else 0
    capacity = max(0, LIMIT - already)

    # Filter: still demanding (exact identity, risky, not fresh-cache — already filtered at queue).
    candidates = list(demands.values())
    # Drop any that became fresh cache since queue (race with parallel path).
    live = []
    cache = state.setdefault('item_detail_cache', {})
    for d in candidates:
        key = d['cache_key']
        cached = cache.get(key)
        fresh = False
        try:
            fresh = 0 <= (when - dt.datetime.fromisoformat(cached['observed_at'])).total_seconds() < TTL_MINUTES * 60
        except (TypeError, KeyError, ValueError):
            fresh = False
        low = d['low']
        if fresh and cached.get('checked_item_price') not in (None, low['item_price']):
            fresh = False
        if fresh:
            run['cached'] = run.get('cached', 0) + 1
            _record_slot_event({
                'phase': 'inspect', 'category': d['category'], 'identity': d['identity'],
                'comparator_item_id': low.get('item_id'), 'comparator_url': low.get('url'),
                'cache_key': key, 'tool_slots_reserved': tool_floor,
                'calls_before': run.get('calls', 0), 'slot_limit': LIMIT,
                'getitem_requested': True, 'getitem_granted': False, 'slot_index': None,
                'denial_reason': 'cache_hit', 'note': 'fresh cached detail reused',
                'near_publish': d.get('near_publish'),
            })
            _apply_cached_to_snapshot(state, d, cached, low)
            continue
        live.append(d)

    rotation = state.get('detail_slot_rotation', 0)
    rotation = rotation if isinstance(rotation, int) and rotation >= 0 else 0
    grants = plan_slot_grants(live, limit=capacity, tool_floor=min(tool_floor, capacity), non_tool_floor=min(non_tool_floor, capacity), rotation=rotation)
    state['detail_slot_rotation'] = (rotation + 1) % len(NON_TOOL_ORDER)
    granted_ids = {g['identity'] for g in grants}

    results = []
    for d in grants:
        if state.get('browse_details_blocked') or (state.get('ask_cache') or {}).get('browse-blocked'):
            break
        if not ebay.available():
            break
        if _budget_remaining(state, when) <= 0:
            break
        if not research_budget.reserve(state, when, 'item-details'):
            break
        slot_index = run['calls']
        run['calls'] += 1
        cached, note = _execute_getitem(state, d['ident'], d['low'], when, d['cache_key'], run, slot_index)
        _record_slot_event({
            'phase': 'inspect', 'category': d['category'], 'identity': d['identity'],
            'comparator_item_id': d['low'].get('item_id'), 'comparator_url': d['low'].get('url'),
            'cache_key': d['cache_key'], 'tool_slots_reserved': tool_floor,
            'calls_before': slot_index, 'slot_limit': LIMIT,
            'getitem_requested': True, 'getitem_granted': True, 'slot_index': slot_index,
            'denial_reason': None, 'note': note, 'near_publish': d.get('near_publish'),
        })
        _apply_cached_to_snapshot(state, d, cached, d['low'])
        results.append(d)

    # Deny remaining live demands (slots/budget/blocked).
    for d in live:
        if d['identity'] in granted_ids:
            continue
        if state.get('browse_details_blocked') or (state.get('ask_cache') or {}).get('browse-blocked'):
            denial, note = 'other', 'browse details blocked'
        elif not ebay.available():
            denial, note = 'other', 'ebay browse unavailable'
        elif run.get('calls', 0) >= LIMIT or d['identity'] not in granted_ids and capacity <= len(grants):
            denial, note = 'slots_exhausted', None
        elif _budget_remaining(state, when) <= 0:
            denial, note = 'budget_exhausted', None
        else:
            denial, note = 'slots_exhausted', None
        cached = {
            'status': 'awaiting_detail_budget',
            'reasons': ['Bounded getItem verification pending; cheap ask retained, not replaced by higher prices'],
            'sub_checks': [{
                'sub_check_failed': SUB_OTHER,
                'expected': 'verified_fields within detail budget',
                'observed': 'awaiting_detail_budget',
                'reason': 'Bounded getItem verification pending; cheap ask retained, not replaced by higher prices',
                'note': 'no getItem this pass; not a parser failure',
            }],
        }
        # Do not poison item_detail_cache with awaiting — pending is ephemeral.
        _record_slot_event({
            'phase': 'inspect', 'category': d['category'], 'identity': d['identity'],
            'comparator_item_id': d['low'].get('item_id'), 'comparator_url': d['low'].get('url'),
            'cache_key': d['cache_key'], 'tool_slots_reserved': tool_floor,
            'calls_before': run.get('calls', 0), 'slot_limit': LIMIT,
            'getitem_requested': True, 'getitem_granted': False, 'slot_index': None,
            'denial_reason': denial, 'note': note, 'near_publish': d.get('near_publish'),
        })
        _apply_cached_to_snapshot(state, d, cached, d['low'])

    # Trim detail cache.
    cache = state.get('item_detail_cache') or {}
    state['item_detail_cache'] = dict(sorted(cache.items(), key=lambda x: x[1].get('observed_at', ''), reverse=True)[:400])
    state['detail_demands_closed'] = True
    return results

def _apply_cached_to_snapshot(state, demand, cached, low):
    """Patch ask_cache snapshot for this identity with detail outcome."""
    if cached.get('status') == 'verified_fields' and cached.get('checked_item_price') not in (None, low['item_price']):
        cached = {**cached, 'status': 'price_changed'}
    ask_cache = state.get('ask_cache') or {}
    identity = demand.get('identity')
    for key, snap in list(ask_cache.items()):
        if not isinstance(snap, dict):
            continue
        if snap.get('query') == identity or key == getattr(demand.get('ident'), 'match', None):
            ask_cache[key] = {
                **snap,
                'detail_required': True,
                'lowest_detail': cached,
                'detail_status': cached.get('status'),
            }
    # Also stamp the demand snapshot object if still referenced.
    snap = demand.get('snapshot')
    if isinstance(snap, dict):
        snap['detail_required'] = True
        snap['lowest_detail'] = cached
        snap['detail_status'] = cached.get('status')

# Guide section 5 names. Additive side channel only — never drives status/reasons.
SUB_TITLE_MODEL='title_model_number_missing'
SUB_CONDITION='condition_mismatch'
SUB_PRICE='price_mismatch'
SUB_SHIP_UNKNOWN='shipping_unknown'
SUB_SHIP_MISMATCH='shipping_mismatch'
SUB_AVAIL='availability_unavailable'
SUB_VARIATION='variation_mismatch'
SUB_OTHER='other'

# Tool voltage tokens may be "18", "18.0v", "18 volt", etc. Decimal-aware.
_VOLTAGE_TOKEN=re.compile(r'(?<![\d.])(\d+(?:\.\d+)?)\s*-?\s*(?:volts?|v)\b',re.I)

def normalise_voltage(value):
    """Parse a voltage string to float volts, or None. Never raises."""
    try:
        if value is None:return None
        text=str(value).strip().lower()
        if not text:return None
        # Strip trailing unit: volts/volt/-volts/-volt/v with optional whitespace.
        text=re.sub(r'(?:\s*-?\s*volts?|\s*-?\s*v)\s*$','',text).strip()
        if not text:return None
        return float(text)
    except (TypeError,ValueError):
        return None

def extract_voltages(text):
    """Whole-token voltages from free text, including decimals like 18.0V / 21.6V."""
    try:
        if text is None:return []
        raw=str(text)
        found=[normalise_voltage(m.group(0)) for m in _VOLTAGE_TOKEN.finditer(raw)]
        nums=[n for n in found if n is not None]
        if nums:return nums
        whole=normalise_voltage(raw)
        return [whole] if whole is not None else []
    except (TypeError,ValueError):
        return []

def voltage_matches_expected(observed,expected=18):
    """True only when every parsed voltage equals expected. Empty/garbage -> False."""
    try:
        nums=extract_voltages(observed)
        return bool(nums) and all(n==float(expected) for n in nums)
    except (TypeError,ValueError):
        return False

def risky(ident):
    return ident.category in ('fragrance','trainers','tech','tools') or bool(re.search(r'\b(controller|headset|peripheral)\b',ident.match,re.I))

def _fail(sub_checks, name, reason, expected=None, observed=None, note=None):
    """Record an additive sub-check failure. Does not decide status."""
    entry={'sub_check_failed':name,'expected':expected,'observed':observed,'reason':reason}
    if note is not None:entry['note']=note
    sub_checks.append(entry)
    return reason

def assess(data,offer,ident,when):
    from . import market
    out={'item_id':offer['item_id'],'observed_at':when.isoformat(timespec='seconds'),'status':'incomplete','reasons':[],
        'gtin':data.get('gtin'),'mpn':data.get('mpn'),'aspects':data.get('localizedAspects',[])[:40],
        'checked_item_price':offer['item_price'],'identity_query':ident.match,'condition_id':data.get('conditionId'),'availability':data.get('estimatedAvailabilities',[]),'source_url':offer['url']}
    bad=[];missing=[];sub_checks=[]
    # Retain already-fetched getItem fields for diagnostics — no extra API calls.
    out['title']=data.get('title')
    if data.get('primaryItemGroup') or data.get('itemGroupHref'):
        missing.append(_fail(sub_checks,SUB_VARIATION,'variation listing requires unambiguous selected-variant price',
                             expected='single selected variant',observed='variation group present'))
    if data.get('conditionId') is None:
        missing.append(_fail(sub_checks,SUB_CONDITION,'condition missing',expected='1000',observed=None))
    elif str(data.get('conditionId'))!='1000':
        bad.append(_fail(sub_checks,SUB_CONDITION,'condition not NEW',expected='1000',observed=str(data.get('conditionId'))))
    if not market.matches(data.get('title',''),ident):
        bad.append(_fail(sub_checks,SUB_TITLE_MODEL,'detail title contradicts exact identity',
                         expected=ident.match,observed=data.get('title')))
    if market.money(data.get('price'))!=offer['item_price']:
        bad.append(_fail(sub_checks,SUB_PRICE,'price changed or currency unknown',
                         expected=offer['item_price'],observed=market.money(data.get('price'))))
    avail=data.get('estimatedAvailabilities',[])
    if any(a.get('estimatedAvailabilityStatus')=='OUT_OF_STOCK' or a.get('estimatedAvailableQuantity')==0 for a in avail):
        bad.append(_fail(sub_checks,SUB_AVAIL,'out of stock',expected='IN_STOCK/LIMITED_STOCK or qty>0',observed=avail))
    if not any(a.get('estimatedAvailabilityStatus') in ('IN_STOCK','LIMITED_STOCK') or (a.get('estimatedAvailableQuantity') or 0)>0 for a in avail):
        missing.append(_fail(sub_checks,SUB_AVAIL,'current availability not supplied',expected='IN_STOCK/LIMITED_STOCK or qty>0',observed=avail or None))
    end=data.get('itemEndDate')
    if end:
        try:
            if dt.datetime.fromisoformat(end.replace('Z','+00:00'))<=when:
                bad.append(_fail(sub_checks,SUB_AVAIL,'ended',expected='end date in future',observed=end))
        except (ValueError,TypeError):
            missing.append(_fail(sub_checks,SUB_OTHER,'end date invalid',expected='parseable ISO end date',observed=end,note='end date invalid'))
    shipping=[market.money(a.get('shippingCost')) for a in data.get('shippingOptions',[]) if a.get('shippingCostType')=='FIXED']
    shipping=[n for n in shipping if n is not None]
    out['fixed_shipping']=min(shipping) if shipping else None
    if not shipping and isinstance(offer.get('shipping'),(int,float)) and not isinstance(offer.get('shipping'),bool) and offer['shipping']>=0:
        # getItem often omits shippingOptions. The Browse search summary for this same item id
        # already supplied a FIXED shipping cost, so delivered price is known from that observation.
        out['fixed_shipping']=offer['shipping']
        out['shipping_basis']='Browse search summary fixed shipping for the same item (getItem omitted shippingOptions)'
    elif not shipping:
        missing.append(_fail(sub_checks,SUB_SHIP_UNKNOWN,'fixed detail shipping not supplied',expected='FIXED shippingCost',observed=None))
    elif abs(min(shipping)-offer['shipping'])>.01:
        bad.append(_fail(sub_checks,SUB_SHIP_MISMATCH,'delivered price changed',expected=offer['shipping'],observed=min(shipping)))
    aspects={variants.clean(a.get('name','')).strip():str(a.get('value','')) for a in data.get('localizedAspects',[])}
    def values(*keys):return ' '.join(aspects.get(k,'') for k in keys).strip()
    v=getattr(ident,'variant',{})
    if getattr(ident,'coverage',False):
        # Coverage identities are model-level (colour/size agnostic) by construction, so the
        # reviewed-variant aspect checks (pinned colour, UK size, style code) do not apply.
        # The title must still re-parse to the same coverage product (checked above), and
        # kids/department contradictions are rejected explicitly.
        _coverage_detail_checks(ident, data, values, bad, missing, sub_checks)
    elif ident.category=='fragrance':
        volume=values('volume','size','unit quantity')
        ml={int(n) for n in re.findall(r'(?<!\d)(\d{1,3})\s*ml\b',volume,re.I)}
        if not ml:missing.append(_fail(sub_checks,SUB_VARIATION,'bottle volume aspect missing',expected=v.get('ml'),observed=volume or None))
        elif ml!={v.get('ml')}:bad.append(_fail(sub_checks,SUB_VARIATION,'bottle volume mismatch',expected=v.get('ml'),observed=sorted(ml)))
        kind=variants.clean(values('type','concentration','formulation'))
        concentration=variants.concentration(kind)
        wanted=v.get('concentration')
        if wanted=='aftershave lotion':
            if not ('aftershave' in kind or 'after shave' in kind):
                missing.append(_fail(sub_checks,SUB_VARIATION,'aftershave type aspect missing',expected='aftershave lotion',observed=kind or None))
            if concentration in ('edt','edp','parfum') or 'balm' in kind:
                bad.append(_fail(sub_checks,SUB_VARIATION,'lotion versus fragrance/balm mismatch',expected='aftershave lotion',observed=kind or concentration))
        elif concentration is None:
            missing.append(_fail(sub_checks,SUB_VARIATION,'concentration aspect missing',expected=wanted,observed=kind or None))
        elif concentration!=wanted:
            bad.append(_fail(sub_checks,SUB_VARIATION,'concentration mismatch',expected=wanted,observed=concentration))
    elif ident.category=='trainers':
        size=values('uk shoe size','uk size')
        nums={float(n) for n in re.findall(r'(?<!\d)\d{1,2}(?:\.5)?(?!\d)',size)}
        if not nums:missing.append(_fail(sub_checks,SUB_VARIATION,'explicit UK size aspect missing',expected=v.get('uk_size'),observed=size or None))
        elif nums!={v.get('uk_size')}:bad.append(_fail(sub_checks,SUB_VARIATION,'UK size mismatch',expected=v.get('uk_size'),observed=sorted(nums)))
        department=variants.clean(values('department','gender')).strip()
        if not department:missing.append(_fail(sub_checks,SUB_VARIATION,'department aspect missing',expected=v.get('department'),observed=None))
        if department and ((v.get('department')=='men' and ('women' in department or 'girl' in department or 'boy' in department)) or (v.get('department')=='women' and department in ('men','mens','male'))):
            bad.append(_fail(sub_checks,SUB_VARIATION,'department mismatch',expected=v.get('department'),observed=department))
        style=values('style code','mpn','manufacturer part number') or str(data.get('mpn') or '')
        if not style:missing.append(_fail(sub_checks,SUB_TITLE_MODEL,'style-colour code aspect missing',expected=v.get('style_code'),observed=None))
        elif not re.search(r'(?<![a-z0-9])'+re.escape(v.get('style_code',''))+r'(?![a-z0-9])',style,re.I):
            bad.append(_fail(sub_checks,SUB_TITLE_MODEL,'style-colour code mismatch',expected=v.get('style_code'),observed=style))
    elif ident.category=='tools':
        included=variants.clean(values('battery included','batteries included','charger included')).strip()
        if re.sub(r'\b(?:not included|not supplied|sold separately|no|false|0)\b','',included).strip():
            bad.append(_fail(sub_checks,SUB_VARIATION,'battery/charger inclusion contradicts bare tool',
                             expected='not included / no battery',observed=included))
        voltage=values('voltage')
        if voltage and not voltage_matches_expected(voltage,18):
            bad.append(_fail(sub_checks,SUB_VARIATION,'tool voltage mismatch',expected=18,observed=voltage))
        model=values('model','mpn','manufacturer part number') or str(data.get('mpn') or '')
        expected=v.get('model','')
        if not model:
            missing.append(_fail(sub_checks,SUB_TITLE_MODEL,'exact tool model aspect missing',expected=expected,observed=None))
        elif not re.search(r'(?<![a-z0-9])'+re.escape(expected)+(r'(?:-XJ)?' if v.get('brand')=='DeWalt' else '')+r'(?![-a-z0-9])',model,re.I):
            bad.append(_fail(sub_checks,SUB_TITLE_MODEL,'tool model mismatch',expected=expected,observed=model))
    elif ident.category=='tech':
        model=values('model','mpn','manufacturer part number') or str(data.get('mpn') or '')
        compact=lambda s:re.sub(r'[^a-z0-9]','',s.lower())
        if not model:
            missing.append(_fail(sub_checks,SUB_TITLE_MODEL,'model aspect missing',expected=v.get('model'),observed=None))
        elif not re.search(r'(?<![a-z0-9])'+r'[\s-]*'.join(re.escape(c) for c in compact(v.get('model','')))+r'(?![a-z0-9])',model,re.I) and compact(model)!=compact(v.get('manufacturer_model','')):
            bad.append(_fail(sub_checks,SUB_TITLE_MODEL,'model aspect mismatch',expected=v.get('model'),observed=model))
        declared_mpn=str(data.get('mpn') or values('mpn','manufacturer part number')).strip()
        if v.get('manufacturer_model') and declared_mpn and compact(declared_mpn) not in (compact(v['manufacturer_model']),compact(v['model'])):
            bad.append(_fail(sub_checks,SUB_TITLE_MODEL,'manufacturer MPN requires exact variant verification; suffix not inferred',
                             expected=v.get('manufacturer_model'),observed=declared_mpn))
        colour=variants.clean(values('colour','color') or str(data.get('color') or '')).strip()
        if not colour:
            missing.append(_fail(sub_checks,SUB_VARIATION,'colour aspect missing',expected=v.get('colour'),observed=None))
        elif colour not in (v.get('colour'), 'blue' if v.get('colour')=='glass blue' else v.get('colour')):
            bad.append(_fail(sub_checks,SUB_VARIATION,'colour mismatch',expected=v.get('colour'),observed=colour))
    out['status']='conflict' if bad else 'incomplete' if missing else 'verified_fields'
    out['reasons']=bad+missing
    out['sub_checks']=sub_checks
    out['meaning']='Declared listing fields checked, NOT authenticity, sold evidence or checkout guarantee'
    # Inventory of fields already returned by this getItem payload (no refetch).
    present=[];absent=[]
    for label,ok in (
        ('title',bool(data.get('title'))),
        ('conditionId',data.get('conditionId') is not None),
        ('price',bool(data.get('price'))),
        ('shippingOptions',bool(data.get('shippingOptions'))),
        ('estimatedAvailabilities',bool(data.get('estimatedAvailabilities'))),
        ('localizedAspects',bool(data.get('localizedAspects'))),
        ('mpn',bool(data.get('mpn'))),
        ('gtin',bool(data.get('gtin'))),
        ('itemEndDate',bool(data.get('itemEndDate'))),
    ):
        (present if ok else absent).append(label)
    out['getitem_fields_present']=present
    out['getitem_fields_missing']=absent
    return out

def _coverage_detail_checks(ident, data, values, bad, missing, sub_checks):
    """Detail checks for model-level coverage identities (trainers/tech/tools/fragrance)."""
    v = getattr(ident, 'variant', {}) or {}
    cat = ident.category
    title = str(data.get('title') or '')
    if cat in ('trainers', 'sportswear'):
        department = variants.clean(values('department', 'gender')).strip()
        kids = bool(re.search(r'\b(?:kids?|children|child|boys?|girls?|infants?|toddlers?|junior|youth)\b', department + ' ' + variants.clean(title)))
        if kids:
            bad.append(_fail(sub_checks, SUB_VARIATION, 'kids/junior listing contradicts adult trainer identity',
                             expected='adult ' + str(v.get('department', 'not stated')), observed=department or title))
        want = v.get('department')
        if department and want in ('men', 'women'):
            if (want == 'men' and re.search(r'\bwomen|\bladies', department)) or (want == 'women' and department in ('men', 'mens', 'male')):
                bad.append(_fail(sub_checks, SUB_VARIATION, 'department mismatch', expected=want, observed=department))
    elif cat == 'tech':
        model = values('model', 'mpn', 'manufacturer part number') or str(data.get('mpn') or '')
        compact = lambda s: re.sub(r'[^a-z0-9]', '', str(s).lower())
        want = compact(v.get('model', ''))
        if not model:
            missing.append(_fail(sub_checks, SUB_TITLE_MODEL, 'model aspect missing', expected=v.get('model'), observed=None))
        elif want and want not in compact(model) and want not in compact(title):
            bad.append(_fail(sub_checks, SUB_TITLE_MODEL, 'model aspect mismatch', expected=v.get('model'), observed=model))
    elif cat == 'tools':
        included = variants.clean(values('battery included', 'batteries included', 'charger included')).strip()
        if v.get('contents') == 'bare tool' and re.sub(r'\b(?:not included|not supplied|sold separately|no|false|0)\b', '', included).strip():
            bad.append(_fail(sub_checks, SUB_VARIATION, 'battery/charger inclusion contradicts bare tool',
                             expected='not included / no battery', observed=included))
        model = values('model', 'mpn', 'manufacturer part number') or str(data.get('mpn') or '')
        code = str(v.get('code', '')).lower()
        if model and code and code not in re.sub(r'[^a-z0-9]', '', model.lower()) and code not in re.sub(r'[^a-z0-9]', '', title.lower()):
            bad.append(_fail(sub_checks, SUB_TITLE_MODEL, 'tool model mismatch', expected=v.get('code'), observed=model))
    elif cat == 'fragrance':
        volume = values('volume', 'size', 'unit quantity')
        ml = {float(n) for n in re.findall(r'(?<!\d)(\d{1,3}(?:\.\d)?)\s*ml\b', volume, re.I)}
        try:
            want_ml = float(v.get('ml'))
        except (TypeError, ValueError):
            want_ml = None
        if ml and want_ml is not None and ml != {want_ml}:
            bad.append(_fail(sub_checks, SUB_VARIATION, 'bottle volume mismatch', expected=v.get('ml'), observed=sorted(ml)))
        kind = variants.clean(values('type', 'concentration', 'formulation'))
        concentration = variants.concentration(kind)
        if concentration and v.get('concentration') and concentration != v.get('concentration'):
            bad.append(_fail(sub_checks, SUB_VARIATION, 'concentration mismatch', expected=v.get('concentration'), observed=concentration))


def map_reason_to_sub_check(reason):
    """Fallback mapper for cached detail rows written before sub_checks existed."""
    text=str(reason or '')
    rules=(
        (SUB_CONDITION,('condition missing','condition not NEW')),
        (SUB_PRICE,('price changed or currency unknown',)),
        (SUB_SHIP_UNKNOWN,('fixed detail shipping not supplied',)),
        (SUB_SHIP_MISMATCH,('delivered price changed',)),
        (SUB_AVAIL,('out of stock','current availability not supplied','ended')),
        (SUB_TITLE_MODEL,('detail title contradicts exact identity','exact tool model aspect missing','tool model mismatch','model aspect missing','model aspect mismatch','style-colour code','manufacturer MPN')),
        (SUB_VARIATION,('variation listing','bottle volume','concentration','aftershave','UK size','department','battery/charger','tool voltage','colour')),
    )
    for name,needles in rules:
        if any(n.lower() in text.lower() for n in needles):
            return name
    return SUB_OTHER

def inspect_snapshot(snapshot,ident,state,when):
    """Queue risky exact identities for deferred slot allocation (Option B).

    Cache hits remain free and are applied immediately. Actual getItem grants
    happen in flush_slot_allocation after enrich finishes collecting demand.
    """
    if not risky(ident) or not snapshot.get('offers'):
        _record_slot_event({'phase':'inspect_skip','category':getattr(ident,'category',None),'identity':getattr(ident,'match',None),
            'getitem_requested':False,'getitem_granted':False,'slot_index':None,
            'denial_reason':'not_risky_lowest' if ident and not risky(ident) else 'other',
            'note':'not risky or no comparator offers','comparator_item_id':None})
        return snapshot
    low=min(snapshot['offers'],key=lambda o:o['listed_total'])
    cache=state.setdefault('item_detail_cache',{})
    key=low['item_id']+'::'+ident.match
    cached=cache.get(key)
    try:fresh=0<=(when-dt.datetime.fromisoformat(cached['observed_at'])).total_seconds()<TTL_MINUTES*60
    except (TypeError,KeyError,ValueError):fresh=False
    run=state.setdefault('detail_run',{'calls':0,'cached':0,'errors':[],'reserved_tools':TOOL_SLOTS_RESERVED_DEFAULT})
    if 'reserved_tools' not in run:run['reserved_tools']=TOOL_SLOTS_RESERVED_DEFAULT
    if fresh and cached.get('checked_item_price') not in (None,low['item_price']):fresh=False
    event={'phase':'inspect','category':ident.category,'identity':ident.match,'comparator_item_id':low.get('item_id'),
           'comparator_url':low.get('url'),'cache_key':key,'tool_slots_reserved':run.get('reserved_tools'),
           'calls_before':run.get('calls',0),'slot_limit':LIMIT,'near_publish':_near_publish_pending(snapshot)}
    if fresh:
        run['cached']=run.get('cached',0)+1
        event.update(getitem_requested=True,getitem_granted=False,slot_index=None,denial_reason='cache_hit',note='fresh cached detail reused')
        _record_slot_event(event)
        if cached.get('status')=='verified_fields' and cached.get('checked_item_price') not in (None,low['item_price']):
            cached={**cached,'status':'price_changed'}
        cache=dict(sorted(cache.items(),key=lambda x:x[1].get('observed_at',''),reverse=True)[:400]);state['item_detail_cache']=cache
        return {**snapshot,'detail_required':True,'lowest_detail':cached,'detail_status':cached['status']}

    # Post-flush: do not reopen the demand window; return pending without re-queue.
    if state.get('detail_demands_closed'):
        cached={'status':'awaiting_detail_budget','reasons':['Bounded getItem verification pending; cheap ask retained, not replaced by higher prices'],
                 'sub_checks':[{'sub_check_failed':SUB_OTHER,'expected':'verified_fields within detail budget','observed':'awaiting_detail_budget','reason':'Bounded getItem verification pending; cheap ask retained, not replaced by higher prices','note':'detail allocation window closed this scan'}]}
        return {**snapshot,'detail_required':True,'lowest_detail':cached,'detail_status':cached['status']}

    # Defer grant to flush_slot_allocation (category rotation). Record demand only.
    _queue_demand(state, ident, low, snapshot, when, key)
    cached={'status':'awaiting_detail_budget','reasons':['Bounded getItem verification pending; cheap ask retained, not replaced by higher prices'],
             'sub_checks':[{'sub_check_failed':SUB_OTHER,'expected':'verified_fields within detail budget','observed':'awaiting_detail_budget','reason':'Bounded getItem verification pending; cheap ask retained, not replaced by higher prices','note':'queued for category rotation; not a parser failure'}]}
    # Event for the grant/deny is recorded at flush time; do not double-count here.
    return {**snapshot,'detail_required':True,'lowest_detail':cached,'detail_status':cached['status']}


def for_acquisition(snapshot,raw,ident,state,when):
    """Verify the actual independent low after own-listing/seller exclusion."""
    from . import asking
    if not risky(ident):return snapshot
    ids={asking.item_id(v) for v in [raw.get('url'),raw.get('acquisition_url'),raw.get('ebay_item_id')] if asking.item_id(v)}
    seller=str(raw.get('acquisition_seller') or '').casefold()
    independent=[o for o in snapshot.get('offers',[]) if asking.item_id(o.get('item_id')) not in ids and not (seller and str(o.get('seller') or '').casefold()==seller)]
    checked=inspect_snapshot({**snapshot,'offers':independent},ident,state,when)
    return {**snapshot,**{k:checked[k] for k in ('detail_required','lowest_detail','detail_status') if k in checked}}

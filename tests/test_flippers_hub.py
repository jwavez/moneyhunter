"""Flippers Hub upgrade contracts: tiers, postage, demand, sources, routing and cards. Offline only."""
import contextlib, copy, datetime as dt, io, json, os, tempfile, unittest
from unittest.mock import patch
from moneyhunter import asking, config as C, discord, fees, flippers, hub, market, postage, research_budget, tcg, tiers as T, watch_priority
from moneyhunter.scanners import ebay, hotukdeals
from tests.test_asking_estimates import RAW, NOW, offer, snap

STATS = {'A': 0, 'B': 0, 'R': 0, 'errors': [], 'scanned': 1, 'priced': 0, 'unpriced': 1, 'affordable': 0}


def row(cost=5, sale=50, n=6, **kw):
    raw = {**RAW, 'price': cost, 'inbound_delivery': 0, 'heat': 0, **kw}
    raw['ask_estimate'] = asking.estimate(raw, snap([offer(i, sale + i) for i in range(n)]), NOW)
    return raw


def route(rows, seen=(), hooks=None, state=None, drops=None, status='live'):
    calls = []
    def send(ch, cards, *a, **kw):
        if any(e.get('_mh_product_card') for e in cards): assert discord.build_payload(cards) is not None, ch
        calls.append((ch, cards)); return 204
    stats = dict(STATS)
    env = {'MONEYHUNTER_WEBHOOKS': json.dumps(hooks or {})}
    with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, env), patch.object(hub, 'PRICES', td + '/p.json'), \
         patch.object(hub, 'send', side_effect=send), patch.object(hub, 'acquisition_status', return_value=status), \
         patch.object(hub, 'read_prices', return_value={}), patch.object(hub, 'price_drops', return_value=(drops or [], {})), \
         contextlib.redirect_stdout(io.StringIO()):
        keys = hub.route(rows, [], stats, [], set(seen), dry=False, state=state)
    return calls, keys, stats


class Tiers(unittest.TestCase):
    def test_bands_and_rules(self):
        self.assertEqual(T.tier_for(99.99).key, 'under-100'); self.assertEqual(T.tier_for(100).key, 'under-100')
        self.assertEqual(T.tier_for(100.01).key, 'under-250'); self.assertEqual(T.tier_for(500).key, 'under-500')
        self.assertEqual(T.tier_for(1000).key, 'under-1000'); self.assertIsNone(T.tier_for(1000.01)); self.assertIsNone(T.tier_for(0))
        self.assertTrue(T.passes(10, 50)); self.assertFalse(T.passes(9.99, 40)); self.assertFalse(T.passes(12, 80))  # 15% < 20%
        self.assertTrue(T.passes(20, 130)); self.assertFalse(T.passes(19.99, 130))
        self.assertTrue(T.passes(35, 290)); self.assertTrue(T.passes(60, 600)); self.assertFalse(T.passes(59, 600))
        self.assertEqual(C.MAX_PURCHASE, 1000)
        self.assertEqual([(t.min_profit, t.min_roi) for t in T.TIERS], [(10, .20), (20, .15), (35, .12), (60, .10)])

    def test_near_miss_is_positive_profit_below_the_rule_only(self):
        self.assertTrue(T.near_miss(6, 60)); self.assertFalse(T.near_miss(10, 50)); self.assertFalse(T.near_miss(-1, 50))
        self.assertFalse(T.near_miss(1.5, 10)); self.assertEqual(T.shortfall(6, 60), (4.0, 10.0))

    def test_max_landed_buy_passes_its_own_tier(self):
        for proceeds in (30, 130, 300, 700, 1200):
            c = T.max_landed_buy(proceeds)
            if c: self.assertTrue(T.passes(round(proceeds - c, 2), c), proceeds)


class Postage(unittest.TestCase):
    def test_parcel_bands_by_type_and_lego_pieces(self):
        self.assertEqual(postage.band('gaming', 'EA FC 26 PS5')[0], 'letter')
        self.assertEqual(postage.band('gaming', 'Resident Evil Requiem Xbox Series X')[0], 'letter')
        self.assertEqual(postage.band('gaming', 'PS5 Pro console 2TB')[0], 'xl')
        self.assertEqual(postage.band('gaming', 'Nintendo Switch 2 console')[0], 'medium')
        self.assertEqual(postage.band('gaming', 'DualSense controller')[0], 'small')
        self.assertEqual(postage.band('lego', 'LEGO 10316 Rivendell 6181 pieces')[0], 'xl')
        self.assertEqual(postage.band('lego', 'LEGO 40674 Stitch 250 pcs')[0], 'small')
        self.assertEqual(postage.band('lego', 'LEGO 60400', 20)[0], 'small')
        self.assertEqual(postage.band('tools', 'Makita DHP485Z body only')[0], 'large')
        self.assertEqual(postage.band('tools', 'DeWalt DCK266P2 twin pack kit')[0], 'xl')
        self.assertEqual(postage.band('tcg', 'Pokemon Prismatic Evolutions Booster Box')[0], 'medium')

    def test_service_follows_sale_value_with_cover(self):
        self.assertIn('Evri', postage.quote('gaming', 'game', 15)['service'])
        self.assertEqual(postage.quote('gaming', 'game', 50)['cost'], C.PARCEL_BANDS['letter'][3])
        self.assertIn('uninsured', postage.quote('tech', 'headphones', 200)['service'])
        self.assertIn('£750', postage.quote('tech', 'headphones', 400)['service'])
        self.assertIn('£1,000', postage.quote('gaming', 'PS5 Pro console 2TB', 900)['service'])
        self.assertEqual(C.POSTAGE_CHECKED, '2026-12-06'); self.assertTrue(all(s.startswith('https://') for s in C.POSTAGE_SOURCES.values()))


class Reconciliation(unittest.TestCase):
    def test_card_numbers_reconcile_to_the_penny(self):
        for cost, sale in ((5, 50), (30, 64), (180, 260), (420, 520), (700, 850)):
            r = row(cost, sale); x = flippers.maths(r)
            self.assertAlmostEqual(round(x['sale'] - x['fee'] - x['postage'] - x['packaging'] - x['returns'] - x['cost'], 2), x['net'], places=2, msg=(cost, sale))
            self.assertEqual(x['net'], r['ask_estimate']['net'])
            if x['net'] > 0 and T.passes(x['net'], x['cost']):
                e = flippers.card(r, 'deal', NOW); txt = json.dumps(e, ensure_ascii=False)
                for v in ('sale', 'fee', 'postage', 'packaging', 'returns', 'cost'): self.assertIn(f"£{x[v]:.2f}", txt, v)

    def test_tcg_fee_row(self):
        self.assertEqual(fees.EBAY_BUSINESS_FVF['tcg'], [(None, 0.109)])
        self.assertEqual(fees.net_profit(100, 50, 'ebay_business', 'tcg', 3, .5, .03).platform_fee,
                         fees.net_profit(100, 50, 'ebay_business', 'lego', 3, .5, .03).platform_fee)


class Demand(unittest.TestCase):
    def test_levels(self):
        self.assertEqual(asking.demand(4, {})['level'], 'low')
        self.assertEqual(asking.demand(12, {})['level'], 'high')
        s = {'demand_detail': {'availability': [{'estimatedSoldQuantity': 25}]}}
        self.assertEqual(asking.demand(6, s)['level'], 'high')
        s = {'demand_detail': {'availability': [{'estimatedSoldQuantity': 0}]}}
        self.assertEqual(asking.demand(6, s)['level'], 'low')

    def test_low_demand_is_research_only(self):
        raw = {**RAW, 'price': 5, 'inbound_delivery': 0}
        s = snap([offer(i, 50 + i) for i in range(6)]); s['demand_detail'] = {'availability': [{'estimatedSoldQuantity': 0}]}
        m = asking.estimate(raw, s, NOW); self.assertFalse(m['estimated_opportunity']); self.assertFalse(m['near_miss'])
        calls, keys, _ = route([{**raw, 'heat': 0, 'ask_estimate': m}])
        self.assertFalse(any(e.get('_mh_hub_kind') for _, cards in calls for e in cards))


class Sources(unittest.TestCase):
    def test_tcg_identity_rejects_singles_and_foreign(self):
        i = tcg.identity('Pokemon TCG Prismatic Evolutions Elite Trainer Box')
        self.assertIsNotNone(i)
        self.assertTrue(tcg.matches('Pokémon Prismatic Evolutions Elite Trainer Box ETB New Sealed', i))
        for t in ('Pokemon Prismatic Evolutions Booster Bundle', 'Pokemon Prismatic Evolutions Elite Trainer Box Japanese',
                  'Pokemon Prismatic Evolutions Pokemon Center Elite Trainer Box', '2x Pokemon Prismatic Evolutions Elite Trainer Box'):
            self.assertFalse(tcg.matches(t, i), t)

    def test_junk_comparators_are_filtered(self):
        ident = market.identity({'category': 'tech', 'title': 'Sony WH-1000XM5 Wireless Headphones Black', 'price': 200})
        for t in ('Sony WH1000XM5 Black Replacement Ear Pads', 'Sony WH1000XM5 Black case only', 'Sony WH1000XM5 Black spares or repair'):
            self.assertFalse(market.matches(t, ident), t)

    def test_cross_border_and_home_delivery(self):
        self.assertEqual(hotukdeals.cross_border('LEGO 10316', 'Amazon France'), 'France')
        self.assertIsNone(hotukdeals.cross_border('LEGO 10316', 'Smyths Toys'))
        self.assertEqual(hotukdeals.retailer_home_delivery('Very'), 3.99)

    def test_expiry_is_scoped_to_this_thread(self):
        url = 'https://www.hotukdeals.com/deals/x-4567890'
        html = '{"threadId":"1111111","isExpired":false} ... {"threadId":"4567890","isExpired":true} {"threadId":"222","isExpired":false}'
        self.assertEqual(hotukdeals.expiry_from_html(html, url), 'expired')
        self.assertEqual(hotukdeals.expiry_from_html('no flag', url), 'unknown')

    def test_widened_feeds_exclude_used_stock(self):
        paths = [p for ps in C.FEEDS.values() for p in ps]
        self.assertGreaterEqual(len(paths), 40); self.assertNotIn('tag/amazon-warehouse', paths)
        self.assertFalse(C.EBAY_ACQUISITION_ENABLED)

    def test_watchlist_priority_only(self):
        lego = C.RETIRING_LEGO[0]
        self.assertIn('Retiring LEGO', watch_priority.match({'category': 'lego', 'title': f'LEGO {lego} Set'}))
        self.assertIsNone(watch_priority.match({'category': 'lego', 'title': 'LEGO 99999 Set'}))


class RateLimits(unittest.TestCase):
    def payload(self, limit=5000, remaining=4900):
        return {'rateLimits': [{'apiName': 'Browse', 'resources': [{'name': 'buy.browse', 'rates': [{'limit': limit, 'remaining': remaining, 'count': limit - remaining, 'timeWindow': 86400, 'reset': '2026-12-07T08:00:00Z'}]}]}]}

    def test_cap_from_confirmed_allotment_with_margin(self):
        rl = ebay.parse_rate_limits(self.payload())
        self.assertEqual(rl['limit'], 5000)
        self.assertEqual(research_budget.effective_limit({'ebay_rate_limit': rl}), 4250)
        self.assertEqual(research_budget.effective_limit({}), 800)
        self.assertEqual(research_budget.effective_limit({'ebay_rate_limit': {'limit': 10000, 'time_window': 86400}}), 4500)

    def test_reported_remaining_guard(self):
        state = {'ebay_rate_limit': {'limit': 5000, 'remaining': 300, 'calls_at_probe': 0, 'probe_day': NOW.date().isoformat(), 'time_window': 86400}}
        research_budget.configure(state)
        try:
            self.assertTrue(research_budget.reserve(state, NOW, 'x'))
            state['browse_usage']['calls'] = 60
            self.assertFalse(research_budget.reserve(state, NOW, 'x'))
        finally:
            research_budget.configure({})


class Router(unittest.TestCase):
    def test_loss_rows_never_posted_anywhere(self):
        calls, keys, stats = route([row(60, 50)], hooks={k: 'https://discord.invalid/' + k for k in flippers.CHANNELS})
        self.assertFalse(any(e.get('_mh_product_card') for _, cards in calls for e in cards))
        self.assertEqual(stats['flippers_hub']['loss_or_skip_held'], 1)

    def test_each_tier_gets_exactly_one_budget_channel(self):
        hooks = {k: 'https://discord.invalid/' + k for k in flippers.CHANNELS}
        for cost, sale, tier in ((5, 50, 'under-100'), (150, 230, 'under-250'), (300, 420, 'under-500'), (600, 780, 'under-1000')):
            r = row(cost, sale)
            if not r['ask_estimate']['estimated_opportunity']: continue
            calls, _, _ = route([r], hooks=hooks)
            budget = [c for c, cards in calls if c.startswith('under-') and cards[0].get('_mh_hub_kind')]
            self.assertEqual(budget, [tier], (cost, sale))
            self.assertIn('games-consoles', [c for c, _ in calls])

    def test_near_miss_routes_to_near_misses_only(self):
        r = row(30, 50)
        m = r['ask_estimate']
        self.assertTrue(m['near_miss'], (m['net'], m['roi'])); self.assertFalse(m['estimated_opportunity'])
        calls, keys, _ = route([r], hooks={'near-misses': 'x', 'under-100': 'y'})
        kinds = [(c, cards[0]['_mh_hub_kind']) for c, cards in calls if cards[0].get('_mh_hub_kind')]
        self.assertEqual(kinds, [('near-misses', 'near')]); self.assertTrue(any(k.startswith('nm:v1:') for k in keys))
        self.assertIn('NEAR MISS', calls[0][1][0]['author']['name'])

    def test_ebay_merchant_deals_are_never_posted(self):
        r = row(5, 50, merchant='eBay', ebay_item_id='v1|1|0')
        self.assertIsNone(flippers.kind(r))

    def test_dedupe_expiry_and_unknown_retry(self):
        r = row(5, 50)
        _, keys, _ = route([r]); self.assertTrue(keys)
        calls, again, _ = route([r], seen=keys); self.assertFalse(any(k.startswith('deal:') for k in again))
        for status in ('expired', 'unknown'):
            calls, keys2, st = route([r], status=status)
            self.assertFalse(any(k.startswith('deal:') for k in keys2)); self.assertFalse(any(cards[0].get('_mh_hub_kind') for _, cards in calls))

    def test_price_drop_only_for_qualified_or_near(self):
        good, bad = row(5, 50), row(60, 50, url='https://www.hotukdeals.com/deals/synthetic-loss')
        calls, _, _ = route([good, bad], hooks={'price-drops': 'x'}, drops=[(good, {'price': 9, 'ts': '2026-12-01'}), (bad, {'price': 90, 'ts': '2026-12-01'})])
        drops = [cards[0] for c, cards in calls if c == 'price-drops']
        self.assertEqual(len(drops), 1); self.assertIn('PRICE DROP', drops[0]['author']['name']); self.assertIn('£9.00 → £5.00', drops[0]['description'])

    def test_daily_once_per_day_and_no_stacking_into_fallback(self):
        state = {}
        with patch.object(flippers, 'daily_due', return_value=True):
            calls, keys, _ = route([row(5, 50)], hooks={'opportunities': 'x'}, state=state)
        authors = [cards[0].get('author', {}).get('name', '') for _, cards in calls]
        self.assertEqual(sum('DAILY BRIEFING' in a for a in authors), 1)
        self.assertEqual(sum('DAILY SUMMARY' in a for a in authors), 0)  # no 4 tier copies stacked into the shared fallback
        self.assertTrue(any(k.startswith('hubday:') for k in keys))
        with patch.object(flippers, 'daily_due', return_value=True):
            calls, _, _ = route([], hooks={k: 'x' for k in flippers.CHANNELS}, state=state)
        self.assertEqual(sorted(c for c, _ in calls if c.startswith('under-')), ['under-100', 'under-1000', 'under-250', 'under-500'])
        uk = dt.datetime(2026, 12, 6, 7, 30, tzinfo=dt.timezone.utc)
        self.assertFalse(flippers.daily_due(set(), uk)); self.assertTrue(flippers.daily_due(set(), uk + dt.timedelta(hours=1)))
        self.assertFalse(flippers.daily_due({'hubday:2026-12-06'}, uk + dt.timedelta(hours=1)))

    def test_digest_command_is_retired(self):
        from moneyhunter import cli
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch.object(hub, 'send', side_effect=AssertionError('no send')): cli.cmd_digest(type('A', (), {'deals': 'x', 'dry_run': False})())
        self.assertIn('retired', out.getvalue())


class Card(unittest.TestCase):
    def test_premium_card_within_discord_limits(self):
        r = row(5, 50, merchant='Amazon France', cross_border='France')
        e = flippers.card(r, 'deal', NOW); p = discord.build_payload([e])
        self.assertIsNotNone(p); emb = p['embeds'][0]
        self.assertLessEqual(len(emb['title']), 256); self.assertLessEqual(len(emb['description']), 4096)
        self.assertTrue(all(len(f['value']) <= 1024 and len(f['name']) <= 256 for f in emb['fields']))
        self.assertLessEqual(len(emb['title']) + len(emb['description']) + sum(len(f['name']) + len(f['value']) for f in emb['fields']) + len(emb['footer']['text']) + len(emb['author']['name']), 6000)
        self.assertEqual(emb['color'], C.HUB_TIER_COLOURS['under-100'])
        for s in ('BUY £', 'SELL £', 'PROFIT', 'ROI', '💡'): self.assertIn(s, emb['description'])
        self.assertTrue(any(f['value'].startswith('||') for f in emb['fields']))
        self.assertIn('France', json.dumps(emb, ensure_ascii=False))
        e2 = flippers.card(row(5, 50, merchant='Amazon Germany'), 'deal', NOW)   # flag derived even when not pre-set
        self.assertIn('Germany', e2['fields'][3]['value']); self.assertIn('import charges', e2['footer']['text'])
        self.assertNotIn('_mh_', json.dumps(p))

    def test_details_button_only_when_page_base_set(self):
        r = row(5, 50)
        self.assertFalse(any(b['label'] == 'Full maths' for b in flippers.buttons(r)[0]['components']))
        with patch.dict(os.environ, {'MH_DETAILS_PAGE_BASE': 'https://worker.example.workers.dev'}):
            self.assertTrue(any(b['label'] == 'Full maths' and '/deal/' in b['url'] for b in flippers.buttons(r)[0]['components']))


if __name__ == '__main__': unittest.main()


class CaptureDelivery(unittest.TestCase):
    def test_captured_very_cc_row_gets_home_delivery(self):
        from moneyhunter.scanners import capture
        now = dt.datetime.now(dt.timezone.utc)
        item = {"kind": "feed_offer_only", "title": "LEGO City Classic Beach Tram 60506 - W/Code - Free C&C", "url": "https://www.hotukdeals.com/deals/lego-beach-tram-5056050",
                "price": 43.2, "category": "lego", "merchant": "Very", "published_at": now.isoformat(), "last_seen": now.isoformat(), "first_seen": now.isoformat()}
        payload = json.dumps({"schema_version": 1, "kind": "feed_capture_only", "items": [item]}).encode()
        class R(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): return False
        with patch.dict(os.environ, {"MONEYHUNTER_CAPTURE_URL": capture.URL}), patch.object(capture, "urlopen", return_value=R(payload)):
            rows = capture.scan(log=lambda m: None, when=now)
        self.assertEqual(rows[0]["inbound_delivery"], 3.99); self.assertIn("C&C not assumed", rows[0]["inbound_delivery_basis"])
        self.assertEqual(rows[0]["click_collect"]["cost"], 0.0)

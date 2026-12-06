"""Dec 2026 profit-accuracy audit: fee rows, inbound delivery parsing, single sale basis,
multi-channel assumptions, card header and Discord size limits. Synthetic data only."""
import datetime as dt
import json
import unittest
from moneyhunter import asking, channels, config as C, daily_digest as DD, discord as D, fees
from moneyhunter.scanners.hotukdeals import delivery_info, delivery_cost

NOW = dt.datetime.now(dt.timezone.utc)


def offer(i, total, ship=4.0, **kw):
    return {"item_id": f"v1|{223456789000+i}|0", "url": f"https://www.ebay.co.uk/itm/{223456789000+i}",
            "seller": f"seller-{i}", "country": "GB", "currency": "GBP", "declared_condition": "new",
            "title": "x", "item_price": round(total - ship, 2), "shipping": ship, "listed_total": total, **kw}


def snap(offers, cat="lego"):
    return {"kind": "active_ask", "query": "q", "category": cat, "observed_at": NOW.isoformat(), "offers": offers}


def est(raw, offers, cat=None):
    return asking.estimate(raw, snap(offers, cat or raw["category"]), NOW)


class FeeRows(unittest.TestCase):
    def test_headphones_are_6_9_not_everything_else_12_9(self):
        self.assertEqual(fees.fee_category("tech", "Sony WH-1000XM5 Wireless Noise Cancelling Headphones"), "tech_6_9")
        self.assertEqual(fees.fee_category("tech", "Apple AirPods Pro 2"), "tech_6_9")
        self.assertEqual(fees.fee_category("tech", "JBL Flip 6 Bluetooth speaker"), "tech")
        # £100 delivered: (6.9% + 0.35%) * 100 + £0.40, +20% VAT
        self.assertEqual(fees.ebay_business_fee(100, "tech_6_9"), round((6.9 + .35 + .40) * 1.2, 2))
        self.assertEqual(fees.ebay_business_fee(100, "tech"), round((9.9 + .35 + .40) * 1.2, 2))
        self.assertLess(fees.ebay_business_fee(100, "tech"), fees.ebay_business_fee(100, "default"))

    def test_console_band_and_games_stay_9_9(self):
        self.assertEqual(fees.fee_category("gaming", "PS5 Slim Digital Console"), "gaming_console")
        self.assertEqual(fees.fee_category("gaming", "DualSense controller for PS5 console"), "gaming")
        self.assertEqual(fees.fee_category("gaming", "Astro Bot (PS5)"), "gaming")
        self.assertAlmostEqual(fees.ebay_business_fee(500, "gaming_console"), round((400*.069 + 100*.02 + .40 + 500*.0035)*1.2, 2))

    def test_trainers_7_percent_tests_item_price_excluding_postage(self):
        post = C.postage_for("trainers")
        # £102 delivered with our postage => item price under £100 => 11.9% on the total
        n = fees.net_profit(102, 0, "ebay_business", "trainers", post, 0, 0)
        self.assertEqual(n.platform_fee, round((102*.119 + .40 + 102*.0035)*1.2, 2))
        n = fees.net_profit(100 + post + 1, 0, "ebay_business", "trainers", post, 0, 0)
        total = 100 + post + 1
        self.assertEqual(n.platform_fee, round((total*.07 + .40 + total*.0035)*1.2, 2))

    def test_lego_fee_unchanged_and_vat_once(self):
        n = fees.net_profit(97.28, 98.99, "ebay_business", "lego", 4.79, .5, .03)
        self.assertEqual((n.platform_fee, n.returns_allowance, n.net), (13.61, 2.92, -23.53))
        self.assertEqual(n.platform_fee, round((97.28*.109 + .40 + 97.28*.0035)*1.2, 2))


class InboundDelivery(unittest.TestCase):
    def test_free_click_and_collect_is_recorded_but_not_assumed_as_delivery(self):
        from moneyhunter.scanners.hotukdeals import click_collect_info, retailer_home_delivery
        t = "LEGO 75439 Darth Vader Bust £32.40 W/Code Free C&C @ Very"
        self.assertEqual(click_collect_info(t), (0.0, "free click & collect, collection required"))
        self.assertEqual(delivery_info(t, "", 32.4), (None, None))   # a reseller pays home delivery
        self.assertEqual(retailer_home_delivery("Very"), 3.99)
        self.assertIsNone(retailer_home_delivery("Smyths Toys"))

    def test_paid_click_and_collect(self):
        from moneyhunter.scanners.hotukdeals import click_collect_info
        self.assertEqual(click_collect_info("Astro Bot - PS5 (£2.95 C&C)")[0], 2.95)
        self.assertIsNone(delivery_info("Astro Bot - PS5 (£2.95 C&C)", "", 29.99)[0])

    def test_including_delivery_only_when_amount_is_the_deal_price(self):
        self.assertEqual(delivery_info("Skullcandy Now £18.34 including delivery", "", 18.34),
                         (0.0, "price stated as including delivery"))
        self.assertEqual(delivery_info("Thing £10 including delivery", "", 12), (None, None))

    def test_conditional_and_unstated_stay_unknown(self):
        for t in ("Free delivery over £50", "Free C&C for members", "LEGO Mario Kart W/Code", "c&c only"):
            self.assertIsNone(delivery_cost(t), t)


RAW = {"title": "LEGO 21368 Snoopy's Doghouse", "url": "https://www.hotukdeals.com/deals/synthetic-snoopy",
       "category": "lego", "price": 30.0, "inbound_delivery": 0.0, "inbound_delivery_basis": "free click & collect, collection required",
       "online_eligible": True, "merchant": "Very"}


class SingleSaleBasis(unittest.TestCase):
    def offers(self, low=64.0):
        return [offer(i, low + i * .5) for i in range(6)]

    def test_net_is_at_listing_and_conservative_is_only_a_downside(self):
        m = est(RAW, self.offers())
        self.assertEqual(m["suggested_listing"], 63.99)
        self.assertEqual(m["outbound_postage"], C.postage_for("lego", RAW["title"], 63.99))
        want = fees.net_profit(63.99, 30.0, "ebay_business", "lego", m["outbound_postage"], C.PACKAGING, C.RETURNS_ALLOWANCE)
        self.assertEqual(m["net"], want.net); self.assertEqual(m["fees"], want.platform_fee)
        down = fees.net_profit(m["estimated_resale"], 30.0, "ebay_business", "lego", m["outbound_postage"], C.PACKAGING, C.RETURNS_ALLOWANCE)
        self.assertEqual(m["net_conservative"], down.net)
        self.assertGreater(m["net"], m["net_conservative"])

    def test_stress_is_10_percent_from_listing_not_from_cut_target(self):
        m = est(RAW, self.offers())
        self.assertEqual(m["review_stress_sale"], 57.59)  # floor(63.99*0.9)

    def test_loss_stays_a_loss(self):
        m = est({**RAW, "price": 98.99, "inbound_delivery": None}, [offer(i, 100.29 + i) for i in range(6)])
        self.assertLess(m["net_before_unknown_delivery"], 0)
        self.assertFalse(m["estimated_opportunity"]); self.assertFalse(m["worth_reviewing"])

    def test_card_summary_header(self):
        m = est(RAW, self.offers())
        s = m["card_summary"]
        for part in ("BUY £30.00 incl. delivery (free click & collect, collection required)", "SELL £63.99 (eBay, business fees)",
                     f"FEES £{m['fees']:.2f}", f"POSTAGE+PACK £{m['outbound_postage'] + C.PACKAGING:.2f}", f"ROI {m['roi']:.0f}%"):
            self.assertIn(part, s)
        u = est({**RAW, "inbound_delivery": None}, self.offers())
        self.assertIn("delivery UNKNOWN", u["card_summary"]); self.assertIn("(upper bound)", u["card_summary"])

    def test_channels_are_labelled_assumptions_and_never_gate(self):
        m = est({**RAW, "price": 55.0}, self.offers())
        cn = m["channel_nets"]
        self.assertEqual(cn["channels"]["ebay_business"]["evidence"], "comparators")
        self.assertEqual(cn["channels"]["vinted"]["evidence"], "assumption")
        self.assertEqual(cn["channels"]["vinted"]["sale"], 59.99)  # cheapest competitor item price 60.00 − 1p
        self.assertEqual(cn["channels"]["fb_local"]["net"], round(59.99 - 55.0, 2))
        self.assertEqual(cn["best_channel"], "fb_local"); self.assertTrue(cn["best_is_assumption"])
        self.assertLess(m["net"], 0)
        self.assertFalse(m["estimated_opportunity"]); self.assertFalse(m["worth_reviewing"])
        self.assertIn("ASSUMPTION", cn["assumption"])
        self.assertIn("assumed price", m["channels_summary"])

    def test_headphones_get_their_fee_row_in_the_model(self):
        raw = {**RAW, "title": "Sony WH-1000XM5 Headphones", "category": "tech", "price": 150.0}
        m = est(raw, [offer(i, 250 + i) for i in range(6)])
        self.assertEqual(m["fee_category"], "tech_6_9")

    def test_fragrance_has_no_channel_profit(self):
        raw = {**RAW, "title": "Dior Sauvage EDT 100ml", "category": "fragrance"}
        m = est(raw, self.offers())
        self.assertIsNone(m["card_summary"]); self.assertIsNone(m["channel_nets"]); self.assertIsNone(m["net"])


class DiscordLimits(unittest.TestCase):
    def big(self, n_fields=14, desc=3900):
        return {"title": "t" * 300, "description": "d" * desc, "footer": {"text": "f" * 100},
                "author": {"name": "a" * 50}, "fields": [{"name": "n" * 40, "value": "v" * 300} for _ in range(n_fields)]}

    def test_digest_plus_lego_cards_split_under_6000(self):
        parts = D.split_messages([self.big(0, 3990)] + [self.big(14, 300) for _ in range(3)])
        self.assertGreater(len(parts), 1)
        for p in parts:
            self.assertLessEqual(sum(D.embed_chars(e) for e in p), D.EMBED_TOTAL)
            self.assertLessEqual(len(p), D.MAX_EMBEDS)
        self.assertEqual(sum(len(p) for p in parts), 4)

    def test_single_oversized_embed_is_trimmed_and_clamped(self):
        e = self.big(30, 4500)
        only = D.split_messages([e])[0][0]
        self.assertLessEqual(D.embed_chars(only), D.EMBED_TOTAL)
        self.assertLessEqual(len(only["fields"]), 25); self.assertLessEqual(len(only["title"]), 256)

    def test_post_daily_sends_each_part_within_limits(self):
        from unittest.mock import patch
        sent = []
        big = self.big(14, 300)
        def send(ch, embeds, comp, dry):
            sent.append((ch, len(embeds), sum(D.embed_chars(e) for e in embeds))); return 204
        plan = {ch: ({"title": ch, "description": "x" * 3990, "footer": {"text": "f"}}, [{"category": "lego"}]) for ch in DD.ALL_DAILY_CHANNELS}
        with patch.object(DD, "build", return_value=plan), patch.object(DD, "lego_cards", return_value=[big, big, big]), \
             patch.object(DD, "configured", return_value=True), patch.object(DD, "_item", return_value={}):
            new, rep = DD.post_daily([], set(), send, lambda s: s == 204, dry=False, card_fn=lambda r: big)
        rw = [x for x in sent if x[0] == "research-watch"]
        self.assertGreater(len(rw), 1)  # the old single 4-embed message was > 6000 chars => HTTP 400
        self.assertTrue(all(n <= D.EMBED_TOTAL for _, _, n in sent))
        self.assertEqual(rep["channels"]["research-watch"]["status"], "posted")


if __name__ == "__main__":
    unittest.main()


class DealPageShipping(unittest.TestCase):
    def test_only_the_threads_own_shipping_object_counts(self):
        from moneyhunter.scanners.hotukdeals import page_shipping_from_html as f
        url = "https://www.hotukdeals.com/deals/lego-mario-kart-72037-wcode-5056650"
        main = '{"threadId":"5056650","title":"x"} {"threadId":"5049790","shipping":{"price":3.99,"isFree":false}} '
        html = main + '{"threadId":"5056650","merchant":{"merchantName":"Very"},"shipping":{"price":0,"isFree":true}}'
        self.assertEqual(f(html, url), 0.0)
        html = main + '{"threadId":"5056650","shipping":{"price":4.99,"isFree":false}}'
        self.assertEqual(f(html, url), 4.99)
        # Related widget's shipping must not be borrowed when the thread has none.
        self.assertIsNone(f('{"threadId":"5056650"}{"threadId":"1234567","shipping":{"price":0,"isFree":true}}', url))
        self.assertIsNone(f(html, "https://www.hotukdeals.com/deals/no-id"))

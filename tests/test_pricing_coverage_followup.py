import datetime as dt
import unittest

from moneyhunter import coverage, coverage_budget, market, asking, daily_digest, publication

NOW = dt.datetime(2026, 12, 4, 19, 0, tzinfo=dt.timezone.utc)


class ParserFixes(unittest.TestCase):
    def test_tools_ah_decimal_not_lost(self):
        a = coverage.identity({"title": "DEWALT DCB182-XJ 18V XR 4.0Ah Li-Ion Battery", "category": "tools"})
        b = coverage.identity({"title": "DEWALT 18V XR 4Ah Battery, DCB182-XJ", "category": "tools"})
        self.assertEqual(a.variant["ah"], "4")
        self.assertEqual(market.cache_key(a), market.cache_key(b))
        self.assertTrue(market.matches("DeWalt DCB182 18V 4.0Ah XR Li-Ion Battery", b))

    def test_trainer_model_spacing_normalised(self):
        a = coverage.identity({"title": "Adidas SL 72 OG Shoes", "category": "trainers"})
        b = coverage.identity({"title": "adidas Originals SL72 OG Women's Trainers", "category": "trainers"})
        self.assertEqual(a.variant["model"], b.variant["model"])

    def test_on_running_brand_alias(self):
        i = coverage.identity({"title": "On Running Womens Cloudcore 1 Running Shoes Trainers (Iron/Lavender)", "category": "trainers"})
        self.assertIsNotNone(i)
        self.assertEqual(i.variant["model"], "cloudcore1")

    def test_fragrance_audience_opposite_rejected(self):
        him = coverage.identity({"title": "Calvin Klein CKIN2U For Him, Eau de Toilette for Men 100ml", "category": "fragrance"})
        self.assertFalse(market.matches("Calvin Klein for Her - CKIN2U - 100ml EDT", him))
        self.assertTrue(market.matches("Calvin Klein CKIN2U for Him Mens EDT 100ml", him))
        self.assertTrue(market.matches("CKIN2U Calvin Klein 100ml EDT", him))

    def test_fragrance_free_gift_rejected(self):
        him = coverage.identity({"title": "Calvin Klein CKIN2U For Him, Eau de Toilette for Men 100ml", "category": "fragrance"})
        self.assertFalse(market.matches("Calvin Klein CKIN2U for Him Mens EDT 100ml With Free Fragrance Gift", him))

    def test_fragrance_numeric_name(self):
        i = coverage.identity({"title": "Paco Rabanne 1 Million EDT 100ml", "category": "fragrance"})
        self.assertIsNotNone(i)
        self.assertIn("1 million", i.match)

    def test_official_controller_identity(self):
        i = market.identity({"title": "PlayStation DualSense Wireless Controller - Midnight Black", "category": "gaming"})
        self.assertIsNotNone(i)
        self.assertTrue(market.matches("Sony DualSense PS5 Wireless Controller - Midnight Black", i))
        for bad in ("PlayStation DualSense Wireless Controller - Starlight Blue",
                    "DualSense Controller Charging Station Midnight Black",
                    "Sony DualSense Edge Wireless Controller Midnight Black",
                    "Sony DualSense Wireless Controller Midnight Black - Used"):
            self.assertFalse(market.matches(bad, i), bad)
        self.assertIsNone(market.identity({"title": "PlayStation DualSense Wireless Controller", "category": "gaming"}))
        self.assertIsNone(market.identity({"title": "PLAYSTATION PS5 DualSense Wireless Controller - White (Grade Good)", "category": "gaming"}))


class AdaptiveBudget(unittest.TestCase):
    def test_unused_share_only_and_capped(self):
        early = dt.datetime(2026, 12, 4, 0, 0, tzinfo=dt.timezone.utc)
        self.assertLessEqual(coverage_budget.adaptive_asking_budget({}, early), 10)
        late = dt.datetime(2026, 12, 4, 20, 0, tzinfo=dt.timezone.utc)
        self.assertGreater(coverage_budget.adaptive_asking_budget({"browse_usage": {"date": "2026-12-04", "calls": 400}}, late), 10)

    def test_exhausted_daily_budget_gives_zero(self):
        late = dt.datetime(2026, 12, 4, 23, 0, tzinfo=dt.timezone.utc)
        self.assertEqual(coverage_budget.adaptive_asking_budget({"browse_usage": {"date": "2026-12-04", "calls": 799}}, late), 0)


def _offer(i, total):
    return {"item_id": f"v1|{1000+i}|0", "seller": f"s{i}", "url": f"https://www.ebay.co.uk/itm/{1000+i}",
            "title": "LEGO 71495", "declared_condition": "new", "country": "GB", "currency": "GBP",
            "item_price": total, "shipping": 0.0, "listed_total": total, "buying_options": ["FIXED_PRICE"]}


class StaleResearch(unittest.TestCase):
    def test_stale_snapshot_is_research_only(self):
        snap = {"kind": "active_ask", "query": "LEGO 71495", "category": "lego",
                "observed_at": (NOW - dt.timedelta(hours=10)).isoformat(),
                "offers": [_offer(i, 25 + i) for i in range(6)]}
        raw = {"title": "LEGO DREAMZzz 71495", "category": "lego", "price": 12.5, "url": "https://www.hotukdeals.com/deals/x-1"}
        m = asking.estimate(raw, snap, NOW)
        self.assertIsNotNone(m)
        self.assertTrue(m["stale_research_only"])
        self.assertFalse(publication.proof({**raw, "ask_estimate": m}, NOW)["ok"])


class DigestResearch(unittest.TestCase):
    def test_research_rows_require_robust_and_not_supported(self):
        row = {"title": "Soundcore R50i", "url": "https://www.hotukdeals.com/deals/s-1", "category": "tech", "item_price": 19.99,
               "ask_estimate": {"robust": {"robust_ok": True, "est_sell": 22.55, "comp_count": 21, "low": 19.95, "high": 34.99}}}
        rows = daily_digest.research_model_rows([row], ("tech",))
        self.assertEqual(len(rows), 1)
        line = daily_digest.research_line(row)
        self.assertIn("RESEARCH ONLY", line)
        weak = {**row, "ask_estimate": {"robust": {"robust_ok": False, "est_sell": 22.55}}}
        self.assertEqual(daily_digest.research_model_rows([weak], ("tech",)), [])


if __name__ == "__main__":
    unittest.main()

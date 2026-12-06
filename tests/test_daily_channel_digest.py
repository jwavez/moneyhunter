"""Daily per-channel digest: once per UK day, priced-only, no opportunity leakage."""
import copy
import datetime as dt
import io
import contextlib
import tempfile
import unittest
from unittest.mock import patch

from moneyhunter import daily_digest as DD, discord, hub
from tests.test_asking_estimates import RAW, offer, snap, NOW
from moneyhunter import asking


def priced_row(url, category="gaming", cost=30, sale=45, title=None):
    r = {**copy.deepcopy(RAW), "url": url, "category": category, "price": cost, "inbound_delivery": 0}
    if title:
        r["title"] = title
    r["ask_estimate"] = asking.estimate({**r}, snap([offer(i, sale + i) for i in range(6)]), NOW)
    return r


HOOKS = {ch: "https://discord.invalid/synthetic" for ch in DD.ALL_DAILY_CHANNELS}


class DailyDigest(unittest.TestCase):
    def setUp(self):
        self._hooks = patch.object(hub, "hooks", return_value=HOOKS)
        self._hooks.start()
        self.addCleanup(self._hooks.stop)
    def test_every_deal_channel_gets_one_digest_and_second_scan_same_day_is_silent(self):
        rows = [priced_row("https://www.hotukdeals.com/deals/a"),
                {"url": "https://www.hotukdeals.com/deals/unpriced-trainer", "title": "Unpriced trainer ZX", "category": "trainers", "price": 20}]
        calls = []
        def send(ch, embeds, *a, **kw):
            calls.append((ch, embeds)); return 204
        seen = set()
        new, report = DD.post_daily(rows, seen, send, hub.ok, dry=False)
        self.assertEqual(sorted(c[0] for c in calls), sorted(DD.ALL_DAILY_CHANNELS))
        self.assertEqual(len(new), len(DD.ALL_DAILY_CHANNELS))
        for ch, embeds in calls:
            self.assertIsNotNone(discord.build_payload(embeds), ch)
        # same UK day: nothing new
        calls.clear()
        new2, report2 = DD.post_daily(rows, seen | new, send, hub.ok, dry=False)
        self.assertEqual(calls, [])
        self.assertEqual(new2, set())
        self.assertTrue(all(v["status"] == "already_posted_today" for v in report2["channels"].values()))

    def test_next_uk_day_posts_again(self):
        d1 = dt.datetime(2026, 12, 4, 12, tzinfo=dt.timezone.utc)
        d2 = dt.datetime(2026, 12, 5, 12, tzinfo=dt.timezone.utc)
        k1 = DD.daily_key("lego", d1)
        calls = []
        new, _ = DD.post_daily([], {k1}, lambda ch, e, *a, **k: calls.append(ch) or 204, hub.ok, now=d2)
        self.assertIn("lego", calls)
        self.assertIn(DD.daily_key("lego", d2), new)

    def test_uk_midnight_boundary(self):
        # 23:30 UTC in winter = 23:30 London; 00:30 UTC = 00:30 London next day
        a = dt.datetime(2026, 12, 4, 23, 30, tzinfo=dt.timezone.utc)
        b = dt.datetime(2026, 12, 5, 0, 30, tzinfo=dt.timezone.utc)
        self.assertNotEqual(DD.uk_date(a), DD.uk_date(b))

    def test_unpriced_offers_are_never_named(self):
        rows = [{"url": "https://www.hotukdeals.com/deals/secret-unpriced", "title": "Secret Unpriced Gadget", "category": "tech", "price": 15}]
        plan = DD.build(rows)
        for ch, (embed, items) in plan.items():
            self.assertEqual(items, [], ch)
            self.assertNotIn("Secret Unpriced Gadget", str(embed), ch)
            self.assertNotIn("secret-unpriced", str(embed), ch)
        self.assertIn("No qualifying priced deals today", plan["tech"][0]["description"])

    def test_opportunities_daily_never_lists_negative_research(self):
        r = priced_row("https://www.hotukdeals.com/deals/neg", cost=60, sale=50)
        self.assertFalse(__import__("moneyhunter.routing", fromlist=["opportunity"]).opportunity(r))
        embed, items = DD.build([r])["opportunities"]
        self.assertEqual(items, [])
        self.assertNotIn("hotukdeals.com/deals/neg", embed["description"])
        # research-watch does list it, labelled not a buy
        rw, rw_items = DD.build([r])["research-watch"]
        self.assertEqual(len(rw_items), 1)
        self.assertIn("not an opportunity", DD.label(r))

    def test_dry_run_reports_would_post_without_webhook(self):
        calls = []
        new, report = DD.post_daily([], set(), lambda ch, e, *a, **k: calls.append(ch) or 0, hub.ok, dry=True)
        self.assertEqual(len(calls), len(DD.ALL_DAILY_CHANNELS))
        self.assertTrue(all(v["status"] == "would_post" for v in report["channels"].values()))

    def test_live_without_webhook_is_not_marked_posted(self):
        self._hooks.stop()
        with patch.object(hub, "hooks", return_value={}):
            new, report = DD.post_daily([], set(), lambda *a, **k: 0, hub.ok, dry=False)
        self.assertEqual(new, set())
        self.assertTrue(all(v["status"] == "no_webhook_configured" for v in report["channels"].values()))

    def test_route_records_daily_keys_in_returned_seen(self):
        stats = {"A": 0, "B": 0, "errors": [], "scanned": 0, "priced": 0, "unpriced": 0, "affordable": 0, "R": 0}
        with tempfile.TemporaryDirectory() as td, patch.object(hub, "PRICES", td + "/prices.json"), \
             patch.object(hub, "send", return_value=204), patch.object(hub, "price_drops", return_value=([], {})), \
             contextlib.redirect_stdout(io.StringIO()):
            state = {}
            with patch("moneyhunter.flippers.daily_due", return_value=True):
                keys = hub.route([], [], stats, [], set(), dry=True, state=state)
            sends = [c.args[0] for c in hub.send.call_args_list]
            authors = [(c.args[1][0].get("author") or {}).get("name", "") for c in hub.send.call_args_list]
        # Flippers Hub: one daily briefing + one summary per budget channel, keyed once per UK day.
        self.assertTrue(any(str(k).startswith("hubday:") for k in keys))
        self.assertEqual(sum("DAILY BRIEFING" in a for a in authors), 1)   # may resolve to a fallback key
        for t in ("under-100", "under-250", "under-500", "under-1000"):
            self.assertLessEqual(sends.count(t), 1)
        self.assertNotIn("research-watch", sends)
        self.assertNotIn("daily_channel_digest", stats)


if __name__ == "__main__":
    unittest.main()

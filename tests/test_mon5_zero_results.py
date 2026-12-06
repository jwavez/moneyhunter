"""MON-5: no leftover £60/40% rule, an honest per-gate audit, and wider exact tech/tool identities."""
import datetime as dt, inspect, unittest
from unittest.mock import patch
from moneyhunter import cli, config as C, coverage as V, embeds, flippers, policy


class NoLegacyCap(unittest.TestCase):
    def test_policy_and_scan_use_one_maximum_purchase(self):
        with patch.dict("os.environ", {"MH_TIER_WARNING": "fallback"}):
            p = policy.current()
        self.assertEqual(p["cap"], C.MAX_PURCHASE); self.assertEqual(p["watch_ceiling"], C.MAX_PURCHASE)
        src = inspect.getsource(cli.run_scan)
        self.assertIn("cap = C.MAX_PURCHASE", src)
        self.assertNotIn("Using starter policy", src)       # private tier index no longer drives anything

    def test_report_has_no_stale_cap_wording_and_one_expiry_source(self):
        stats = {"scanned": 10, "priced": 0, "unpriced": 10, "affordable": 0, "A": 0, "B": 0, "R": 0, "expiry_checked": 0,
                 "expiry_check": {"checked": 39, "live": 22, "expired": 17, "unknown": 0}}
        text = str(embeds.scan_summary(stats, []))
        for stale in ("£60", "under cap", "over cap", "T1 Scout", "Above-budget remains WATCH ONLY"):
            self.assertNotIn(stale, text)
        self.assertIn("deal-page expiry checks 39 (live 22, expired 17", text)


def row(net, cost=40.0, **m):
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    est = {"model": "competitor-asks-v2", "observed_at": now, "suggested_listing": 70.0, "estimated_resale": 68.0, "net": net,
           "landed_cost": cost, "item_price": cost, "delivery_known": True, "roi": round(net / cost * 100, 1), "seller_count": 9,
           "demand": {"level": "medium"}, "tier_passed": net >= 10 and net / cost >= .2}
    est.update(m)
    if est["delivery_known"] is False: est["net"] = None; est["roi"] = None; est["tier_passed"] = False
    return {"title": f"Thing {net}", "url": f"https://www.hotukdeals.com/deals/x-{net}", "category": "gaming", "merchant": "Argos", "ask_estimate": est}


class GateAudit(unittest.TestCase):
    def test_gate_order_and_text(self):
        rows = [row(15), row(-3), row(5), row(12, delivery_known=False, net_before_unknown_delivery=12)]
        with patch.object(flippers.publication, "proof", side_effect=lambda r, now=None: {"ok": r["ask_estimate"]["net"] != 15, "reason": "fewer_than_five_exact_independent_comparators"}):
            a = flippers.gate_audit(rows)
        self.assertEqual(a["modelled"], 4)
        gates = {x["title"]: x["gate"] for x in a["best"]}
        self.assertEqual(gates["Thing 15"], "evidence:fewer_than_five_exact_independent_comparators")
        self.assertEqual(gates["Thing -3"], "loss"); self.assertEqual(gates["Thing 5"], "below_tier_rule")
        self.assertEqual(gates["Thing 12"], "delivery_unknown")
        self.assertTrue(next(x for x in a["best"] if x["title"] == "Thing 12")["cost_is_item_only"])
        self.assertEqual(a["tier_passed_any_gate"], 1)
        t = flippers.gate_text(a)
        self.assertIn("4 priced · 1 meet a tier", t); self.assertIn("Thing 15", t); self.assertNotIn("http", t)
        self.assertNotIn("Best profit", flippers.gate_text(a, best=False)); self.assertNotIn("Stopped by", flippers.gate_text(a, gates=False))


class Coverage(unittest.TestCase):
    def test_new_exact_tech_models_and_generation_pinning(self):
        self.assertEqual(V.tech("Bose QuietComfort Ultra Earbuds (2nd Gen) - Black").match, "bose quietcomfort ultra earbuds 2nd gen")
        self.assertIsNone(V.tech("Bose QuietComfort Ultra Earbuds - Black"))          # generation not stated
        ident = V.tech("JBL Tour Pro 3, True Wireless Noise Cancelling Earbuds, Black")
        self.assertTrue(V.matches("JBL Tour Pro 3 Wireless Earbuds Latte New Sealed", ident))
        self.assertFalse(V.matches("JBL Tour Pro 2 Wireless Earbuds", ident))
        self.assertIsNone(V.tech("Bowers & Wilkins Px8 007 Edition"))
        self.assertIsNone(V.tech("Garmin Venu 3S"))
        self.assertIsNone(V.tech("Bose SoundLink Max Portable Speaker - Refurbished"))   # used/refurb never
        self.assertIsNone(V.tech("Charging case for Dyson OnTrac"))

    def test_ryobi_codes(self):
        self.assertEqual(V.tools("RYOBI 18V ONE+ Brushed Jigsaw (Bare Tool) R18JS-0").variant["code"], "r18js")
        self.assertIsNone(V.tools("DEWALT DCD778P2T-SFGB 18V 2 x 5.0Ah Combi Drill"))   # reviewed rule: kit+case suffix stays unsupported
        self.assertEqual(V.tools("DEWALT DCD778 Body Only").variant["contents"], "bare tool")

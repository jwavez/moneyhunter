"""Parsers, comp filters, detail checks and stale-research window for the all-categories pricing work."""
import datetime as dt
import unittest

from moneyhunter import market, coverage, details, asking, robust


class TrainerOnBrand(unittest.TestCase):
    def test_on_model_not_swallowed_by_brand_alias(self):
        i = coverage.trainer("On Cloudflow 5 Trainers - Sizes 7-11")
        self.assertIsNotNone(i)
        self.assertEqual(i.match, "on cloudflow5")

    def test_on_running_prefix_still_parsed(self):
        i = coverage.trainer("On Running Womens Cloudcore 1 Running Shoes Trainers (Iron/Lavender)")
        self.assertEqual(i.match, "on cloudcore1 women")


class LegoOfferIdentity(unittest.TestCase):
    def test_gift_with_purchase_promo_has_no_identity(self):
        self.assertIsNone(market.identity({"title": "Cyber Monday - Free Lego Sets - With £45 & £90 Spends - eg Free Go-Kart Racer 30719 When Spending £45", "category": "lego"}))

    def test_assortment_has_no_identity(self):
        self.assertIsNone(market.identity({"title": "LEGO Formula 1 Racing Car Assortment e.g. Oracle Red Bull Racing 77243", "category": "lego"}))

    def test_normal_set_still_identified(self):
        i = market.identity({"title": "LEGO Botanicals Daisies 11508", "category": "lego"})
        self.assertEqual(i.match, "LEGO 11508")


class LegoComponentComps(unittest.TestCase):
    def ident(self, title):
        return market.identity({"title": title, "category": "lego"})

    def test_minifigure_and_part_comps_rejected(self):
        i = self.ident("LEGO Star Wars Clone Trooper & Battle Droid Battle Pack 75372")
        for t in ("Lego Star Wars Mini Figure Super Battle Droid (2024) 75372 SW1321",
                  "LEGO STAR WARS CLONE TROOPER VISORS AND RANGEFINDERS 75372",
                  "Lego Disney Up House  43217 Mini figures Only",
                  "LEGO Star Wars: 75454  Imperial Remnant AT-AT™ only.No figures.No Box.New",
                  "Lego 76460 Harry Potter Slytherin 2x2 Printed Tile",
                  "LEGO GENUINE 6588855 MINI WIG W/ WIZZARD HAT Harry Potter 76460 black"):
            self.assertTrue(market._lego_component_listing(t, i), t)

    def test_whole_set_with_included_figures_kept(self):
        i = self.ident("LEGO City 60454 Holiday Adventure Camper Van Set")
        for t in ("Lego City 60454 Holiday Camper Van & 3 Mini Figure Building Construction Playset",
                  "LEGO Marvel Avengers Doctor Doom Bust 76345 18+  Collection Inc Mini Figure 👌",
                  "LEGO City 60454 Holiday Adventure Camper Van Set New Sealed"):
            self.assertFalse(market._lego_component_listing(t, i), t)


class TechAccessoryComps(unittest.TestCase):
    def test_accessory_and_spare_comps_rejected(self):
        for t in ("Silicone Ear Cap Fit For Shokz OpenRun Pro 2 Sport Earbuds Wind Noise Reduct NEW",
                  "SPARKED Charger Cable USB C Charging Lead for Marshall Middleton, Major V",
                  "EVA Hard Carrying Case Storage Bag for Marshall Major V IV III II Headphones",
                  "Battery For MARSHALL Major V High Performing Li-Polymer 930mAh",
                  "Sennheiser HD 560S Head-Band 3.5 MM Connector - Black"):
            self.assertIsNone(coverage.tech(t), t)

    def test_real_products_kept(self):
        self.assertEqual(coverage.tech("Marshall Major V Wireless Bluetooth Headphones 100 Hour Battery Life Black New").match, "marshall major v")
        self.assertEqual(coverage.tech("Apple AirPods 5 with Wireless Charging Case Wireless Earbuds").match, "apple airpods 5")

    def test_shokz_mini_is_separate_variant(self):
        std = coverage.tech("SHOKZ OpenRun Pro 2 S820 Bone Conduction Open-Ear Sports Headphones")
        self.assertFalse(market.matches("Shokz OpenRun Pro 2 Mini Bone Conduction Wireless Sports Headphones Black", std))
        self.assertTrue(market.matches("Shokz OpenRun Pro 2 Bone Conduction Bluetooth Wireless Sports Headphones Black", std))


class GamingWolverineAlias(unittest.TestCase):
    def test_marvels_prefix_same_identity(self):
        a = market.identity({"title": "Wolverine PS5", "category": "gaming"})
        b = market.identity({"title": "Marvel's Wolverine PS5", "category": "gaming"})
        self.assertEqual(a.match, b.match)


class CoverageDetailChecks(unittest.TestCase):
    def assess(self, offer_title, cat, detail_title, aspects, price=10.0):
        ident = market.identity({"title": offer_title, "category": cat})
        data = {"title": detail_title, "localizedAspects": [{"name": k, "value": v} for k, v in aspects.items()],
                "conditionId": "1000", "price": {"value": str(price), "currency": "GBP"},
                "estimatedAvailabilities": [{"estimatedAvailabilityStatus": "IN_STOCK"}],
                "shippingOptions": [{"shippingCostType": "FIXED", "shippingCost": {"value": "0", "currency": "GBP"}}]}
        return details.assess(data, {"item_id": "v1|1|0", "item_price": price, "shipping": 0.0, "url": "https://www.ebay.co.uk/itm/1"},
                              ident, dt.datetime(2026, 12, 4, tzinfo=dt.timezone.utc))

    def test_colour_agnostic_tech_not_failed_for_colour(self):
        a = self.assess("SOUNDCORE R50i Wireless Bluetooth Earbuds - Black", "tech",
                        "Anker Soundcore R50i Wireless Bluetooth Earbuds Black Wireless Headset",
                        {"Model": "R50i", "Colour": "Black", "MPN": "Anker R50i Black"})
        self.assertEqual(a["status"], "verified_fields", a["reasons"])

    def test_kids_trainer_detail_rejected(self):
        a = self.assess("adidas Originals Sl72 Women's Shoes - Sol Red/Ice", "trainers",
                        "UK 4 - Adidas SL72 Trainers - Pink/White/Green - JR1099",
                        {"Department": "Unisex Kids", "UK Shoe Size": "4"})
        self.assertEqual(a["status"], "conflict")
        self.assertIn("kids/junior listing contradicts adult trainer identity", a["reasons"])


class DetailSlotRotation(unittest.TestCase):
    def test_fragrance_gets_leftover_turn_only(self):
        dem = [{"category": c, "identity": c + str(n)} for c in ("trainers", "tech", "fragrance") for n in range(3)]
        got = [[g["category"] for g in details.plan_slot_grants(dem, limit=4, rotation=r)] for r in range(3)]
        self.assertTrue(all("fragrance" not in g for g in got))
        dem = [{"category": c, "identity": c + str(n)} for c in ("trainers", "fragrance") for n in range(3)]
        got = [g["category"] for g in details.plan_slot_grants(dem, limit=4, rotation=0)]
        self.assertEqual(got.count("trainers"), 3); self.assertEqual(got.count("fragrance"), 1)


class StaleResearchWindow(unittest.TestCase):
    def test_window_is_48h(self):
        self.assertEqual(asking.STALE_RESEARCH_HOURS, 48)


class RobustEstimator(unittest.TestCase):
    def test_requires_five_comps(self):
        self.assertFalse(robust.assess([10, 11, 12, 13])["robust_ok"])
        self.assertTrue(robust.assess([10, 10.5, 11, 11.5, 12])["robust_ok"])

    def test_p30_below_median(self):
        rb = robust.assess([10, 11, 12, 13, 14, 15, 30])
        self.assertLessEqual(rb["est_sell"], rb["median"])


if __name__ == "__main__":
    unittest.main()


class SnapshotRebuiltCoverageIdentity(unittest.TestCase):
    """Detail checks run on identities rebuilt from persisted snapshots (watchlist.ident)."""

    def rebuilt(self, title, cat):
        from moneyhunter import watchlist
        i = market.identity({"title": title, "category": cat})
        return i, watchlist.ident({"category": cat, "query": i.match, "identity": i.identity})

    def test_variant_survives_snapshot_round_trip(self):
        for title, cat in (("SOUNDCORE R50i Wireless Bluetooth Earbuds - Black", "tech"),
                           ("adidas Originals Sl72 Women's Shoes", "trainers"),
                           ("JOOP! Jump For Him Eau de Toilette Spray 100ml", "fragrance")):
            i, w = self.rebuilt(title, cat)
            self.assertEqual(i.variant, w.variant, title)
            self.assertTrue(getattr(w, "coverage", False))
            self.assertEqual(market.cache_key(i), market.cache_key(w))

    def test_old_snapshot_without_variant_is_rederived(self):
        from moneyhunter import watchlist
        w = watchlist.ident({"category": "tech", "query": "soundcore r50i", "identity": {"condition": "new", "coverage": "coverage-v1"}})
        self.assertEqual(w.variant.get("model"), "r50i")
        w = watchlist.ident({"category": "trainers", "query": "adidas sl72 women", "identity": {"condition": "new", "coverage": "coverage-v1"}})
        self.assertEqual(w.variant.get("model"), "sl72")

    def test_detail_check_on_rebuilt_identity_verifies_same_model(self):
        _, w = self.rebuilt("SOUNDCORE R50i Wireless Bluetooth Earbuds - Black", "tech")
        data = {"title": "Anker Soundcore R50i Wireless Bluetooth Earbuds Black Wireless Headset",
                "localizedAspects": [{"name": "Model", "value": "R50i"}, {"name": "Colour", "value": "Black"}],
                "conditionId": "1000", "price": {"value": "19.95", "currency": "GBP"},
                "estimatedAvailabilities": [{"estimatedAvailabilityStatus": "IN_STOCK"}],
                "shippingOptions": [{"shippingCostType": "FIXED", "shippingCost": {"value": "0", "currency": "GBP"}}]}
        a = details.assess(data, {"item_id": "v1|1|0", "item_price": 19.95, "shipping": 0.0, "url": ""}, w,
                           dt.datetime(2026, 12, 4, tzinfo=dt.timezone.utc))
        self.assertEqual(a["status"], "verified_fields", a["reasons"])


class TechBrandlessAndVariantConflicts(unittest.TestCase):
    def test_brandless_jbuds_mini_anc_identified(self):
        i = coverage.tech("JBuds Mini ANC Jélle Noise Cancelling True Wireless Bluetooth In-Ear Headphones with Mic/Remote, Iridescent")
        self.assertIsNotNone(i)
        self.assertEqual(i.match, "jlab jbuds mini anc")
        self.assertEqual(i.variant.get("size_variant"), "standard")
        j = coverage.tech("JLab JBuds Mini ANC True Wireless Earbuds")
        self.assertEqual(j.match, i.match)
        self.assertTrue(coverage.matches("JLab JBuds Mini ANC True Wireless Earbuds", i))

    def test_shokz_mini_still_separate(self):
        mini = coverage.tech("SHOKZ OpenRun Pro 2 Mini Bone Conduction Headphones")
        std = coverage.tech("SHOKZ OpenRun Pro 2 Bone Conduction Headphones")
        self.assertEqual(mini.variant.get("size_variant"), "mini")
        self.assertEqual(std.variant.get("size_variant"), "standard")
        self.assertFalse(coverage.matches("SHOKZ OpenRun Pro 2 Mini Bone Conduction Headphones", std))

    def test_r50i_nc_and_multi_unit_comps_rejected(self):
        i = coverage.tech("SOUNDCORE R50i Wireless Bluetooth Earbuds - Black")
        for t in ("Soundcore R50i Wireless Bluetooth True Noise-Cancelling Earbuds Black - A3959",
                  "SOUNDCORE R50i Wireless Bluetooth Earbuds Black Noise Cancelling Deep Bass...",
                  "soundcore R50i True Wireless In-Ear Earbuds, Bluetooth, Black (Double)",
                  "ANKER SOUNDCORE SOUNDCORE R50I B2B BLUE",
                  "soundcore R50i NC Earbuds"):
            self.assertIsNone(coverage.tech(t), t)
            self.assertFalse(coverage.matches(t, i), t)
        for t in ("SOUNDCORE R50i Wireless Bluetooth Earbuds Black Non Noise Cancelling In-Ear",
                  "Anker Soundcore R50i Wireless Bluetooth Earbuds Black - A3949H12"):
            self.assertTrue(coverage.matches(t, i), t)

    def test_anc_models_not_rejected_by_noise_cancelling_wording(self):
        self.assertIsNotNone(coverage.tech("JLab JBuds ANC 3 Smart Noise Cancelling Earbuds - Bluetooth In Ear"))
        self.assertIsNotNone(coverage.tech("Sennheiser ACCENTUM Plus Wireless Bluetooth Headphones Noise Cancelling"))

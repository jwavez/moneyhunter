import datetime as dt
import unittest
from moneyhunter import coverage, market, robust, matching as M


class FragranceCoverage(unittest.TestCase):
    def test_single_bottle_identity(self):
        i = coverage.identity({'title': 'Ghost Cherish Eau de Toilette- 30 ml', 'category': 'fragrance'})
        self.assertIsNotNone(i)
        self.assertEqual(i.variant['concentration'], 'edt')
        self.assertEqual(i.variant['ml'], '30')
        self.assertIn('cherish', i.match)

    def test_gift_set_and_multi_size_rejected(self):
        for t in ('Dolce & Gabbana Q For Her Eau De Parfum Gift Set 50ml',
                  'DIOR Sauvage Eau de Toilette 60ml/ 100ml £82.50/ Eau De Parfum 60ml £60.74',
                  'Montblanc Explorer EDP 100ml / Montblanc Legend EDP 100ml £35.10'):
            self.assertIsNone(coverage.identity({'title': t, 'category': 'fragrance'}), t)

    def test_subscriber_price_slash_is_not_multi_product(self):
        i = coverage.identity({'title': 'Ghost Orb of Night Eau De Parfum 75ml (£25.00 / £23.75 max S&S)', 'category': 'fragrance'})
        self.assertIsNotNone(i)
        self.assertEqual(i.variant['ml'], '75')

    def test_wrong_concentration_or_ml_comp_rejected(self):
        i = coverage.identity({'title': 'JOOP! Jump For Him Eau de Toilette Spray 100ml', 'category': 'fragrance'})
        self.assertTrue(coverage.matches('Joop Jump EDT 100ml Eau de Toilette Spray for Men', i))
        self.assertFalse(coverage.matches('Joop Jump EDP 100ml', i))
        self.assertFalse(coverage.matches('Joop Jump EDT 50ml', i))
        self.assertFalse(coverage.matches('Joop Homme EDT 100ml', i))


class TrainerCoverage(unittest.TestCase):
    def test_brand_model_without_style_code(self):
        i = coverage.identity({'title': "Nike Men’s Revolution 8 Running Shoes, Sizes 6-12 in Navy", 'category': 'trainers'})
        self.assertIsNotNone(i)
        self.assertEqual(i.variant['model'], 'revolution8')  # 'revolution 8' == 'revolution8' (spacing normalised)
        self.assertEqual(i.variant['department'], 'men')

    def test_clothing_kids_and_roundups_rejected(self):
        for t in ("Adidas Originals Men's ID96 Puffer Winter Down Jacket - 2XS Only",
                  'Nike Kids Socks, 3 Pack, Size 6.5-9.5',
                  "adidas Unisex Tensaur Sport 3.0 Kids Shoes, Size 6",
                  "Men's Footwear Sale e.g Nike Winflo 12 / Hoka Stinson 7 £69.99 / Brooks Ghost 17 £68.99",
                  '£20 Bonus on £80+ Spend at New Balance - First 1,500 Opt Ins'):
            self.assertIsNone(coverage.identity({'title': t, 'category': 'trainers'}), t)

    def test_other_department_comp_rejected(self):
        i = coverage.identity({'title': "adidas Men's Galaxy 8 Running Shoes - Size 13.5 UK", 'category': 'trainers'})
        self.assertTrue(coverage.matches('Adidas Galaxy 8 Mens Running Shoes Black UK 9', i))
        self.assertFalse(coverage.matches('Adidas Galaxy 8 Womens Running Shoes Black UK 5', i))
        self.assertFalse(coverage.matches('Adidas Galaxy 7 Mens Running Shoes', i))


class TechAndToolsCoverage(unittest.TestCase):
    def test_tech_model(self):
        i = coverage.identity({'title': 'SHOKZ OpenRun Pro 2 S820 Bone Conduction Open-Ear Sports Headphones', 'category': 'tech'})
        self.assertEqual(i.match, 'shokz openrun pro 2')
        self.assertFalse(coverage.matches('Shokz OpenRun Pro Bone Conduction Headphones', i))
        self.assertIsNone(coverage.identity({'title': 'APPLE AirPods 5 Wireless Earbuds - REFURB-C - Currys Clearance', 'category': 'tech'}))

    def test_tools_battery_quantity_and_bare_kit(self):
        one = coverage.identity({'title': 'DEWALT 18V XR 4Ah Battery, DCB182-XJ', 'category': 'tools'})
        two = coverage.identity({'title': '2 x DeWalt 18V 4Ah Li-ion Battery - DCB182-XJ', 'category': 'tools'})
        self.assertEqual(one.variant['contents'], 'battery')
        self.assertEqual(two.variant['quantity'], 2)
        self.assertNotEqual(market.cache_key(one), market.cache_key(two))
        self.assertFalse(coverage.matches('DeWalt DCB182 18V 4Ah Battery', two))
        self.assertIsNone(coverage.identity({'title': 'DeWalt Combi Drill Driver DCD778 Body Only - Refurbished: Very Good', 'category': 'tools'}))


class RobustEstimator(unittest.TestCase):
    def test_low_outlier_removed_and_p30(self):
        r = robust.assess([5.99, 104.81, 105.42, 105.92, 114.21, 114.89, 119.02, 122.99, 124.89, 133.81])
        self.assertEqual(r['low_outliers_removed'], [5.99])
        self.assertEqual(r['comp_count'], 9)
        self.assertTrue(r['robust_ok'])
        self.assertAlmostEqual(r['est_sell'], r['p30'])
        self.assertLess(r['est_sell'], r['median'])

    def test_requires_five_comps(self):
        r = robust.assess([10, 11, 12, 13])
        self.assertFalse(r['robust_ok'])
        self.assertIn('fewer than 5', r['robust_reasons'][0])

    def test_wide_spread_not_robust(self):
        r = robust.assess([20, 22, 40, 60, 80, 90])
        self.assertFalse(r['robust_ok'])


class LegoAndGamingIdentity(unittest.TestCase):
    def test_hyphen_model_anchor(self):
        i = market.identity({'title': 'LEGO Star Wars 75440 AT-AT W/Code - Free Click & Collect', 'category': 'lego'})
        self.assertIsNotNone(i)
        self.assertEqual(i.match, 'LEGO 75440')

    def test_short_game_and_loyalty_points(self):
        self.assertIsNotNone(market.identity({'title': 'Dead Space PS5', 'category': 'gaming'}))
        i = market.identity({'title': 'Rise of the Ronin - PS5 - Free C&C - 2x Nectar Points', 'category': 'gaming'})
        self.assertIsNotNone(i)
        self.assertEqual(i.match, 'rise of the ronin ps5')
        self.assertTrue(M._multipack(M.norm('2 x LEGO set')))
        self.assertFalse(M._multipack(M.norm('rise of the ronin ps5 2x nectar points')))
        self.assertIsNone(market.identity({'title': 'Christmas Knitted Jumpers - Xbox / Big Bang Theory', 'category': 'gaming'}))

    def test_component_from_set_rejected(self):
        i = market.identity({'title': "LEGO Super Heroes Iron Man Mark 3 Collectors’ Edition 76344", 'category': 'lego'})
        self.assertIsNotNone(i)
        self.assertFalse(market.matches("LEGO Plate 1x4 3710 From Iron Man Mark 3 Collectors' Edition 76344 - 74 Pieces", i))


if __name__ == '__main__':
    unittest.main()

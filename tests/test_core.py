import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from exilesledger.parser import parse_item, lookup_keys, norm
from exilesledger.pricing import PriceBook, parse_exchange, parse_stash_items

CURRENCY = """Item Class: Stackable Currency\r\nRarity: Currency\r\nExalted Orb\r\n--------\r\nStack Size: 1,234/5,000\r\n--------\r\nAugments a Rare item with a new random modifier\r\n--------\r\nRight click this item then left click a rare item to apply it.\r\n"""
UNIQUE = """Item Class: Rings
Rarity: Unique
Blackheart
Iron Ring
--------
Requires: Level 8
--------
Item Level: 79
--------
Adds 1 to 4 Physical Damage to Attacks
--------
Corrupted
"""
RARE = """Item Class: Body Armours
Rarity: Rare
Doom Shell
Expert Full Plate
--------
Armour: 900
--------
Item Level: 82
"""
GEM = """Item Class: Uncut Skill Gems
Rarity: Currency
Uncut Skill Gem
--------
Level: 19
--------
Stack Size: 3/20
"""

EXCHANGE = {
    "core": {"primary": "exalted", "secondary": "divine",
             "rates": {"divine": 0.08696, "chaos": 0.8333},
             "items": [{"id": "exalted", "name": "Exalted Orb", "category": "Currency", "detailsId": "exalted-orb"},
                       {"id": "divine", "name": "Divine Orb", "category": "Currency", "detailsId": "divine-orb"},
                       {"id": "chaos", "name": "Chaos Orb", "category": "Currency", "detailsId": "chaos-orb"}]},
    "items": [{"id": "alch", "name": "Orb of Alchemy", "detailsId": "orb-of-alchemy"}],
    "lines": [{"id": "alch", "primaryValue": 0.3571, "volumePrimaryValue": 2.5},
              {"id": "exalted", "primaryValue": 1},
              {"id": "divine", "primaryValue": 11.5},
              {"id": "artificers", "primaryValue": 0.4, "detailsId": "artificers-orb"}],
}
UNCUT = {"core": {"primary": "exalted", "rates": {"divine": 0.087}},
         "lines": [{"id": "uncut-skill-gem-19", "name": "Uncut Skill Gem (Level 19)", "primaryValue": 2.0}]}
UNIQUES = {"lines": [
    {"name": "Blackheart", "baseType": "Iron Ring", "primaryValue": 0.5, "listingCount": 300, "corrupted": False},
    {"name": "Blackheart", "baseType": "Iron Ring", "primaryValue": 0.2, "listingCount": 40, "corrupted": True},
]}


class ParserTests(unittest.TestCase):
    def test_currency(self):
        it = parse_item(CURRENCY)
        self.assertEqual((it.name, it.rarity, it.quantity), ("Exalted Orb", "Currency", 1234))

    def test_unique(self):
        it = parse_item(UNIQUE)
        self.assertEqual((it.name, it.base, it.corrupted, it.item_level), ("Blackheart", "Iron Ring", True, 79))
        self.assertEqual(it.display_name, "Blackheart (Iron Ring)")

    def test_rare_and_gem(self):
        self.assertEqual(parse_item(RARE).base, "Expert Full Plate")
        g = parse_item(GEM)
        self.assertEqual((g.gem_level, g.quantity), (19, 3))
        self.assertIn(norm("Uncut Skill Gem (Level 19)"), lookup_keys(g))

    def test_not_item(self):
        self.assertIsNone(parse_item("hello world"))
        self.assertIsNone(parse_item(""))


class PricingTests(unittest.TestCase):
    def test_exchange(self):
        out = {}
        rate = parse_exchange(EXCHANGE, "Currency", out)
        self.assertAlmostEqual(rate, 1 / 0.08696, places=3)
        self.assertAlmostEqual(out[norm("Orb of Alchemy")].unit_ex, 0.3571)
        self.assertAlmostEqual(out[norm("Divine Orb")].unit_ex, 11.5)
        self.assertIn(norm("artificers orb"), out)  # named from detailsId

    def test_divine_primary(self):
        out = {}
        data = {"core": {"primary": "divine", "rates": {"exalted": 12.0}},
                "lines": [{"id": "x", "name": "Thing", "primaryValue": 0.5}]}
        rate = parse_exchange(data, "Currency", out)
        self.assertEqual(rate, 12.0)
        self.assertAlmostEqual(out["thing"].unit_ex, 6.0)

    def test_book_lookup(self):
        pb = PriceBook(tempfile.mkdtemp())
        parse_exchange(EXCHANGE, "Currency", pb.general)
        parse_exchange(UNCUT, "UncutGems", pb.general)
        parse_stash_items(UNIQUES, "UniqueAccessories", pb.uniques)
        self.assertAlmostEqual(pb.price_item(parse_item(UNIQUE)).unit_ex, 0.2)  # corrupted variant
        self.assertEqual(pb.price_item(parse_item(GEM)).unit_ex, 2.0)
        self.assertIsNone(pb.price_item(parse_item(RARE)))
        self.assertEqual(pb.price_item(parse_item(CURRENCY)).unit_ex, 1)

    def test_cache_used_offline(self):
        d = tempfile.mkdtemp()
        pb = PriceBook(d)
        import time
        for kind, typ, data in (("exchange", "Currency", EXCHANGE),):
            with open(pb._cache_path("L", kind, typ), "w") as f:
                json.dump({"fetched_at": time.time(), "data": data}, f)
        # Everything else 404/unreachable -> must not crash on the cached one
        import exilesledger.pricing as pr
        orig = pr.urllib.request.urlopen
        def boom(*a, **k): raise OSError("offline")
        pr.urllib.request.urlopen = boom
        try:
            pb.load("L")
            self.assertAlmostEqual(pb.ex_per_div, 1 / 0.08696, places=3)
            self.assertTrue(pb.warnings)
            with self.assertRaises(OSError):
                PriceBook(tempfile.mkdtemp()).load("L")
        finally:
            pr.urllib.request.urlopen = orig


if __name__ == "__main__":
    unittest.main()

import os, sys, tempfile, time, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_core import EXCHANGE, UNIQUES, CURRENCY, UNIQUE
from exilesledger.parser import parse_item
from exilesledger.pricing import PriceBook, league_slug, slim_exchange, slim_stash


class MirrorTests(unittest.TestCase):
    def book(self, bundle):
        pb = PriceBook(tempfile.mkdtemp())
        direct = []
        pb._mirror_file = lambda name, force: bundle if name == f"prices-{league_slug('My League')}.json" else None
        def fake_get(url, path, force):
            direct.append(url)
            return EXCHANGE if "type=Currency" in url else (UNIQUES if "UniqueAccessories" in url else None)
        pb._get_json = fake_get
        return pb, direct

    def test_uses_fresh_mirror(self):
        bundle = {"updated": time.time(), "exchange": {"Currency": slim_exchange(EXCHANGE)},
                  "stash": {"UniqueAccessories": slim_stash(UNIQUES)}}
        pb, direct = self.book(bundle)
        pb.load("My League")
        self.assertEqual(direct, [])
        self.assertEqual(pb.source, "price mirror")
        self.assertAlmostEqual(pb.price_item(parse_item(CURRENCY)).unit_ex, 1.0)
        self.assertAlmostEqual(pb.price_item(parse_item(UNIQUE)).unit_ex, 0.2)
        self.assertAlmostEqual(pb.ex_per_div, 1 / 0.08696, places=3)

    def test_stale_mirror_falls_back(self):
        bundle = {"updated": time.time() - 5 * 3600, "exchange": {}, "stash": {}}
        pb, direct = self.book(bundle)
        pb.load("My League")
        self.assertEqual(pb.source, "poe.ninja")
        self.assertTrue(direct)
        self.assertAlmostEqual(pb.price_item(parse_item(CURRENCY)).unit_ex, 1.0)

    def test_slug(self):
        self.assertEqual(league_slug("HC Conquerors of Wraeclast"), "hc-conquerors-of-wraeclast")


if __name__ == "__main__":
    unittest.main()

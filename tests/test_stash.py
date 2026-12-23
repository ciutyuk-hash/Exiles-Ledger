import unittest

import cv2
import numpy as np

from exilesledger.stacks import _digits, read_count
from exilesledger.stash_total import StashBook


def slot_with_number(text: str, size: int = 70) -> np.ndarray:
    """A dark slot with the game's digits (from the saved digit pictures) in the top-left."""
    slot = np.full((size, size, 3), (60, 20, 30), np.uint8)
    dh, dw = int(size * 0.22), int(size * 0.13)
    x = 4
    for ch in text:
        w = max(3, int(dh * 0.3)) if ch == "1" else dw     # the game's 1 is narrow
        g = cv2.resize(_digits()[int(ch)], (w, dh), interpolation=cv2.INTER_LINEAR) > 0.5
        slot[3:3 + dh, x:x + w][g] = (235, 235, 235)
        x += w + 2
    return slot


class StackTests(unittest.TestCase):
    def test_reads_numbers(self):
        for text in ("1", "7", "42", "169", "8695"):
            self.assertEqual(read_count(slot_with_number(text)), int(text), text)

    def test_other_screen_sizes_never_read_a_wrong_number(self):
        """1280x720 (0.5) to 4K (1.5): the same slot drawn smaller or bigger. A count may be
        left unknown, but never read as another number."""
        right = 0
        cases = [(z, t) for z in (0.5, 0.6, 0.75, 0.9, 1.25, 1.5) for t in ("7", "42", "169", "18")]
        for size, text in cases:
            slot = cv2.resize(slot_with_number(text), None, fx=size, fy=size,
                              interpolation=cv2.INTER_AREA if size < 1 else cv2.INTER_CUBIC)
            got = read_count(slot, size)
            self.assertIn(got, (None, int(text)), (size, text))
            right += got == int(text)
        self.assertGreaterEqual(right, len(cases) * 0.7)

    def test_no_number_on_other_screen_sizes(self):
        for size in (0.5, 0.75, 1.5):
            n = int(70 * size)
            self.assertIsNone(read_count(np.full((n, n, 3), (60, 20, 30), np.uint8), size))

    def test_no_number(self):
        self.assertIsNone(read_count(np.full((70, 70, 3), (60, 20, 30), np.uint8)))


class StashTotalTests(unittest.TestCase):
    def test_tabs_add_up_and_same_tab_is_not_counted_twice(self):
        book = StashBook()
        prices = {"Chaos Orb": 2.0, "Divine Orb": 300.0}
        book.record("currency", "Currency", None, [("Chaos Orb", 10), ("Divine Orb", 1)])
        look = np.full((64, 64), 40, np.uint8)
        book.record(None, None, look, [("Chaos Orb", 5)])
        book.record(None, None, look + 2, [("Chaos Orb", 6)])     # same tab, one more orb
        sm = book.summary(prices.get)
        self.assertEqual(sm["count"], 2)
        self.assertAlmostEqual(sm["total"], 10 * 2 + 300 + 6 * 2)
        self.assertEqual(sm["biggest"][0][0], "Divine Orb")
        self.assertEqual([b for b in sm["biggest"] if b[0] == "Chaos Orb"][0][1], 16)


if __name__ == "__main__":
    unittest.main()


class ChangeTests(unittest.TestCase):
    def test_one_item_taken_out_counts_as_a_change(self):
        from exilesledger.overlay import OverlayController
        rng = np.random.default_rng(1)
        tab = rng.integers(20, 200, (64, 64)).astype(np.int16)
        noisy = np.clip(tab + rng.integers(-3, 4, tab.shape), 0, 255).astype(np.int16)
        self.assertTrue(OverlayController._same(tab, noisy))
        taken = tab.copy()
        taken[10:15, 20:25] = 20          # one slot (about 5x5 of the 64x64 picture) now empty
        self.assertFalse(OverlayController._same(tab, taken))

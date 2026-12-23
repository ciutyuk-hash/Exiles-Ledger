import unittest

import cv2
import numpy as np

from exilesledger.layouts import LayoutBook


class LayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = LayoutBook()

    def test_all_layouts_load(self):
        ids = {l.id for l in self.book.layouts}
        self.assertTrue({"currency", "essences", "runes1", "abyss", "breach", "delirium"} <= ids)
        for l in self.book.layouts:
            self.assertGreater(len(l.slots), 10, l.id)

    def test_each_tab_is_recognised_even_when_shifted(self):
        for lay in self.book.layouts:
            big = cv2.resize(lay.ref, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
            frame = cv2.cvtColor(big, cv2.COLOR_GRAY2BGR)
            shifted = np.roll(np.roll(frame, 9, axis=1), -6, axis=0)
            for img in (frame, shifted):
                found = self.book.match(img, lay.ref_scale)
                self.assertIsNotNone(found, lay.id)
                self.assertEqual(found[0].id, lay.id)

    def test_tab_is_recognised_whatever_is_in_its_slots(self):
        """Other players have different items and stack sizes, or empty slots: only the
        background, frames and slot positions may decide which tab it is."""
        rng = np.random.default_rng(3)
        for lay in self.book.layouts:
            big = cv2.resize(lay.ref, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
            for fill in ("noise", "empty"):
                frame = cv2.cvtColor(big, cv2.COLOR_GRAY2BGR)
                for x, y, w, h in lay.slots:
                    p = int(w * 0.15)
                    inside = frame[y + p:y + h - p, x + p:x + w - p]
                    inside[:] = rng.integers(0, 255, inside.shape, dtype=np.uint8) \
                        if fill == "noise" else 22
                for f in (1.0, 0.75):
                    img = frame if f == 1 else cv2.resize(frame, None, fx=f, fy=f,
                                                          interpolation=cv2.INTER_AREA)
                    found = self.book.match(img, lay.ref_scale * f)
                    self.assertIsNotNone(found, (lay.id, fill, f))
                    self.assertEqual(found[0].id, lay.id, (fill, f))

    def test_wrong_set_up_size_is_measured_and_corrected(self):
        """At 1920x1080 the icon size guessed at set-up can be several percent out."""
        lay = next(l for l in self.book.layouts if l.id == "currency")
        big = cv2.resize(lay.ref, None, fx=4 * 0.75, fy=4 * 0.75, interpolation=cv2.INTER_AREA)
        frame = cv2.cvtColor(big, cv2.COLOR_GRAY2BGR)
        true = lay.ref_scale * 0.75
        for err in (0.96, 1.04, 0.85, 1.15):
            book = LayoutBook()
            found = book.match(frame, true * err) or (book.measure(frame, true * err)
                                                      and book.match(frame, true * err))
            self.assertTrue(found, err)
            self.assertEqual(found[0].id, "currency")
            self.assertAlmostEqual(book.true_scale(true * err) / true, 1.0, delta=0.006)

    def test_unknown_tab_is_left_to_the_normal_scan(self):
        grid = np.full((848, 850, 3), 18, np.uint8)
        for x in range(0, 850, 70):
            cv2.line(grid, (x, 0), (x, 847), (60, 70, 80), 2)
        for y in range(0, 848, 70):
            cv2.line(grid, (0, y), (849, y), (60, 70, 80), 2)
        self.assertIsNone(self.book.match(grid, 0.6496))

    def test_empty_placeholder_slot_is_not_filled(self):
        slot = np.full((70, 70, 3), (20, 17, 22), np.uint8)
        cv2.circle(slot, (35, 35), 20, (40, 30, 45), -1)       # faded picture
        self.assertFalse(LayoutBook.filled(slot, (0, 0, 70, 70)))
        slot[:] = (60, 20, 30)                                  # dark blue filled background
        cv2.circle(slot, (35, 35), 20, (200, 220, 240), -1)
        self.assertTrue(LayoutBook.filled(slot, (0, 0, 70, 70)))


if __name__ == "__main__":
    unittest.main()

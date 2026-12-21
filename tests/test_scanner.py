import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import cv2  # noqa: F401
    from synth import make_icons, make_screen
    from exilesledger.scanner import Scanner, find_scale
    HAVE_CV = True
except ImportError:
    HAVE_CV = False


@unittest.skipUnless(HAVE_CV, "opencv not installed")
class ScannerTests(unittest.TestCase):
    def test_find_and_recognise(self):
        entries = make_icons(80)
        screen, (rx, ry, w, h), truth = make_screen(entries, scale=0.6)
        region = screen[ry:ry + h, rx:rx + w]
        scale, n = find_scale(region, entries[:50])
        # test pictures are 78 px per square; the scanner sizes everything as 108 px per square
        self.assertAlmostEqual(scale, 0.6 * 78 / 108, delta=0.04)
        dets = Scanner(entries, scale).scan(region, (rx, ry))
        names = {t[0] for t in truth}
        found = [d.price.name for d in dets]
        self.assertGreaterEqual(sum(f in names for f in found), len(names) - 2)
        self.assertLessEqual(sum(f not in names for f in found), 1)  # ghosts/false hits


if __name__ == "__main__":
    unittest.main()

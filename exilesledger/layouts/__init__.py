"""Fixed layouts of PoE2's special stash tabs (Currency, Essences, Runes, Abyss, Breach…).

In these tabs every item has its own slot, shown as a faded picture when you have none.
Knowing where the slots are means the app does not have to search the whole tab: it checks
each slot, and when something is there it names it by looking only inside that slot.
This finds items the free search misses and never puts a price on an empty slot.

Each layout was measured from a screenshot at REF_SCALE (layouts.json, <id>.png).
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass

import cv2
import numpy as np

from ..scanner import Detection, Scanner
from ..stacks import read_count

HERE = os.path.dirname(os.path.abspath(__file__))
QUARTER = 0.25           # tabs are recognised on quarter-size grey pictures
INSET = 10               # quarter pixels cut off each side of the reference, so it can shift
MIN_MATCH = 0.55         # how alike the screen and a known tab must be
MIN_LEAD = 0.05          # ...and how much better than the next-best tab
SLOT_PAD = 0.12          # share of a slot's size kept round its edge when its inside is ignored
NAVY_SHARE = 0.40        # share of a slot's rim showing the dark blue "filled slot" colour
NAVY_SOME = 0.15         # ...a big picture may hide most of it (placeholders show about 0.11)
BRIGHT = 140             # brightest bits of a real item (placeholders stay under about 70)


@dataclass
class Layout:
    id: str
    name: str
    ref_scale: float
    size: tuple[int, int]
    slots: list[tuple[int, int, int, int]]
    categories: set
    items: dict            # slot index -> the item that belongs there (only where it matters)
    ref: np.ndarray        # quarter-size grey picture of the tab
    mask: np.ndarray = None  # 255 where the picture is the same for everyone, 0 inside slots


def navy_mask(img: np.ndarray) -> np.ndarray:
    b, g, r = (img[:, :, k].astype(np.int16) for k in range(3))
    return ((b > r + 12) & (b > g + 5) & (b < 110) & (b > 25)).astype(np.uint8)


def slot_colour_share(sub: np.ndarray) -> float:
    """How much of a slot's rim shows a stash slot's background: dark blue, or dark red for
    corrupted items. Items on the ground, in menus or in shops show none."""
    if sub is None or sub.shape[0] < 12 or sub.shape[1] < 12:
        return 0.0
    rim = _rim(sub.shape[1], sub.shape[0])
    b, g, r = (sub[:, :, k].astype(np.int16) for k in range(3))
    red = (r > b + 15) & (r > g + 10) & (r < 140) & (r > 30)
    return float(max(navy_mask(sub)[rim].mean(), red[rim].mean()))


def _rim(w: int, h: int) -> np.ndarray:
    m = np.zeros((h, w), bool)
    k = max(3, min(w, h) // 9)
    m[2:2 + k, 2:-2] = m[-2 - k:-2, 2:-2] = True
    m[2:-2, 2:2 + k] = m[2:-2, -2 - k:-2] = True
    return m


def _subpixel(res: np.ndarray, x: int, y: int, axis: int) -> float:
    """Refine a peak position to a fraction of a pixel (fit a parabola through 3 points)."""
    if axis == 1:
        if not 0 < x < res.shape[1] - 1:
            return 0.0
        a, b, c = res[y, x - 1], res[y, x], res[y, x + 1]
    else:
        if not 0 < y < res.shape[0] - 1:
            return 0.0
        a, b, c = res[y - 1, x], res[y, x], res[y + 1, x]
    d = a - 2 * b + c
    return float(max(-0.5, min(0.5, 0.5 * (a - c) / d))) if d < 0 else 0.0


def _shared_mask(lay: "Layout") -> np.ndarray:
    """Recognise a tab by what every player sees: its background, frames and where the slots
    are. The inside of each slot shows that player's own items and stack sizes, so it is left
    out of the comparison."""
    m = np.full(lay.ref.shape, 255, np.uint8)
    for x, y, w, h in lay.slots:
        px, py = w * SLOT_PAD, h * SLOT_PAD
        x0, y0 = int((x + px) * QUARTER), int((y + py) * QUARTER)
        x1, y1 = int(np.ceil((x + w - px) * QUARTER)), int(np.ceil((y + h - py) * QUARTER))
        m[max(0, y0):y1, max(0, x0):x1] = 0
    return m


def _grey_quarter(img: np.ndarray) -> np.ndarray:
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return cv2.resize(g, None, fx=QUARTER, fy=QUARTER, interpolation=cv2.INTER_AREA)


class LayoutBook:
    def __init__(self, folder: str = HERE):
        self.layouts: list[Layout] = []
        path = os.path.join(folder, "layouts.json")
        if not os.path.exists(path):
            return
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        for d in data["layouts"]:
            ref = cv2.imread(os.path.join(folder, d["id"] + ".png"), cv2.IMREAD_GRAYSCALE)
            if ref is None:
                continue
            self.layouts.append(Layout(
                id=d["id"], name=d["name"], ref_scale=float(d["ref_scale"]),
                size=tuple(d["size"]), slots=[tuple(s[:4]) for s in d["slots"]],
                categories=set(d.get("categories", [])), ref=ref,
                items={i: s[4] for i, s in enumerate(d["slots"]) if len(s) > 4}))
            self.layouts[-1].mask = _shared_mask(self.layouts[-1])

    # -------------------------------------------------------------------- matching
    def match(self, frame: np.ndarray, scale: float):
        """Which known tab is on screen? Returns (layout, factor, dx, dy, score) or None.

        factor maps layout pixels to frame pixels; (dx, dy) is where the layout's corner sits.
        """
        if not self.layouts or frame is None or frame.size == 0:
            return None
        scored = []
        for lay in self.layouts:
            f = scale / lay.ref_scale
            small = _grey_quarter(cv2.resize(frame, None, fx=1 / f, fy=1 / f,
                                             interpolation=cv2.INTER_AREA)) if abs(f - 1) > 0.02 \
                else _grey_quarter(frame)
            ref = lay.ref[INSET:-INSET, INSET:-INSET]
            mask = lay.mask[INSET:-INSET, INSET:-INSET]
            if ref.shape[0] > small.shape[0] or ref.shape[1] > small.shape[1]:
                pad_y = max(0, ref.shape[0] - small.shape[0]) + 2
                pad_x = max(0, ref.shape[1] - small.shape[1]) + 2
                small = cv2.copyMakeBorder(small, pad_y, pad_y, pad_x, pad_x, cv2.BORDER_REPLICATE)
            else:
                pad_x = pad_y = 0
            res = cv2.matchTemplate(small, ref, cv2.TM_CCOEFF_NORMED, mask=mask)
            res = np.clip(np.nan_to_num(res, nan=0.0, posinf=0.0, neginf=0.0), -1.0, 1.0)
            _, v, _, (x, y) = cv2.minMaxLoc(res)
            x, y = x + _subpixel(res, x, y, 1), y + _subpixel(res, x, y, 0)
            dx = (x - pad_x - INSET) / QUARTER * f
            dy = (y - pad_y - INSET) / QUARTER * f
            scored.append((float(v), lay, f, dx, dy))
        scored.sort(key=lambda s: -s[0])
        best = scored[0]
        second = scored[1][0] if len(scored) > 1 else 0.0
        if best[0] < MIN_MATCH or best[0] - second < MIN_LEAD:
            return None
        v, lay, f, dx, dy = best
        return lay, f, dx, dy, v

    def slot_boxes(self, frame: np.ndarray, found, with_index: bool = False) -> list:
        lay, f, dx, dy, _ = found
        H, W = frame.shape[:2]
        out = []
        for i, (x, y, w, h) in enumerate(lay.slots):
            X, Y = int(round(dx + x * f)), int(round(dy + y * f))
            ww, hh = int(round(w * f)), int(round(h * f))
            if X < 0 or Y < 0 or X + ww > W or Y + hh > H:
                continue
            out.append((i, (X, Y, ww, hh)) if with_index else (X, Y, ww, hh))
        return out

    @staticmethod
    def filled(frame: np.ndarray, box) -> bool:
        """Is there an item in this slot (not just its faded placeholder)?

        A filled slot has the dark blue background showing round its rim. Big pictures
        (Perfect essences) cover most of the rim, but they are bright where placeholders
        are always dim.
        """
        x, y, w, h = box
        sub = frame[y:y + h, x:x + w]
        if sub.shape[0] < 12 or sub.shape[1] < 12:
            return False
        rim = float(navy_mask(sub)[_rim(sub.shape[1], sub.shape[0])].mean())
        if rim >= NAVY_SHARE:
            return True
        if rim < NAVY_SOME:
            return False
        hh, ww = sub.shape[0] // 6, sub.shape[1] // 6
        v = cv2.cvtColor(sub[hh:-hh, ww:-ww], cv2.COLOR_BGR2HSV)[:, :, 2]
        return float(np.percentile(v, 95)) >= BRIGHT

    def detect(self, frame: np.ndarray, scanner: Scanner, scale: float, found=None):
        """Prices for a known tab, or None when the tab is not one we know.

        found: a match from earlier (e.g. while a tooltip hides part of the tab).
        """
        if found is None:
            found = self.match(frame, scale)
        if found is None:
            return None
        lay = found[0]
        # Every priced item, including ones whose picture is too thin to search for on its own
        # (Arcanist's Etcher): the slot still says which item it is.
        by_name = {name: price for name, (price, _) in getattr(scanner, "_icons", {}).items()}
        by_name.update({t.price.name: t.price for t in scanner.templates})
        out = []
        for i, box in self.slot_boxes(frame, found, with_index=True):
            if not self.filled(frame, box):
                continue
            x, y, w, h = box
            m = max(4, w // 12)
            crop = frame[max(0, y - m):y + h + m, max(0, x - m):x + w + m]
            hit = scanner.identify(crop, lay.categories or None)
            if hit is None:
                continue
            price, score = hit
            # Each of these slots only ever holds one item. Pictures that differ only in a tier
            # mark or a shade (Orb / Greater Orb, Lesser / Greater essence) are settled by the slot.
            meant = by_name.get(lay.items.get(i, ""))
            if meant is not None and (meant.icon == price.icon or meant.category == price.category):
                price = meant
            count = read_count(frame[y:y + h, x:x + w]) or 1
            out.append(Detection(x=x, y=y, w=w, h=h, price=price, score=score, count=count))
        return out

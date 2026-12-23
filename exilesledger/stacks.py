"""Read the stack size (the white number in a slot's top-left corner).

The game always draws it in the same font, so each digit is compared with a small picture of
that digit (layouts/digits.npy, 14x10, taken from real stash screenshots at 2560x1440, where a
slot is REF_SLOT pixels tall).

On other screens the digits are smaller or bigger and their edges softer, so slots of another
size are read with settings for their size band (SIZE_BANDS), tuned on the same screenshots
shrunk and enlarged from 1280x720 to 4K. Those readings give up rather than guess when a digit
is unclear, so a count is left unknown instead of shown wrong.
"""
from __future__ import annotations

import os

import cv2
import numpy as np

_DIGITS = None
MAX_DIFF = 0.16
OUTLINE_MAX = 75     # digits have a dark outline (real ones measure at most 45)
REF_SLOT = 70        # slot height (pixels) the digit pictures were taken at
MARGIN = 0.04        # the best digit must beat the second best by this much
MAX_ASPECT = 0.8    # no digit is wider than this share of its height
AFTER_MAX = 0.25    # white bits after a number, as a share of a digit, that mean one is missing

# Settings per slot size, relative to REF_SLOT: below 0.7 (e.g. 1280x720), up to 1.1
# (1920x1080 and 2560x1440 with a smaller UI), and larger (4K).
SIZE_BANDS = {
    "small": dict(spread=60, min_top=110, floor=90, rel=0.55, outline=115, ringpct=50,
                  maxdiff=0.28, enlarge=True, soft=False, near_lo=0.6, hfrac=0.65, one=0.45,
                  margin=MARGIN, after_max=AFTER_MAX, strict=True),
    "mid": dict(spread=80, min_top=140, floor=90, rel=0.65, outline=115, ringpct=50,
                maxdiff=0.26, enlarge=False, soft=True, near_lo=0.6, hfrac=0.72, one=0.45,
                margin=MARGIN, after_max=99.0, strict=False),
    "large": dict(spread=80, min_top=120, floor=110, rel=0.65, outline=115, ringpct=25,
                  maxdiff=0.26, enlarge=False, soft=False, near_lo=0.6, hfrac=0.72, one=0.45,
                margin=MARGIN, after_max=99.0, strict=False),
}
_SOFT = None


def _digits() -> np.ndarray:
    global _DIGITS
    if _DIGITS is None:
        _DIGITS = np.load(os.path.join(os.path.dirname(__file__), "layouts", "digits.npy"))
    return _DIGITS


def _text_mask(img: np.ndarray) -> np.ndarray:
    b, g, r = (img[:, :, k].astype(np.int16) for k in range(3))
    mn = np.minimum(np.minimum(b, g), r)
    mx = np.maximum(np.maximum(b, g), r)
    return ((mn > 165) & (mx - mn < 60)).astype(np.uint8)


def _glyphs(slot: np.ndarray) -> list[np.ndarray]:
    h, w = slot.shape[:2]
    reg = slot[:int(h * 0.45), :int(w * 0.75)]
    n, lab, st, _ = cv2.connectedComponentsWithStats(_text_mask(reg), connectivity=8)
    grey = cv2.cvtColor(reg, cv2.COLOR_BGR2GRAY)
    found = []
    for i in range(1, n):
        x, y, ww, hh, a = st[i]
        if 0.13 * h <= hh <= 0.36 * h and ww <= 0.3 * w and a >= 6 and y <= 0.2 * h:
            # The game outlines its digits in black; bright bits of an item picture aren't.
            y0, y1, x0, x1 = max(0, y - 1), y + hh + 1, max(0, x - 1), x + ww + 1
            mk = (lab[y0:y1, x0:x1] == i).astype(np.uint8)
            ring = cv2.dilate(mk, np.ones((3, 3), np.uint8)) > mk
            if ring.any() and float(grey[y0:y1, x0:x1][ring].mean()) > OUTLINE_MAX:
                continue
            found.append((x, y, ww, hh, (lab[y:y + hh, x:x + ww] == i)))
    if not found:
        return []
    found.sort(key=lambda g: g[0])
    run = [found[0]]
    for g in found[1:]:
        last = run[-1]
        if abs((g[1] + g[3]) - (last[1] + last[3])) <= 3 and g[0] - (last[0] + last[2]) <= 0.08 * w \
                and abs(g[3] - run[0][3]) <= max(2, 0.2 * run[0][3]):
            run.append(g)
    if run[0][0] > 0.35 * w:
        return []
    return [cv2.resize(g[4].astype(np.float32), (10, 14), interpolation=cv2.INTER_AREA) for g in run]


def _soft_digits() -> np.ndarray:
    global _SOFT
    if _SOFT is None:
        _SOFT = np.stack([cv2.GaussianBlur(d.astype(np.float32), (3, 3), 0.8) for d in _digits()])
    return _SOFT


def _band(k: float) -> dict:
    return SIZE_BANDS["small" if k < 0.7 else "mid" if k < 1.1 else "large"]


def _glyphs_any_size(slot: np.ndarray, P: dict, size: float):
    """Digit shapes and their width/height, or None when a digit seems to be missing."""
    h, w = slot.shape[:2]
    reg = slot[:int(h * 0.45), :int(w * 0.75)]
    b, g, r = (reg[:, :, k].astype(np.int16) for k in range(3))
    mn = np.minimum(np.minimum(b, g), r)
    mx = np.maximum(np.maximum(b, g), r)
    white = mx - mn < P["spread"]
    if not white.any():
        return []
    top = float(np.percentile(mn[white], 99.5))        # how bright this slot's white text is
    if top < P["min_top"]:
        return []
    mask = ((mn > max(P["floor"], top * P["rel"])) & white).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    grey = cv2.cvtColor(reg, cv2.COLOR_BGR2GRAY)
    found = []
    for i in range(1, n):
        x, y, ww, hh, a = st[i]
        if 0.13 * h <= hh <= 0.36 * h and ww <= 0.3 * w and a >= 6 * size ** 2 \
                and y <= 0.2 * h:
            y0, y1, x0, x1 = max(0, y - 1), y + hh + 1, max(0, x - 1), x + ww + 1
            mk = (lab[y0:y1, x0:x1] == i).astype(np.uint8)
            ring = cv2.dilate(mk, np.ones((3, 3), np.uint8)) > mk
            # Softer edges: look at the darkest part of the outline, not its average.
            if ring.any() and float(np.percentile(grey[y0:y1, x0:x1][ring], P["ringpct"])) \
                    > P["outline"]:
                continue
            found.append((x, y, ww, hh, lab[y:y + hh, x:x + ww] == i))
    if not found:
        return []
    found.sort(key=lambda q: q[0])
    run = [found[0]]
    for q in found[1:]:
        last = run[-1]
        tall = max(z[3] for z in run + [q])
        # A small "1" loses the tip of its stroke, so heights in a number may differ a bit.
        if abs((q[1] + q[3]) - (last[1] + last[3])) <= max(3, 0.05 * h) \
                and q[0] - (last[0] + last[2]) <= 0.08 * w \
                and min(q[3], min(z[3] for z in run)) >= P["hfrac"] * tall:
            run.append(q)
    if run[0][0] > 0.35 * w:
        return []
    last, rh = run[-1], run[0][3]
    ry0, ry1 = min(q[1] for q in run), max(q[1] + q[3] for q in run)
    for i in range(1, n):
        x, y, ww, hh, a = st[i]
        if last[0] + last[2] - 1 <= x <= last[0] + last[2] + 0.08 * w \
                and P["near_lo"] * rh <= hh <= 1.25 * rh \
                and (abs((y + hh) - ry1) <= max(2, 0.2 * rh)
                     or (P["strict"] and (abs((y + hh) - ry1) <= max(2, 0.3 * rh)
                                          or abs(y - ry0) <= max(2, 0.2 * rh)))) \
                and y < ry1 and y + hh > ry0 and not any(x == q[0] and y == q[1] for q in run):
            return None          # something digit-like right after the number: one may be missing
    # Pieces of white text inside the number's line, just right of it: a digit broke up
    # (small screens) and was missed, so the number would read short.
    x0, x1 = last[0] + last[2], last[0] + last[2] + rh
    bits = sum(int(st[i][4]) for i in range(1, n)
               if x0 <= st[i][0] <= x1 and st[i][1] >= ry0 - 2 and st[i][1] + st[i][3] <= ry1 + 2
               and not any(st[i][0] == q[0] and st[i][1] == q[1] for q in run))
    if bits >= P["after_max"] * float(np.mean([q[4].sum() for q in run])):
        return None
    # White starting right where a next digit would, level with the digits' tops: a digit
    # stuck to the item picture behind it. The number may go on, so don't read it short.
    for i in range(1, n if P["strict"] else 1):
        x, y, ww, hh, a = st[i]
        if last[0] + last[2] - 1 <= x <= last[0] + last[2] + 0.06 * w and abs(y - ry0) <= 0.3 * rh \
                and hh >= 0.6 * rh and not any(x == q[0] and y == q[1] for q in run):
            return None
    if any(q[2] > MAX_ASPECT * q[3] for q in run):
        return None              # wider than any digit: not a number
    return [(cv2.resize(q[4].astype(np.float32), (10, 14), interpolation=cv2.INTER_AREA),
             q[2] / q[3]) for q in run]


def _read_any_size(slot_bgr: np.ndarray, size: float) -> int | None:
    P = _band(size)
    if P["enlarge"]:
        k = 1.0 / size
        slot_bgr = cv2.resize(slot_bgr, None, fx=k, fy=k, interpolation=cv2.INTER_LINEAR)
        size = 1.0
    glyphs = _glyphs_any_size(slot_bgr, P, size)
    if not glyphs:
        return None
    digits = _soft_digits() if P["soft"] else _digits()
    text = ""
    for g, aspect in glyphs:
        if P["soft"]:
            g = cv2.GaussianBlur(g, (3, 3), 0.8)
        diffs = np.abs(digits - g[None]).mean(axis=(1, 2))
        if aspect < P["one"]:                   # narrow: only a 1 is that thin
            diffs = np.where(np.arange(10) == 1, diffs, 9.0)
        elif aspect > P["one"] + 0.1:           # wide: never a 1
            diffs[1] = 9.0
        order = np.argsort(diffs)
        k = int(order[0])
        if diffs[k] > P["maxdiff"] or diffs[order[1]] - diffs[k] < P["margin"]:
            return None                          # unclear digit: don't guess
        text += str(k)
    if not text or len(text) > 6:
        return None
    n = int(text)
    return n if n > 0 else None


def read_count(slot_bgr: np.ndarray, size: float = 1.0) -> int | None:
    """The stack size shown in this slot, or None when there is no readable number.

    size: how big the stash is drawn compared with the 2560x1440 screenshots the digits come
    from (about 0.75 at 1920x1080, 1.5 at 4K)."""
    if slot_bgr is None or slot_bgr.shape[0] < 14 or slot_bgr.shape[1] < 14:
        return None
    if not 0.95 <= size <= 1.05:
        return _read_any_size(slot_bgr, size)    # another screen size
    if slot_bgr.shape[0] < 20 or slot_bgr.shape[1] < 20:
        return None
    digits = _digits()
    text = ""
    for g in _glyphs(slot_bgr):
        diffs = np.abs(digits - g[None]).mean(axis=(1, 2))
        k = int(np.argmin(diffs))
        if diffs[k] > MAX_DIFF:
            break
        text += str(k)
    if not text or len(text) > 6:
        return None
    n = int(text)
    return n if n > 0 else None


def slot_around(frame: np.ndarray, x: int, y: int, w: int, h: int) -> np.ndarray:
    """The slot an item box sits in (item pictures can be a little smaller than the slot)."""
    H, W = frame.shape[:2]
    mx, my = int(w * 0.06), int(h * 0.06)
    x0, y0 = max(0, x - mx), max(0, y - my)
    return frame[y0:min(H, y + h + my), x0:min(W, x + w + mx)]

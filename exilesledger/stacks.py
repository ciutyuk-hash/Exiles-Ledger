"""Read the stack size (the white number in a slot's top-left corner).

The game always draws it in the same font, so each digit is compared with a small picture of
that digit (layouts/digits.npy, 14x10, taken from real stash screenshots).
"""
from __future__ import annotations

import os

import cv2
import numpy as np

_DIGITS = None
MAX_DIFF = 0.16
OUTLINE_MAX = 75     # digits have a dark outline (real ones measure at most 45)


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


def read_count(slot_bgr: np.ndarray) -> int | None:
    """The stack size shown in this slot, or None when there is no readable number."""
    if slot_bgr is None or slot_bgr.shape[0] < 20 or slot_bgr.shape[1] < 20:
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

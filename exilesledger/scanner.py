"""Find known item icons in a screenshot of the stash.

Every priced item from poe.ninja comes with an icon. We shrink each icon to the size
it appears in game and look for it in the stash area with OpenCV template matching.
The top-left corner of each icon (where the stack size number is drawn) is ignored.
"""
from __future__ import annotations

import base64
import json
import os
import time
from dataclasses import dataclass

import cv2
import numpy as np

from .pricing import Price

WORK_CELL = 36          # an ordinary 1x1 icon is matched at about this many pixels
DEFAULT_THRESHOLD = 0.76   # tested on real essence, abyss and empty tabs
COLOUR_WEIGHT = 1.5
COARSE_MARGIN = 0.10
MAX_COLOUR_DIFF = 0.22   # beyond this the colours clearly don't match   # how much lower the rough check may score than the real one
SLOT_BG = np.array([22, 22, 24], np.float32)  # dark stash slot behind icons (BGR)


@dataclass
class Detection:
    x: int
    y: int
    w: int
    h: int
    price: Price
    score: float
    count: int = 1          # stack size read from the slot (1 when there is no number)


@dataclass
class _Template:
    price: Price
    bgr: np.ndarray
    mask: np.ndarray
    mean_v: float
    mean_s: float
    top: int
    full_h: int
    mean_bgr: np.ndarray
    detail: float = 0.0
    coarse: np.ndarray | None = None


REF_CELL = 108.0   # poe.ninja draws one inventory square as 108 pixels; everything is sized to that


def icon_cells(url: str) -> tuple[int, int]:
    """How many inventory squares (wide, high) an icon covers.

    GGG's own image links (web.poecdn.com/gen/image/<base64>/…) say it, e.g. a belt is 2x1.
    poe.ninja's currency-style pictures are always one square.
    """
    if "/gen/image/" in url:
        try:
            seg = url.split("/gen/image/")[1].split("/")[0]
            info = json.loads(base64.urlsafe_b64decode(seg + "=" * (-len(seg) % 4)))
            meta = next(x for x in info if isinstance(x, dict))
            return max(1, int(meta.get("w", 1))), max(1, int(meta.get("h", 1)))
        except Exception:  # noqa: BLE001
            pass
    return 1, 1


def icon_unit(icons: list[np.ndarray]) -> float:
    """Size in icon-file pixels of a 1x1 icon (the smallest common icon size)."""
    sizes = sorted(min(i.shape[0], i.shape[1]) for i in icons if i is not None)
    if not sizes:
        return 64.0
    return float(sizes[len(sizes) // 4])


def _trim(icon: np.ndarray) -> np.ndarray | None:
    a = icon[:, :, 3]
    ys, xs = np.where(a > 20)
    if len(xs) < 20:
        return None
    return icon[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


class Scanner:
    def __init__(self, entries: list[tuple[Price, np.ndarray]], scale: float,
                 threshold: float = DEFAULT_THRESHOLD):
        """entries: (price, BGRA icon). scale: screen pixels per icon-file pixel."""
        self.scale = scale
        self.threshold = threshold
        # scale = screen pixels per poe.ninja picture pixel (108 px per inventory square).
        self.down = min(1.0, WORK_CELL / max(REF_CELL * scale, 1.0))
        self.templates: list[_Template] = []
        self._icons = {}           # price name -> original picture, for the full-size check
        self._full = {}            # price name -> (bgr, mask) at screen size, made when needed
        for price, icon in entries:
            self._icons.setdefault(price.name, (price, icon))
            # Bring every picture to 108 px per square first: GGG's unique pictures use 47,
            # and a few poe.ninja ones 80, so one shared scale would make them the wrong size.
            cw, _ = icon_cells(getattr(price, "icon", "") or "")
            per_square = icon.shape[1] / cw
            f = scale * self.down * (REF_CELL / max(per_square, 1.0))
            t = _trim(icon)
            if t is None:
                continue
            w, h = int(round(t.shape[1] * f)), int(round(t.shape[0] * f))
            if w < 8 or h < 8:
                continue
            small = cv2.resize(t, (w, h), interpolation=cv2.INTER_AREA)
            alpha = small[:, :, 3].astype(np.float32) / 255.0
            bgr = (small[:, :, :3].astype(np.float32) * alpha[:, :, None]
                   + SLOT_BG * (1 - alpha[:, :, None])).astype(np.uint8)
            m = (small[:, :, 3] > 140).astype(np.uint8)
            # Stack size numbers sit at the top-left: match only the lower part of the icon.
            top = int(h * 0.40)
            bgr, m = np.ascontiguousarray(bgr[top:]), m[top:]
            if m.sum() < 0.15 * m.size or bgr.shape[0] < 6:
                continue
            hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
            sel = m.astype(bool)
            coarse = cv2.resize(bgr, (max(4, bgr.shape[1] // 2), max(3, bgr.shape[0] // 2)),
                                interpolation=cv2.INTER_AREA)
            self.templates.append(_Template(
                price=price, bgr=bgr, mask=m, top=top, full_h=h,
                mean_bgr=bgr[m.astype(bool)].astype(np.float32).mean(axis=0),
                detail=_detail(bgr, m.astype(bool)),
                coarse=coarse,
                mean_v=float(hsv[:, :, 2][sel].mean()), mean_s=float(hsv[:, :, 1][sel].mean())))

    # ------------------------------------------------------------------ scanning
    def prepare(self, image_bgr: np.ndarray) -> dict:
        img = image_bgr
        if self.down < 1.0:
            img = cv2.resize(img, None, fx=self.down, fy=self.down, interpolation=cv2.INTER_AREA)
        H, W = img.shape[:2]
        return {"img": img, "hsv": cv2.cvtColor(img, cv2.COLOR_BGR2HSV),
                "coarse": cv2.resize(img, (W // 2, H // 2), interpolation=cv2.INTER_AREA)}

    def _match_one(self, prep: dict, t: _Template) -> list[tuple]:
        img, hsv, coarse_img = prep["img"], prep["hsv"], prep["coarse"]
        H, W = img.shape[:2]
        th, tw = t.bgr.shape[:2]
        if th > H or tw > W:
            return []
        # Quick rough check at half size; most icons are ruled out here.
        ch, cw = t.coarse.shape[:2]
        if ch < coarse_img.shape[0] and cw < coarse_img.shape[1]:
            rough = cv2.matchTemplate(coarse_img, t.coarse, cv2.TM_CCOEFF_NORMED)
            if np.nan_to_num(rough).max() < self.threshold - COARSE_MARGIN:
                return []
        res = cv2.matchTemplate(img, t.bgr, cv2.TM_CCOEFF_NORMED)
        res = np.nan_to_num(res, nan=0.0, posinf=0.0, neginf=0.0)
        if res.max() < self.threshold:
            return []
        k = max(3, min(th, tw) // 2) | 1
        peaks = (res >= self.threshold) & (res == cv2.dilate(res, np.ones((k, k), np.float32)))
        ys, xs = np.nonzero(peaks)
        sel = t.mask.astype(bool)
        out = []
        for y, x in zip(ys, xs):
            patch = hsv[y:y + th, x:x + tw]
            v = float(patch[:, :, 2][sel].mean())
            s = float(patch[:, :, 1][sel].mean())
            # Greyed-out placeholders in special tabs are dim and washed out.
            if t.mean_v > 30 and v < 0.6 * t.mean_v:
                continue
            if t.mean_s > 50 and s < 0.45 * t.mean_s:
                continue
            # Empty slots are dark and nearly flat; a real icon has about as much detail
            # (light and dark spots) as the picture it matched.
            if t.detail > 12 and _detail(img[y:y + th, x:x + tw], sel) < 0.5 * t.detail:
                continue
            # Same shape but different tint (Gnawed vs Preserved…): prefer the closer colour.
            pb = img[y:y + th, x:x + tw][sel].astype(np.float32).mean(axis=0)
            cdist = float(np.abs(pb - t.mean_bgr).mean()) / 255.0
            if cdist > MAX_COLOUR_DIFF:
                continue
            rank = float(res[y, x]) - COLOUR_WEIGHT * cdist
            # Report the whole icon box, not just the lower part we matched.
            out.append((rank, int(x), int(y) - t.top, tw, t.full_h, t, float(res[y, x])))
        return out

    def identify(self, crop_bgr: np.ndarray, categories: set | None = None,
                 min_score: float = 0.55) -> tuple[Price, float] | None:
        """Name the one item inside a stash slot (the crop is the slot plus a small margin).

        We already know something is there, so a lower score is enough; colour still decides
        between icons of the same shape.
        """
        img = crop_bgr
        if self.down < 1.0:
            img = cv2.resize(img, None, fx=self.down, fy=self.down, interpolation=cv2.INTER_AREA)
        H, W = img.shape[:2]

        shortlist = {"list": []}

        def best_of(templates):
            best = None
            for t in templates:
                th, tw = t.bgr.shape[:2]
                if th > H or tw > W:
                    continue
                res = np.nan_to_num(cv2.matchTemplate(img, t.bgr, cv2.TM_CCOEFF_NORMED))
                _, v, _, (x, y) = cv2.minMaxLoc(res)
                if v < min_score:
                    continue
                pb = img[y:y + th, x:x + tw][t.mask.astype(bool)].astype(np.float32).mean(axis=0)
                cdist = float(np.abs(pb - t.mean_bgr).mean()) / 255.0
                if cdist > MAX_COLOUR_DIFF:
                    continue
                rank = float(v) - COLOUR_WEIGHT * cdist
                shortlist["list"].append((rank, t))
                if best is None or rank > best[0]:
                    best = (rank, t.price, float(v))
            shortlist["list"].sort(key=lambda r: -r[0])
            return best

        found = None
        if categories:
            found = best_of([t for t in self.templates if t.price.category in categories])
        if found is None or found[2] < 0.7:
            other = best_of([t for t in self.templates
                             if not categories or t.price.category not in categories])
            if other is not None and (found is None or other[0] > found[0] + 0.05):
                found = other
        if found is None:
            return None
        # Several icons can look alike when shrunk (soul cores differ only in small details):
        # compare the closest few again at full size, pixel by pixel and in colour.
        close = shortlist.get("list", [])
        if len(close) > 1:
            best = self._refine(crop_bgr, [t for _, t in close if _ >= found[0] - 0.12][:6])
            if best is not None:
                return best
        return (found[1], found[2])

    def _full_template(self, price: Price):
        hit = self._full.get(price.name)
        if hit is None:
            _, icon = self._icons.get(price.name, (None, None))
            if icon is None:
                return None
            cw, _ = icon_cells(getattr(price, "icon", "") or "")
            f = self.scale * (REF_CELL / max(icon.shape[1] / cw, 1.0))
            t = _trim(icon)
            if t is None:
                return None
            w, h = int(round(t.shape[1] * f)), int(round(t.shape[0] * f))
            small = cv2.resize(t, (w, h), interpolation=cv2.INTER_AREA)
            alpha = small[:, :, 3].astype(np.float32) / 255.0
            bgr = (small[:, :, :3].astype(np.float32) * alpha[:, :, None]
                   + SLOT_BG * (1 - alpha[:, :, None])).astype(np.uint8)
            top = int(h * 0.40)
            hit = (np.ascontiguousarray(bgr[top:]), (small[top:, :, 3] > 140))
            self._full[price.name] = hit
        return hit

    def _refine(self, crop_bgr: np.ndarray, templates: list) -> tuple[Price, float] | None:
        H, W = crop_bgr.shape[:2]
        best = None
        for t in templates:
            ft = self._full_template(t.price)
            if ft is None:
                continue
            bgr, sel = ft
            th, tw = bgr.shape[:2]
            if th > H or tw > W or sel.sum() < 30:
                continue
            res = np.nan_to_num(cv2.matchTemplate(crop_bgr, bgr, cv2.TM_CCOEFF_NORMED))
            _, v, _, (x, y) = cv2.minMaxLoc(res)
            patch = crop_bgr[y:y + th, x:x + tw][sel].astype(np.float32)
            pix = float(np.abs(patch - bgr[sel].astype(np.float32)).mean()) / 255.0
            rank = float(v) - 2.0 * pix
            if best is None or rank > best[0]:
                best = (rank, t.price, float(v))
        return (best[1], best[2]) if best else None

    def candidates(self, prep: dict, templates: list[_Template] | None = None) -> list[tuple]:
        """Match many icons at once, spread over all CPU cores (OpenCV releases the GIL)."""
        templates = self.templates if templates is None else templates
        if not templates:
            return []
        out: list[tuple] = []
        for part in _pool().map(lambda t: self._match_one(prep, t), templates, chunksize=1) \
                if len(templates) > 8 else map(lambda t: self._match_one(prep, t), templates):
            out.extend(part)
        return out

    def finish(self, cands: list[tuple], offset: tuple[int, int] = (0, 0)) -> list[Detection]:
        cands = sorted(cands, key=lambda c: c[0], reverse=True)
        kept: list[tuple] = []
        for c in cands:
            if all(_iou(c, k) < 0.25 for k in kept):
                kept.append(c)
        ox, oy = offset
        inv = 1.0 / self.down
        return [Detection(x=ox + int(x * inv), y=oy + int(y * inv), w=int(w * inv), h=int(h * inv),
                          price=t.price, score=raw) for _, x, y, w, h, t, raw in kept]

    def scan(self, image_bgr: np.ndarray, offset: tuple[int, int] = (0, 0)) -> list[Detection]:
        if not self.templates:
            return []
        return self.finish(self.candidates(self.prepare(image_bgr)), offset)


_POOL = None


def _pool():
    global _POOL
    if _POOL is None:
        from concurrent.futures import ThreadPoolExecutor
        _POOL = ThreadPoolExecutor(max_workers=max(2, min(12, (os.cpu_count() or 4) - 1)),
                                   thread_name_prefix="scan")
    return _POOL


def _detail(bgr: np.ndarray, sel: np.ndarray) -> float:
    """How much light/dark variation a picture has (standard deviation of brightness)."""
    g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)[sel]
    return float(g.std()) if g.size else 0.0


def _iou(a, b) -> float:
    ax, ay, aw, ah = a[1], a[2], a[3], a[4]
    bx, by, bw, bh = b[1], b[2], b[3], b[4]
    ix = max(0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    if inter == 0:
        return 0.0
    # Overlap relative to the smaller box, so a small icon inside a big one counts.
    return inter / min(aw * ah, bw * bh)


def find_scale(image_bgr: np.ndarray, entries: list[tuple[Price, np.ndarray]],
               lo: float = 0.3, hi: float = 1.6, progress=None) -> tuple[float, int]:
    """Try a range of icon sizes and return (best scale, items found at it)."""
    def score(s: float) -> tuple[int, float]:
        dets = Scanner(entries, s, threshold=0.78).scan(image_bgr)
        strong = [d.score for d in dets if d.score >= 0.86]
        return len(strong), sum(strong)

    coarse = list(np.geomspace(lo, hi, 14))
    best, best_key = coarse[0], (-1, 0.0)
    for i, s in enumerate(coarse):
        if progress:
            progress(i + 1, len(coarse) + 7)
        key = score(s)
        if key > best_key:
            best, best_key = s, key
    base = best
    for j, f in enumerate(np.linspace(0.92, 1.08, 7)):
        if progress:
            progress(len(coarse) + j + 1, len(coarse) + 7)
        s = base * f
        key = score(s)
        if key > best_key:
            best, best_key = s, key
    return float(best), best_key[0]

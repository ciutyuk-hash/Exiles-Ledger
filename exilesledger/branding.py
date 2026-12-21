"""The app's chest icon, drawn in code so it needs no image files."""
from __future__ import annotations

import base64
import struct

import cv2
import numpy as np


def _poly(img, pts, colour, s):
    cv2.fillPoly(img, [np.round(np.array(pts) * s).astype(np.int32)], colour, cv2.LINE_AA)


def draw_chest(size: int = 256) -> np.ndarray:
    """A wooden treasure chest with gold bands and a glow of coins. BGRA."""
    S = 1024
    s = S / 100.0
    img = np.zeros((S, S, 4), np.uint8)

    wood_dark, wood, wood_light = (20, 45, 90, 255), (35, 75, 140, 255), (55, 105, 180, 255)
    gold_dark, gold, gold_light = (10, 120, 190, 255), (40, 175, 240, 255), (140, 225, 255, 255)
    outline = (12, 18, 28, 255)

    # soft golden glow behind
    glow = np.zeros((S, S), np.float32)
    cv2.circle(glow, (int(50 * s), int(42 * s)), int(36 * s), 1.0, -1, cv2.LINE_AA)
    glow = cv2.GaussianBlur(glow, (0, 0), 9 * s)
    for c, v in enumerate((60, 200, 255)):
        img[:, :, c] = (glow * v).astype(np.uint8)
    img[:, :, 3] = (glow * 170).astype(np.uint8)

    # coins peeking out of the open lid
    for cx, cy, r in ((38, 40, 7), (50, 36, 8), (62, 40, 7), (44, 44, 6), (57, 44, 6)):
        cv2.circle(img, (int(cx * s), int(cy * s)), int(r * s), outline, -1, cv2.LINE_AA)
        cv2.circle(img, (int(cx * s), int(cy * s)), int((r - 1.2) * s), gold, -1, cv2.LINE_AA)
        cv2.circle(img, (int((cx - 1.5) * s), int((cy - 1.5) * s)), int(r * 0.35 * s), gold_light, -1, cv2.LINE_AA)

    # lid (rounded top, slightly open)
    _poly(img, [(12, 48), (12, 36), (20, 24), (80, 24), (88, 36), (88, 48)], outline, s)
    _poly(img, [(15, 46), (15, 37), (22, 27), (78, 27), (85, 37), (85, 46)], wood, s)
    _poly(img, [(22, 27), (78, 27), (82, 33), (18, 33)], wood_light, s)

    # body
    cv2.rectangle(img, (int(10 * s), int(46 * s)), (int(90 * s), int(88 * s)), outline, -1, cv2.LINE_AA)
    cv2.rectangle(img, (int(13 * s), int(49 * s)), (int(87 * s), int(85 * s)), wood, -1, cv2.LINE_AA)
    for y in (58, 70):  # planks
        cv2.line(img, (int(13 * s), int(y * s)), (int(87 * s), int(y * s)), wood_dark, int(1.6 * s), cv2.LINE_AA)
    cv2.rectangle(img, (int(13 * s), int(49 * s)), (int(87 * s), int(52 * s)), wood_light, -1, cv2.LINE_AA)

    # gold bands
    for x in (20, 74):
        cv2.rectangle(img, (int((x - 1) * s), int(25 * s)), (int((x + 7) * s), int(87 * s)), outline, -1, cv2.LINE_AA)
        cv2.rectangle(img, (int(x * s), int(26 * s)), (int((x + 6) * s), int(86 * s)), gold, -1, cv2.LINE_AA)
        cv2.rectangle(img, (int(x * s), int(26 * s)), (int((x + 2) * s), int(86 * s)), gold_light, -1, cv2.LINE_AA)
    cv2.rectangle(img, (int(10 * s), int(45 * s)), (int(90 * s), int(50 * s)), outline, -1, cv2.LINE_AA)
    cv2.rectangle(img, (int(11 * s), int(46 * s)), (int(89 * s), int(49 * s)), gold_dark, -1, cv2.LINE_AA)

    # lock
    cv2.rectangle(img, (int(41 * s), int(44 * s)), (int(59 * s), int(64 * s)), outline, -1, cv2.LINE_AA)
    cv2.rectangle(img, (int(43 * s), int(46 * s)), (int(57 * s), int(62 * s)), gold, -1, cv2.LINE_AA)
    cv2.rectangle(img, (int(43 * s), int(46 * s)), (int(57 * s), int(49 * s)), gold_light, -1, cv2.LINE_AA)
    cv2.circle(img, (int(50 * s), int(53 * s)), int(2.6 * s), outline, -1, cv2.LINE_AA)
    _poly(img, [(48.8, 54), (51.2, 54), (52, 59.5), (48, 59.5)], outline, s)

    return cv2.resize(img, (size, size), interpolation=cv2.INTER_AREA)


def png_bytes(size: int) -> bytes:
    ok, buf = cv2.imencode(".png", draw_chest(size))
    return buf.tobytes()


def photo(size: int):
    import tkinter as tk
    return tk.PhotoImage(data=base64.b64encode(png_bytes(size)))


def write_ico(path: str, sizes=(16, 24, 32, 48, 64, 128, 256)) -> None:
    """Windows .ico with PNG images inside (supported since Windows Vista)."""
    pngs = [png_bytes(sz) for sz in sizes]
    header = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    entries, data = b"", b""
    for sz, png in zip(sizes, pngs):
        entries += struct.pack("<BBBBHHII", sz % 256, sz % 256, 0, 0, 1, 32, len(png), offset + len(data))
        data += png
    with open(path, "wb") as f:
        f.write(header + entries + data)


if __name__ == "__main__":
    import sys
    write_ico(sys.argv[1] if len(sys.argv) > 1 else "chest.ico")

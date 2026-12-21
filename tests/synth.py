"""Synthetic stash screenshots for testing the icon scanner."""
import cv2, numpy as np
from exilesledger.pricing import Price

def make_icons(n=60, seed=1, unit=78):
    rng = np.random.default_rng(seed)
    out = []
    for i in range(n):
        big = i % 12 == 11
        h, w = (unit * 3, unit * 2) if big else (unit, unit)
        img = np.zeros((h, w, 4), np.uint8)
        col = tuple(int(c) for c in rng.integers(40, 255, 3))
        col2 = tuple(int(c) for c in rng.integers(0, 255, 3))
        kind = rng.integers(0, 4)
        cx, cy = w // 2, h // 2
        if kind == 0:
            cv2.circle(img, (cx, cy), int(min(w, h) * 0.42), col + (255,), -1)
        elif kind == 1:
            pts = rng.integers(5, min(w, h) - 5, (6, 2)); pts[:, 1] = pts[:, 1] * h // min(w, h)
            cv2.fillPoly(img, [cv2.convexHull(pts.astype(np.int32))], col + (255,))
        elif kind == 2:
            cv2.rectangle(img, (int(w*.15), int(h*.15)), (int(w*.85), int(h*.85)), col + (255,), -1)
        else:
            cv2.ellipse(img, (cx, cy), (int(w*.4), int(h*.25)), int(rng.integers(0, 180)), 0, 360, col + (255,), -1)
        # internal detail so icons differ
        for _ in range(6):
            p = (int(rng.integers(w*.2, w*.8)), int(rng.integers(h*.2, h*.8)))
            cv2.circle(img, p, int(rng.integers(3, 12)), col2 + (255,), -1)
        noise = rng.integers(-25, 25, (h, w, 3))
        rgb = np.clip(img[:, :, :3].astype(int) + noise, 0, 255).astype(np.uint8)
        img[:, :, :3] = np.where(img[:, :, 3:] > 0, rgb, 0)
        img = cv2.GaussianBlur(img, (3, 3), 0)
        out.append((Price(name=f"Item {i}", unit_ex=float(i + 1), category="Currency", icon=f"u{i}"), img))
    return out

def make_screen(entries, scale=0.68, seed=2, ghosts=4, cells=11):
    rng = np.random.default_rng(seed)
    screen = rng.integers(0, 120, (1080, 1920, 3)).astype(np.uint8)
    screen = cv2.GaussianBlur(screen, (9, 9), 0)
    unit = 78 * scale
    rx, ry = 40, 150
    size = int(unit * cells)
    bg = (rng.integers(10, 30, (size, size, 3))).astype(np.uint8)
    screen[ry:ry+size, rx:rx+size] = bg
    truth = []
    used = np.zeros((cells, cells), bool)
    order = rng.permutation(len(entries))
    placed = 0
    for idx in order:
        p, icon = entries[idx]
        ch, cw = round(icon.shape[0] / 78), round(icon.shape[1] / 78)
        for _ in range(30):
            gx, gy = rng.integers(0, cells - cw + 1), rng.integers(0, cells - ch + 1)
            if not used[gy:gy+ch, gx:gx+cw].any():
                break
        else:
            continue
        used[gy:gy+ch, gx:gx+cw] = True
        w, h = int(icon.shape[1] * scale), int(icon.shape[0] * scale)
        small = cv2.resize(icon, (w, h), interpolation=cv2.INTER_AREA)
        x0, y0 = int(rx + gx * unit), int(ry + gy * unit)
        a = small[:, :, 3:].astype(float) / 255
        ghost = placed < ghosts
        rgb = small[:, :, :3].astype(float)
        if ghost:
            g = rgb.mean(axis=2, keepdims=True); rgb = g * 0.35
        roi = screen[y0:y0+h, x0:x0+w].astype(float)
        screen[y0:y0+h, x0:x0+w] = (roi * (1 - a) + rgb * a).astype(np.uint8)
        if not ghost:
            cv2.putText(screen, str(int(rng.integers(1, 999))), (x0 + 2, y0 + 13), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 255), 1, cv2.LINE_AA)
            truth.append((p.name, x0, y0, w, h))
        placed += 1
        if placed >= 34:
            break
    return screen, (rx, ry, size, size), truth

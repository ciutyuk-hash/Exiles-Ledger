"""Download and cache item icons from poe.ninja so the overlay can recognise them."""
from __future__ import annotations

import hashlib
import os
import urllib.request

import cv2
import numpy as np

from .pricing import USER_AGENT, Price


class IconLibrary:
    def __init__(self, folder: str):
        self.folder = folder
        os.makedirs(folder, exist_ok=True)
        self._mem: dict[str, np.ndarray | None] = {}

    def _path(self, url: str) -> str:
        ext = os.path.splitext(url.split("?")[0])[1] or ".png"
        return os.path.join(self.folder, hashlib.sha1(url.encode()).hexdigest()[:20] + ext)

    def have(self, url: str) -> bool:
        return os.path.exists(self._path(url))

    def download_missing(self, prices: list[Price], progress=None) -> int:
        todo = [p for p in prices if p.icon and not self.have(p.icon)]
        failed = 0
        for i, p in enumerate(todo, 1):
            if progress:
                progress(i, len(todo))
            try:
                req = urllib.request.Request(p.icon, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=15) as r:
                    data = r.read()
                tmp = self._path(p.icon) + ".tmp"
                with open(tmp, "wb") as f:
                    f.write(data)
                os.replace(tmp, self._path(p.icon))
            except Exception:  # noqa: BLE001
                failed += 1
        return failed

    def load(self, url: str) -> np.ndarray | None:
        """Icon as BGRA uint8, or None."""
        if url in self._mem:
            return self._mem[url]
        img = None
        path = self._path(url)
        if os.path.exists(path):
            buf = np.fromfile(path, dtype=np.uint8)
            img = cv2.imdecode(buf, cv2.IMREAD_UNCHANGED)
            if img is not None:
                if img.ndim == 2:
                    img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGRA)
                elif img.shape[2] == 3:
                    img = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
        self._mem[url] = img
        return img

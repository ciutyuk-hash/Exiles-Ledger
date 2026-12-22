"""Whole-stash value, built up tab by tab as you open them.

PoE2 has no stash API, so the app only knows the tabs you have looked at. For each tab it keeps
what was in it (item names and stack sizes); values are worked out with today's prices whenever
the panel is drawn. Special tabs are recognised by their layout; other tabs by a tiny grey
picture of them, so opening the same tab again updates it instead of counting it twice.
"""
from __future__ import annotations

import base64
import json
import time

import numpy as np

SETTING = "stash_tabs"
FORMAT = "2"        # bump to start the total afresh after a fix that made old entries wrong
SAME_TAB = 6.0      # mean grey difference (0-255) below which two tab pictures are the same tab


class StashBook:
    def __init__(self, store=None):
        self.store = store
        self.tabs: dict[str, dict] = {}
        self.current: str | None = None
        self._load()

    # ------------------------------------------------------------ keeping tabs
    def record(self, layout_id: str | None, layout_name: str | None, thumb: np.ndarray | None,
               items: list[tuple[str, int]]) -> str:
        key = None
        if layout_id:
            key = "layout:" + layout_id
        elif thumb is not None:
            best = None
            for k, t in self.tabs.items():
                if k.startswith("layout:") or t.get("thumb") is None:
                    continue
                d = float(np.abs(t["thumb"].astype(np.int16) - thumb.astype(np.int16)).mean())
                if d < SAME_TAB and (best is None or d < best[0]):
                    best = (d, k)
            if best:
                key = best[1]
        if key is None:
            n = 1 + sum(1 for k in self.tabs if k.startswith("tab:"))
            while f"tab:{n}" in self.tabs:
                n += 1
            key = f"tab:{n}"
        tab = self.tabs.setdefault(key, {"name": layout_name or f"Tab {key.split(':')[1]}"})
        if layout_name:
            tab["name"] = layout_name
        if thumb is not None and not layout_id:
            tab["thumb"] = thumb.astype(np.uint8)
        merged: dict[str, int] = {}
        for name, count in items:
            merged[name] = merged.get(name, 0) + max(1, int(count))
        tab["items"] = merged
        tab["seen"] = time.time()
        self.current = key
        self._save()
        return key

    def reset(self) -> None:
        self.tabs.clear()
        self.current = None
        self._save()

    # ------------------------------------------------------------ totals
    def summary(self, unit_ex, top: int = 6) -> dict:
        """unit_ex(name) -> price of one item in exalted orbs (or None when unknown)."""
        tabs, total = [], 0.0
        held: dict[str, list] = {}           # the same item in several tabs counts as one stack
        for key, tab in self.tabs.items():
            value = 0.0
            for name, count in tab.get("items", {}).items():
                ex = unit_ex(name)
                if ex is None:
                    continue
                value += ex * count
                h = held.setdefault(name, [0, 0.0])
                h[0] += count
                h[1] += ex * count
            total += value
            tabs.append((tab.get("name", key), value, key == self.current))
        tabs.sort(key=lambda t: -t[1])
        stacks = sorted(((n, c, v) for n, (c, v) in held.items()), key=lambda s: -s[2])
        return {"total": total, "tabs": tabs, "biggest": stacks[:top], "count": len(self.tabs),
                "current": next((t for t in tabs if t[2]), None)}

    # ------------------------------------------------------------ saving
    def _save(self) -> None:
        if self.store is None:
            return
        out = {}
        for k, t in self.tabs.items():
            d = {"name": t.get("name"), "items": t.get("items", {}), "seen": t.get("seen", 0)}
            if t.get("thumb") is not None:
                d["thumb"] = base64.b64encode(t["thumb"].tobytes()).decode()
            out[k] = d
        self.store.set_setting(SETTING, json.dumps(out))

    def _load(self) -> None:
        if self.store is None:
            return
        if self.store.get_setting(SETTING + "_format") != FORMAT:
            # 3.2.0-3.2.3 could count an Arcanist's Etcher as a Vaal infuser and add stray
            # matches from outside the stash: start the total again.
            self.store.set_setting(SETTING, "{}")
            self.store.set_setting(SETTING + "_format", FORMAT)
        try:
            data = json.loads(self.store.get_setting(SETTING) or "{}")
        except ValueError:
            return
        for k, d in data.items():
            t = {"name": d.get("name") or k, "items": {n: int(c) for n, c in d.get("items", {}).items()},
                 "seen": d.get("seen", 0)}
            if d.get("thumb"):
                try:
                    t["thumb"] = np.frombuffer(base64.b64decode(d["thumb"]), np.uint8).reshape(64, 64)
                except ValueError:
                    pass
            self.tabs[k] = t

"""SQLite storage for settings (league, stash area, options) and any prices you set yourself."""
from __future__ import annotations

import sqlite3

from .parser import norm

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS price_overrides (
    league TEXT NOT NULL,
    norm_name TEXT NOT NULL,
    unit_ex REAL NOT NULL,
    PRIMARY KEY (league, norm_name)
);
"""


class Store:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.commit()

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)", (key, value))
        self.db.commit()

    def overrides(self, league: str) -> dict[str, float]:
        rows = self.db.execute("SELECT norm_name, unit_ex FROM price_overrides WHERE league=?",
                               (league,)).fetchall()
        return {r["norm_name"]: r["unit_ex"] for r in rows}

    def set_override(self, league: str, name: str, unit_ex: float | None) -> None:
        if unit_ex is None:
            self.db.execute("DELETE FROM price_overrides WHERE league=? AND norm_name=?",
                            (league, norm(name)))
        else:
            self.db.execute("INSERT OR REPLACE INTO price_overrides VALUES (?,?,?)",
                            (league, norm(name), unit_ex))
        self.db.commit()

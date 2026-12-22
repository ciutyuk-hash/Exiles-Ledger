"""Price data for PoE2 from poe.ninja's public economy API.

Prices are cached on disk and refreshed at most once an hour (poe.ninja itself only
updates PoE2 prices about hourly). All values are stored in Exalted Orbs.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from urllib.error import HTTPError

from .parser import ParsedItem, lookup_keys, norm

BASE = "https://poe.ninja/poe2/api/economy"
USER_AGENT = "ExilesLedger/2 (PoE2 stash price overlay; +https://github.com/ciutyuk-hash/Exiles-Ledger)"

# Hourly copy of poe.ninja's prices, published by this project's GitHub Actions ("prices"
# release), so poe.ninja gets one request an hour in total instead of one from every user.
MIRROR_URL = "https://github.com/{repo}/releases/download/prices/{file}"
MIRROR_MAX_AGE = 3 * 3600   # older than this and we ask poe.ninja directly
MIRROR_CHECK_EVERY = 3600
MAX_AGE_SECONDS = 60 * 60
REQUEST_GAP_SECONDS = 0.4  # be polite to poe.ninja

EXCHANGE_TYPES = [
    "Currency", "Fragments", "Abyss", "UncutGems", "LineageSupportGems", "Essences",
    "SoulCores", "Idols", "Runes", "Ritual", "Expedition", "Delirium", "Breach",
    "Verisium", "Forgemarks",
]
STASH_TYPES = [
    "UniqueWeapons", "UniqueArmours", "UniqueAccessories", "UniqueFlasks", "UniqueCharms",
    "UniqueJewels", "UniqueSanctumRelics", "UniqueTablets", "PrecursorTablets",
]
# The price mirror keeps every type, but the app leaves these out: tablets aren't priced.
APP_SKIP = {"UniqueTablets", "PrecursorTablets"}
APP_STASH_TYPES = [t for t in STASH_TYPES if t not in APP_SKIP]


@dataclass
class Price:
    name: str
    unit_ex: float
    category: str
    listings: int = 0
    corrupted: bool = False
    icon: str = ""


class PriceBook:
    def __init__(self, cache_dir: str):
        self.cache_dir = cache_dir
        os.makedirs(cache_dir, exist_ok=True)
        self.league: str | None = None
        self.general: dict[str, Price] = {}        # currency, fragments, essences, ...
        self.uniques: dict[str, list[Price]] = {}  # unique name -> variants
        self.ex_per_div: float | None = None
        self.loaded_at: float | None = None
        self.warnings: list[str] = []
        self.source = "poe.ninja"

    # ------------------------------------------------------------------ network
    def _cache_path(self, league: str, kind: str, typ: str) -> str:
        safe = "".join(c if c.isalnum() else "_" for c in league)
        return os.path.join(self.cache_dir, f"{safe}__{kind}__{typ}.json")

    def _get_json(self, url: str, cache_path: str, force: bool) -> dict | list | None:
        cached = None
        if os.path.exists(cache_path):
            try:
                with open(cache_path, "r", encoding="utf-8") as f:
                    cached = json.load(f)
            except (OSError, ValueError):
                cached = None
        if cached and not force and time.time() - cached.get("fetched_at", 0) < MAX_AGE_SECONDS:
            return cached["data"]

        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if cached and cached.get("etag"):
            headers["If-None-Match"] = cached["etag"]
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                etag = resp.headers.get("ETag")
        except HTTPError as e:
            if e.code == 304 and cached:
                cached["fetched_at"] = time.time()
                self._write_cache(cache_path, cached)
                return cached["data"]
            if e.code == 404:
                return None
            if cached:
                self.warnings.append(f"Using old prices for {os.path.basename(cache_path)} ({e.code})")
                return cached["data"]
            raise
        except OSError:
            if cached:
                self.warnings.append("No connection to poe.ninja - using saved prices")
                return cached["data"]
            raise
        self._write_cache(cache_path, {"fetched_at": time.time(), "etag": etag, "url": url, "data": data})
        time.sleep(REQUEST_GAP_SECONDS)
        return data

    @staticmethod
    def _write_cache(path: str, payload: dict) -> None:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f)
        os.replace(tmp, path)

    def _safe_get(self, url, path, force, typ):
        try:
            return self._get_json(url, path, force)
        except Exception as e:  # noqa: BLE001
            self._errors.append(f"{typ}: {e}")
            return None

    # ------------------------------------------------------------------ mirror
    @staticmethod
    def _mirror_repo() -> str:
        from . import version
        return version.UPDATE_REPO

    def _mirror_file(self, name: str, force: bool):
        repo = self._mirror_repo()
        if not repo:
            return None
        path = os.path.join(self.cache_dir, "mirror-" + name)
        cached = None
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    cached = json.load(f)
            except (OSError, ValueError):
                cached = None
        if cached and not force and time.time() - cached.get("fetched_at", 0) < MIRROR_CHECK_EVERY:
            return cached["data"]
        try:
            req = urllib.request.Request(MIRROR_URL.format(repo=repo, file=name),
                                         headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=25) as r:
                data = json.loads(r.read().decode("utf-8"))
        except (OSError, ValueError):
            return cached["data"] if cached else None
        self._write_cache(path, {"fetched_at": time.time(), "data": data})
        return data

    def fetch_leagues(self) -> list[str]:
        mirrored = self._mirror_file("leagues.json", force=False)
        if isinstance(mirrored, list) and mirrored:
            return [lg.get("id") or lg.get("name") for lg in mirrored if isinstance(lg, dict)]
        data = self._get_json(f"{BASE}/leagues", os.path.join(self.cache_dir, "leagues.json"), force=False)
        return [lg.get("id") or lg.get("name") for lg in (data or []) if isinstance(lg, dict)]

    def load(self, league: str, force: bool = False, progress=None) -> None:
        self.warnings = []
        self._errors: list[str] = []
        self.counts: dict[str, int] = {}
        general: dict[str, Price] = {}
        uniques: dict[str, list[Price]] = {}
        ex_per_div = None
        q = urllib.parse.quote(league)
        total = len(EXCHANGE_TYPES) + len(APP_STASH_TYPES)
        n = 0
        bundle = self._mirror_file(f"prices-{league_slug(league)}.json", force)
        if not (isinstance(bundle, dict) and time.time() - bundle.get("updated", 0) < MIRROR_MAX_AGE):
            bundle = None
        self.source = "price mirror" if bundle else "poe.ninja"

        def get(kind: str, typ: str):
            if bundle is not None:
                return (bundle.get(kind) or {}).get(typ)
            url = (f"{BASE}/exchange/current/overview?league={q}&type={typ}" if kind == "exchange"
                   else f"{BASE}/stash/current/item/overview?league={q}&type={typ}")
            return self._safe_get(url, self._cache_path(league, kind, typ), force, typ)

        for typ in EXCHANGE_TYPES:
            n += 1
            if progress:
                progress(n, total, typ)
            data = get("exchange", typ)
            if not isinstance(data, dict):
                continue
            self.counts[typ] = len(data.get("lines") or [])
            rate = parse_exchange(data, typ, general)
            if typ == "Currency" and rate:
                ex_per_div = rate
        for typ in APP_STASH_TYPES:
            n += 1
            if progress:
                progress(n, total, typ)
            data = get("stash", typ)
            if not isinstance(data, dict):
                continue
            self.counts[typ] = len(data.get("lines") or [])
            parse_stash_items(data, typ, uniques)
        if not general and not uniques:
            raise OSError(self._errors[0] if self._errors else "no price data returned")
        if self._errors:
            self.warnings.append(f"Some price lists failed to load ({len(self._errors)}): {self._errors[0]}")
        self.general, self.uniques, self.ex_per_div = general, uniques, ex_per_div
        self.league = league
        self.loaded_at = time.time()

    # ------------------------------------------------------------------ lookup
    def price_item(self, item: ParsedItem) -> Price | None:
        if item.rarity.lower() == "unique":
            variants = self.uniques.get(norm(item.name))
            if not variants and item.unidentified:
                return None
            if variants:
                return pick_variant(variants, item.corrupted)
            return None
        if item.rarity.lower() == "rare":
            return None
        for key in lookup_keys(item):
            if key in self.general:
                return self.general[key]
        return None

    def all_prices(self) -> list[Price]:
        """Every distinct priced item (one per unique name)."""
        seen, out = set(), []
        for p in self.general.values():
            if id(p) not in seen:
                seen.add(id(p))
                out.append(p)
        for variants in self.uniques.values():
            out.append(pick_variant(variants, False))
        return out

    def price_name(self, name: str) -> Price | None:
        key = norm(name)
        if key in self.general:
            return self.general[key]
        if key in self.uniques:
            return pick_variant(self.uniques[key], False)
        return None


def league_slug(league: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", league.lower()).strip("-") or "league"


def slim_exchange(data: dict) -> dict:
    """Only the fields the app uses (keeps the mirror small)."""
    keep_item = ("id", "name", "image", "detailsId", "category")
    def items(lst):
        return [{k: i[k] for k in keep_item if k in i} for i in (lst or []) if isinstance(i, dict)]
    core = data.get("core") or {}
    return {
        "core": {"primary": core.get("primary"), "secondary": core.get("secondary"),
                 "rates": core.get("rates") or {}, "items": items(core.get("items"))},
        "items": items(data.get("items")),
        "lines": [{k: ln[k] for k in ("id", "name", "detailsId", "primaryValue", "volumePrimaryValue")
                   if k in ln} for ln in (data.get("lines") or []) if isinstance(ln, dict)],
    }


def slim_stash(data: dict) -> dict:
    keep = ("name", "baseType", "variant", "primaryValue", "listingCount", "corrupted", "icon")
    return {"lines": [{k: ln[k] for k in keep if k in ln}
                      for ln in (data.get("lines") or []) if isinstance(ln, dict)]}


def pick_variant(variants: list[Price], corrupted: bool) -> Price:
    same = [v for v in variants if v.corrupted == corrupted] or variants
    return max(same, key=lambda v: v.listings)


def _collect_names(obj, names: dict[str, str]) -> None:
    """Find any {id, name} records in the response so line ids can be named."""
    if isinstance(obj, dict):
        if "id" in obj and isinstance(obj.get("name"), str) and isinstance(obj["id"], (str, int)):
            names.setdefault(str(obj["id"]), obj["name"])
        for v in obj.values():
            if isinstance(v, (dict, list)):
                _collect_names(v, names)
    elif isinstance(obj, list):
        for v in obj:
            _collect_names(v, names)


def _name_from_slug(slug: str) -> str:
    return slug.replace("-", " ").replace("_", " ").strip()


def parse_exchange(data: dict, category: str, out: dict[str, Price]) -> float | None:
    """Add exchange lines to `out`. Returns Exalted-per-Divine if it can be worked out."""
    core = data.get("core") or {}
    primary = (core.get("primary") or "exalted").lower()
    rates = core.get("rates") or {}

    names: dict[str, str] = {}
    _collect_names({k: v for k, v in data.items() if k != "lines"}, names)
    details: dict[str, str] = {}
    icons: dict[str, str] = {}
    for rec in _iter_dicts(data):
        if "id" in rec and isinstance(rec.get("detailsId"), str):
            details.setdefault(str(rec["id"]), rec["detailsId"])
        img = rec.get("image") or rec.get("icon")
        if "id" in rec and isinstance(img, str) and img:
            icons.setdefault(str(rec["id"]), icon_url(img))

    # Conversion from the primary currency into Exalted Orbs.
    to_ex = 1.0
    if primary != "exalted":
        r = _num(rates.get("exalted"))
        if r:
            to_ex = r
    ex_per_div = None
    if primary == "exalted" and _num(rates.get("divine")):
        ex_per_div = 1.0 / _num(rates["divine"])
    elif primary == "divine":
        ex_per_div = _num(rates.get("exalted"))

    for line in data.get("lines") or []:
        if not isinstance(line, dict):
            continue
        val = _num(line.get("primaryValue"))
        if val is None:
            continue
        lid = str(line.get("id", ""))
        name = line.get("name") or names.get(lid)
        if not name and details.get(lid):
            name = _name_from_slug(details[lid])
        if not name and line.get("detailsId"):
            name = _name_from_slug(line["detailsId"])
        unit_ex = val * to_ex
        if lid == "divine" and ex_per_div is None and primary == "exalted":
            ex_per_div = unit_ex
        p = Price(name=name or lid, unit_ex=unit_ex, category=category,
                  listings=int(_num(line.get("volumePrimaryValue")) or 0),
                  icon=icons.get(lid, ""))
        for key in {norm(name or ""), norm(lid), norm(details.get(lid, ""))}:
            if key and key not in out:
                out[key] = p
    return ex_per_div


def parse_stash_items(data: dict, category: str, out: dict[str, list[Price]]) -> None:
    for line in data.get("lines") or []:
        if not isinstance(line, dict) or not line.get("name"):
            continue
        val = _num(line.get("primaryValue"))
        if val is None:
            continue
        p = Price(name=line["name"], unit_ex=val, category=category,
                  listings=int(_num(line.get("listingCount")) or 0),
                  corrupted=bool(line.get("corrupted")),
                  icon=icon_url(line.get("icon") or line.get("image") or ""))
        out.setdefault(norm(line["name"]), []).append(p)


def icon_url(path: str) -> str:
    if not path:
        return ""
    if path.startswith("//"):
        return "https:" + path
    if path.startswith("/"):
        return "https://web.poecdn.com" + path
    return path


def _iter_dicts(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from _iter_dicts(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _iter_dicts(v)


def _num(v) -> float | None:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None

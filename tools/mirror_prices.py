"""Fetch every PoE2 price list from poe.ninja once and write one small file per league.

Run hourly by .github/workflows/prices.yml, which uploads the files to the "prices" release.
The app downloads its league's file from there, so poe.ninja only sees this one job.

    python tools/mirror_prices.py OUT_DIR
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from urllib.error import HTTPError

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from exilesledger.pricing import (BASE, EXCHANGE_TYPES, STASH_TYPES, USER_AGENT,  # noqa: E402
                                 league_slug, slim_exchange, slim_stash)

GAP = 0.5  # seconds between requests, to be gentle with poe.ninja


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except HTTPError as e:
            if e.code == 404:
                return None
            if attempt == 2:
                raise
        except OSError:
            if attempt == 2:
                raise
        time.sleep(5 * (attempt + 1))
    return None


def main(out):
    os.makedirs(out, exist_ok=True)
    leagues = get(f"{BASE}/leagues") or []
    json.dump(leagues, open(os.path.join(out, "leagues.json"), "w"))
    for lg in leagues:
        league = lg.get("id") or lg.get("name")
        q = urllib.parse.quote(league)
        bundle = {"league": league, "updated": time.time(), "exchange": {}, "stash": {}}
        for typ in EXCHANGE_TYPES:
            data = get(f"{BASE}/exchange/current/overview?league={q}&type={typ}")
            if isinstance(data, dict):
                bundle["exchange"][typ] = slim_exchange(data)
            time.sleep(GAP)
        for typ in STASH_TYPES:
            data = get(f"{BASE}/stash/current/item/overview?league={q}&type={typ}")
            if isinstance(data, dict):
                bundle["stash"][typ] = slim_stash(data)
            time.sleep(GAP)
        bundle["updated"] = time.time()
        path = os.path.join(out, f"prices-{league_slug(league)}.json")
        json.dump(bundle, open(path, "w"), separators=(",", ":"))
        n = sum(len(v.get("lines", [])) for k in ("exchange", "stash") for v in bundle[k].values())
        print(f"{league}: {n} prices, {os.path.getsize(path) // 1024} KB")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "mirror_out")

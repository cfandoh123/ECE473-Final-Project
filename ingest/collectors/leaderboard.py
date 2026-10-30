"""Hourly leaderboard snapshots (the leaderboard keeps no history, so every missed hour is lost).

GET https://data-api.polymarket.com/v2/leaderboard ?time_period=day|week|month|all &category=...
&sort_by=PNL|VOLUME &limit<=1000 &cursor=...; user_id is the proxy wallet (same address as v1's
proxyWallet). Run from cron on an always-on machine:  0 * * * *  python -m ingest.collectors.leaderboard
"""
from __future__ import annotations

import time

import httpx
import polars as pl

from common.config import load_config
from common.io import write_table

URL = "https://data-api.polymarket.com/v2/leaderboard"


def fetch_board(client: httpx.Client, period: str, category: str, sort_by: str, limit: int) -> list[dict]:
    rows, cursor = [], None
    while len(rows) < limit:
        params = {"time_period": period, "category": category, "sort_by": sort_by,
                  "limit": min(1000, limit - len(rows))}
        if cursor:
            params["cursor"] = cursor
        for attempt in range(5):
            r = client.get(URL, params=params, timeout=30)
            if r.status_code != 429:
                break
            time.sleep(2 ** attempt)
        r.raise_for_status()
        body = r.json()
        rows += body.get("data", [])
        page = body.get("pagination", {})
        cursor = page.get("next_cursor")
        if not page.get("has_more") or not cursor:
            break
    return rows


def snapshot() -> pl.DataFrame:
    cfg = load_config().live
    ts = int(time.time() * 1000)
    out = []
    with httpx.Client() as client:
        for period in cfg.leaderboard_periods:
            for cat in cfg.leaderboard_categories:
                for sort_by in cfg.leaderboard_sort:
                    for r in fetch_board(client, period, cat, sort_by, cfg.leaderboard_limit):
                        out.append({"snapshot_ts": ts, "window": period, "category": cat, "sort_by": sort_by,
                                    "rank": int(r["rank"]), "wallet": str(r["user_id"]).lower(),
                                    "pnl": r.get("pnl"), "volume": r.get("volume")})
    df = pl.DataFrame(out)
    # Each run writes its own file so hourly snapshots in one day never overwrite each other.
    from common.io import table_path
    import datetime as dt

    d = dt.datetime.fromtimestamp(ts / 1000, dt.timezone.utc).date()
    p = table_path("leaderboard_snapshots") / f"date={d}"
    p.mkdir(parents=True, exist_ok=True)
    from common.schemas import validate

    validate(df, "leaderboard_snapshots").write_parquet(p / f"{ts}.parquet")
    return df


if __name__ == "__main__":
    df = snapshot()
    print(f"{df.height:,} rows", df.group_by("window", "category", "sort_by").len().sort("len").head(3))

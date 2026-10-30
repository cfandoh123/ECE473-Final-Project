"""Order-book snapshots for the top markets by 24h volume (calibrates the impact model post-Apr 28).

Markets: Gamma /markets?closed=false ordered by volume24hr. Books: POST clob.polymarket.com/books
with up to 500 token ids per call. Writes one parquet file per run to book_snapshots/date=.../.
Run continuously:  python -m ingest.collectors.books --loop
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import time

import httpx
import polars as pl

from common.config import load_config
from common.io import table_path
from common.schemas import validate

GAMMA = "https://gamma-api.polymarket.com/markets"
BOOKS = "https://clob.polymarket.com/books"


def top_tokens(client: httpx.Client, n: int) -> list[str]:
    toks, offset = [], 0
    while len(toks) < 2 * n:
        params = {"closed": "false", "active": "true", "order": "volume24hr", "ascending": "false",
                  "limit": 100, "offset": offset}
        for attempt in range(6):
            r = client.get(GAMMA, params=params, timeout=30)
            if r.status_code != 429:
                break
            time.sleep(2 ** attempt)
        r.raise_for_status()
        rows = r.json()
        if not rows:
            break
        for m in rows:
            if m.get("enableOrderBook") and m.get("clobTokenIds"):
                toks += json.loads(m["clobTokenIds"])
        offset += 100
    return toks[: 2 * n]


def _levels(xs) -> list[dict]:
    return [{"price": float(x["price"]), "size": float(x["size"])} for x in xs or []]


def snapshot(client: httpx.Client, tokens: list[str]) -> pl.DataFrame:
    rows = []
    for i in range(0, len(tokens), 500):
        r = client.post(BOOKS, json=[{"token_id": t} for t in tokens[i:i + 500]], timeout=30)
        r.raise_for_status()
        recv = int(time.time() * 1000)
        for b in r.json():
            rows.append({"ts": int(b.get("timestamp") or recv), "token_id": b["asset_id"],
                         "bids": _levels(b.get("bids")), "asks": _levels(b.get("asks"))})
    return validate(pl.DataFrame(rows), "book_snapshots")


def write(df: pl.DataFrame) -> None:
    ts = int(time.time() * 1000)
    d = dt.datetime.fromtimestamp(ts / 1000, dt.timezone.utc).date()
    p = table_path("book_snapshots") / f"date={d}"
    p.mkdir(parents=True, exist_ok=True)
    df.write_parquet(p / f"{ts}.parquet")


def main() -> None:
    cfg = load_config().live
    ap = argparse.ArgumentParser()
    ap.add_argument("--loop", action="store_true")
    a = ap.parse_args()
    with httpx.Client() as client:
        tokens, refreshed = top_tokens(client, cfg.book_top_n), time.time()
        while True:
            if time.time() - refreshed > 3600:
                tokens, refreshed = top_tokens(client, cfg.book_top_n), time.time()
            t0 = time.time()
            df = snapshot(client, tokens)
            write(df)
            if not a.loop:
                print(f"{df.height} books")
                return
            time.sleep(max(0.0, cfg.book_interval_s - (time.time() - t0)))


if __name__ == "__main__":
    main()

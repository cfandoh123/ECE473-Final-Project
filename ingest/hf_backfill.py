"""Backfill fills and market metadata from the public Polymarket-v1 archive (Jan 1 - Apr 28, 2026).

Source: huggingface.co/datasets/TimeSeventeen/Polymarket-v1, layer daily_aligned/ (standard binary
markets, neg_risk = false, relayer/exchange summary rows already removed, one row per maker fill,
UTC day files). Fields used: taker_direction is ground truth from the settlement leg; p_event / D
put both outcome tokens on one event axis. The archive's fee_usdc is not a USDC fee (it equals 10%
of shares on every row), so fees are recomputed with common.fees.

Post-Apr-28 fills (CLOB V2, pUSD) need the on-chain indexer or a Dune export: onchain_backfill.py.
"""
from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path

import duckdb
import polars as pl

from common.config import load_config
from common.io import write_table

REPO = "TimeSeventeen/Polymarket-v1"
LAYER = "daily_aligned"


def raw_dir() -> Path:
    return load_config().data_dir / "raw" / "hf" / LAYER


def day_file(d: dt.date) -> Path:
    return raw_dir() / f"{d:%Y_%m_%d}.parquet"


def download(start: dt.date, end: dt.date) -> None:
    from huggingface_hub import snapshot_download

    days = [start + dt.timedelta(i) for i in range((end - start).days + 1)]
    pats = [f"{LAYER}/{d:%Y_%m_%d}.parquet" for d in days if not day_file(d).exists()]
    if pats:
        snapshot_download(REPO, repo_type="dataset", local_dir=str(raw_dir().parent),
                          allow_patterns=pats, max_workers=8)


def scope_sql(cfg=None) -> str:
    """SQL CASE assigning scope ('sports' | 'crypto' | NULL) from category_refined and slug."""
    s = (cfg or load_config()).scope
    sp = ",".join(f"'{c}'" for c in s.sports.categories)
    cr = ",".join(f"'{c}'" for c in s.crypto.categories)
    game = "AND regexp_matches(market_slug, '-\\d{4}-\\d{2}-\\d{2}')" if s.sports.games_only else ""
    return f"""CASE
      WHEN category_refined IN ({sp}) {game} THEN 'sports'
      WHEN category_refined IN ({cr}) AND regexp_matches(market_slug, '{s.crypto.asset_prefix}')
           AND NOT regexp_matches(market_slug, '{s.crypto.exclude_slug}') THEN 'crypto'
    END"""


def load_day(d: dt.date, con: duckdb.DuckDBPyConnection | None = None) -> pl.DataFrame:
    """Scoped fills for one UTC day, on the contract schema except fee_usdc (added after markets)."""
    con = con or duckdb.connect()
    f = day_file(d)
    q = f"""
    WITH s AS (
      SELECT *, {scope_sql()} AS scope FROM read_parquet('{f}')
    ), k AS (
      SELECT *, row_number() OVER (PARTITION BY block_timestamp, asset_id, maker, taker, usdc_amount, price
                                   ORDER BY block_timestamp) AS dup_rank
      FROM s WHERE scope IS NOT NULL AND price > 0 AND price < 1 AND usdc_amount > 0
    )
    SELECT
      hash(block_timestamp, asset_id, maker, taker, usdc_amount, price, dup_rank) AS fill_id,
      block_timestamp * 1000 AS block_ts,
      lower(maker) AS maker, lower(taker) AS taker,
      asset_id AS token_id, condition_id, outcome_seq::TINYINT AS outcome_seq,
      taker_direction AS side, price, p_event, D::TINYINT AS d_taker,
      usdc_amount / price AS size_shares, usdc_amount AS usdc_notional, scope
    FROM k
    """
    df = pl.from_arrow(con.sql(q).arrow())
    return df.with_columns(pl.lit(d).alias("date"))


def market_rows(days: list[dt.date], con: duckdb.DuckDBPyConnection | None = None) -> pl.DataFrame:
    """Archive metadata per scoped condition (frozen snapshot fields)."""
    con = con or duckdb.connect()
    files = ",".join(f"'{day_file(d)}'" for d in days if day_file(d).exists())
    q = f"""
    WITH s AS (SELECT *, {scope_sql()} AS scope FROM read_parquet([{files}]))
    SELECT condition_id,
      max(CASE WHEN outcome_seq = 1 THEN asset_id END) AS token_1,
      max(CASE WHEN outcome_seq = 2 THEN asset_id END) AS token_2,
      max(CASE WHEN outcome_seq = 1 THEN outcome_label END) AS label_1,
      max(CASE WHEN outcome_seq = 2 THEN outcome_label END) AS label_2,
      any_value(winning_outcome_label) AS winner,
      any_value(resolution_status) AS resolution_status,
      any_value(market_slug) AS question, any_value(category_refined) AS category,
      any_value(scope) AS scope,
      epoch_ms(min(opens_at)) AS opens_ts, epoch_ms(max(close_at)) AS end_ts,
      epoch_ms(max(resolved_at)) AS resolved_ts
    FROM s WHERE scope IS NOT NULL GROUP BY condition_id
    """
    return pl.from_arrow(con.sql(q).arrow())


def run(start: dt.date, end: dt.date, fetch: bool = True, markets_only: bool = False) -> None:
    from ingest.gamma_markets import build_markets

    if fetch:
        download(start, end)
    days = [start + dt.timedelta(i) for i in range((end - start).days + 1)]
    con = duckdb.connect()
    con.sql("SET threads TO 8")
    meta = market_rows(days, con)
    markets = build_markets(meta)
    write_table(markets, "markets")
    if markets_only:
        return
    fee_cols = markets.explode("token_ids").select(
        pl.col("token_ids").alias("token_id"), "fee_rate", "fee_exponent")
    for d in days:
        if not day_file(d).exists():
            print(f"skip {d}: no archive file")
            continue
        df = load_day(d, con).join(fee_cols, on="token_id", how="left")
        df = df.with_columns(
            fee_usdc=(pl.col("size_shares") * pl.col("fee_rate").fill_null(0.0)
                      * (pl.col("price") * (1 - pl.col("price"))).pow(pl.col("fee_exponent").fill_null(1.0))))
        write_table(df.drop("fee_rate", "fee_exponent"), "fills")
        print(f"{d}: {df.height:,} fills, ${df['usdc_notional'].sum() / 1e6:,.1f}M")


def main() -> None:
    cfg = load_config()
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default=str(cfg.period.start))
    ap.add_argument("--end", default=str(cfg.period.end))
    ap.add_argument("--sample", action="store_true", help="only the 1-week sample from config")
    ap.add_argument("--no-fetch", action="store_true")
    ap.add_argument("--markets-only", action="store_true", help="rebuild the markets table, keep fills")
    a = ap.parse_args()
    s, e = (cfg.sample.start, cfg.sample.end) if a.sample else (a.start, a.end)
    run(dt.date.fromisoformat(str(s)), dt.date.fromisoformat(str(e)), fetch=not a.no_fetch,
        markets_only=a.markets_only)


if __name__ == "__main__":
    main()

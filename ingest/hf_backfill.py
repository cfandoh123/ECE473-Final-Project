"""Backfill fills and market metadata from the public Polymarket archives (config `sources`).

Sources: huggingface.co/datasets/TimeSeventeen/Polymarket-v1 (V1 exchange contracts, to Apr 28) and
Polymarket-v2 (V2 contracts, from Apr 3), layer daily_aligned/ (standard binary markets,
neg_risk = false, relayer/exchange summary rows already removed, one row per maker fill, UTC day
files). Both have the same schema. They index different contracts, so a day covered by both takes
the union (no row appears in both). Fields used: taker_direction is ground truth from the settlement
leg; p_event / D put both outcome tokens on one event axis. The archive's fee_usdc is not a USDC fee
(it equals 10% of shares on every row), so fees are recomputed with common.fees.

A day missing from a source's cleaned layer (v2 has no daily_aligned for Oct 29) is rebuilt from its
raw OrderFilled layer with rebuild_from_raw(): drop the exchange summary rows, map tokens to markets
and outcomes with the markets table, and put prices and taker direction on the event axis. On Oct 28,
where both exist, the rebuild matches the cleaned layer to 1 row and $3 of $60M.
"""
from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path

import duckdb
import polars as pl

from common.config import load_config
from common.io import write_table

LAYER = "daily_aligned"


def _sources(d: dt.date):
    cfg = load_config()
    return [s for s in cfg.sources if cfg.date(s.start) <= d <= cfg.date(s.end)]


def raw_dir(src_dir: str = "hf") -> Path:
    return load_config().data_dir / "raw" / src_dir / LAYER


def rebuilt_path(src, d: dt.date) -> Path:
    return raw_dir(src.dir).parent / f"{LAYER}_rebuilt" / f"{d:%Y_%m_%d}.parquet"


def day_files(d: dt.date, existing: bool = True) -> list[Path]:
    """Archive files for one UTC day, one per source covering it (a rebuilt file stands in for a
    missing cleaned one)."""
    fs = []
    for s in _sources(d):
        f = raw_dir(s.dir) / f"{d:%Y_%m_%d}.parquet"
        fs.append(f if f.exists() or not rebuilt_path(s, d).exists() else rebuilt_path(s, d))
    return [f for f in fs if f.exists()] if existing else fs


def rebuild_from_raw(d: dt.date, src) -> Path:
    """Cleaned-layer columns for one day from the raw OrderFilled layer (standard binary markets
    already in the markets table)."""
    from huggingface_hub import hf_hub_download

    from common.io import scan_table

    raw = raw_dir(src.dir).parent / src.raw.format(d=d)
    if not raw.exists():
        hf_hub_download(src.repo, src.raw.format(d=d), repo_type="dataset", local_dir=str(raw.parent.parent))
    m = (scan_table("markets").select("condition_id", "token_ids", "question").collect()
         .with_columns(seq=pl.int_ranges(1, 3)).explode("token_ids", "seq").rename({"token_ids": "asset_id"}))
    con = duckdb.connect()
    con.register("m", m.to_arrow())
    ex = ",".join(f"'{a}'" for a in src.exchanges)
    out = rebuilt_path(src, d)
    out.parent.mkdir(parents=True, exist_ok=True)
    con.sql(f"""COPY (
      SELECT r.token_asset_id AS asset_id, r.timestamp AS block_timestamp, r.price, r.maker, r.taker,
             r.taker_direction, r.usdc_amount, m.condition_id, m.seq AS outcome_seq, m.question AS market_slug,
             CASE WHEN m.seq = 1 THEN r.price ELSE 1 - r.price END AS p_event,
             (CASE WHEN r.taker_direction = 'BUY' THEN 1 ELSE -1 END) * (CASE WHEN m.seq = 1 THEN 1 ELSE -1 END) AS D
      FROM read_parquet('{raw}') r JOIN m ON m.asset_id = r.token_asset_id
      WHERE lower(r.taker) NOT IN ({ex})) TO '{out}' (FORMAT parquet)""")
    return out


def day_file(d: dt.date) -> Path:
    """The first source's file for a day (reconciliation compares one source at a time)."""
    return day_files(d, existing=False)[0]


def download(start: dt.date, end: dt.date) -> None:
    from huggingface_hub import snapshot_download

    days = [start + dt.timedelta(i) for i in range((end - start).days + 1)]
    for src in load_config().sources:
        pats = [f"{LAYER}/{d:%Y_%m_%d}.parquet" for d in days if src in _sources(d)
                and not (raw_dir(src.dir) / f"{d:%Y_%m_%d}.parquet").exists()]
        if pats:
            snapshot_download(src.repo, repo_type="dataset", local_dir=str(raw_dir(src.dir).parent),
                              allow_patterns=pats, max_workers=8)


def scope_sql(cfg=None) -> str:
    """SQL CASE assigning scope ('sports' | 'crypto' | NULL) from the market slug."""
    s = (cfg or load_config()).scope
    crypto = (f"regexp_matches(market_slug, '{s.crypto.asset_prefix}') "
              f"AND NOT regexp_matches(market_slug, '{s.crypto.exclude_slug}')")
    other = ""
    if s.get("other"):   # optional third scope: every other market except crypto-asset and intraday ones
        other = (f"WHEN NOT regexp_matches(market_slug, '{s.crypto.asset_prefix}') "
                 f"AND NOT regexp_matches(market_slug, '{s.other.exclude_slug}') THEN 'other'")
    return f"""CASE
      WHEN {crypto} THEN 'crypto'
      WHEN regexp_matches(market_slug, '{s.sports.game_slug}') THEN 'sports'
      {other}
    END"""


def _read(files: list[Path]) -> str:
    return "read_parquet([" + ",".join(f"'{f}'" for f in files) + "], union_by_name = true)"


def load_day(d: dt.date, con: duckdb.DuckDBPyConnection | None = None) -> pl.DataFrame:
    """Scoped fills for one UTC day, on the contract schema except fee_usdc (added after markets)."""
    con = con or duckdb.connect()
    q = f"""
    WITH s AS (
      SELECT *, {scope_sql()} AS scope FROM {_read(day_files(d))}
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
    files = [f for d in days for f in day_files(d)]
    q = f"""
    WITH s AS (SELECT *, {scope_sql()} AS scope FROM {_read(files)})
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
    missing = [(d, s) for d in days for s in _sources(d) if not day_files(d)
               and not (raw_dir(s.dir) / f"{d:%Y_%m_%d}.parquet").exists()]
    con = duckdb.connect()
    con.sql("SET threads TO 8")
    meta = market_rows(days, con)
    markets = build_markets(meta)
    write_table(markets, "markets")
    for d, s in missing:          # needs the markets table for token -> market mapping
        print(f"{d}: no cleaned file in {s.repo}; rebuilding from its raw layer")
        rebuild_from_raw(d, s)
    if markets_only:
        return
    fee_cols = markets.explode("token_ids").select(
        pl.col("token_ids").alias("token_id"), "fee_rate", "fee_exponent")
    for d in days:
        if not day_files(d):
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

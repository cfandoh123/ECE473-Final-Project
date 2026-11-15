"""Check common.fees against fees actually charged on-chain (V2 contracts only).

The v2 archive's raw OrderFilled layer records the taker fee on each match's summary row (the row
whose taker is the exchange contract; its maker is the taker's own order). For a sample of days we
recompute that fee with the per-market schedule in `markets` and compare, by market and in total.
The v1 raw layer has no usable fee field, so the pre-Apr-28 fees rest on the Gamma schedules alone.

Output: data/derived/fee_check.parquet (one row per day and scope).
"""
from __future__ import annotations

import argparse
import datetime as dt

import duckdb
import polars as pl

from common.config import load_config
from common.io import scan_table, write_derived
from ingest.hf_backfill import raw_dir


def check_day(d: dt.date, fee_tab: pl.DataFrame, con=None) -> pl.DataFrame:
    cfg = load_config()
    src = next(s for s in cfg.sources if s.repo.endswith("v2"))
    f = raw_dir(src.dir).parent / src.raw.format(d=d)
    if not f.exists():
        from huggingface_hub import hf_hub_download

        hf_hub_download(src.repo, src.raw.format(d=d), repo_type="dataset", local_dir=str(f.parent.parent))
    con = con or duckdb.connect()
    ex = ",".join(f"'{a}'" for a in src.exchanges)
    con.register("ft", fee_tab.to_arrow())
    q = f"""
    SELECT ft.scope, count(*) AS n_taker_orders, sum(r.fee_usdc) AS fee_onchain,
           sum(r.token_amount * ft.fee_rate * pow(r.price * (1 - r.price), ft.fee_exponent)) AS fee_ours,
           sum(r.usdc_amount) AS usdc,
           avg(CASE WHEN abs(r.fee_usdc - r.token_amount * ft.fee_rate * pow(r.price * (1 - r.price), ft.fee_exponent))
                         <= greatest(0.01, 0.02 * r.fee_usdc) THEN 1 ELSE 0 END) AS share_rows_match
    FROM read_parquet('{f}') r JOIN ft ON ft.token_id = r.token_asset_id
    WHERE lower(r.taker) IN ({ex})
    GROUP BY ALL
    """
    return pl.from_arrow(con.sql(q).arrow()).with_columns(date=pl.lit(d))


def run(days: list[dt.date]) -> pl.DataFrame:
    fee_tab = (scan_table("markets").select("token_ids", "scope", "fee_rate", "fee_exponent").collect()
               .explode("token_ids").rename({"token_ids": "token_id"}))
    out = pl.concat([check_day(d, fee_tab) for d in days]).with_columns(
        ratio=pl.col("fee_ours") / pl.col("fee_onchain"))
    write_derived(out, "fee_check")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("days", nargs="*", default=["2026-05-15", "2026-06-15", "2026-07-15", "2026-08-15",
                                                  "2026-09-15", "2026-10-15"])
    a = ap.parse_args()
    with pl.Config(tbl_cols=12, tbl_width_chars=200):
        print(run([dt.date.fromisoformat(x) for x in a.days]))

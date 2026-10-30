"""Proxy wallet -> owner EOA and first-seen time.

owner_eoa needs the proxy/Safe factory creation logs on Polygon (or Dune users_address_lookup);
until that lookup exists it is null, and every stage scores the proxy wallet, per the plan.
"""
from __future__ import annotations

import polars as pl

from common.io import scan_table, write_table


def build_wallet_map(fills: pl.LazyFrame | None = None) -> pl.DataFrame:
    lf = fills if fills is not None else scan_table("fills")
    both = pl.concat([
        lf.select(pl.col("maker").alias("proxy_wallet"), "block_ts"),
        lf.select(pl.col("taker").alias("proxy_wallet"), "block_ts"),
    ])
    wm = (both.group_by("proxy_wallet").agg(first_seen_ts=pl.col("block_ts").min())
          .with_columns(owner_eoa=pl.lit(None, pl.Utf8)).collect())
    write_table(wm, "wallet_map")
    return wm


if __name__ == "__main__":
    print(build_wallet_map().height, "wallets")

"""Leader fills in the evaluation window become copy signals.

A signal is one leader action: all of a wallet's legs in one condition, one block (second) and one
event-axis direction, merged (a taker order that sweeps several makers is one action). Both maker
and taker legs are copied; the copier is always a taker.
"""
from __future__ import annotations

import polars as pl

from common.config import load_config
from skill.wallet_returns import legs, window_fills


def copy_signals(leaders, w, fills: pl.LazyFrame | None = None) -> pl.DataFrame:
    """leaders: iterable of wallets (or None for every wallet). Returns one row per signal."""
    cfg = load_config()
    fills = fills if fills is not None else window_fills(w, "eval")
    lg = legs(fills)
    if leaders is not None:
        lg = lg.filter(pl.col("wallet").is_in(pl.Series(list(leaders)).implode()))
    sig = (lg.with_columns(t=pl.col("block_ts") // 1000)
           .group_by("wallet", "condition_id", "t", "d")
           .agg(leader_shares=pl.col("size_shares").sum(), leader_usdc=pl.col("usdc_notional").sum(),
                leader_price=(pl.col("p_event") * pl.col("size_shares")).sum() / pl.col("size_shares").sum(),
                leader_maker=pl.col("is_maker").all())
           .filter(pl.col("leader_usdc") >= cfg.sim.min_leader_usdc)
           .sort("t", "wallet", "condition_id")
           .with_row_index("order_id")
           .collect(engine="streaming"))
    return sig.with_columns(pl.col("order_id").cast(pl.Int64), pl.col("d").cast(pl.Int8))

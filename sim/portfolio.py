"""Ledger -> performance."""
from __future__ import annotations

import polars as pl


def ledger_to_pnl(ledger: pl.DataFrame, by: list[str] | tuple[str, ...] = ()) -> pl.DataFrame:
    """Net PnL, gross, fees, notional, return on notional, fill rate and trade counts."""
    agg = [
        pl.len().alias("n_signals"),
        pl.col("filled").sum().alias("n_filled"),
        pl.col("notional").sum(),
        pl.col("gross").sum(),
        pl.col("fee").sum(),
        pl.col("pnl").sum(),
    ]
    g = ledger.group_by(list(by)).agg(agg) if by else ledger.select(agg)
    return g.with_columns(ret=pl.col("pnl") / pl.col("notional"),
                          fill_rate=pl.col("n_filled") / pl.col("n_signals"))


def drawdown(ledger: pl.DataFrame) -> float:
    """Max drawdown of cumulative PnL booked in signal order (settlement PnL is attributed at entry)."""
    c = ledger.sort("t")["pnl"].cum_sum()
    return float((c - c.cum_max()).min() or 0.0)

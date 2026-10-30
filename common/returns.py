"""The one definition of a fill's return, used by every stage.

A fill's payoff is measured on the event axis: a position of d * s shares bought at p pays
d * s * (V - p), where V = resolved outcome (0/1) if the market resolves inside the window, otherwise
the last traded event price at window end. Capital at risk is s * p for a buy and s * (1 - p) for a sell.
"""
from __future__ import annotations

import polars as pl


def last_prices(fills: pl.DataFrame | pl.LazyFrame, end_ms: int) -> pl.LazyFrame:
    """Last traded p_event per condition strictly before end_ms."""
    return (fills.lazy().filter(pl.col("block_ts") < end_ms)
            .group_by("condition_id")
            .agg(pl.col("p_event").sort_by("block_ts").last().alias("mark")))


def settle_values(fills: pl.DataFrame | pl.LazyFrame, markets: pl.DataFrame | pl.LazyFrame,
                  end_ms: int) -> pl.LazyFrame:
    """Per condition: value V at window end and whether it is a resolution (vs a mark)."""
    m = markets.lazy().select("condition_id", "resolved_outcome", "resolved_ts")
    return (m.join(last_prices(fills, end_ms), on="condition_id", how="left")
            .with_columns(
                resolved_in_window=(pl.col("resolved_ts").is_not_null() & (pl.col("resolved_ts") < end_ms)
                                    & pl.col("resolved_outcome").is_not_null()))
            .with_columns(
                V=pl.when(pl.col("resolved_in_window")).then(pl.col("resolved_outcome").cast(pl.Float64))
                .otherwise(pl.col("mark")))
            .select("condition_id", "V", "resolved_in_window"))


def trade_return(trades: pl.DataFrame | pl.LazyFrame, values: pl.LazyFrame,
                 d: str = "d", price: str = "p_event", shares: str = "size_shares") -> pl.LazyFrame:
    """Attach pnl and capital to trades (columns condition_id, d, p_event, size_shares).

    `values` comes from settle_values(); trades in conditions with no value (no trade before the
    window end and no resolution) get null pnl and should be dropped by the caller.
    """
    return (trades.lazy().join(values, on="condition_id", how="left")
            .with_columns(
                pnl=pl.col(d) * pl.col(shares) * (pl.col("V") - pl.col(price)),
                capital=pl.when(pl.col(d) > 0).then(pl.col(shares) * pl.col(price))
                .otherwise(pl.col(shares) * (1 - pl.col(price)))))

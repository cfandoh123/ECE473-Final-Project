"""Per-wallet, per-event (condition) payoffs in a window.

Every fill gives two legs: the taker trades d_taker on the event axis and the maker trades -d_taker.
Payoffs use common.returns.trade_return (resolution inside the window, else mark at window end).
The event level is the unit of inference: trades in one market are not independent.
"""
from __future__ import annotations

import polars as pl

from common.config import load_config
from common.io import scan_table
from common.returns import settle_values, trade_return
from common.windows import Window


def legs(fills: pl.LazyFrame, min_usdc: float = 0.0) -> pl.LazyFrame:
    """Wallet-level legs of each fill on the event axis."""
    base = fills.filter(pl.col("usdc_notional") >= min_usdc).select(
        "block_ts", "condition_id", "p_event", "size_shares", "usdc_notional", "d_taker", "maker", "taker")
    taker = base.select("block_ts", "condition_id", "p_event", "size_shares", "usdc_notional",
                        pl.col("taker").alias("wallet"), pl.col("d_taker").cast(pl.Int8).alias("d"),
                        pl.lit(False).alias("is_maker"))
    maker = base.select("block_ts", "condition_id", "p_event", "size_shares", "usdc_notional",
                        pl.col("maker").alias("wallet"), (-pl.col("d_taker")).cast(pl.Int8).alias("d"),
                        pl.lit(True).alias("is_maker"))
    return pl.concat([taker, maker])


def window_fills(w: Window, part: str) -> pl.LazyFrame:
    lo, hi = w.bounds(part)
    start = w.form_start if part == "form" else w.eval_start
    end = w.form_end if part == "form" else w.eval_end
    return scan_table("fills", start, end).filter(pl.col("block_ts").is_between(lo, hi, closed="left"))


def wallet_events(w: Window, part: str = "form", markets: pl.DataFrame | None = None,
                  fills: pl.LazyFrame | None = None) -> pl.DataFrame:
    """One row per (wallet, condition): pnl, capital, shares, fills, maker notional, direction mix."""
    cfg = load_config()
    lo, hi = w.bounds(part)
    # Always trim to the window, so a caller passing a wider frame cannot leak future data.
    fills = (fills if fills is not None else window_fills(w, part)).lazy().filter(
        pl.col("block_ts").is_between(lo, hi, closed="left"))
    markets = markets if markets is not None else scan_table("markets").collect()
    values = settle_values(fills, markets, hi)
    t = trade_return(legs(fills, cfg.skill.min_fill_usdc), values)
    return (t.filter(pl.col("V").is_not_null())
            .group_by("wallet", "condition_id")
            .agg(pnl=pl.col("pnl").sum(), capital=pl.col("capital").sum(),
                 shares=pl.col("size_shares").sum(), notional=pl.col("usdc_notional").sum(),
                 maker_notional=pl.col("usdc_notional").filter(pl.col("is_maker")).sum(),
                 n_fills=pl.len(), resolved=pl.col("resolved_in_window").first(),
                 net_shares=(pl.col("d") * pl.col("size_shares")).sum(),
                 # pnl = net_shares * V - dsp, so the fair-price null can redraw V cheaply
                 dsp=(pl.col("d") * pl.col("size_shares") * pl.col("p_event")).sum(),
                 avg_price=(pl.col("size_shares") * pl.col("p_event")).sum() / pl.col("size_shares").sum(),
                 two_sided=(pl.col("d").n_unique() > 1),
                 first_ts=pl.col("block_ts").min())
            .collect(engine="streaming"))


def wallet_stats(events: pl.DataFrame) -> pl.DataFrame:
    """Aggregate wallet_events to one row per wallet (no test statistics)."""
    return (events.group_by("wallet")
            .agg(n_trades=pl.col("n_fills").sum(),
                 n_resolved=pl.col("n_fills").filter(pl.col("resolved")).sum(),
                 n_events=pl.len(), notional=pl.col("notional").sum(), pnl=pl.col("pnl").sum(),
                 capital=pl.col("capital").sum(), shares=pl.col("shares").sum(),
                 maker_share=pl.col("maker_notional").sum() / pl.col("notional").sum(),
                 two_sided_share=pl.col("two_sided").mean())
            .with_columns(mean_ret=pl.col("pnl") / pl.col("capital"),
                          edge_per_share=pl.col("pnl") / pl.col("shares")))

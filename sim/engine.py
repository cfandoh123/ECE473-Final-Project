"""Event-driven copy simulator, vectorised.

Each signal becomes a copier taker order at t + delay in the same event-axis direction, priced by
common.execution.exec_prices (VWAP of real same-side fills after the delay, plus impact), charged
the market's taker fee, and settled with common.returns (resolution inside the window, else marked
at the last trade before window end). Leader exits are mirrored automatically: a leader sell is a
d = -1 signal, which reduces the copier's event-axis position by the same logic.
"""
from __future__ import annotations

from dataclasses import dataclass

import polars as pl

from common.config import load_config
from common.execution import build_tape, exec_prices, hourly_volume, trailing_adv
from common.fees import fee_expr
from common.returns import settle_values


@dataclass
class CopySimulator:
    delay: float
    size_usdc: float
    size_mode: str = "fixed"   # fixed: size_usdc per signal; ratio: size_usdc x leader notional

    def run(self, signals: pl.DataFrame, tape: pl.DataFrame, values: pl.DataFrame,
            markets: pl.DataFrame, end_ms: int) -> pl.DataFrame:
        """Returns a ledger: one row per signal with fill status, price, shares, fee, pnl."""
        cfg = load_config()
        size = (pl.lit(float(self.size_usdc)) if self.size_mode == "fixed"
                else pl.col("leader_usdc") * self.size_usdc)
        orders = signals.with_columns(size_usdc=size, t=pl.col("t").cast(pl.Float64))
        cols = ["order_id", "condition_id", "d", "t", "size_usdc"] + (["adv_usdc"] if "adv_usdc" in orders.columns else [])
        ex = exec_prices(orders.select(cols), tape, self.delay, cfg)
        led = (signals.join(ex.select("order_id", "size_usdc", "exec_t", "vwap", "impact", "price", "filled"),
                            on="order_id")
               .with_columns(filled=pl.col("filled") & (pl.col("exec_t") * 1000 < end_ms))
               .join(values, on="condition_id", how="left")
               .join(markets.select("condition_id", "fee_rate", "fee_exponent"), on="condition_id", how="left"))
        cost = pl.when(pl.col("d") > 0).then(pl.col("price")).otherwise(1 - pl.col("price"))
        led = led.with_columns(shares=pl.when(pl.col("filled")).then(pl.col("size_usdc") / cost).otherwise(0.0))
        led = led.with_columns(
            fee=pl.when(pl.col("filled")).then(fee_expr("shares", "price")).otherwise(0.0),
            gross=pl.when(pl.col("filled") & pl.col("V").is_not_null())
            .then(pl.col("d") * pl.col("shares") * (pl.col("V") - pl.col("price"))).otherwise(0.0),
            notional=pl.when(pl.col("filled")).then(pl.col("size_usdc")).otherwise(0.0),
            delay=pl.lit(float(self.delay)))
        return led.with_columns(pnl=pl.col("gross") - pl.col("fee"))


def window_inputs(w, markets: pl.DataFrame, fills: pl.LazyFrame | None = None):
    """Tape and settlement values for an evaluation window (built once, reused across delays)."""
    from skill.wallet_returns import window_fills

    fills = fills if fills is not None else window_fills(w, "eval")
    lo, hi = w.bounds("eval")
    tape = build_tape(fills)
    values = settle_values(fills, markets, hi).collect()
    return tape, values, hi


def add_adv(signals: pl.DataFrame, w) -> pl.DataFrame:
    """Each signal's market volume over the 24 h before its hour (the fitted impact's liquidity input)."""
    import datetime as dt

    hv = hourly_volume(w.eval_start - dt.timedelta(days=1), w.eval_end)
    keys = signals.select("order_id", "condition_id", hour=pl.col("t") // 3600)
    adv = trailing_adv(keys, hv).select("order_id", "adv_usdc")
    return signals.join(adv, on="order_id", how="left")

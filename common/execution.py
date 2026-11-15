"""Copier execution price.

historical: VWAP of real same-direction taker fills in [t + delay, t + delay + vwap_window_s] on the
event axis, falling back to the first such fill within max_wait_s, plus modelled impact for the
copier's own size. Same-direction means takers who pushed the event price the way the copier wants
to trade (d_taker == d), i.e. the side of the book the copier would hit.

Impact (config impact.model): `power` is the model fitted by ingest.impact.fit on archived books,
cost = exp(a) (S/1000)^b (adv/1e5)^c with adv the market's USDC volume over the previous 24 h;
`sqrt` is the Milestone I placeholder.
"""
from __future__ import annotations

import datetime as dt
import json
from functools import lru_cache

import duckdb
import numpy as np
import polars as pl

from common.config import load_config


def build_tape(fills: pl.DataFrame | pl.LazyFrame) -> pl.DataFrame:
    """Per (condition_id, d) cumulative sums of shares and price*shares, sorted by time (seconds)."""
    return (fills.lazy()
            .select(pl.col("condition_id"), pl.col("d_taker").alias("d"),
                    (pl.col("block_ts") // 1000).alias("t"), "p_event", "size_shares")
            .group_by("condition_id", "d", "t")
            .agg(ps=(pl.col("p_event") * pl.col("size_shares")).sum(), s=pl.col("size_shares").sum())
            .sort("condition_id", "d", "t")
            .with_columns(cum_ps=pl.col("ps").cum_sum().over("condition_id", "d"),
                          cum_s=pl.col("s").cum_sum().over("condition_id", "d"))
            .select("condition_id", "d", "t", (pl.col("ps") / pl.col("s")).alias("p_at"),
                    "cum_ps", "cum_s")
            .collect())


def _asof(q: pl.DataFrame, tape: pl.DataFrame, on: str, strategy: str, suffix: str) -> pl.DataFrame:
    return q.sort(on).join_asof(
        tape.select("condition_id", "d", pl.col("t").alias(on), pl.col("t").alias(f"t{suffix}"),
                    pl.col("cum_ps").alias(f"cum_ps{suffix}"), pl.col("cum_s").alias(f"cum_s{suffix}"),
                    pl.col("p_at").alias(f"p_at{suffix}")).sort(on),
        on=on, by=["condition_id", "d"], strategy=strategy, check_sortedness=False)


@lru_cache(maxsize=1)
def fitted_params() -> dict:
    p = load_config().data_dir / "derived" / "impact_params.json"
    if not p.exists():
        raise FileNotFoundError(f"{p} missing: run python -m ingest.impact.fit (or set impact.model: sqrt)")
    return json.loads(p.read_text())


def impact(size_usdc, adv_usdc=None, cfg=None):
    """Copier's walk cost beyond the best price, in event-price units."""
    c = (cfg or load_config()).impact
    s = np.maximum(np.asarray(size_usdc, dtype=float), 0.0)
    if c.model == "sqrt":
        return c.coef * np.sqrt(s / c.ref_usdc)
    p = fitted_params()
    adv = np.full(s.shape, c.ref_adv_usdc, dtype=float) if adv_usdc is None else \
        np.nan_to_num(np.asarray(adv_usdc, dtype=float), nan=0.0)
    adv = np.maximum(adv, c.min_adv_usdc)
    return np.minimum(np.exp(p["a"]) * (s / 1000) ** p["b"] * (adv / 1e5) ** p["c"], c.max_impact)


def hourly_volume(start: dt.date, end: dt.date) -> pl.DataFrame:
    """USDC volume per (condition_id, hour) from fills; the input to trailing 24 h volume."""
    from common.io import scan_table

    return (scan_table("fills", start, end)
            .group_by("condition_id", hour=pl.col("block_ts") // 3_600_000)
            .agg(usdc=pl.col("usdc_notional").sum())
            .collect(engine="streaming"))


def trailing_adv(keys: pl.DataFrame, hv: pl.DataFrame) -> pl.DataFrame:
    """keys: condition_id, hour (UTC hours since epoch). Adds adv_usdc = volume in [hour - 24, hour)."""
    con = duckdb.connect()
    con.register("k", keys.select("condition_id", "hour").unique().to_arrow())
    con.register("v", hv.to_arrow())
    out = pl.from_arrow(con.sql("""
        SELECT k.condition_id, k.hour, coalesce(sum(v.usdc), 0) AS adv_usdc
        FROM k LEFT JOIN v ON v.condition_id = k.condition_id
         AND v.hour >= k.hour - 24 AND v.hour < k.hour
        GROUP BY ALL""").arrow())
    return keys.join(out, on=["condition_id", "hour"], how="left")


def exec_prices(orders: pl.DataFrame, tape: pl.DataFrame, delay_s: float, cfg=None) -> pl.DataFrame:
    """Vectorised historical execution for many orders.

    orders: columns order_id, condition_id, d (+1/-1), t (signal time, seconds), size_usdc, and
    optionally adv_usdc (trailing 24 h market volume, for the fitted impact). Returns orders with exec_t, vwap (before impact), price (after impact, clipped), filled flag.
    """
    cfg = cfg or load_config()
    w, wait = cfg.sim.vwap_window_s, cfg.sim.max_wait_s
    q = orders.with_columns(a=(pl.col("t") + delay_s).ceil().cast(pl.Int64))
    q = q.with_columns(a_prev=pl.col("a") - 1, b=pl.col("a") + w)
    q = _asof(q, tape, "a_prev", "backward", "_0")   # cumulative before the window
    q = _asof(q, tape, "b", "backward", "_1")        # cumulative at window end
    q = _asof(q, tape, "a", "forward", "_f")         # first fill at or after t + delay
    q = q.with_columns(
        ds=(pl.col("cum_s_1") - pl.col("cum_s_0").fill_null(0.0)),
        dps=(pl.col("cum_ps_1") - pl.col("cum_ps_0").fill_null(0.0)))
    in_window = pl.col("ds") > 1e-9
    fallback = pl.col("t_f").is_not_null() & (pl.col("t_f") - pl.col("a") <= wait)
    q = q.with_columns(
        vwap=pl.when(in_window).then(pl.col("dps") / pl.col("ds"))
        .when(fallback).then(pl.col("p_at_f")).otherwise(None),
        exec_t=pl.when(in_window).then(pl.col("a")).when(fallback).then(pl.col("t_f")).otherwise(None),
        filled=in_window | fallback)
    adv = q["adv_usdc"].to_numpy() if "adv_usdc" in q.columns else None
    imp = pl.Series(impact(q["size_usdc"].to_numpy(), adv, cfg))
    q = q.with_columns(impact=imp).with_columns(
        price=(pl.col("vwap") + pl.col("d") * pl.col("impact")).clip(0.001, 0.999))
    keep = [c for c in orders.columns] + ["exec_t", "vwap", "impact", "price", "filled"]
    return q.select(keep).sort("order_id")


def exec_price(token_id: str, side: int, size: float, ts: int, mode: str = "historical",
               tape: pl.DataFrame | None = None, delay_s: float = 0.0) -> float | None:
    """Single-order convenience wrapper (contract signature). token_id here is the condition_id
    on the event axis; side is +1 (buy event) / -1; ts in ms; size in USDC."""
    if mode != "historical":
        raise NotImplementedError("live mode walks recorded books (Milestone II)")
    if tape is None:
        raise ValueError("pass a tape from build_tape()")
    o = pl.DataFrame({"order_id": [0], "condition_id": [token_id], "d": [side], "t": [ts / 1000],
                      "size_usdc": [size]}, schema_overrides={"d": pl.Int8, "t": pl.Float64})
    r = exec_prices(o, tape.with_columns(pl.col("d").cast(pl.Int8)), delay_s)
    return r["price"][0] if r["filled"][0] else None

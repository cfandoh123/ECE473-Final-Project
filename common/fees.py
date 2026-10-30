"""Taker fees. fee = shares * rate * (p (1 - p)) ** exponent; makers pay nothing.

The schedule is fixed per market at creation: Gamma's feeSchedule {rate, exponent} is the primary
source (e.g. legacy 15-minute crypto: rate 0.25, exponent 2, i.e. 1.56 cents per share at p = 0.5;
Fee Structure V2 crypto: rate 0.07, exponent 1). When Gamma has none, the config fallback is keyed
on category and market creation date. The formula is symmetric in p and 1 - p, so event-axis and
token prices give the same fee.
"""
from __future__ import annotations

import datetime as dt
from functools import lru_cache

import numpy as np
import polars as pl

from common.config import load_config


def fee_amount(shares, price, rate, exponent=1.0):
    """Vectorised fee in USDC. Works on floats, numpy arrays or polars expressions."""
    if isinstance(shares, pl.Expr):
        return shares * rate * (price * (1 - price)).pow(exponent)
    p = np.clip(np.asarray(price, dtype=float), 0.0, 1.0)
    return np.asarray(shares, dtype=float) * np.asarray(rate, dtype=float) * (p * (1 - p)) ** np.asarray(exponent, dtype=float)


def fee_expr(shares: str = "size_shares", price: str = "p_event", rate: str = "fee_rate",
             exponent: str = "fee_exponent") -> pl.Expr:
    return (pl.col(shares) * pl.col(rate).fill_null(0.0)
            * (pl.col(price) * (1 - pl.col(price))).pow(pl.col(exponent).fill_null(1.0)))


def fallback_schedule(scope: str, created: dt.date) -> tuple[float, float]:
    """(rate, exponent) from the config fallback: last entry for the scope starting on or before created."""
    rate, expo = 0.0, 1.0
    for e in sorted(load_config().fees.fallback, key=lambda e: str(e["from"])):
        if e["category"] == scope and dt.date.fromisoformat(str(e["from"])) <= created:
            rate, expo = float(e["rate"]), float(e["exponent"])
    return rate, expo


@lru_cache(maxsize=1)
def _market_fees() -> dict[str, tuple[float, float]]:
    """token_id -> (rate, exponent), from the markets table."""
    from common.io import read_table

    m = read_table("markets", columns=["token_ids", "fee_rate", "fee_exponent"]).explode("token_ids")
    return {t: (r or 0.0, e or 1.0) for t, r, e in m.iter_rows()}


def fee(token_id: str, price: float, size: float, ts: int | None = None) -> float:
    """USDC fee for a taker fill of `size` shares at `price` on `token_id`.

    ts is accepted for the contract signature; the schedule is fixed at market creation so it is
    looked up per market rather than per trade date.
    """
    rate, expo = _market_fees().get(token_id, (0.0, 1.0))
    return float(fee_amount(size, price, rate, expo))

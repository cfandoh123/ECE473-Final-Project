"""Synthetic fills and markets on the contract schema, so tests never need the real data."""
from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl
import pytest

from common.windows import Window

T0 = int(dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc).timestamp() * 1000)
DAY = 86_400_000


def make_fills(n_markets=30, n_wallets=40, n_fills=4000, days=42, seed=0) -> tuple[pl.DataFrame, pl.DataFrame]:
    rng = np.random.default_rng(seed)
    conds = [f"0xc{i:03d}" for i in range(n_markets)]
    wallets = [f"0xw{i:03d}" for i in range(n_wallets)]
    p_true = rng.uniform(0.2, 0.8, n_markets)
    outcome = (rng.random(n_markets) < p_true).astype(int)
    end = T0 + rng.integers(5, days, n_markets) * DAY
    mi = rng.integers(0, n_markets, n_fills)
    ts = T0 + (rng.random(n_fills) * (end[mi] - T0)).astype(np.int64)
    p = np.clip(p_true[mi] + rng.normal(0, 0.05, n_fills), 0.02, 0.98)
    d = rng.choice([-1, 1], n_fills)
    mk = rng.integers(0, n_wallets, n_fills)
    tk = (mk + 1 + rng.integers(0, n_wallets - 1, n_fills)) % n_wallets
    shares = rng.lognormal(3, 1, n_fills)
    fills = pl.DataFrame({
        "fill_id": np.arange(n_fills, dtype=np.uint64), "block_ts": ts,
        "maker": [wallets[i] for i in mk], "taker": [wallets[i] for i in tk],
        "token_id": [f"{conds[i]}_1" for i in mi], "condition_id": [conds[i] for i in mi],
        "outcome_seq": np.ones(n_fills, dtype=np.int8), "side": np.where(d > 0, "BUY", "SELL"),
        "price": p, "p_event": p, "d_taker": d.astype(np.int8), "size_shares": shares,
        "usdc_notional": shares * p, "fee_usdc": np.zeros(n_fills), "scope": "sports",
    }).with_columns(date=pl.from_epoch("block_ts", time_unit="ms").dt.date())
    markets = pl.DataFrame({
        "condition_id": conds, "token_ids": [[f"{c}_1", f"{c}_2"] for c in conds],
        "question": conds, "category": "Sports", "scope": "sports",
        "created_ts": np.full(n_markets, T0), "end_ts": end, "resolved_outcome": outcome.astype(np.int8),
        "resolved_ts": end + 3_600_000, "fee_rate": 0.03, "fee_exponent": 1.0, "fee_source": "gamma",
    })
    return fills, markets


IMPACT_PARAMS = {"a": float(np.log(0.01)), "b": 0.5, "c": -0.4}


@pytest.fixture(autouse=True)
def fitted_impact(monkeypatch):
    """Tests never read data/derived: the fitted impact model gets fixed parameters."""
    import common.execution as ex

    monkeypatch.setattr(ex, "fitted_params", lambda: IMPACT_PARAMS)


@pytest.fixture
def synthetic():
    return make_fills()


@pytest.fixture
def window():
    return Window(0, dt.date(2026, 1, 1), dt.date(2026, 1, 28), dt.date(2026, 1, 29), dt.date(2026, 2, 11))

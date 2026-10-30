"""The plan's must-have tests, plus correctness checks on the shared definitions."""
from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl
import pytest

from common.config import load_config
from common.execution import build_tape, exec_prices
from common.fees import fallback_schedule, fee_amount
from common.returns import settle_values, trade_return
from common.windows import make_windows
from skill.fdr import benjamini_hochberg
from skill.select import score_window
from skill.tests import fair_price_pvalue, skill_pvalue
from sim.baselines import random_wallets
from tests.conftest import DAY, T0


# --- fees -----------------------------------------------------------------------------------

def test_fee_zero_for_fee_free_markets():
    assert fee_amount(100, 0.5, 0.0) == 0.0


def test_fee_formula_matches_published_peaks():
    # Fee Structure V2 crypto: 0.07 * 0.25 = 1.75 cents per share at p = 0.5
    assert fee_amount(100, 0.5, 0.07, 1) == pytest.approx(1.75)
    # legacy 15-minute crypto: rate 0.25, exponent 2 -> 1.5625 cents per share at 50%
    assert fee_amount(1, 0.5, 0.25, 2) == pytest.approx(0.015625)
    # symmetric in p and 1 - p, so event-axis prices give the same fee
    assert fee_amount(10, 0.3, 0.05) == pytest.approx(fee_amount(10, 0.7, 0.05))


def test_fee_fallback_is_zero_before_regime_start():
    assert fallback_schedule("sports", dt.date(2026, 3, 29)) == (0.0, 1.0)
    assert fallback_schedule("sports", dt.date(2026, 3, 30))[0] > 0
    assert fallback_schedule("crypto", dt.date(2026, 1, 1)) == (0.0, 1.0)


# --- returns and windows --------------------------------------------------------------------

def test_trade_return_resolution_and_mark():
    fills = pl.DataFrame({"condition_id": ["a", "a", "b"], "block_ts": [T0, T0 + 1000, T0],
                          "p_event": [0.4, 0.45, 0.6]})
    markets = pl.DataFrame({"condition_id": ["a", "b"], "resolved_outcome": [1, None],
                            "resolved_ts": [T0 + 10_000, None]}, schema_overrides={"resolved_outcome": pl.Int8})
    v = settle_values(fills, markets, T0 + DAY)
    trades = pl.DataFrame({"condition_id": ["a", "b"], "d": [1, -1], "p_event": [0.4, 0.5], "size_shares": [10.0, 10.0]})
    r = trade_return(trades, v).collect().sort("condition_id")
    assert r["pnl"].to_list() == pytest.approx([6.0, -1.0])        # resolved to 1; marked at 0.6
    assert r["capital"].to_list() == pytest.approx([4.0, 5.0])     # buy costs p, sell costs 1 - p


def test_windows_do_not_overlap_formation_and_eval():
    ws = make_windows("2026-01-01", "2026-04-28")
    assert len(ws) == 6
    for w in ws:
        assert w.form_end < w.eval_start and (w.eval_end - w.eval_start).days == 13


# --- no look-ahead --------------------------------------------------------------------------

def test_no_lookahead_in_wallet_scores(synthetic, window):
    fills, markets = synthetic
    base = score_window(window, markets, fills=fills.lazy())
    lo, hi = window.bounds("eval")
    # rewrite every evaluation-window fill: flip directions, move prices, change sizes
    tampered = fills.with_columns(
        pl.when(pl.col("block_ts") >= lo).then(-pl.col("d_taker")).otherwise(pl.col("d_taker")).alias("d_taker"),
        pl.when(pl.col("block_ts") >= lo).then(1 - pl.col("p_event")).otherwise(pl.col("p_event")).alias("p_event"),
        pl.when(pl.col("block_ts") >= lo).then(pl.col("size_shares") * 7).otherwise(pl.col("size_shares")).alias("size_shares"))
    after = score_window(window, markets, fills=tampered.lazy())
    a, b = base.sort("wallet"), after.sort("wallet")
    assert a["wallet"].equals(b["wallet"]) and a["selected"].equals(b["selected"])
    for c in ("pnl", "p_sign", "p_fair"):          # parallel sums differ only in the last bits
        assert np.allclose(a[c].to_numpy(), b[c].to_numpy(), rtol=1e-9, atol=1e-12)


# --- execution ------------------------------------------------------------------------------

def _trending_tape():
    t = np.arange(0, 600)
    p = 0.40 + 0.0004 * t                      # buyers keep pushing the event price up
    f = pl.DataFrame({"condition_id": "a", "d_taker": np.ones(t.size, dtype=np.int8),
                      "block_ts": t * 1000, "p_event": p, "size_shares": np.full(t.size, 100.0)})
    return build_tape(f)


def test_exec_price_worsens_with_size_and_delay():
    tape = _trending_tape()
    orders = pl.DataFrame({"order_id": [0], "condition_id": ["a"], "d": [1], "t": [10.0], "size_usdc": [100.0]},
                          schema_overrides={"d": pl.Int8})
    prices_delay = [exec_prices(orders, tape, d)["price"][0] for d in (2, 10, 60, 300)]
    assert prices_delay == sorted(prices_delay) and prices_delay[0] < prices_delay[-1]
    sizes = [exec_prices(orders.with_columns(size_usdc=pl.lit(s)), tape, 2)["price"][0] for s in (10, 1e3, 1e5)]
    assert sizes == sorted(sizes) and sizes[0] < sizes[-1]


def test_exec_unfilled_when_no_same_side_flow():
    tape = _trending_tape()
    sell = pl.DataFrame({"order_id": [0], "condition_id": ["a"], "d": [-1], "t": [10.0], "size_usdc": [100.0]},
                        schema_overrides={"d": pl.Int8})
    assert not exec_prices(sell, tape, 2)["filled"][0]


# --- inference ------------------------------------------------------------------------------

def test_bh_matches_definition():
    p = np.array([0.001, 0.008, 0.039, 0.041, 0.042, 0.06, 0.074, 0.205, 0.212, 0.216])
    q, sel = benjamini_hochberg(p, 0.05)
    assert sel.sum() == 2 and q[0] == pytest.approx(0.01)


def _null_events(n_wallets=400, n_events=40, seed=1):
    rng = np.random.default_rng(seed)
    p = rng.uniform(0.05, 0.95, (n_wallets, n_events))
    v = (rng.random(p.shape) < p).astype(float)
    d = rng.choice([-1.0, 1.0], p.shape)
    s = rng.lognormal(3, 1, p.shape)
    cap = np.where(d > 0, s * p, s * (1 - p))
    pnl = d * s * (v - p)
    return pl.DataFrame({"wallet": np.repeat([f"w{i}" for i in range(n_wallets)], n_events),
                         "r": (pnl / cap).ravel(), "capital": cap.ravel(), "net_shares": (d * s).ravel(),
                         "dsp": (d * s * p).ravel(), "avg_price": p.ravel(), "resolved": True})


def test_fair_price_null_is_calibrated():
    pv = fair_price_pvalue(_null_events(), n_draws=200, seed=0)["p_fair"].to_numpy()
    assert 0.02 < np.mean(pv < 0.05) < 0.09        # ~5% false positives under the null


def test_sign_null_is_calibrated_for_symmetric_bets():
    rng = np.random.default_rng(2)
    r = rng.lognormal(0, 1, (400, 40)) * rng.choice([-1.0, 1.0], (400, 40))   # symmetric payoffs
    ev = pl.DataFrame({"wallet": np.repeat([f"w{i}" for i in range(400)], 40), "r": r.ravel()})
    pv = skill_pvalue(ev, n_draws=200, seed=0)["p_value"].to_numpy()
    assert 0.02 < np.mean(pv < 0.05) < 0.09


def test_fair_price_null_catches_favourite_streaks_that_sign_test_rewards():
    # a wallet buying 95c favourites that won every event: lucky, not skilled
    n = 25
    p = np.full(n, 0.95)
    ev = pl.DataFrame({"wallet": "fav", "r": (1 - p) / p, "capital": 10 * p, "net_shares": 10.0,
                       "dsp": 10 * p, "avg_price": p, "resolved": True})
    p_sign = skill_pvalue(ev, n_draws=2000)["p_value"][0]
    p_fair = fair_price_pvalue(ev, n_draws=2000)["p_fair"][0]
    assert p_sign < 1e-4                                   # sign test calls it skill...
    assert p_fair == pytest.approx(0.95 ** n, abs=0.03)    # ...fair price: a 28% coin flip


def test_saddlepoint_tail_matches_monte_carlo():
    from skill.tests import two_point_tail
    rng = np.random.default_rng(5)
    n = 50
    p = rng.uniform(0.05, 0.95, n)
    hi, lo = rng.lognormal(0, 1, n), -rng.lognormal(0, 1, n)
    mu, sd = (lo + (hi - lo) * p).sum(), np.sqrt(((hi - lo) ** 2 * p * (1 - p)).sum())
    x = mu + 3 * sd
    sims = (lo + (hi - lo) * (rng.random((400_000, n)) < p)).sum(1)
    assert two_point_tail(np.zeros(n, int), 1, lo, hi, p, np.array([x]))[0] == pytest.approx((sims >= x).mean(), rel=0.1)


# --- reproducibility ------------------------------------------------------------------------

def test_random_wallet_baseline_reproducible():
    rng = np.random.default_rng(0)
    pool = pl.DataFrame({"wallet": [f"w{i}" for i in range(300)], "n_trades": rng.integers(20, 500, 300)})
    pw = pl.DataFrame({"wallet": pool["wallet"], "pnl": rng.normal(0, 10, 300), "notional": rng.uniform(50, 500, 300)})
    chosen = pool["wallet"].head(8).to_list()
    a = random_wallets(pw, pool, chosen, n=200, seed=load_config().seed)
    b = random_wallets(pw, pool, chosen, n=200, seed=load_config().seed)
    assert a.equals(b)
    assert not a.equals(random_wallets(pw, pool, chosen, n=200, seed=1))


def test_random_wallets_use_copy_pnl_not_formation_pnl():
    # wallet_scores carries formation pnl/notional with the same names as the copy ledger
    pool = pl.DataFrame({"wallet": [f"w{i}" for i in range(50)], "n_trades": np.arange(50) + 20,
                         "pnl": 1e6, "notional": 1.0})
    pw = pl.DataFrame({"wallet": pool["wallet"], "pnl": -1.0, "notional": 10.0})
    rd = random_wallets(pw, pool, ["w0", "w1"], n=20, seed=0)
    assert np.allclose(rd["ret"].to_numpy(), -0.1)

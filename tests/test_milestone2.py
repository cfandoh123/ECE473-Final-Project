"""Milestone II: fitted impact, slug scope, leaderboard listing dates, event study, overfitting checks."""
from __future__ import annotations

import datetime as dt

import duckdb
import numpy as np
import polars as pl
import pytest

import common.execution as ex
from behavior.event_study import _att
from behavior.leaderboard_rebuild import first_listing
from ingest.hf_backfill import scope_sql
from ingest.impact.fit import fit_cells
from sim.overfit import deflated_sharpe, pbo, window_ci
from tests.conftest import IMPACT_PARAMS as PARAMS


def test_fitted_impact_rises_with_size_and_falls_with_liquidity():
    s = np.array([10, 100, 1000, 10000.0])
    imp = ex.impact(s, np.full(4, 1e5))
    assert np.all(np.diff(imp) > 0) and imp[2] == pytest.approx(0.01)
    thin, deep = ex.impact([1000.0], [1e4])[0], ex.impact([1000.0], [1e6])[0]
    assert thin > deep
    assert ex.impact([1e9], [1.0])[0] == pytest.approx(0.5)            # capped at max_impact


def test_impact_fit_recovers_known_exponents():
    rng = np.random.default_rng(0)
    s = 10 ** rng.integers(1, 5, 400).astype(float)
    adv = 10 ** rng.uniform(3, 6.5, 400)
    cost = np.exp(PARAMS["a"]) * (s / 1000) ** PARAMS["b"] * (adv / 1e5) ** PARAMS["c"]
    cells = pl.DataFrame({"size_usdc": s, "adv_usdc": adv, "cost": cost * np.exp(rng.normal(0, 0.05, 400)),
                          "n": np.full(400, 100)})
    f = fit_cells(cells)
    assert f["b"] == pytest.approx(0.5, abs=0.03) and f["c"] == pytest.approx(-0.4, abs=0.03)


def test_slug_scope_rule():
    slugs = ["nba-tor-cle-2026-04-20-spread-home-8pt5", "atp-lajal-jon-2026-04-19", "btc-updown-5m-1776663600",
             "bitcoin-above-74k-on-june-21-2026", "ethereum-up-or-down-april-20-2026-1am-et",
             "us-x-iran-permanent-peace-deal-by-june-15-2026", "hyperbeat-fdv-above-50m-one-day-after-launch"]
    con = duckdb.connect()
    con.register("t", pl.DataFrame({"market_slug": slugs}).to_arrow())
    got = [r[0] for r in con.execute(f"SELECT {scope_sql()} FROM t").fetchall()]
    assert got == ["sports", "sports", None, "crypto", None, None, None]


def test_first_listing_takes_earliest_day_per_top_n():
    d = [dt.date(2026, 2, 1) + dt.timedelta(i) for i in range(3)]
    lb = pl.DataFrame({"date": [d[0], d[1], d[2], d[0]], "scope": "sports",
                       "wallet": ["a", "a", "b", "b"], "rank": [30, 5, 10, 90], "pnl": 1.0})
    fl = first_listing(lb).filter(pl.col("board") == "sports").sort("top_n", "wallet")
    top20 = fl.filter(pl.col("top_n") == 20)
    assert top20["wallet"].to_list() == ["a", "b"] and top20["first_date"].to_list() == [d[1], d[2]]
    assert fl.filter((pl.col("top_n") == 100) & (pl.col("wallet") == "b"))["first_date"][0] == d[0]


def _panel(effect: float, seed: int = 0):
    """Treated wallets jump by `effect` from their listing week; everyone shares a common trend."""
    rng = np.random.default_rng(seed)
    weeks = [dt.datetime(2026, 3, 2) + dt.timedelta(weeks=k) for k in range(20)]
    rows_t, rows_c = [], []
    for i in range(150):
        g = weeks[rng.integers(7, 12)]
        for k, w in enumerate(weeks):
            e = (w - g).days // 7
            if -6 <= e <= 8:
                rows_t.append((f"t{i}", g, e, w, 0.02 * k + effect * (e >= 0) + rng.normal(0, 0.05)))
    for j in range(300):
        for k, w in enumerate(weeks):
            rows_c.append((f"c{j}", w, 0.02 * k + rng.normal(0, 0.05)))
    t = pl.DataFrame(rows_t, schema=["wallet", "g", "e", "week", "y"], orient="row")
    c = pl.DataFrame(rows_c, schema=["wallet", "week", "y"], orient="row")
    tb = t.filter(pl.col("e") == -1).select("wallet", "g", yb="y")
    td = t.join(tb, on=["wallet", "g"]).select("wallet", "g", "e", diff=pl.col("y") - pl.col("yb"))
    coh = t.select("g").unique()
    cc = c.join(coh, how="cross").with_columns(e=((pl.col("week") - pl.col("g")).dt.total_days() // 7)) \
        .filter(pl.col("e").is_between(-6, 8))
    cb = cc.filter(pl.col("e") == -1).select("wallet", "g", yb="y")
    cd = cc.join(cb, on=["wallet", "g"]).select("wallet", "g", "e", diff=pl.col("y") - pl.col("yb"))
    return td, cd


def test_event_study_recovers_effect_and_flat_pretrend():
    t, c = _panel(0.10)
    r = _att(t, c, n_boot=50, seed=0)
    post = r.filter(pl.col("e") == "post").row(0, named=True)
    pre = r.filter(pl.col("e") == "pre").row(0, named=True)
    assert post["att"] == pytest.approx(0.10, abs=0.02) and post["lo"] > 0
    assert abs(pre["att"]) < 0.02 and pre["lo"] < 0 < pre["hi"]


def test_event_study_is_zero_without_effect():
    t, c = _panel(0.0, seed=1)
    post = _att(t, c, n_boot=50, seed=0).filter(pl.col("e") == "post").row(0, named=True)
    assert post["lo"] < 0 < post["hi"]


def test_overfitting_checks_on_pure_noise():
    rng = np.random.default_rng(0)
    m = rng.normal(0, 0.05, (18, 30))                 # 18 windows, 30 unskilled configurations
    assert 0.2 < pbo(m)["pbo"] < 0.8
    sr = m.mean(0) / m.std(0, ddof=1)
    b = int(np.argmax(sr))
    assert deflated_sharpe(m[:, b], sr)["dsr"] < 0.95  # the best of 30 noise series is not significant
    ci = window_ci(m[:, 0], seed=0)
    assert ci["lo"] < 0 < ci["hi"]


def test_pbo_low_when_one_configuration_is_truly_better():
    rng = np.random.default_rng(1)
    m = rng.normal(0, 0.02, (18, 10))
    m[:, 3] += 0.05
    assert pbo(m)["pbo"] < 0.1


def test_crowding_fit_recovers_slope(monkeypatch):
    import sim.crowding as cr

    monkeypatch.setattr(cr, "write_derived", lambda *a, **k: None)
    rng = np.random.default_rng(0)
    n = 600
    ex_f = rng.uniform(0, 3, n)
    own = rng.normal(0.02, 0.05, n)
    df = pl.DataFrame({"ret": -0.02 - 0.01 * ex_f + 0.3 * own + rng.normal(0, 0.01, n), "excess_mean": ex_f,
                       "own_ret": own, "notional": rng.uniform(100, 1000, n), "window_id": rng.integers(0, 10, n)})
    f = cr.fit(df)
    slope = f.filter(pl.col("term") == "excess_followers").row(0, named=True)
    assert slope["coef"] == pytest.approx(-0.01, abs=0.002) and slope["t"] < -3

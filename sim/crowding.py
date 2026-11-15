"""Crowding (model prediction P3): is copying a leader worth less when more wallets copy them?

For every leader in behavior's copy-intensity sample (FDR-selected, top PnL, top volume, and 200
random eligible wallets per window), the copy return at one block and the default size is regressed
on the leader's excess followers per action, controlling for the leader's own next-window return
(so crowding is not confused with the leader simply doing badly). Standard errors are clustered by
window.

Output: data/derived/crowding.parquet (per leader-window) and crowding_fit.parquet.
"""
from __future__ import annotations

import numpy as np
import polars as pl

from common.config import load_config
from common.io import read_derived, scan_table, write_derived
from common.windows import windows_from_config
from sim.baselines import per_wallet
from sim.engine import CopySimulator, add_adv, window_inputs
from sim.signals import copy_signals


def leader_copy_returns(delay: float = 2.0) -> pl.DataFrame:
    cfg = load_config()
    ci = read_derived("copy_intensity")
    markets = scan_table("markets").collect()
    rows = []
    for w in windows_from_config():
        leaders = ci.filter(pl.col("window_id") == w.window_id)
        if leaders.height == 0:
            continue
        sig = add_adv(copy_signals(leaders["wallet"].unique().to_list(), w), w)
        tape, values, end_ms = window_inputs(w, markets)
        led = CopySimulator(delay, cfg.sim.default_size_usdc, cfg.sim.size_mode).run(sig, tape, values, markets, end_ms)
        own = read_derived(f"events_eval_w{w.window_id}").group_by("wallet").agg(
            own_ret=pl.col("pnl").sum() / pl.col("capital").sum())
        pw = (per_wallet(led).filter(pl.col("notional") > 0)
              .join(leaders.select("wallet", "set", "excess_mean", "n_actions"), on="wallet")
              .join(own, on="wallet", how="left")
              .with_columns(window_id=pl.lit(w.window_id)))
        rows.append(pw)
    out = pl.concat(rows, how="diagonal_relaxed")
    write_derived(out, "crowding")
    return out


def fit(df: pl.DataFrame) -> pl.DataFrame:
    """WLS of copy return on excess followers (+ own return), weights = copied notional,
    window-clustered standard errors."""
    d = df.drop_nulls(["ret", "excess_mean", "own_ret"]).filter(pl.col("ret").is_finite() & pl.col("own_ret").is_finite())
    y = d["ret"].to_numpy()
    X = np.column_stack([np.ones(d.height), d["excess_mean"].to_numpy(), d["own_ret"].to_numpy()])
    w = d["notional"].to_numpy()
    XtWX = (X * w[:, None]).T @ X
    beta = np.linalg.solve(XtWX, (X * w[:, None]).T @ y)
    u = (y - X @ beta) * w
    g = d["window_id"].to_numpy()
    meat = sum(np.outer(X[g == k].T @ u[g == k], X[g == k].T @ u[g == k]) for k in np.unique(g))
    bread = np.linalg.inv(XtWX)
    se = np.sqrt(np.diag(bread @ meat @ bread))
    names = ["intercept", "excess_followers", "own_next_return"]
    out = pl.DataFrame({"term": names, "coef": beta, "se": se, "t": beta / se,
                        "n_leaders": d.height, "n_windows": len(np.unique(g))})
    write_derived(out, "crowding_fit")
    return out


if __name__ == "__main__":
    print(fit(leader_copy_returns()))

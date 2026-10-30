"""Baselines. Every strategy is a set of signals run through the same engine, so costs are identical.

Per-wallet copy ledgers are computed once for every eligible wallet; a strategy is then a subset of
wallets, which makes 1,000 random-wallet portfolios cheap.
"""
from __future__ import annotations

import numpy as np
import polars as pl

from sim.portfolio import ledger_to_pnl


def no_trade(window_id: int) -> dict:
    return {"window_id": window_id, "strategy": "no_trade", "pnl": 0.0, "notional": 0.0, "ret": 0.0}


def buy_and_hold(signals: pl.DataFrame) -> pl.DataFrame:
    """Passive baseline: same markets, times and sizes as the copy signals, but always buys the
    event (outcome_seq 1) instead of following the leader's direction. Isolates the value of the
    leader's direction from the value of the markets and timing it picks."""
    return signals.with_columns(d=pl.lit(1, pl.Int8))


def leaderboard_top(scores: pl.DataFrame, k: int) -> list[str]:
    """Top-k non-MM wallets by formation-window PnL: the rule the public PnL leaderboard applies."""
    return scores.filter(~pl.col("is_mm")).sort("pnl", descending=True).head(k)["wallet"].to_list()


def top_volume(scores: pl.DataFrame, k: int) -> list[str]:
    return scores.filter(~pl.col("is_mm")).sort("notional", descending=True).head(k)["wallet"].to_list()


def random_wallets(per_wallet: pl.DataFrame, pool: pl.DataFrame, chosen: list[str], n: int = 1000,
                   seed: int = 0) -> pl.DataFrame:
    """n portfolios of len(chosen) wallets drawn from `pool` (non-MM eligible wallets), matched on
    formation trade-count decile. per_wallet: copy results per wallet (wallet, pnl, notional).

    Returns one row per draw: pnl, notional, ret.
    """
    rng = np.random.default_rng(seed)
    pool = pool.with_columns(dec=(pl.col("n_trades").rank("ordinal") * 10 / (pool.height + 1)).floor())
    # pool (wallet_scores) has its own formation pnl/notional: keep only the copy results
    pw = (pool.select("wallet", "dec")
          .join(per_wallet.select("wallet", "pnl", "notional"), on="wallet", how="left").fill_null(0.0))
    target = pw.filter(pl.col("wallet").is_in(chosen))["dec"].value_counts().sort("dec")  # fixed order
    by_dec = {d: pw.filter((pl.col("dec") == d) & ~pl.col("wallet").is_in(chosen)) for d in target["dec"]}
    pnl = np.zeros(n)
    notional = np.zeros(n)
    for d, cnt in target.iter_rows():
        grp = by_dec[d]
        if grp.height == 0:
            continue
        idx = np.stack([rng.choice(grp.height, size=min(cnt, grp.height), replace=False) for _ in range(n)])
        pnl += grp["pnl"].to_numpy()[idx].sum(axis=1)
        notional += grp["notional"].to_numpy()[idx].sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        ret = np.where(notional > 0, pnl / notional, np.nan)
    return pl.DataFrame({"draw": np.arange(n), "pnl": pnl, "notional": notional, "ret": ret})


def per_wallet(ledger: pl.DataFrame) -> pl.DataFrame:
    return ledger_to_pnl(ledger, ["wallet"])

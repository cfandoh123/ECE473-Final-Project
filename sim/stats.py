"""Inference on copy results. Resampling is by market (condition), since trades in one market are
correlated; Milestone II adds the stationary block bootstrap over windows, deflated Sharpe and PBO."""
from __future__ import annotations

import numpy as np
import polars as pl


def bootstrap_ci(ledger: pl.DataFrame, n_boot: int = 2000, alpha: float = 0.05, seed: int = 0,
                 baseline: pl.DataFrame | None = None) -> dict:
    """CI for return on notional (pnl / notional) of a ledger, resampling markets with replacement.
    With `baseline`, the CI is for the difference in returns (strategy - baseline), resampling the
    union of markets jointly."""
    def by_market(l):
        return l.group_by("condition_id").agg(pl.col("pnl").sum(), pl.col("notional").sum())

    a = by_market(ledger)
    if baseline is not None:
        b = by_market(baseline).rename({"pnl": "pnl_b", "notional": "notional_b"})
        a = a.join(b, on="condition_id", how="full", coalesce=True).fill_null(0.0)
    rng = np.random.default_rng(seed)
    m = a.height
    if m == 0:
        return {"est": None, "lo": None, "hi": None, "n_markets": 0}
    idx = rng.integers(0, m, size=(n_boot, m))
    p, nt = a["pnl"].to_numpy(), a["notional"].to_numpy()

    def stat(ix):
        r = p[ix].sum(-1) / np.maximum(nt[ix].sum(-1), 1e-12)
        if baseline is not None:
            pb, nb = a["pnl_b"].to_numpy(), a["notional_b"].to_numpy()
            r = r - pb[ix].sum(-1) / np.maximum(nb[ix].sum(-1), 1e-12)
        return r

    est = float(stat(np.arange(m)[None, :])[0])
    bs = stat(idx)
    lo, hi = np.nanquantile(bs, [alpha / 2, 1 - alpha / 2])
    return {"est": est, "lo": float(lo), "hi": float(hi), "n_markets": m}

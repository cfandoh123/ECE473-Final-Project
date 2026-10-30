"""Capacity: the largest copied size at which net PnL stays positive (H3)."""
from __future__ import annotations

import numpy as np
import polars as pl


def capacity(results: pl.DataFrame, strategy: str = "fdr_selected", by: str = "delay") -> pl.DataFrame:
    """results: rows of (strategy, delay, size_usdc, ret). Linear interpolation of the zero crossing
    of return in log size; null when return never crosses zero on the grid."""
    out = []
    r = results.filter(pl.col("strategy") == strategy)
    for (k,), g in r.group_by(by):
        g = g.group_by("size_usdc").agg(pl.col("pnl").sum(), pl.col("notional").sum()).sort("size_usdc")
        x = np.log(g["size_usdc"].to_numpy())
        y = (g["pnl"] / g["notional"]).to_numpy()
        cap = None
        for i in range(len(y) - 1):
            if y[i] > 0 >= y[i + 1]:
                cap = float(np.exp(x[i] + (x[i + 1] - x[i]) * y[i] / (y[i] - y[i + 1])))
                break
        out.append({by: k, "capacity_usdc": cap, "ret_at_min_size": float(y[0]) if len(y) else None})
    return pl.DataFrame(out)

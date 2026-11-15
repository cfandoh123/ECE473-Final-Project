"""Inference across windows and across the rules we tried (Milestone II).

Every number here is computed on the per-window net copy return at the default size, one series
per configuration (strategy x delay). Evaluation windows do not overlap, so each series is a short
time series.

* window_ci: mean of a series (or of strategy minus baseline) with a stationary bootstrap CI
  (Politis and Romano 1994), which keeps serial dependence between consecutive windows.
* deflated_sharpe: probability that the best configuration's Sharpe ratio is above what the best of
  N unskilled trials would show (Bailey and Lopez de Prado 2014).
* pbo: probability of backtest overfitting by combinatorially symmetric cross-validation (Bailey,
  Borwein, Lopez de Prado and Zhu 2017): pick the best configuration on half the windows, and count
  how often it ranks below the median on the other half. It measures whether the ranking holds out
  of sample, not whether returns are positive; deflated_sharpe answers that.

Output: data/derived/overfit.parquet (one row per test) and window_means.parquet.
"""
from __future__ import annotations

import itertools

import numpy as np
import polars as pl
from scipy.stats import kurtosis, norm, skew

from common.config import load_config
from common.io import read_derived, write_derived

RULES = ("fdr_selected", "fdr_q20", "fdr_100ev", "top_pnl", "top_volume", "buy_and_hold")
EULER = 0.5772156649


def stationary_bootstrap(x: np.ndarray, n_boot: int = 5000, mean_block: float = 3.0, seed: int = 0) -> np.ndarray:
    """Bootstrap means of x with geometric blocks of mean length mean_block (circular)."""
    rng = np.random.default_rng(seed)
    n = x.size
    out = np.empty(n_boot)
    p = 1.0 / mean_block
    for b in range(n_boot):
        idx = np.empty(n, dtype=int)
        i = rng.integers(n)
        for k in range(n):
            idx[k] = i
            i = rng.integers(n) if rng.random() < p else (i + 1) % n
        out[b] = x[idx].mean()
    return out


def window_ci(x: np.ndarray, seed: int = 0, alpha: float = 0.05) -> dict:
    x = x[np.isfinite(x)]
    if x.size < 3:
        return {"mean": float(np.mean(x)) if x.size else None, "lo": None, "hi": None, "n": int(x.size)}
    bs = stationary_bootstrap(x, seed=seed)
    lo, hi = np.quantile(bs, [alpha / 2, 1 - alpha / 2])
    return {"mean": float(x.mean()), "lo": float(lo), "hi": float(hi), "n": int(x.size),
            "p_le_0": float(np.mean(bs <= 0))}


def deflated_sharpe(best: np.ndarray, all_sr: np.ndarray) -> dict:
    """best: the chosen configuration's per-window returns; all_sr: Sharpe ratios of all N trials."""
    t = best.size
    sr = best.mean() / best.std(ddof=1)
    n = all_sr.size
    v = np.var(all_sr, ddof=1)
    sr0 = np.sqrt(v) * ((1 - EULER) * norm.ppf(1 - 1 / n) + EULER * norm.ppf(1 - 1 / (n * np.e)))
    g3, g4 = skew(best), kurtosis(best, fisher=False)
    z = (sr - sr0) * np.sqrt(t - 1) / np.sqrt(max(1 - g3 * sr + (g4 - 1) / 4 * sr ** 2, 1e-12))
    return {"sharpe": float(sr), "sr0": float(sr0), "dsr": float(norm.cdf(z)), "n_trials": int(n), "t": int(t)}


def pbo(m: np.ndarray, n_groups: int = 8) -> dict:
    """m: T windows x N configurations. Windows are cut into n_groups contiguous groups; every
    half of the groups is used once as the in-sample set."""
    t, n = m.shape
    groups = np.array_split(np.arange(t), n_groups)
    lam = []
    for ins in itertools.combinations(range(n_groups), n_groups // 2):
        i_rows = np.concatenate([groups[g] for g in ins])
        o_rows = np.concatenate([groups[g] for g in range(n_groups) if g not in ins])
        best = np.nanargmax(np.nanmean(m[i_rows], axis=0))
        oos = np.nanmean(m[o_rows], axis=0)
        w = (np.sum(oos < oos[best]) + 0.5 * (np.sum(oos == oos[best]) - 1) + 1) / (n + 1)
        lam.append(np.log(w / (1 - w)))
    lam = np.array(lam)
    return {"pbo": float(np.mean(lam <= 0)), "n_splits": int(lam.size), "median_logit": float(np.median(lam))}


def run() -> pl.DataFrame:
    cfg = load_config()
    size = cfg.sim.default_size_usdc
    r = read_derived("sim_results").filter((pl.col("size_usdc") == size) & pl.col("strategy").is_in(RULES))
    wide = (r.with_columns(cfg_name=pl.col("strategy") + "@" + pl.col("delay").cast(pl.Int64).cast(pl.Utf8))
            .pivot(on="cfg_name", index="window_id", values="ret").sort("window_id"))
    names = [c for c in wide.columns if c != "window_id"]
    m = wide.select(names).to_numpy().astype(float)
    rows, means = [], []

    # mean per configuration and selected-minus-baseline, over windows
    for j, c in enumerate(names):
        means.append({"config": c, **window_ci(m[:, j], seed=cfg.seed)})
    rnd = (read_derived("sim_random").filter(pl.col("size_usdc") == size)
           .select("window_id", "delay", "ret_mean").sort("window_id"))
    for d in cfg.sim.delays_s:
        key = f"fdr_selected@{int(d)}"
        if key not in names:
            continue
        sel = wide.select("window_id", key)
        for base in ("top_pnl", "top_volume", "buy_and_hold"):
            bk = f"{base}@{int(d)}"
            if bk in names:
                diff = (wide[key] - wide[bk]).to_numpy().astype(float)
                rows.append({"test": "selected_minus_baseline", "config": key, "baseline": base,
                             **window_ci(diff, seed=cfg.seed)})
        rd = sel.join(rnd.filter(pl.col("delay") == d), on="window_id")
        diff = (rd[key] - rd["ret_mean"]).to_numpy().astype(float)
        rows.append({"test": "selected_minus_baseline", "config": key, "baseline": "random_wallets",
                     **window_ci(diff, seed=cfg.seed)})

    # deflated Sharpe of the best configuration, and PBO, over all configurations tried
    ok = np.all(np.isfinite(m), axis=0)
    mm, nn = m[:, ok], [n for n, k in zip(names, ok) if k]
    if mm.shape[1] >= 2 and mm.shape[0] >= 4:
        sr = mm.mean(0) / mm.std(0, ddof=1)
        b = int(np.argmax(sr))
        rows.append({"test": "deflated_sharpe", "config": nn[b], **deflated_sharpe(mm[:, b], sr)})
        rows.append({"test": "pbo", "config": "all", **pbo(mm, n_groups=min(8, mm.shape[0] // 2 * 2))})
        # Across delays the ranking is partly mechanical (shorter delays win), so also compare the
        # rules at one fixed delay: is the rule that wins in half the windows still good in the rest?
        d0 = int(min(cfg.sim.delays_s))
        cols = [k for k, n in enumerate(nn) if n.endswith(f"@{d0}") and not n.startswith("buy_and_hold")]
        if len(cols) >= 2:
            rows.append({"test": "pbo", "config": f"rules_at_{d0}s",
                         **pbo(mm[:, cols], n_groups=min(8, mm.shape[0] // 2 * 2))})
    out = pl.DataFrame(rows, infer_schema_length=None)
    write_derived(out, "overfit")
    write_derived(pl.DataFrame(means), "window_means")
    with pl.Config(tbl_rows=60, tbl_cols=14):
        print(out)
    return out


if __name__ == "__main__":
    run()

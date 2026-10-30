"""Two skill nulls, reported side by side (research report, "Two nulls, shrinkage and FDR").

Sign randomisation (after Gomez-Cram et al. 2026): for per-event returns r_e = pnl_e / capital_e the
statistic is S = sum_e r_e; the null flips each event's sign at random (taking the other side of
every trade in an event flips its payoff exactly). It asks whether direction choice added value, but
treats payoffs as symmetric, which skewed favourite/longshot bets are not: a wallet buying 95c
favourites wins 20 straight events 36% of the time by luck, yet passes it.

Fair price (calibration null, an adaptation of Kosowski et al.): redraw each resolved event's
outcome V ~ Bernoulli(p_e) at the wallet's average entry price and recompute r_e = (N_e V - K_e) / C_e,
asking whether the wallet beat the market's own probability. Statistic: S = sum_e r_e.

Under either null S is a sum of independent two-point variables, so its upper tail has an accurate
Lugannani-Rice saddlepoint approximation. That matters twice over: BH across ~40k wallets needs
p-values near 1e-6, far below any Monte-Carlo floor, and a normal tail understates the probability
of lucky streaks on skewed bets. The reported p-value is hybrid: the Monte-Carlo p-value
(1 + #{S_b >= S}) / (B + 1) where it is well resolved (>= MC_RESOLVED), else the saddlepoint. That
keeps exact small-sample behaviour (the saddlepoint has no lattice correction, so it is too small
when many bets share one price) and uses the approximation only in the deep tail where it is
accurate (within ~3% of 2M-draw Monte Carlo at 3.5 sd in tests). Inference is clustered by event.
"""
from __future__ import annotations

import numpy as np
import polars as pl
from scipy.special import expit
from scipy.stats import norm

MC_RESOLVED = 0.01


def two_point_tail(wid: np.ndarray, k: int, lo: np.ndarray, hi: np.ndarray, pi: np.ndarray,
                   obs: np.ndarray, iters: int = 60) -> np.ndarray:
    """P(sum_e X_e >= obs_w) per wallet w, where X_e = hi_e w.p. pi_e, else lo_e (independent).

    Lugannani-Rice saddlepoint on Y = sum a_e B_e (a = hi - lo, B ~ Bernoulli(pi)); exact at the
    upper end of the support (every event at its better value); normal near the mean.
    """
    a = hi - lo
    pi = np.clip(pi, 1e-12, 1 - 1e-12)
    y = obs - np.bincount(wid, weights=lo, minlength=k)
    ymax = np.bincount(wid, weights=np.maximum(a, 0), minlength=k)
    ymin = np.bincount(wid, weights=np.minimum(a, 0), minlength=k)
    mean = np.bincount(wid, weights=a * pi, minlength=k)
    var = np.bincount(wid, weights=a * a * pi * (1 - pi), minlength=k)
    logit = np.log(pi) - np.log1p(-pi)
    # P(Y = ymax): every event lands on its larger value
    log_pmax = np.bincount(wid, weights=np.where(a > 0, np.log(pi), np.where(a < 0, np.log1p(-pi), 0.0)),
                           minlength=k)
    scale = np.maximum(np.bincount(wid, weights=np.abs(a), minlength=k), 1e-12)
    # Newton on K'(t) = y with bisection safeguards; t > 0 for the upper tail
    lo_t, hi_t = np.zeros(k), np.full(k, 60.0) / np.maximum(np.sqrt(var), 1e-12)
    t = np.clip((y - mean) / np.maximum(var, 1e-300), 0, hi_t)
    target = np.clip(y, ymin + 1e-12 * scale, ymax - 1e-12 * scale)
    for _ in range(iters):
        q = expit(logit + t[wid] * a)
        k1 = np.bincount(wid, weights=a * q, minlength=k)
        k2 = np.bincount(wid, weights=a * a * q * (1 - q), minlength=k)
        f = k1 - target
        lo_t = np.where(f < 0, t, lo_t)
        hi_t = np.where(f > 0, t, hi_t)
        step = t - f / np.maximum(k2, 1e-300)
        bad = (step <= lo_t) | (step >= hi_t) | ~np.isfinite(step)
        t = np.where(bad, 0.5 * (lo_t + hi_t), step)
    q = expit(logit + t[wid] * a)
    k2 = np.bincount(wid, weights=a * a * q * (1 - q), minlength=k)
    kt = np.bincount(wid, weights=np.logaddexp(np.log1p(-pi), np.log(pi) + t[wid] * a), minlength=k)
    with np.errstate(invalid="ignore", divide="ignore"):
        w = np.sqrt(np.maximum(2 * (t * target - kt), 0.0))
        u = t * np.sqrt(k2)
        lr = norm.sf(w) + norm.pdf(w) * (1 / u - 1 / w)
        z = np.where(var > 0, (y - mean) / np.sqrt(var), 0.0)
    p = np.where((w > 1e-3) & (u > 1e-8) & np.isfinite(lr), lr, norm.sf(z))
    p = np.where(y <= mean, np.maximum(p, norm.sf(z)), p)          # lower half: normal is fine
    p = np.where(y >= ymax - 1e-9 * scale, np.exp(log_pmax), p)   # at the support's top: exact
    return np.clip(np.maximum(p, np.exp(log_pmax) * (y <= ymax + 1e-9 * scale)), 0.0, 1.0)


def _sorted(events: pl.DataFrame) -> pl.DataFrame:
    keys = [c for c in ("wallet", "condition_id") if c in events.columns]
    return events.sort(keys)          # deterministic order, so MC draws are reproducible


def skill_pvalue(events: pl.DataFrame, n_draws: int = 1000, seed: int = 0,
                 ret_col: str = "r") -> pl.DataFrame:
    """Sign-randomisation null. events: (wallet, event) rows with `ret_col`.
    Returns wallet, t_stat (sum r / sqrt(sum r^2)), p_value (saddlepoint), p_mc."""
    ev = _sorted(events).select("wallet", pl.col(ret_col).fill_nan(0.0).fill_null(0.0).alias("r"))
    wallets, wid = np.unique(ev["wallet"].to_numpy(), return_inverse=True)
    r = ev["r"].to_numpy().astype(np.float64)
    k = len(wallets)
    obs = np.bincount(wid, weights=r, minlength=k)
    ss = np.sqrt(np.bincount(wid, weights=r * r, minlength=k))
    rng = np.random.default_rng(seed)
    ge = np.zeros(k)
    tol = 1e-9 * np.maximum(1.0, np.abs(obs))
    for _ in range(n_draws):
        s = rng.integers(0, 2, size=r.size, dtype=np.int8) * 2 - 1
        ge += np.bincount(wid, weights=s * r, minlength=k) >= obs - tol
    with np.errstate(invalid="ignore", divide="ignore"):
        t = np.where(ss > 0, obs / ss, 0.0)
    p_mc = (1 + ge) / (n_draws + 1)
    p_sp = two_point_tail(wid, k, -np.abs(r), np.abs(r), np.full(r.size, 0.5), obs - tol)
    return pl.DataFrame({"wallet": wallets, "t_stat": t, "p_value": np.where(p_mc >= MC_RESOLVED, p_mc, p_sp),
                         "p_mc": p_mc})


def fair_price_pvalue(events: pl.DataFrame, n_draws: int = 1000, seed: int = 0) -> pl.DataFrame:
    """Fair-price null. events: (wallet, event) rows with net_shares, dsp, capital, avg_price,
    resolved, r. Only events resolved inside the window enter (marked events have no outcome)."""
    ev = _sorted(events.filter(pl.col("resolved") & (pl.col("capital") > 0)))
    wallets, wid = np.unique(ev["wallet"].to_numpy(), return_inverse=True)
    k = len(wallets)
    n, kk, c = (ev[x].to_numpy().astype(np.float64) for x in ("net_shares", "dsp", "capital"))
    p = np.clip(ev["avg_price"].to_numpy().astype(np.float64), 0.0, 1.0)
    obs = np.bincount(wid, weights=ev["r"].to_numpy(), minlength=k)
    rng = np.random.default_rng(seed)
    ge = np.zeros(k)
    tol = 1e-9 * np.maximum(1.0, np.abs(obs))
    for _ in range(n_draws):
        v = (rng.random(p.size) < p).astype(np.float64)
        ge += np.bincount(wid, weights=(n * v - kk) / c, minlength=k) >= obs - tol
    hi, lo = (n - kk) / c, -kk / c                     # r_e if the event happens / does not
    mu = np.bincount(wid, weights=lo + (hi - lo) * p, minlength=k)
    var = np.bincount(wid, weights=(hi - lo) ** 2 * p * (1 - p), minlength=k)
    with np.errstate(invalid="ignore", divide="ignore"):
        z = np.where(var > 0, (obs - mu) / np.sqrt(var), 0.0)
    p_mc = (1 + ge) / (n_draws + 1)
    p_sp = two_point_tail(wid, k, lo, hi, p, obs - tol)
    return pl.DataFrame({"wallet": wallets, "fair_stat": obs, "fair_z": z,
                         "p_fair": np.where(p_mc >= MC_RESOLVED, p_mc, p_sp), "p_fair_mc": p_mc})


def event_returns(events: pl.DataFrame) -> pl.DataFrame:
    return events.with_columns(r=pl.when(pl.col("capital") > 0).then(pl.col("pnl") / pl.col("capital"))
                               .otherwise(0.0))

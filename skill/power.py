"""Power of the selection rule: how often a wallet with true edge e cents/share is FDR-selected.

Synthetic wallets copy the event structure (direction, size, price) of real eligible wallets, but
their outcomes are redrawn as Y ~ Bernoulli(p + d * e), i.e. a true edge of e per share. They are
pooled with the real p-values so the BH threshold is the one the real selection faces.
"""
from __future__ import annotations

import numpy as np
import polars as pl

from common.config import load_config
from common.io import read_derived, write_derived
from skill.fdr import benjamini_hochberg
from skill.tests import fair_price_pvalue, skill_pvalue


def synthetic_events(events: pl.DataFrame, edge: float, rng: np.random.Generator, n_wallets: int) -> pl.DataFrame:
    ev = events.filter(pl.col("net_shares").abs() > 0).with_columns(
        d=pl.col("net_shares").sign(), s=pl.col("net_shares").abs())
    # entry price on the net side, recovered from capital: buys cost p, sells cost 1 - p per share
    ev = ev.with_columns(p=(pl.when(pl.col("d") > 0).then(pl.col("capital") / pl.col("shares"))
                            .otherwise(1 - pl.col("capital") / pl.col("shares"))).clip(0.01, 0.99))
    wallets = ev["wallet"].unique().to_numpy()
    pick = rng.choice(wallets, size=min(n_wallets, wallets.size), replace=False)
    ev = ev.filter(pl.col("wallet").is_in(pick))
    p, d, s = ev["p"].to_numpy(), ev["d"].to_numpy(), ev["s"].to_numpy()
    y = rng.random(p.size) < np.clip(p + d * edge, 0.0, 1.0)
    pnl = d * s * (y - p)
    cap = np.where(d > 0, s * p, s * (1 - p))
    # columns the fair-price test needs: pnl = net_shares * V - dsp, entry price p, all resolved
    return pl.DataFrame({"wallet": "syn_" + ev["wallet"], "r": pnl / cap, "capital": cap,
                         "net_shares": d * s, "dsp": d * s * p, "avg_price": p, "resolved": True})


def selection_pvalues(events: pl.DataFrame, cfg) -> pl.DataFrame:
    """The same p-value the selection uses (config skill.null_model), for synthetic wallets."""
    ps = skill_pvalue(events, cfg.skill.n_draws, seed=cfg.seed + 7).select("wallet", pl.col("p_value").alias("p_sign"))
    pf = fair_price_pvalue(events, cfg.skill.n_draws, seed=cfg.seed + 8).select("wallet", "p_fair")
    p = ps.join(pf, on="wallet", how="left").with_columns(pl.col("p_fair").fill_null(1.0))
    col = {"sign": pl.col("p_sign"), "fair": pl.col("p_fair"),
           "both": pl.max_horizontal("p_sign", "p_fair")}[cfg.skill.null_model]
    return p.with_columns(p_value=col)


def power_curve(window_id: int, edges_cents=None, n_syn: int = 500) -> pl.DataFrame:
    cfg = load_config()
    edges_cents = edges_cents or cfg.skill.power_edges_cents
    scores = read_derived("wallet_scores").filter((pl.col("window_id") == window_id) & ~pl.col("is_mm"))
    events = read_derived(f"events_form_w{window_id}").join(scores.select("wallet"), on="wallet", how="semi")
    rng = np.random.default_rng(cfg.seed)
    rows = []
    for e in edges_cents:
        syn = synthetic_events(events, e / 100, rng, n_syn)
        pv = selection_pvalues(syn, cfg)
        nev = syn.group_by("wallet").agg(n_events=pl.len())
        pv = pv.join(nev, on="wallet")
        allp = np.concatenate([scores["p_value"].to_numpy(), pv["p_value"].to_numpy()])
        _, sel = benjamini_hochberg(allp, cfg.skill.fdr_q, cfg.skill.fdr_method)
        pv = pv.with_columns(selected=pl.Series(sel[scores.height:]))
        for lo, hi in ((10, 25), (25, 50), (50, 100), (100, 10**9)):
            g = pv.filter(pl.col("n_events").is_between(lo, hi, closed="left"))
            rows.append({"window_id": window_id, "edge_cents": e, "events_bucket": f"{lo}-{hi if hi < 10**9 else 'inf'}",
                         "n": g.height, "power": g["selected"].mean() if g.height else None})
        rows.append({"window_id": window_id, "edge_cents": e, "events_bucket": "all", "n": pv.height,
                     "power": pv["selected"].mean()})
    out = pl.DataFrame(rows)
    write_derived(out, f"power_w{window_id}")
    return out


if __name__ == "__main__":
    import sys

    with pl.Config(tbl_rows=40):
        print(power_curve(int(sys.argv[1]) if len(sys.argv) > 1 else 0))

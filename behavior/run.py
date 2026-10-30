"""Milestone I behaviour pipeline.

1. Detector validation on the sample week: recall/purity by gap, chosen gap.
2. Parent orders and wallet-week splitting metrics for the full period (needs only fills).
3. Copying intensity for each window's leader sets (FDR-selected, top PnL, top volume) in their
   evaluation windows, versus a random sample of eligible wallets.
"""
from __future__ import annotations

import polars as pl

from behavior.copy_intensity import followers, leader_intensity
from behavior.parents import detect_parents
from behavior.split_metrics import market_clip_sizes, split_metrics
from behavior.synthetic import choose_gap, detector_recall
from common.config import load_config
from common.io import read_derived, scan_table, write_derived
from common.windows import windows_from_config
from sim.baselines import leaderboard_top, top_volume
from sim.signals import copy_signals
from skill.wallet_returns import legs, window_fills


def validate_detector() -> float:
    cfg = load_config()
    lg = legs(scan_table("fills", cfg.sample.start, cfg.sample.end)).collect()
    tab = detector_recall(lg, seed=cfg.seed)
    write_derived(tab, "detector_recall")
    g = choose_gap(tab)
    print(tab)
    print(f"chosen gap: {g} s (config gap_s = {cfg.behavior.gap_s})")
    return g if g is not None else cfg.behavior.gap_s


def splitting(gap_s: float) -> pl.DataFrame:
    """Week by week to bound memory; a parent can only be cut at a week boundary if it spans
    midnight Monday UTC with gaps <= gap_s, which is negligible at gap_s = 60."""
    import datetime as dt

    cfg = load_config()
    start, end = cfg.date(cfg.period.start), cfg.date(cfg.period.end)
    pars, chs, offset = [], [], 0
    d = start
    while d <= end:
        e = min(d + dt.timedelta(days=6), end)
        par, ch = detect_parents(scan_table("fills", d, e), gap_s)
        pars.append(par.with_columns(pl.col("parent_id") + offset))
        chs.append(ch.with_columns(pl.col("parent_id") + offset))
        offset += int(par["parent_id"].max() or 0) + 1
        d = e + dt.timedelta(days=1)
    par, ch = pl.concat(pars), pl.concat(chs)
    write_derived(par, "parents")
    met = split_metrics(par, ch, market_clip_sizes(ch))
    write_derived(met, "split_metrics")
    print(f"{par.height:,} parents; {(par['child_count'] > 1).mean():.1%} split; "
          f"{met.height:,} wallet-weeks")
    return met


def intensity() -> pl.DataFrame:
    cfg = load_config()
    scores = read_derived("wallet_scores")
    rows = []
    for w in windows_from_config():
        sc = scores.filter(pl.col("window_id") == w.window_id)
        pool = sc.filter(~pl.col("is_mm"))
        sets = {"fdr_selected": pool.filter(pl.col("selected"))["wallet"].to_list(),
                "top_pnl": leaderboard_top(sc, cfg.sim.top_n),
                "top_volume": top_volume(sc, cfg.sim.top_n),
                "random_eligible": pool.sample(min(200, pool.height), seed=cfg.seed)["wallet"].to_list()}
        fills = window_fills(w, "eval")
        for name, ws in sets.items():
            if not ws:
                continue
            sig = copy_signals(ws, w, fills)
            per = followers(fills, sig, cfg.behavior.follow_window_s)
            li = leader_intensity(per).with_columns(window_id=pl.lit(w.window_id), set=pl.lit(name))
            rows.append(li)
    out = pl.concat(rows)
    write_derived(out, "copy_intensity")
    print(out.group_by("set").agg(pl.len(), pl.col("excess_mean").mean(), pl.col("post_mean").mean(),
                                  pl.col("pre_mean").mean(), pl.col("share_followed").mean()))
    return out


if __name__ == "__main__":
    g = validate_detector()
    splitting(g)
    intensity()

"""Behaviour pipeline (the leaderboard rebuild and event study run after it, see the Makefile).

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
    """ISO week by ISO week (Monday to Sunday) to bound memory, so a wallet-week is never split
    across chunks. A parent is cut at a week boundary only if it spans midnight Monday UTC with
    gaps <= gap_s, which is negligible at gap_s = 60. A market's median child size (the rel_clip
    reference) is taken within the week; most markets in scope trade within one week. Parents are
    written per week under data/derived/parents/."""
    import datetime as dt

    cfg = load_config()
    start, end = cfg.date(cfg.period.start), cfg.date(cfg.period.end)
    (cfg.data_dir / "derived" / "parents").mkdir(parents=True, exist_ok=True)
    mets, n_par, n_split, offset = [], 0, 0, 0
    d = start
    while d <= end:
        e = min(d + dt.timedelta(days=6 - d.weekday()), end)
        par, ch = detect_parents(scan_table("fills", d, e), gap_s)
        par = par.with_columns(pl.col("parent_id") + offset)
        write_derived(par, f"parents/{d}")
        mets.append(split_metrics(par, ch, market_clip_sizes(ch)))
        n_par += par.height
        n_split += int((par["child_count"] > 1).sum())
        offset += int(par["parent_id"].max() or 0) + 1
        d = e + dt.timedelta(days=1)
    met = pl.concat(mets)
    write_derived(met, "split_metrics")
    print(f"{n_par:,} parents; {n_split / max(n_par, 1):.1%} split; {met.height:,} wallet-weeks")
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

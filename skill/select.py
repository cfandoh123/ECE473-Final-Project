"""Score every eligible wallet in each formation window and select leaders by FDR.

Eligible: >= min_resolved_trades fills in markets resolved inside the window and >= min_events
events. Market makers (mostly maker-side and two-sided in most events) are flagged and excluded
from selection: their edge is the spread, which a taker copier cannot earn. Only formation-window
data is read, so scores cannot see the evaluation window.
"""
from __future__ import annotations

import numpy as np
import polars as pl

from common.config import load_config
from common.io import read_derived, scan_table, write_derived
from common.windows import Window, windows_from_config
from skill.fdr import benjamini_hochberg
from skill.tests import event_returns, fair_price_pvalue, skill_pvalue
from skill.wallet_returns import wallet_events, wallet_stats


def score_window(w: Window, markets: pl.DataFrame | None = None, fills: pl.LazyFrame | None = None,
                 events: pl.DataFrame | None = None) -> pl.DataFrame:
    cfg = load_config()
    s = cfg.skill
    ev = events if events is not None else wallet_events(w, "form", markets, fills)
    st = wallet_stats(ev).with_columns(
        is_mm=(pl.col("maker_share") >= s.mm_maker_share) & (pl.col("two_sided_share") >= s.mm_two_sided_share))
    elig = st.filter((pl.col("n_resolved") >= s.min_resolved_trades) & (pl.col("n_events") >= s.min_events))
    if elig.height < s.get("min_tested", 1):   # too few wallets to test (thin early periods): skip
        return None
    ev_e = event_returns(ev.join(elig.select("wallet"), on="wallet", how="semi"))
    ps = skill_pvalue(ev_e, s.n_draws, seed=cfg.seed + w.window_id).rename({"p_value": "p_sign", "p_mc": "p_sign_mc"})
    pf = fair_price_pvalue(ev_e, s.n_draws, seed=cfg.seed + 1000 + w.window_id)
    out = (elig.join(ps, on="wallet", how="left").join(pf, on="wallet", how="left")
           .with_columns(pl.col("p_fair").fill_null(1.0), pl.col("p_fair_mc").fill_null(1.0)))
    # Intersection-union: "skilled" must beat both nulls, so the larger p-value is a valid test.
    p = {"sign": pl.col("p_sign"), "fair": pl.col("p_fair"),
         "both": pl.max_horizontal("p_sign", "p_fair")}[s.null_model]
    out = out.with_columns(p_value=p)
    # FDR over the wallets a copier could follow (non-MM); MMs keep their p-values for reference.
    test = out.filter(~pl.col("is_mm"))
    qv, sel = benjamini_hochberg(test["p_value"].to_numpy(), s.fdr_q, s.fdr_method)
    _, sel_loose = benjamini_hochberg(test["p_value"].to_numpy(), s.robust_q, s.fdr_method)
    test = test.with_columns(q_value=pl.Series(qv), selected=pl.Series(sel) & (pl.col("mean_ret") > 0),
                             selected_q20=pl.Series(sel_loose) & (pl.col("mean_ret") > 0))
    # Robustness: the same test over a smaller family, wallets with >= robust_min_events events.
    big = test["n_events"].to_numpy() >= s.robust_min_events
    sel_big = np.zeros(test.height, dtype=bool)
    if big.any():
        sel_big[big] = benjamini_hochberg(test["p_value"].to_numpy()[big], s.fdr_q, s.fdr_method)[1]
    test = test.with_columns(selected_100ev=pl.Series(sel_big) & (pl.col("mean_ret") > 0))
    mm = out.filter(pl.col("is_mm")).with_columns(q_value=pl.lit(None, pl.Float64), selected=pl.lit(False),
                                                  selected_q20=pl.lit(False), selected_100ev=pl.lit(False))
    res = pl.concat([test, mm]).with_columns(window_id=pl.lit(w.window_id, pl.Int32))
    return res.select("window_id", "wallet", "n_trades", "n_resolved", "n_events", "notional", "pnl",
                      "mean_ret", "edge_per_share", "maker_share", "is_mm", "t_stat", "p_sign", "p_fair", "p_sign_mc", "p_fair_mc",
                      "p_value", "q_value", "selected", "selected_q20", "selected_100ev")


def run(windows: list[Window] | None = None) -> pl.DataFrame:
    windows = windows or windows_from_config()
    markets = scan_table("markets").collect()
    parts = []
    for w in windows:
        ev = wallet_events(w, "form", markets)
        write_derived(ev, f"events_form_w{w.window_id}")
        sc = score_window(w, markets, events=ev)
        if sc is None:
            print(f"window {w.window_id} ({w.form_start}..{w.form_end}): skipped, fewer than "
                  f"{load_config().skill.get('min_tested', 1)} eligible wallets")
            continue
        n_sel = sc["selected"].sum()
        print(f"window {w.window_id} ({w.form_start}..{w.form_end}): {sc.height:,} eligible, "
              f"{sc['is_mm'].sum():,} MM, {n_sel} selected "
              f"(q=0.2: {sc['selected_q20'].sum()}, 100+ events: {sc['selected_100ev'].sum()})")
        parts.append(sc)
    scores = pl.concat(parts)
    write_derived(scores, "wallet_scores")
    return scores


if __name__ == "__main__":
    run()

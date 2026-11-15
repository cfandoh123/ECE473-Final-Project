"""Does formation-window skill predict evaluation-window returns? (H1)

For each window: Spearman rank correlation between formation statistics and next-window returns
for wallets active in both, a decile transition matrix, and the next-window return of each selection
rule: FDR-selected (plus the two robustness rules, q = 0.2 and 100+ events), top-N formation PnL (what the public PnL leaderboard ranks on), top-N volume,
and all eligible non-MM wallets.
"""
from __future__ import annotations

import numpy as np
import polars as pl
from scipy.stats import spearmanr

from common.config import load_config
from common.io import read_derived, scan_table, write_derived
from common.windows import windows_from_config
from skill.wallet_returns import wallet_events, wallet_stats


def eval_stats(w, markets) -> pl.DataFrame:
    ev = wallet_events(w, "eval", markets)
    write_derived(ev, f"events_eval_w{w.window_id}")
    return wallet_stats(ev)


def rule_sets(scores: pl.DataFrame, top_n: int) -> dict[str, pl.Series]:
    cand = scores.filter(~pl.col("is_mm"))
    return {
        "fdr_selected": cand.filter(pl.col("selected"))["wallet"],
        "fdr_q20": cand.filter(pl.col("selected_q20"))["wallet"],
        "fdr_100ev": cand.filter(pl.col("selected_100ev"))["wallet"],
        "top_pnl": cand.sort("pnl", descending=True).head(top_n)["wallet"],
        "top_volume": cand.sort("notional", descending=True).head(top_n)["wallet"],
        "all_eligible": cand["wallet"],
    }


def persistence_table(scores: pl.DataFrame | None = None) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    cfg = load_config()
    scores = scores if scores is not None else read_derived("wallet_scores")
    markets = scan_table("markets").collect()
    corr_rows, rule_rows, trans = [], [], []
    for w in windows_from_config():
        sc = scores.filter(pl.col("window_id") == w.window_id)
        if sc.height == 0:
            continue
        nxt = eval_stats(w, markets)
        both = sc.filter(~pl.col("is_mm")).join(
            nxt.select("wallet", pl.col("mean_ret").alias("ret_next"), pl.col("pnl").alias("pnl_next"),
                       pl.col("n_events").alias("events_next")), on="wallet", how="inner")
        both = both.filter(pl.col("events_next") >= 3)
        row = {"window_id": w.window_id, "n_wallets": both.height}
        for x in ("t_stat", "mean_ret", "pnl"):
            rho = spearmanr(both[x], both["ret_next"]).statistic if both.height > 10 else np.nan
            row[f"rho_{x}"] = float(rho)
        corr_rows.append(row)
        if both.height >= 100:
            dec = both.with_columns(
                d0=(pl.col("mean_ret").rank("ordinal") * 10 / (both.height + 1)).floor().cast(pl.Int8),
                d1=(pl.col("ret_next").rank("ordinal") * 10 / (both.height + 1)).floor().cast(pl.Int8))
            trans.append(dec.group_by("d0", "d1").len().with_columns(window_id=pl.lit(w.window_id)))
        for rule, ws in rule_sets(sc, cfg.sim.top_n).items():
            g = nxt.filter(pl.col("wallet").is_in(ws.implode()))
            rule_rows.append({
                "window_id": w.window_id, "rule": rule, "n_leaders": ws.len(), "n_active_next": g.height,
                "pnl_next": g["pnl"].sum(), "capital_next": g["capital"].sum(),
                "ret_next": g["pnl"].sum() / g["capital"].sum() if g.height else None,
                "share_positive": (g["pnl"] > 0).mean() if g.height else None,
            })
    corr = pl.DataFrame(corr_rows)
    rules = pl.DataFrame(rule_rows)
    tr = pl.concat(trans) if trans else pl.DataFrame()
    if tr.height:
        tr = (tr.group_by("d0", "d1").agg(pl.col("len").sum())
              .with_columns(share=pl.col("len") / pl.col("len").sum().over("d0")).sort("d0", "d1"))
    for name, df in (("persistence_corr", corr), ("persistence_rules", rules), ("persistence_deciles", tr)):
        write_derived(df, name)
    return corr, rules, tr


if __name__ == "__main__":
    c, r, t = persistence_table()
    with pl.Config(tbl_rows=60, tbl_cols=12):
        print(c)
        print(r)

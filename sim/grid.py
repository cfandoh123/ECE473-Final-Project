"""Run every strategy over windows x delays x sizes.

Per window: copy signals of every eligible wallet are built once, run through the engine for each
(delay, size), and every strategy is read off the per-wallet ledger. Outputs:
data/derived/sim_results.parquet (strategy-level), sim_random.parquet (random-draw summary) and
sim_diffs.parquet (FDR-selected minus each baseline, with market-bootstrap CIs, per window).
"""
from __future__ import annotations

import argparse

import numpy as np
import polars as pl

from common.config import load_config
from common.io import read_derived, scan_table, write_derived
from common.windows import windows_from_config
from sim.baselines import buy_and_hold, leaderboard_top, per_wallet, random_wallets, top_volume
from sim.engine import CopySimulator, add_adv, window_inputs
from sim.portfolio import ledger_to_pnl
from sim.signals import copy_signals
from sim.stats import bootstrap_ci


def _row(window_id, delay, size, strategy, perf: pl.DataFrame, extra=None) -> dict:
    r = perf.row(0, named=True)
    return {"window_id": window_id, "delay": delay, "size_usdc": size, "strategy": strategy,
            **{k: r[k] for k in ("n_signals", "n_filled", "notional", "gross", "fee", "pnl", "ret", "fill_rate")},
            **(extra or {})}


def run_grid(delays=None, sizes=None, windows=None, n_random=None) -> tuple[pl.DataFrame, pl.DataFrame]:
    cfg = load_config()
    delays = delays or cfg.sim.delays_s
    sizes = sizes or [cfg.sim.default_size_usdc]
    n_random = n_random or cfg.sim.n_random
    scores = read_derived("wallet_scores")
    markets = scan_table("markets").collect()
    rows, rand_rows, diff_rows = [], [], []
    for w in windows or windows_from_config():
        sc = scores.filter(pl.col("window_id") == w.window_id)
        pool = sc.filter(~pl.col("is_mm"))
        if pool.height == 0:
            continue
        sets = {"fdr_selected": pool.filter(pl.col("selected"))["wallet"].to_list(),
                "fdr_q20": pool.filter(pl.col("selected_q20"))["wallet"].to_list(),
                "fdr_100ev": pool.filter(pl.col("selected_100ev"))["wallet"].to_list(),
                "top_pnl": leaderboard_top(sc, cfg.sim.top_n),
                "top_volume": top_volume(sc, cfg.sim.top_n)}
        sig = add_adv(copy_signals(pool["wallet"].to_list(), w), w)
        tape, values, end_ms = window_inputs(w, markets)
        sel_sig = sig.filter(pl.col("wallet").is_in(sets["fdr_selected"]))
        for delay in delays:
            for size in sizes:
                eng = CopySimulator(delay, size, cfg.sim.size_mode)
                led = eng.run(sig, tape, values, markets, end_ms)
                pw = per_wallet(led)
                subs = {}
                for name, ws in sets.items():
                    sub = led.filter(pl.col("wallet").is_in(ws))
                    subs[name] = sub
                    if not sub.height:
                        continue
                    ci = bootstrap_ci(sub, n_boot=500, seed=cfg.seed)
                    rows.append(_row(w.window_id, delay, size, name, ledger_to_pnl(sub),
                                     {"n_leaders": len(ws), "ci_lo": ci.get("lo"), "ci_hi": ci.get("hi")}))
                sel = subs["fdr_selected"]
                for flag, name in ((True, "fdr_selected_maker"), (False, "fdr_selected_taker")):
                    part = sel.filter(pl.col("leader_maker") == flag)
                    if part.height:
                        rows.append(_row(w.window_id, delay, size, name, ledger_to_pnl(part),
                                         {"n_leaders": part["wallet"].n_unique()}))
                passive = eng.run(buy_and_hold(sel_sig), tape, values, markets, end_ms)
                if passive.height:
                    rows.append(_row(w.window_id, delay, size, "buy_and_hold", ledger_to_pnl(passive),
                                     {"n_leaders": len(sets["fdr_selected"])}))
                if sel.height:
                    for base, bl in (("top_pnl", subs["top_pnl"]), ("top_volume", subs["top_volume"]),
                                     ("buy_and_hold", passive)):
                        dci = bootstrap_ci(sel, n_boot=500, seed=cfg.seed, baseline=bl)
                        diff_rows.append({"window_id": w.window_id, "delay": delay, "size_usdc": size,
                                          "baseline": base, "diff": dci["est"], "lo": dci["lo"], "hi": dci["hi"]})
                rows.append({"window_id": w.window_id, "delay": delay, "size_usdc": size, "strategy": "no_trade",
                             "n_signals": 0, "n_filled": 0, "notional": 0.0, "gross": 0.0, "fee": 0.0,
                             "pnl": 0.0, "ret": 0.0, "fill_rate": None, "n_leaders": 0})
                if sets["fdr_selected"]:
                    rd = random_wallets(pw, pool, sets["fdr_selected"], n_random, seed=cfg.seed + w.window_id)
                    sel_not = float(sel["notional"].sum())
                    sel_ret = float(sel["pnl"].sum()) / sel_not if sel_not > 0 else None
                    rv = rd["ret"].drop_nans().to_numpy()
                    rand_rows.append({"window_id": w.window_id, "delay": delay, "size_usdc": size,
                                      "n_draws": rv.size, "ret_mean": float(np.mean(rv)) if rv.size else None,
                                      "ret_p05": float(np.quantile(rv, 0.05)) if rv.size else None,
                                      "ret_p95": float(np.quantile(rv, 0.95)) if rv.size else None,
                                      "pnl_mean": float(rd["pnl"].mean()),
                                      "notional_mean": float(rd["notional"].mean()),
                                      "selected_ret": sel_ret,
                                      "selected_pctile": float(np.mean(rv < sel_ret)) if rv.size and sel_ret is not None else None})
                    rows.append({"window_id": w.window_id, "delay": delay, "size_usdc": size,
                                 "strategy": "random_wallets", "n_signals": None, "n_filled": None,
                                 "notional": float(rd["notional"].mean()), "gross": None, "fee": None,
                                 "pnl": float(rd["pnl"].mean()), "ret": float(np.nanmean(rd["ret"].to_numpy())),
                                 "fill_rate": None, "n_leaders": len(sets["fdr_selected"])})
        print(f"window {w.window_id}: {sig.height:,} signals from {pool.height:,} wallets")
    res = pl.DataFrame(rows, infer_schema_length=None)
    rnd = pl.DataFrame(rand_rows, infer_schema_length=None)
    write_derived(res, "sim_results")
    write_derived(rnd, "sim_random")
    write_derived(pl.DataFrame(diff_rows, infer_schema_length=None), "sim_diffs")
    return res, rnd


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--delays", type=float, nargs="*")
    ap.add_argument("--sizes", type=float, nargs="*")
    a = ap.parse_args()
    r, _ = run_grid(a.delays, a.sizes)
    with pl.Config(tbl_rows=100, tbl_cols=14):
        print(r.group_by("strategy", "delay").agg(pl.col("pnl").sum(), pl.col("notional").sum())
              .with_columns(ret=pl.col("pnl") / pl.col("notional")).sort("strategy", "delay"))

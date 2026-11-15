"""Event study (H4): does a wallet split its orders more after it first appears on the leaderboard?

Treatment: the week of a wallet's first appearance in the top 20 of the rebuilt sports board
(behavior.leaderboard_rebuild; the crypto rebuild does not match the site, see its docstring). The
"any_board" spec uses either board. Wallets first listed in the board's first 4 weeks are dropped,
since they may have been listed before our data starts. Treated wallets need >= 3 active weeks in
the 6 before listing and >= 2 in the 9 from listing on.

Comparison group: never-listed "near misses", wallets that reached the rebuilt top 100 but never the
top 20. They are similarly profitable but not visible, the plan's "matched skilled wallets".

Estimator (Callaway and Sant'Anna 2021, never-treated controls, base week g - 1):
    ATT(g, e) = mean_treated_g[Y(g + e) - Y(g - 1)] - mean_controls[Y(g + e) - Y(g - 1)]
averaged over cohorts g by the number of treated wallets observed at (g, e). Event time e runs from
-6 to +8 weeks; e < -1 are pre-trend checks. Inference: wallet bootstrap (treated and controls
resampled separately).

Placebos: (1) controls given fake listing weeks drawn from the treated cohorts' distribution,
estimated against the other controls; (2) the Apr 28 venue cutover as a fake listing week for half
of the controls. Both should be zero. Heterogeneity: treated wallets split at the median of excess
followers per action in their first 4 listed weeks (behavior.copy_intensity).

Outcomes are per wallet-week from behavior.split_metrics.
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl

from behavior.copy_intensity import followers
from common.config import load_config
from common.io import read_derived, scan_table, write_derived
from skill.wallet_returns import legs

OUTCOMES = {  # name -> transform applied before differencing
    "share_split": lambda c: c,
    "children_per_parent": lambda c: c.log(),
    "share_subthreshold": lambda c: c,
    "duration_s": lambda c: c.log1p(),
    "rel_clip": lambda c: c.log(),
    "n_parents": lambda c: c.log(),
}
E_MIN, E_MAX = -6, 8
TOP_N = 20
CONTROL_N = 100
BURN_IN_DAYS = 28
MAX_CONTROLS = 4000


def _week(col: str) -> pl.Expr:
    return pl.col(col).cast(pl.Datetime("ms")).dt.truncate("1w")


def groups(board: str = "sports", top_n: int = TOP_N) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Treated wallets with their listing week g, and never-listed near-miss controls. Controls are
    never in the top N of any board, but in the top CONTROL_N of `board`."""
    fl = read_derived("first_listing")
    board_start = read_derived("leaderboard_rebuilt")["date"].min()
    on = fl.filter((pl.col("board") == board) & (pl.col("top_n") == top_n))
    treated = (on.filter(pl.col("first_date") >= board_start + dt.timedelta(days=BURN_IN_DAYS))
               .select("wallet", g=_week("first_date")))
    listed = fl.filter((pl.col("board") == "any") & (pl.col("top_n") == top_n))["wallet"]
    controls = (fl.filter((pl.col("board") == board) & (pl.col("top_n") == CONTROL_N)
                          & ~pl.col("wallet").is_in(listed.implode())).select("wallet"))
    return treated, controls


def panel() -> pl.DataFrame:
    m = read_derived("split_metrics").with_columns(week=_week("week"))
    return m.select("wallet", "week", *[f(pl.col(k)).alias(k) for k, f in OUTCOMES.items()])


def _cells(treated: pl.DataFrame, controls: pl.DataFrame, pan: pl.DataFrame, y: str):
    """Long arrays of differences: treated rows (wallet, g, e, diff) and control rows (wallet, g, e, diff)
    for every treated cohort g."""
    p = pan.select("wallet", "week", y).filter(pl.col(y).is_finite())
    t = treated.join(p, on="wallet").with_columns(e=((pl.col("week") - pl.col("g")).dt.total_days() // 7))
    t = t.filter(pl.col("e").is_between(E_MIN, E_MAX))
    base = t.filter(pl.col("e") == -1).select("wallet", "g", yb=pl.col(y))
    t = t.join(base, on=["wallet", "g"]).with_columns(diff=pl.col(y) - pl.col("yb"))
    cohorts = treated.select("g").unique()
    c = controls.join(p, on="wallet").join(cohorts, how="cross").with_columns(
        e=((pl.col("week") - pl.col("g")).dt.total_days() // 7)).filter(pl.col("e").is_between(E_MIN, E_MAX))
    cb = c.filter(pl.col("e") == -1).select("wallet", "g", yb=pl.col(y))
    c = c.join(cb, on=["wallet", "g"]).with_columns(diff=pl.col(y) - pl.col("yb"))
    return t.select("wallet", "g", "e", "diff"), c.select("wallet", "g", "e", "diff")


def _att(t: pl.DataFrame, c: pl.DataFrame, n_boot: int, seed: int) -> pl.DataFrame:
    """ATT(e) with wallet-bootstrap CIs, plus pre (e <= -2) and post (e >= 0) averages."""
    cells = t.select("g", "e").unique().join(c.select("g", "e").unique(), on=["g", "e"]).sort("g", "e")
    cells = cells.with_row_index("cell")
    t = t.join(cells, on=["g", "e"])
    c = c.join(cells, on=["g", "e"])
    tw = t["wallet"].unique().sort()
    cw = c["wallet"].unique().sort()
    ti = t.join(pl.DataFrame({"wallet": tw}).with_row_index("wi"), on="wallet")
    ci = c.join(pl.DataFrame({"wallet": cw}).with_row_index("wi"), on="wallet")
    tcell, twi, tdiff = ti["cell"].to_numpy(), ti["wi"].to_numpy(), ti["diff"].to_numpy()
    ccell, cwi, cdiff = ci["cell"].to_numpy(), ci["wi"].to_numpy(), ci["diff"].to_numpy()
    ncell = cells.height
    e_of = cells["e"].to_numpy()

    def est(wt, wc):
        ws_t = np.bincount(tcell, wt[twi], ncell)
        ws_c = np.bincount(ccell, wc[cwi], ncell)
        mt = np.bincount(tcell, wt[twi] * tdiff, ncell) / np.maximum(ws_t, 1e-12)
        mc = np.bincount(ccell, wc[cwi] * cdiff, ncell) / np.maximum(ws_c, 1e-12)
        ok = (ws_t > 0) & (ws_c > 0)
        att = np.where(ok, mt - mc, 0.0)
        out = {}
        for e in range(E_MIN, E_MAX + 1):
            k = (e_of == e) & ok
            out[e] = np.sum(att[k] * ws_t[k]) / ws_t[k].sum() if ws_t[k].sum() > 0 else np.nan
        pre = [out[e] for e in range(E_MIN, -1)]
        post = [out[e] for e in range(0, E_MAX + 1)]
        out["pre"], out["post"] = np.nanmean(pre), np.nanmean(post)
        return out

    point = est(np.ones(tw.len()), np.ones(cw.len()))
    rng = np.random.default_rng(seed)
    boots = [est(rng.multinomial(tw.len(), np.full(tw.len(), 1 / tw.len())).astype(float),
                 rng.multinomial(cw.len(), np.full(cw.len(), 1 / cw.len())).astype(float))
             for _ in range(n_boot)]
    rows = []
    n_t = t.group_by("e").agg(pl.col("wallet").n_unique().alias("n")).to_dict(as_series=False)
    n_t = dict(zip(n_t["e"], n_t["n"]))
    for k in list(range(E_MIN, E_MAX + 1)) + ["pre", "post"]:
        b = np.array([x[k] for x in boots], dtype=float)
        se = np.nanstd(b)
        rows.append({"e": str(k), "att": float(point[k]), "se": float(se),
                     "lo": float(np.nanquantile(b, 0.025)), "hi": float(np.nanquantile(b, 0.975)),
                     "n_treated": int(n_t.get(k, tw.len()) if isinstance(k, int) else tw.len()),
                     "n_controls": int(cw.len())})
    return pl.DataFrame(rows)


def estimate(treated, controls, pan, label: str, n_boot: int = 200, seed: int = 0) -> pl.DataFrame:
    out = []
    for y in OUTCOMES:
        t, c = _cells(treated, controls, pan, y)
        if t.height == 0 or c.height == 0:
            continue
        out.append(_att(t, c, n_boot, seed).with_columns(outcome=pl.lit(y), spec=pl.lit(label)))
    return pl.concat(out)


def _eligible(treated: pl.DataFrame, pan: pl.DataFrame) -> pl.DataFrame:
    act = treated.join(pan.select("wallet", "week"), on="wallet").with_columns(
        e=((pl.col("week") - pl.col("g")).dt.total_days() // 7))
    ok = act.group_by("wallet", "g").agg(pre=pl.col("e").is_between(-6, -1).sum(),
                                         post=pl.col("e").is_between(0, 8).sum())
    return treated.join(ok.filter((pl.col("pre") >= 3) & (pl.col("post") >= 2)).select("wallet", "g"),
                        on=["wallet", "g"])


def intensity_split(treated: pl.DataFrame) -> pl.DataFrame:
    """Excess followers per action in each treated wallet's first 4 listed weeks."""
    cfg = load_config()
    lo = treated["g"].min().date()
    hi = (treated["g"].max() + dt.timedelta(days=28)).date()
    fills = scan_table("fills", lo, hi)
    lg = legs(fills).filter(pl.col("wallet").is_in(treated["wallet"].implode()))
    sig = (lg.with_columns(t=pl.col("block_ts") // 1000).group_by("wallet", "condition_id", "t", "d")
           .agg(usdc=pl.col("usdc_notional").sum()).filter(pl.col("usdc") >= cfg.sim.min_leader_usdc)
           .collect(engine="streaming")
           .join(treated.select("wallet", g_s=pl.col("g").dt.epoch("s")), on="wallet")
           .filter(pl.col("t").is_between(pl.col("g_s"), pl.col("g_s") + 28 * 86400, closed="left")))
    if sig.height == 0:
        return treated.with_columns(excess=pl.lit(None, pl.Float64))
    per = followers(fills, sig.select("wallet", "condition_id", "t", "d"), cfg.behavior.follow_window_s)
    ex = per.group_by("wallet").agg(excess=pl.col("excess").mean(), n_actions=pl.len())
    return treated.join(ex, on="wallet", how="left")


def run(n_boot: int = 200) -> pl.DataFrame:
    cfg = load_config()
    pan = panel()
    treated, controls = groups()
    treated = _eligible(treated, pan)
    ctrl = controls.join(pan.select("wallet").unique(), on="wallet")
    if ctrl.height > MAX_CONTROLS:
        ctrl = ctrl.sample(MAX_CONTROLS, seed=cfg.seed)
    print(f"treated {treated.height:,} wallets in {treated['g'].n_unique()} cohorts; controls {ctrl.height:,}")
    res = [estimate(treated, ctrl, pan, "main", n_boot, cfg.seed)]

    # placebo 1: fake listing weeks for half of the controls, drawn from the treated cohorts
    rng = np.random.default_rng(cfg.seed)
    sh = ctrl.sample(fraction=1.0, shuffle=True, seed=cfg.seed)
    fake, rest = sh.head(sh.height // 2), sh.tail(sh.height - sh.height // 2)
    gs = treated["g"].to_numpy()
    fake = fake.with_columns(g=pl.Series(rng.choice(gs, fake.height)))
    res.append(estimate(fake, rest, pan, "placebo_fake_dates", n_boot, cfg.seed + 1))

    # placebo 2: the Apr 28 venue cutover as the listing week
    cut = dt.datetime(2026, 4, 27)
    res.append(estimate(fake.with_columns(g=pl.lit(cut).cast(pl.Datetime("ms"))), rest, pan,
                        "placebo_apr28", n_boot, cfg.seed + 2))

    # robustness: listing on either board, with controls from either board
    ta, ca = groups("any")
    ta = _eligible(ta, pan)
    ca = ca.join(pan.select("wallet").unique(), on="wallet")
    if ca.height > MAX_CONTROLS:
        ca = ca.sample(MAX_CONTROLS, seed=cfg.seed)
    res.append(estimate(ta, ca, pan, "any_board", n_boot, cfg.seed + 4))

    # heterogeneity by copying intensity after listing
    ti = intensity_split(treated)
    med = ti["excess"].median()
    for name, sub in (("high_copying", ti.filter(pl.col("excess") > med)),
                      ("low_copying", ti.filter(pl.col("excess") <= med))):
        if sub.height:
            res.append(estimate(sub.select("wallet", "g"), ctrl, pan, name, n_boot, cfg.seed + 3))
    out = pl.concat(res, how="diagonal_relaxed")
    write_derived(out, "event_study")
    write_derived(ti, "event_study_treated")
    with pl.Config(tbl_rows=60):
        print(out.filter(pl.col("e").is_in(["pre", "post"])).select("spec", "outcome", "e", "att", "lo", "hi", "n_treated"))
    return out


if __name__ == "__main__":
    run()

"""Validate the splitting detector by planting known split orders into real data.

Each planted metaorder belongs to a real active wallet, sits in a market and hour where that market
really trades, and has k ~ U{2..12} children spaced by Exp(mean_spacing_s) seconds (capped at
max_spacing_s) in one direction. Planted children interleave with the wallet's real fills, so the
detector can also wrongly merge them with real activity.

recall(g): share of planted metaorders whose children all land in one detected parent.
purity(g): for those parents, the share of their children that are planted (1 = no contamination).
"""
from __future__ import annotations

import numpy as np
import polars as pl

from behavior.parents import detect_parents
from common.config import load_config


def inject_splits(lg: pl.DataFrame, n: int, seed: int = 0, mean_spacing_s: float = 10.0,
                  max_spacing_s: float = 120.0, k_max: int = 12) -> tuple[pl.DataFrame, pl.DataFrame]:
    """lg: real legs (wallet, condition_id, d, block_ts, size_shares, usdc_notional, p_event, is_maker).
    Returns (legs with planted rows appended, truth table: planted_id per planted child)."""
    rng = np.random.default_rng(seed)
    anchors = lg.select("wallet", "condition_id", "block_ts", "p_event").sample(n, seed=seed, with_replacement=True)
    rows = []
    for i, (w, c, ts, p) in enumerate(anchors.iter_rows()):
        k = int(rng.integers(2, k_max + 1))
        gaps = np.minimum(rng.exponential(mean_spacing_s, k - 1), max_spacing_s)
        times = ts // 1000 + 1 + np.concatenate([[0], np.cumsum(np.maximum(gaps, 1.0))]).astype(np.int64)
        d = int(rng.choice([-1, 1]))
        size = float(rng.lognormal(3.0, 1.0))
        for t in times:
            rows.append({"wallet": w, "condition_id": c, "d": d, "block_ts": int(t) * 1000,
                         "size_shares": size / max(p, 0.01), "usdc_notional": size, "p_event": p,
                         "is_maker": False, "planted_id": i})
    planted = pl.DataFrame(rows, schema_overrides={"d": pl.Int8})
    real = lg.select("wallet", "condition_id", "d", "block_ts", "size_shares", "usdc_notional",
                     "p_event", "is_maker").with_columns(planted_id=pl.lit(None, pl.Int64))
    allg = pl.concat([real, planted.select(real.columns)], how="vertical_relaxed")
    return allg, planted


def detector_recall(lg: pl.DataFrame, gaps=None, n: int | None = None, seed: int = 0, **kw) -> pl.DataFrame:
    cfg = load_config().behavior
    gaps = gaps or cfg.gap_grid_s
    n = n or cfg.synthetic_n
    allg, planted = inject_splits(lg, n, seed, **kw)
    # restrict to the wallets that received plants, which keeps the run small and changes nothing
    allg = allg.filter(pl.col("wallet").is_in(planted["wallet"].unique().implode()))
    child_truth = (allg.filter(pl.col("planted_id").is_not_null())
                   .with_columns(t=pl.col("block_ts") // 1000)
                   .select("wallet", "condition_id", "d", "t", "planted_id").unique())
    out = []
    for g in gaps:
        _, ch = detect_parents(allg.drop("planted_id"), g, from_legs=True)
        m = ch.join(child_truth, on=["wallet", "condition_id", "d", "t"], how="left")
        per_plant = m.filter(pl.col("planted_id").is_not_null()).group_by("planted_id").agg(
            n_parents=pl.col("parent_id").n_unique(), parent=pl.col("parent_id").first())
        whole = per_plant.filter(pl.col("n_parents") == 1)
        pur = (m.filter(pl.col("parent_id").is_in(whole["parent"].implode()))
               .group_by("parent_id").agg(purity=pl.col("planted_id").is_not_null().mean()))
        out.append({"gap_s": g, "recall": whole.height / planted["planted_id"].n_unique(),
                    "purity": pur["purity"].mean() if pur.height else None,
                    "exact": (pur["purity"] == 1.0).mean() if pur.height else None})
    return pl.DataFrame(out)


def choose_gap(table: pl.DataFrame, target: float = 0.9) -> float | None:
    ok = table.filter(pl.col("recall") >= target).sort("gap_s")
    return float(ok["gap_s"][0]) if ok.height else None

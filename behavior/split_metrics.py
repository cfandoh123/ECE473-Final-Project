"""Order-splitting outcomes per wallet-week (the event-study outcome variables for H4)."""
from __future__ import annotations

import polars as pl

from common.config import load_config


def split_metrics(parents: pl.DataFrame, children: pl.DataFrame | None = None,
                  market_clip: pl.DataFrame | None = None) -> pl.DataFrame:
    """Per wallet and ISO week: parents, children per parent, share of parents that are split,
    child-size dispersion, spacing between children, duration of split parents (the model's race
    case shortens it), maker share, and with children: the share of children below the copy
    threshold (sim.min_leader_usdc, the model's stealth case raises it) and clip size relative to
    the market's median child size."""
    p = parents.with_columns(week=pl.from_epoch("start_ts", time_unit="ms").dt.truncate("1w"),
                             spacing_s=pl.when(pl.col("child_count") > 1)
                             .then((pl.col("end_ts") - pl.col("start_ts")) / 1000 / (pl.col("child_count") - 1)))
    out = (p.group_by("wallet", "week")
           .agg(n_parents=pl.len(), children_per_parent=pl.col("child_count").mean(),
                share_split=(pl.col("child_count") > 1).mean(), size_cv=pl.col("size_cv").mean(),
                spacing_s=pl.col("spacing_s").median(), maker_share=pl.col("maker_share").mean(),
                duration_s=((pl.col("end_ts") - pl.col("start_ts")) / 1000)
                .filter(pl.col("child_count") > 1).median(),
                usdc=pl.col("total_usdc").sum()))
    if children is not None and market_clip is not None:
        thr = load_config().sim.min_leader_usdc
        rel = (children.join(market_clip, on="condition_id", how="left")
               .with_columns(rel_clip=pl.col("usdc") / pl.col("median_child_usdc"),
                             week=pl.from_epoch(pl.col("t") * 1000, time_unit="ms").dt.truncate("1w"))
               .group_by("wallet", "week").agg(rel_clip=pl.col("rel_clip").median(),
                                               share_subthreshold=(pl.col("usdc") < thr).mean()))
        out = out.join(rel, on=["wallet", "week"], how="left")
    return out.sort("wallet", "week")


def market_clip_sizes(children: pl.DataFrame) -> pl.DataFrame:
    return children.group_by("condition_id").agg(median_child_usdc=pl.col("usdc").median())

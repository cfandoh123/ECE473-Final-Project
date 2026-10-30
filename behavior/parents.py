"""Metaorder (parent order) reconstruction.

A wallet's legs are first merged per block (one on-chain action = one child), then consecutive
children in the same condition and event-axis direction are one parent while the gap between them
is <= gap_s. gap_s is chosen with synthetic.detector_recall().
"""
from __future__ import annotations

import polars as pl

from skill.wallet_returns import legs


def children(lg: pl.LazyFrame | pl.DataFrame) -> pl.LazyFrame:
    """One row per (wallet, condition, d, block second): a child order."""
    return (lg.lazy().with_columns(t=pl.col("block_ts") // 1000)
            .group_by("wallet", "condition_id", "d", "t")
            .agg(shares=pl.col("size_shares").sum(), usdc=pl.col("usdc_notional").sum(),
                 maker_usdc=pl.col("usdc_notional").filter(pl.col("is_maker")).sum()))


def detect_parents(fills_or_legs: pl.LazyFrame | pl.DataFrame, gap_s: float, from_legs: bool = False) -> pl.DataFrame:
    """Returns the `parents` contract table plus a child -> parent map (as a second frame)."""
    lg = fills_or_legs.lazy() if from_legs else legs(fills_or_legs.lazy())
    ch = (children(lg).sort("wallet", "condition_id", "d", "t")
          .with_columns(gap=pl.col("t").diff().over("wallet", "condition_id", "d"))
          .with_columns(new=(pl.col("gap").is_null() | (pl.col("gap") > gap_s)).cast(pl.Int64))
          .with_columns(parent_id=pl.col("new").cum_sum())
          .collect(engine="streaming"))
    par = (ch.group_by("parent_id")
           .agg(wallet=pl.col("wallet").first(), token_id=pl.col("condition_id").first(),
                side=pl.col("d").first().cast(pl.Int8), child_count=pl.len().cast(pl.Int32),
                start_ts=(pl.col("t").min() * 1000), end_ts=(pl.col("t").max() * 1000),
                total_size=pl.col("shares").sum(), total_usdc=pl.col("usdc").sum(),
                size_cv=(pl.col("usdc").std() / pl.col("usdc").mean()).fill_null(0.0),
                maker_share=pl.col("maker_usdc").sum() / pl.col("usdc").sum())
           .sort("parent_id"))
    return par, ch.select("wallet", "condition_id", "d", "t", "usdc", "parent_id")

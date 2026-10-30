"""Copying intensity: how many other wallets trade the same market and direction right after a
leader action, net of the base rate just before it. Feeds H3 (crowding) and H4 (treatment intensity).

followers_post = distinct other taker wallets with the same (condition, d) in (t, t + window_s]
followers_pre  = the same count in [t - window_s, t)
excess         = post - pre  (copy bots show up only after the leader; organic flow is symmetric)
"""
from __future__ import annotations

import duckdb
import polars as pl


def followers(fills: pl.DataFrame | pl.LazyFrame, signals: pl.DataFrame, window_s: int = 60) -> pl.DataFrame:
    """signals: wallet, condition_id, t (s), d. Returns signals with followers_post/pre/excess."""
    takers = (fills.lazy().select(pl.col("taker").alias("wallet"), "condition_id",
                                  pl.col("d_taker").cast(pl.Int8).alias("d"),
                                  (pl.col("block_ts") // 1000).alias("t"))
              .join(signals.lazy().select("condition_id").unique(), on="condition_id", how="semi")
              .unique().collect())
    sig = signals.select("wallet", "condition_id", "t", "d").unique()
    con = duckdb.connect()
    con.register("tk", takers.to_arrow())
    con.register("sg", sig.to_arrow())
    q = f"""
    SELECT s.wallet, s.condition_id, s.t, s.d,
      count(DISTINCT CASE WHEN k.t > s.t THEN k.wallet END) AS followers_post,
      count(DISTINCT CASE WHEN k.t < s.t THEN k.wallet END) AS followers_pre
    FROM sg s LEFT JOIN tk k
      ON k.condition_id = s.condition_id AND k.d = s.d AND k.wallet <> s.wallet
     AND k.t BETWEEN s.t - {window_s} AND s.t + {window_s} AND k.t <> s.t
    GROUP BY ALL
    """
    out = pl.from_arrow(con.sql(q).arrow())
    return out.with_columns(excess=pl.col("followers_post") - pl.col("followers_pre"))


def leader_intensity(per_signal: pl.DataFrame) -> pl.DataFrame:
    """Per leader: mean excess followers per action and share of actions with any excess."""
    return per_signal.group_by("wallet").agg(
        n_actions=pl.len(), excess_mean=pl.col("excess").mean(),
        post_mean=pl.col("followers_post").mean(), pre_mean=pl.col("followers_pre").mean(),
        share_followed=(pl.col("excess") > 0).mean())

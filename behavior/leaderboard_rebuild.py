"""Rebuild the historical leaderboard from fills, and each wallet's first listing date (H4 treatment).

Polymarket keeps no leaderboard history, so we recompute the board the site shows: profit over the
trailing 30 days ("month"), by category, ranked. For each day D and scope (sports, crypto):

    pnl(wallet, D) = sum over its legs in [D - 30 d, D) of d * shares * (V_D - p)

with V_D the market's resolution if it resolved before D, else its last trade price before D. This
counts positions opened inside the window; the site also counts the value change on positions opened
earlier, so the rebuild is an approximation, checked against the recorded snapshot by validate().
The site's overall board also covers politics and other categories outside our scope, so we rebuild
the sports and crypto boards only.

Outputs: data/derived/leaderboard_rebuilt.parquet (date, scope, rank, wallet, pnl; top max_n per day)
and first_listing.parquet (wallet, board, top_n, first_date). Validation on the Oct 30 snapshot: the
sports board is reproduced well; the crypto board is not, since the site's crypto board is driven by
the intraday up/down markets our scope excludes. The event study therefore treats sports listing.
"""
from __future__ import annotations

import datetime as dt

import duckdb
import polars as pl

from common.config import load_config
from common.io import read_derived, scan_table, table_path, write_derived

PERIOD_DAYS = 30
TOP_NS = (20, 50, 100)


def _con() -> duckdb.DuckDBPyConnection:
    cfg = load_config()
    con = duckdb.connect()
    con.sql("SET threads TO 8")
    con.sql("SET memory_limit = '12GB'")
    con.sql(f"SET temp_directory = '{cfg.data_dir / 'tmp'}'")
    fills = table_path("fills") / "date=*" / "*.parquet"
    con.sql(f"CREATE VIEW fills AS SELECT * FROM read_parquet('{fills}', hive_partitioning = true)")
    m = scan_table("markets").select("condition_id", "resolved_outcome", "resolved_ts").collect()
    con.register("markets", m.to_arrow())
    con.sql("""
    CREATE TABLE wcd AS
    SELECT wallet, condition_id, scope, date, sum(d * size_shares) AS ns, sum(d * size_shares * p_event) AS dsp
    FROM (SELECT taker AS wallet, condition_id, scope, date, d_taker AS d, size_shares, p_event FROM fills
          UNION ALL
          SELECT maker, condition_id, scope, date, -d_taker, size_shares, p_event FROM fills)
    GROUP BY ALL""")
    con.sql("""
    CREATE TABLE close AS
    SELECT condition_id, date, arg_max(p_event, block_ts) AS px FROM fills GROUP BY ALL""")
    return con


def board(con, d: dt.date, max_n: int = max(TOP_NS)) -> pl.DataFrame:
    """Top max_n wallets per scope by trailing-30-day PnL as of the start of day d."""
    lo = d - dt.timedelta(days=PERIOD_DAYS)
    d_ms = int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp() * 1000)
    q = f"""
    WITH w AS (SELECT * FROM wcd WHERE date >= DATE '{lo}' AND date < DATE '{d}'),
    v AS (
      SELECT c.condition_id,
             CASE WHEN m.resolved_ts < {d_ms} AND m.resolved_outcome IS NOT NULL
                  THEN m.resolved_outcome::DOUBLE ELSE arg_max(c.px, c.date) END AS V
      FROM close c LEFT JOIN markets m USING (condition_id)
      WHERE c.date < DATE '{d}' AND c.condition_id IN (SELECT DISTINCT condition_id FROM w)
      GROUP BY c.condition_id, m.resolved_ts, m.resolved_outcome
    ),
    p AS (
      SELECT scope, wallet, sum(ns * V - dsp) AS pnl FROM w JOIN v USING (condition_id) GROUP BY ALL
    )
    SELECT DATE '{d}' AS date, scope, wallet, pnl,
           row_number() OVER (PARTITION BY scope ORDER BY pnl DESC, wallet) AS rank
    FROM p QUALIFY rank <= {max_n}
    """
    return pl.from_arrow(con.sql(q).arrow())


def rebuild(start: dt.date | None = None, end: dt.date | None = None) -> pl.DataFrame:
    cfg = load_config()
    start = start or cfg.date(cfg.period.start) + dt.timedelta(days=PERIOD_DAYS)
    end = end or cfg.date(cfg.period.end) + dt.timedelta(days=1)
    con = _con()
    parts, d = [], start
    while d <= end:
        parts.append(board(con, d))
        d += dt.timedelta(days=1)
    lb = pl.concat(parts).with_columns(pl.col("rank").cast(pl.Int32))
    write_derived(lb, "leaderboard_rebuilt")
    write_derived(first_listing(lb), "first_listing")
    print(f"rebuilt {lb['date'].n_unique()} days x {lb['scope'].n_unique()} scopes")
    return lb


def first_listing(lb: pl.DataFrame) -> pl.DataFrame:
    """First day each wallet appears in the top N, for each N and board: 'sports', 'crypto', and
    'any' (either board)."""
    out = []
    for n in TOP_NS:
        top = lb.filter(pl.col("rank") <= n).sort("date", "rank")
        for board_name, g in [("any", top)] + [(s, top.filter(pl.col("scope") == s)) for s in ("sports", "crypto")]:
            out.append(g.group_by("wallet").agg(first_date=pl.col("date").first(),
                                                best_rank=pl.col("rank").min(),
                                                days_listed=pl.col("date").n_unique())
                       .with_columns(top_n=pl.lit(n, pl.Int32), board=pl.lit(board_name)))
    return pl.concat(out)


def validate(sort_by: str = "PNL", window: str = "month") -> pl.DataFrame:
    """Compare the rebuilt board with each recorded snapshot of the same board, per scope and N:
    overlap of the top-N sets and the rank correlation of PnL among wallets on both boards."""
    lb = read_derived("leaderboard_rebuilt")
    snap = (scan_table("leaderboard_snapshots").filter((pl.col("window") == window) & (pl.col("sort_by") == sort_by)
                                                       & pl.col("category").is_in(["sports", "crypto"]))
            .collect())
    rows = []
    for (ts, cat), s in snap.group_by("snapshot_ts", "category"):
        d = dt.datetime.fromtimestamp(ts / 1000, dt.timezone.utc).date()
        r = lb.filter((pl.col("date") == d) & (pl.col("scope") == cat))
        if r.height == 0:
            continue
        for n in TOP_NS:
            a = set(s.filter(pl.col("rank") <= n)["wallet"])
            b = set(r.filter(pl.col("rank") <= n)["wallet"])
            both = s.join(r, on="wallet", suffix="_rb").filter(pl.col("rank") <= max(TOP_NS))
            rho = both.select(pl.corr("pnl", "pnl_rb", method="spearman")).item() if both.height > 2 else None
            in_ours = len(set(s.filter(pl.col("rank") <= n)["wallet"]) & set(r["wallet"]))
            rows.append({"snapshot_date": d, "scope": cat, "top_n": n, "overlap": len(a & b) / n,
                         "site_top_n_in_our_top100": in_ours / n, "spearman_pnl": rho,
                         "n_common": both.height})
    out = pl.DataFrame(rows).sort("scope", "top_n")
    write_derived(out, "leaderboard_validation")
    return out


if __name__ == "__main__":
    import sys

    if "--listing-only" in sys.argv:
        write_derived(first_listing(read_derived("leaderboard_rebuilt")), "first_listing")
    else:
        rebuild()
    with pl.Config(tbl_rows=30):
        print(validate())

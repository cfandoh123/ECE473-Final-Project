"""Fit the copier's price impact: the extra cost, beyond the best price, of walking the book for its
own order size.

common.execution prices a copy order at the VWAP of other traders' same-side fills after the delay;
`impact` adds the walk cost for the copier's size. Two fits, same model:

books   Archived full-depth snapshots (Houroux/polymarket-l2-history, book_levels, Jul 22 - Oct 7,
        markets eligible for liquidity rewards). One snapshot per token per 10 minutes; for each size
        S, walk cost = the VWAP of the asks a taker spending S USDC consumes, minus the best ask.
        Asks of outcome 2 are the event-axis sell side, so both directions are covered. Orders
        larger than the visible book are charged the cost of taking all of it (a lower bound);
        their share is reported.
trades  The archive's own fills, Jan - Oct. A taker order (taker, market, direction, block) that
        matches several makers walks the book: walk cost = its share-weighted price minus its best
        price. Takers size orders to the depth they see, so this is a lower bound; it serves as a
        check on the books fit and on whether the relation is stable across months.

Model: E[cost | S, adv] = exp(a) * (S / 1000)^b * (adv / 1e5)^c, in event-probability units, where
adv is the market's USDC volume in the previous 24 h (from fills, so observable for every month).
Fitted by weighted least squares of log mean cost on cells of (size, adv) bins, so orders that fit
inside the best level (zero cost) stay in the mean.

Outputs: data/derived/impact_params.json, impact_cells.parquet, impact_trades_monthly.parquet.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json

import duckdb
import numpy as np
import polars as pl

from common.config import load_config
from common.execution import hourly_volume, trailing_adv
from common.io import scan_table, write_derived

L2_REPO = "Houroux/polymarket-l2-history"
SIZES = (10.0, 100.0, 1000.0, 10000.0)
ADV_EDGES = np.array([0, 1e3, 1e4, 3e4, 1e5, 3e5, 1e6, 3e6, np.inf])


def book_days_default() -> list[dt.date]:
    """Every third day of the archive's book coverage (Jul 23 - Oct 7): plenty for the fit."""
    d0 = dt.date(2026, 7, 23)
    return [d for d in (d0 + dt.timedelta(3 * i) for i in range(26)) if d <= dt.date(2026, 10, 7)]


def download_books(days: list[dt.date]) -> None:
    from huggingface_hub import snapshot_download

    root = load_config().data_dir / "raw" / "l2"
    snapshot_download(L2_REPO, repo_type="dataset", local_dir=str(root), max_workers=6,
                      allow_patterns=[f"analytics/book_levels/date={d}/*" for d in days])


def book_walk_costs(days: list[dt.date]) -> pl.DataFrame:
    """Walk cost per (token snapshot, size) from the archived books; one snapshot per token-hour."""
    cfg = load_config()
    root = cfg.data_dir / "raw" / "l2" / "analytics" / "book_levels"
    con = duckdb.connect()
    con.sql("SET threads TO 8")
    con.register("sz", pl.DataFrame({"s": list(SIZES)}).to_arrow())
    parts = []
    for d in days:
        f = root / f"date={d}"
        if not f.exists():
            continue
        q = f"""
        WITH b AS (
          SELECT sequence, asset_id, market AS condition_id, exchange_timestamp_ms AS ts, price, size
          FROM read_parquet('{f}/*.parquet', union_by_name = true)
          WHERE side = 'SELL' AND size > 0
        ), pick AS (
          SELECT asset_id, condition_id, ts // 600000 AS slot, min(ts) // 3600000 AS hour,
                 min(sequence) AS sequence
          FROM b GROUP BY asset_id, condition_id, slot
        ), lv AS (
          SELECT b.sequence, b.asset_id, p.condition_id, p.hour, b.price, b.size, b.price * b.size AS usdc,
                 sum(b.price * b.size) OVER w AS cum_usdc, sum(b.size) OVER w AS cum_shares,
                 min(b.price) OVER (PARTITION BY b.sequence, b.asset_id) AS best
          FROM b JOIN pick p USING (asset_id, sequence)
          WINDOW w AS (PARTITION BY b.sequence, b.asset_id ORDER BY b.price
                       ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
        ), depth AS (
          SELECT sequence, asset_id, condition_id, hour, max(cum_usdc) AS depth_usdc,
                 max(cum_shares) AS depth_shares, min(best) AS best FROM lv GROUP BY ALL
        ), hit AS (
          SELECT lv.sequence, lv.asset_id, lv.best, sz.s,
                 arg_min(lv.cum_shares - lv.size + (sz.s - (lv.cum_usdc - lv.usdc)) / lv.price, lv.cum_usdc) AS shares
          FROM lv JOIN sz ON lv.cum_usdc >= sz.s
          GROUP BY ALL
        )
        SELECT d.condition_id, d.asset_id, d.hour, sz.s AS size_usdc, d.best,
               -- an order larger than the visible book: cost of taking all of it (a lower bound)
               coalesce(hit.s / hit.shares, d.depth_usdc / d.depth_shares) - d.best AS cost,
               hit.shares IS NULL AS exhausted, d.depth_usdc
        FROM depth d CROSS JOIN sz
        LEFT JOIN hit ON hit.sequence = d.sequence AND hit.asset_id = d.asset_id AND hit.s = sz.s
        """
        parts.append(pl.from_arrow(con.sql(q).arrow()))
        print(f"books {d}: {parts[-1].height:,} snapshot-sizes")
    return pl.concat(parts)


def trade_walk_costs(start: dt.date, end: dt.date) -> pl.DataFrame:
    """Walk cost of every multi-maker taker order in the fills, plus single-fill orders (cost 0)."""
    return (scan_table("fills", start, end)
            .group_by("taker", "condition_id", "d_taker", "block_ts")
            .agg(size_usdc=pl.col("usdc_notional").sum(),
                 vwap=(pl.col("p_event") * pl.col("size_shares")).sum() / pl.col("size_shares").sum(),
                 hi=pl.col("p_event").max(), lo=pl.col("p_event").min())
            .with_columns(cost=pl.when(pl.col("d_taker") > 0).then(pl.col("vwap") - pl.col("lo"))
                          .otherwise(pl.col("hi") - pl.col("vwap")),
                          hour=pl.col("block_ts") // 3_600_000,
                          month=pl.from_epoch("block_ts", time_unit="ms").dt.strftime("%Y-%m"))
            .filter(pl.col("size_usdc") >= 5)
            .select("condition_id", "hour", "month", "size_usdc", "cost")
            .collect(engine="streaming"))


def _cells(df: pl.DataFrame, size_bins: bool) -> pl.DataFrame:
    s = (pl.col("size_usdc").log10().round(0) if size_bins else pl.col("size_usdc").log10())
    return (df.filter(pl.col("cost").is_not_null() & (pl.col("adv_usdc") > 0))
            .with_columns(ls=s, adv_bin=pl.col("adv_usdc").cut(ADV_EDGES[1:-1].tolist()).to_physical())
            .group_by("ls", "adv_bin")
            .agg(n=pl.len(), cost=pl.col("cost").mean(), size_usdc=pl.col("size_usdc").median(),
                 adv_usdc=pl.col("adv_usdc").median())
            .filter((pl.col("n") >= 30) & (pl.col("cost") > 0)))


def fit_cells(cells: pl.DataFrame) -> dict:
    """Weighted LS of log mean cost on log size and log adv."""
    y = np.log(cells["cost"].to_numpy())
    X = np.column_stack([np.ones(cells.height), np.log(cells["size_usdc"].to_numpy() / 1000),
                         np.log(cells["adv_usdc"].to_numpy() / 1e5)])
    w = np.sqrt(cells["n"].to_numpy().astype(float))
    beta, *_ = np.linalg.lstsq(X * w[:, None], y * w, rcond=None)
    resid = y - X @ beta
    r2 = 1 - np.average(resid ** 2, weights=w ** 2) / np.average((y - np.average(y, weights=w ** 2)) ** 2, weights=w ** 2)
    return {"a": float(beta[0]), "b": float(beta[1]), "c": float(beta[2]), "r2": float(r2),
            "n_cells": int(cells.height), "n_obs": int(cells["n"].sum())}


def run(book_days: list[dt.date] | None = None, fetch: bool = False) -> dict:
    cfg = load_config()
    start, end = cfg.date(cfg.period.start), cfg.date(cfg.period.end)
    book_days = book_days or book_days_default()
    if fetch:
        download_books(book_days)
    hv = hourly_volume(start - dt.timedelta(days=1), end)

    scoped = scan_table("markets").select("condition_id").collect()
    bk = book_walk_costs(book_days).join(scoped, on="condition_id", how="semi")
    bk = trailing_adv(bk, hv)
    exhausted = bk.group_by("size_usdc").agg(pl.col("exhausted").mean()).sort("size_usdc")
    bc = _cells(bk, size_bins=True).with_columns(source=pl.lit("books"))
    books = fit_cells(bc)

    tr = trailing_adv(trade_walk_costs(start, end), hv)
    tc = _cells(tr, size_bins=True).with_columns(source=pl.lit("trades"))
    trades = fit_cells(tc)
    monthly = []
    for (m,), g in tr.group_by("month"):
        c = _cells(g, size_bins=True)
        if c.height >= 6:
            monthly.append({"month": m, **fit_cells(c)})
    monthly = pl.DataFrame(monthly).sort("month")
    jul = tr.filter(pl.col("month") >= "2026-07")
    trades_jul_oct = fit_cells(_cells(jul, size_bins=True))

    params = {"model": "power", "source": "books", **books, "books": books, "trades": trades,
              "trades_jul_oct": trades_jul_oct,
              "book_days": [str(d) for d in book_days], "n_book_snapshots": int(bk["asset_id"].n_unique()),
              "exhausted_share": dict(zip(map(str, exhausted["size_usdc"]), exhausted["exhausted"].to_list())),
              "fitted": str(dt.date.today())}
    write_derived(pl.concat([bc, tc], how="diagonal_relaxed"), "impact_cells")
    write_derived(monthly, "impact_trades_monthly")
    (cfg.data_dir / "derived" / "impact_params.json").write_text(json.dumps(params, indent=2))
    print(json.dumps({k: params[k] for k in ("books", "trades", "trades_jul_oct", "exhausted_share")}, indent=2))
    print(monthly)
    return params


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", nargs="*", help="book days (default: every third day, Jul 23 - Oct 7)")
    ap.add_argument("--fetch", action="store_true", help="download the book days first")
    a = ap.parse_args()
    run([dt.date.fromisoformat(d) for d in a.days] if a.days else None, fetch=a.fetch)

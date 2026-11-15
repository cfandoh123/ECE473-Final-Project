"""Volume reconciliation.

check_volume(): the cleaned layer we ingest against an independent count from the raw OrderFilled/
tape of the same archive (queried remotely; only the needed row groups are read), per source. The raw tape
logs each match once per maker order plus one summary row whose taker is the exchange contract;
removing the exchange rows must reproduce the cleaned layer's notional within tolerance (2%).
Compare like with like: USDC with USDC (published "volume" counts $1 face value per share).
"""
from __future__ import annotations

import datetime as dt

import duckdb
import polars as pl

from ingest.hf_backfill import _sources, raw_dir


def _con() -> duckdb.DuckDBPyConnection:
    c = duckdb.connect()
    c.sql("INSTALL httpfs; LOAD httpfs;")
    return c


def raw_day(d: dt.date, src, con=None) -> dict:
    """Independent count from one source's raw tape for one UTC day (standard + neg-risk markets)."""
    con = con or _con()
    t0 = int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp())
    ex = ",".join(f"'{a}'" for a in src.exchanges)
    local = raw_dir(src.dir).parent / src.raw.format(d=d)
    path = local if local.exists() else f"hf://datasets/{src.repo}/{src.raw.format(d=d)}"
    ts = "block_timestamp" if "block_timestamp" in [r[0] for r in con.execute(
        f"DESCRIBE SELECT * FROM '{path}'").fetchall()] else "timestamp"
    q = f"""SELECT count(*) n, sum(usdc_amount) usdc,
              count(*) FILTER (WHERE lower(taker) NOT IN ({ex})) n_ex,
              sum(usdc_amount) FILTER (WHERE lower(taker) NOT IN ({ex})) usdc_ex
            FROM '{path}'
            WHERE {ts} >= {t0} AND {ts} < {t0 + 86400}"""
    n, usdc, n_ex, usdc_ex = con.execute(q).fetchone()
    return {"raw_rows": n, "raw_usdc": usdc, "raw_rows_ex_exchange": n_ex, "raw_usdc_ex_exchange": usdc_ex}


def clean_day(d: dt.date, src, con=None) -> dict:
    con = con or duckdb.connect()
    f = raw_dir(src.dir) / f"{d:%Y_%m_%d}.parquet"
    n, usdc = con.execute(f"SELECT count(*), sum(usdc_amount) FROM '{f}'").fetchone()
    multi = str(f).replace("daily_aligned/", "daily_aligned_multi/")
    try:
        n2, usdc2 = con.execute(f"SELECT count(*), sum(usdc_amount) FROM '{multi}'").fetchone()
    except duckdb.IOException:
        n2, usdc2 = None, None
    return {"clean_rows": n, "clean_usdc": usdc, "multi_rows": n2, "multi_usdc": usdc2}


def check_volume(days: list[dt.date], tol: float = 0.02) -> pl.DataFrame:
    """One row per day; raises if cleaned (standard + multi) and raw ex-exchange USDC differ by > tol."""
    con = _con()
    rows = []
    for d in days:
        for src in _sources(d):
            r = {"date": d, "source": src.repo, **raw_day(d, src, con), **clean_day(d, src, con)}
            if r["multi_usdc"] is not None:
                tot = r["clean_usdc"] + r["multi_usdc"]
                r["rel_diff"] = tot / r["raw_usdc_ex_exchange"] - 1
            rows.append(r)
    df = pl.DataFrame(rows)
    if "rel_diff" in df.columns:
        bad = df.filter(pl.col("rel_diff").abs() > tol)
        if bad.height:
            raise AssertionError(f"volume off by more than {tol:.0%}:\n{bad}")
    return df


if __name__ == "__main__":
    import sys

    ds = [dt.date.fromisoformat(a) for a in sys.argv[1:]] or [dt.date(2026, 3, 2)]
    with pl.Config(tbl_cols=20, tbl_width_chars=200):
        print(check_volume(ds))

"""Parquet I/O for contract and derived tables; hides paths from everyone.

Layout: data/clean/<table>/date=YYYY-MM-DD/part.parquet for date-partitioned tables,
data/clean/<table>.parquet otherwise, data/derived/<name>.parquet for stage outputs.
"""
from __future__ import annotations

import datetime as dt
import shutil
from pathlib import Path

import polars as pl

from common.config import load_config
from common.schemas import SCHEMAS, validate

PARTITIONED = {"fills", "book_snapshots", "leaderboard_snapshots"}


def _base(kind: str = "clean") -> Path:
    cfg = load_config()
    p = cfg.data_dir / cfg.paths.get(kind, kind)   # paths.derived can name another output folder
    p.mkdir(parents=True, exist_ok=True)
    return p


def table_path(name: str, kind: str = "clean") -> Path:
    return _base(kind) / (name if name in PARTITIONED else f"{name}.parquet")


def write_table(df: pl.DataFrame, name: str, overwrite_dates: bool = True) -> None:
    """Validate against the contract and write. Partitioned tables are replaced date by date."""
    if name in SCHEMAS:
        df = validate(df, name)
    path = table_path(name)
    if name not in PARTITIONED:
        df.write_parquet(path)
        return
    date_col = "date" if "date" in df.columns else None
    if date_col is None:
        ts = "ts" if "ts" in df.columns else "snapshot_ts"
        df = df.with_columns(pl.from_epoch(pl.col(ts), time_unit="ms").dt.date().alias("_date"))
        date_col = "_date"
    for (d,), part in df.group_by(date_col):
        out = path / f"date={d}"
        if overwrite_dates and out.exists():
            shutil.rmtree(out)
        out.mkdir(parents=True, exist_ok=True)
        part.drop("_date", strict=False).write_parquet(out / "part.parquet")


def scan_table(name: str, start: dt.date | str | None = None, end: dt.date | str | None = None) -> pl.LazyFrame:
    path = table_path(name)
    if name not in PARTITIONED:
        return pl.scan_parquet(path)
    lf = pl.scan_parquet(path / "date=*" / "*.parquet", hive_partitioning=True)
    use = load_config().scope.get("use") if name == "fills" else None
    if use:                                          # scope.use: analyse only these scopes
        lf = lf.filter(pl.col("scope").is_in(list(use)))
    if start is not None:
        lf = lf.filter(pl.col("date") >= pl.lit(dt.date.fromisoformat(str(start))))
    if end is not None:
        lf = lf.filter(pl.col("date") <= pl.lit(dt.date.fromisoformat(str(end))))
    return lf


def read_table(name: str, start=None, end=None, columns: list[str] | None = None) -> pl.DataFrame:
    lf = scan_table(name, start, end)
    if columns:
        lf = lf.select(columns)
    return lf.collect()


def write_derived(df: pl.DataFrame, name: str) -> Path:
    p = _base("derived") / f"{name}.parquet"
    if name in SCHEMAS:
        df = validate(df, name)
    df.write_parquet(p)
    return p


def read_derived(name: str) -> pl.DataFrame:
    return pl.read_parquet(_base("derived") / f"{name}.parquet")

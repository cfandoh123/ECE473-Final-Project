"""Checks on the real tables. Skipped when the data is not built; the reconciliation also needs the
network (it reads the raw OrderFilled tape remotely): run with RUN_NETWORK_TESTS=1."""
from __future__ import annotations

import datetime as dt
import os

import polars as pl
import pytest

from common.config import load_config
from common.io import table_path

HAVE_FILLS = table_path("fills").exists()


@pytest.mark.skipif(not HAVE_FILLS, reason="fills not built (make ingest)")
def test_fills_invariants():
    from common.io import scan_table

    cfg = load_config()
    f = scan_table("fills", cfg.sample.start, cfg.sample.end)
    s = f.select(n=pl.len(), uniq=pl.col("fill_id").n_unique(),
                 exch=pl.col("taker").is_in(["0x4bfb41d5b3570defd03c39a9a4d8de6bd8b8982e",
                                             "0xc5d563a36ae78145c45a50134d48a1215220f80a"]).sum(),
                 bad_price=((pl.col("price") <= 0) | (pl.col("price") >= 1)).sum(),
                 self_trade=(pl.col("maker") == pl.col("taker")).sum()).collect().row(0, named=True)
    assert s["n"] == s["uniq"], "duplicate fill ids"
    assert s["exch"] == 0, "exchange summary rows would double-count volume"
    assert s["bad_price"] == 0 and s["self_trade"] == 0


@pytest.mark.skipif(not (HAVE_FILLS and os.environ.get("RUN_NETWORK_TESTS")),
                    reason="needs local archive day files and RUN_NETWORK_TESTS=1")
def test_no_double_counted_fills_vs_raw_tape():
    from ingest.reconcile import check_volume

    df = check_volume([dt.date(2026, 3, 2)])
    assert abs(df["rel_diff"][0]) < 0.02

from __future__ import annotations

import numpy as np
import polars as pl

from behavior.model.simulate import check_lemmas, grid
from behavior.parents import detect_parents
from behavior.synthetic import choose_gap, detector_recall
from skill.wallet_returns import legs
from tests.conftest import make_fills


def test_parents_group_by_gap():
    lg = pl.DataFrame({"wallet": "w", "condition_id": "a", "d": [1, 1, 1, 1, -1],
                       "block_ts": [0, 5_000, 9_000, 200_000, 6_000], "size_shares": 10.0,
                       "usdc_notional": 5.0, "p_event": 0.5, "is_maker": False},
                      schema_overrides={"d": pl.Int8})
    par, _ = detect_parents(lg, gap_s=10, from_legs=True)
    assert sorted(par["child_count"].to_list()) == [1, 1, 3]


def test_detector_recovers_90pct_of_injected_splits():
    fills, _ = make_fills(n_fills=3000, seed=3)
    lg = legs(fills.lazy()).collect()
    tab = detector_recall(lg, gaps=[2, 10, 60, 120], n=400, seed=0)
    g = choose_gap(tab)
    assert g is not None
    assert tab.filter(pl.col("gap_s") == g)["recall"][0] >= 0.9


def test_model_comparative_statics():
    chk = check_lemmas(grid())
    assert chk["stealth_monotone_in_m"] and chk["mbar_nondecreasing_in_delta"]

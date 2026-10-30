"""Post-Apr-28 fills (CLOB V2 exchange, pUSD collateral) - Milestone II, blocked on a data-source choice.

Options: (a) Dune export of polymarket_polygon.market_trades for the scoped conditions, or
(b) our own OrderFilled indexer on a Polygon archive RPC (~$50-200/month): pull_fills(block_start,
block_end) with checkpoints, then decode.decode_fill() into the same `fills` contract the archive
backfill produces. Until then the sample period ends at the archive's 2026-04-28.
"""
from __future__ import annotations


def pull_fills(block_start: int, block_end: int):
    raise NotImplementedError("pick Dune export or own indexer for Apr 28 - Sep 30 (see module docstring)")

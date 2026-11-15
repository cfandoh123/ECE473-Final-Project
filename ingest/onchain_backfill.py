"""Not used: superseded by the public Polymarket-v2 archive (ingest.hf_backfill, config `sources`).

Kept as the fallback if that archive stops updating: our own OrderFilled indexer on a Polygon
archive RPC, pull_fills(block_start, block_end), decoded into the same `fills` contract.
"""
from __future__ import annotations


def pull_fills(block_start: int, block_end: int):
    raise NotImplementedError("fills after Apr 28 come from the Polymarket-v2 archive (see module docstring)")

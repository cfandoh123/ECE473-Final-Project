"""Contract tables. Every writer calls validate() before saving; a schema change needs all three to approve.

Conventions: timestamps are UTC milliseconds (Int64); wallets are lower-case hex; prices on the
*event axis* (p_event = price of outcome_seq 1) unless a column says otherwise. d = +1 buys the
event (outcome_seq 1), -1 sells it (equivalently buys the other outcome at 1 - p_event).
"""
from __future__ import annotations

import polars as pl

SCHEMAS: dict[str, dict[str, pl.DataType]] = {
    # One row per maker-taker fill (relayer/exchange summary rows removed, so no double counting).
    # The archive has no tx_hash/log_index; fill_id is a deterministic hash of the row plus its
    # duplicate rank, and block_ts stands in for the block.
    "fills": {
        "fill_id": pl.UInt64,
        "block_ts": pl.Int64,
        "date": pl.Date,
        "maker": pl.Utf8,
        "taker": pl.Utf8,
        "token_id": pl.Utf8,
        "condition_id": pl.Utf8,
        "outcome_seq": pl.Int8,
        "side": pl.Utf8,            # taker side on token_id: BUY | SELL (ground truth from settlement)
        "price": pl.Float64,        # token price
        "p_event": pl.Float64,      # event-axis price
        "d_taker": pl.Int8,         # taker direction on the event axis; maker is -d_taker
        "size_shares": pl.Float64,
        "usdc_notional": pl.Float64,
        "fee_usdc": pl.Float64,     # taker fee from common.fees (archive fee field is not USDC)
        "scope": pl.Utf8,           # sports | crypto
    },
    "markets": {
        "condition_id": pl.Utf8,
        "token_ids": pl.List(pl.Utf8),   # [outcome_seq 1, outcome_seq 2]
        "question": pl.Utf8,             # market slug
        "category": pl.Utf8,             # category_refined
        "scope": pl.Utf8,
        "created_ts": pl.Int64,          # Gamma createdAt (falls back to opens_at)
        "end_ts": pl.Int64,              # scheduled close
        "resolved_outcome": pl.Int8,     # 1 if outcome_seq 1 won, 0 if it lost, null if unresolved
        "resolved_ts": pl.Int64,
        "fee_rate": pl.Float64,
        "fee_exponent": pl.Float64,
        "fee_source": pl.Utf8,           # gamma | fallback
    },
    "wallet_map": {
        "proxy_wallet": pl.Utf8,
        "owner_eoa": pl.Utf8,            # null until the on-chain proxy-factory lookup is added
        "first_seen_ts": pl.Int64,
    },
    "book_snapshots": {
        "ts": pl.Int64,
        "token_id": pl.Utf8,
        "bids": pl.List(pl.Struct({"price": pl.Float64, "size": pl.Float64})),
        "asks": pl.List(pl.Struct({"price": pl.Float64, "size": pl.Float64})),
    },
    "leaderboard_snapshots": {
        "snapshot_ts": pl.Int64,
        "window": pl.Utf8,
        "category": pl.Utf8,
        "sort_by": pl.Utf8,
        "rank": pl.Int32,
        "wallet": pl.Utf8,
        "pnl": pl.Float64,
        "volume": pl.Float64,
    },
    "wallet_scores": {
        "window_id": pl.Int32,
        "wallet": pl.Utf8,
        "n_trades": pl.Int64,
        "n_resolved": pl.Int64,
        "n_events": pl.Int64,
        "notional": pl.Float64,
        "pnl": pl.Float64,
        "mean_ret": pl.Float64,          # pnl per dollar of capital
        "edge_per_share": pl.Float64,
        "maker_share": pl.Float64,
        "is_mm": pl.Boolean,
        "t_stat": pl.Float64,
        "p_sign": pl.Float64,            # event-level sign-randomisation null
        "p_fair": pl.Float64,            # fair-price (calibration) null
        "p_sign_mc": pl.Float64,         # Monte-Carlo versions (1,000 draws), calibration check
        "p_fair_mc": pl.Float64,
        "p_value": pl.Float64,           # the one used for FDR, per config skill.null
        "q_value": pl.Float64,
        "selected": pl.Boolean,
        "selected_q20": pl.Boolean,
        "selected_100ev": pl.Boolean,
    },
    "parents": {
        "wallet": pl.Utf8,
        "token_id": pl.Utf8,             # condition_id on the event axis
        "side": pl.Int8,                 # event-axis direction
        "parent_id": pl.Int64,
        "child_count": pl.Int32,
        "start_ts": pl.Int64,
        "end_ts": pl.Int64,
        "total_size": pl.Float64,        # shares
        "total_usdc": pl.Float64,
        "size_cv": pl.Float64,
        "maker_share": pl.Float64,
    },
}


def validate(df: pl.DataFrame, name: str, strict: bool = True) -> pl.DataFrame:
    """Check columns and cast to the contract dtypes. Extra columns are an error when strict."""
    schema = SCHEMAS[name]
    missing = [c for c in schema if c not in df.columns]
    if missing:
        raise ValueError(f"{name}: missing columns {missing}")
    extra = [c for c in df.columns if c not in schema]
    if extra and strict:
        raise ValueError(f"{name}: unexpected columns {extra}")
    return df.select([pl.col(c).cast(t, strict=False) for c, t in schema.items()])

"""Price impact used by common.execution. Milestone I ships the uncalibrated sqrt placeholder from
config.impact; Milestone II replaces it with impact.fit.fit_impact() parameters fitted on recorded
book snapshots (price move vs order size over visible depth), stored in data/derived/impact.json.
"""
from __future__ import annotations

from common.execution import impact as placeholder_impact


def impact(token_id: str, side: int, size_usdc: float, ts: int | None = None) -> float:
    return float(placeholder_impact(size_usdc))

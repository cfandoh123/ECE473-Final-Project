"""Price impact used by common.execution: the model fitted by ingest.impact.fit (config
impact.model = power, parameters in data/derived/impact_params.json) or the sqrt placeholder."""
from __future__ import annotations

from common.execution import impact as _impact


def impact(token_id: str, side: int, size_usdc: float, ts: int | None = None,
           adv_usdc: float | None = None) -> float:
    return float(_impact([size_usdc], None if adv_usdc is None else [adv_usdc])[0])

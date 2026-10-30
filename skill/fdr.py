"""Multiple-testing control across thousands of wallets."""
from __future__ import annotations

import numpy as np


def bh_qvalues(p: np.ndarray, pi0: float = 1.0) -> np.ndarray:
    """Benjamini-Hochberg q-values (Storey's when pi0 < 1)."""
    p = np.asarray(p, dtype=float)
    n = p.size
    if n == 0:
        return p
    order = np.argsort(p)
    q = pi0 * p[order] * n / np.arange(1, n + 1)
    q = np.minimum.accumulate(q[::-1])[::-1]
    out = np.empty(n)
    out[order] = np.minimum(q, 1.0)
    return out


def storey_pi0(p: np.ndarray, lam: float = 0.5) -> float:
    p = np.asarray(p, dtype=float)
    if p.size == 0:
        return 1.0
    return float(min(1.0, np.mean(p > lam) / (1 - lam)))


def benjamini_hochberg(pvals, q: float = 0.10, method: str = "bh") -> tuple[np.ndarray, np.ndarray]:
    """Returns (q-values, selected mask) at FDR level q."""
    p = np.asarray(pvals, dtype=float)
    pi0 = storey_pi0(p) if method == "storey" else 1.0
    qv = bh_qvalues(p, pi0)
    return qv, qv <= q

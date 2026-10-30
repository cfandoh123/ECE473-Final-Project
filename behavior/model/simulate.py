"""Numerical illustration of the leader-copier execution game (model.md)."""
from __future__ import annotations

import math

import polars as pl

from common.config import load_config

DEFAULT = dict(Q=1000.0, lam=1e-5, eta=2e-5, c=0.05, alpha=0.5, Delta=2.0, theta=10.0, k_max=300)


def T(k: int, n: int) -> float:
    return (k - 1 - n) * (k - n) / 2 if k > n + 1 else 0.0


def cost(k: int, m: float, delta: float, theta: float, Q, lam, eta, c, alpha, Delta, **_) -> float:
    q = Q / k
    n = math.floor(delta / Delta)
    copier = lam * alpha * m * q * q * T(k, n) if q >= theta else 0.0
    return lam * q * q * k * (k - 1) / 2 + k * eta * q * q + copier + c * (k - 1)


def best_k(m: float, delta: float, theta: float | None = None, **p) -> tuple[int, float, bool]:
    p = {**DEFAULT, **p}
    theta = p.pop("theta") if theta is None else (p.pop("theta"), theta)[1]
    costs = [(cost(k, m, delta, theta, **p), k) for k in range(1, p["k_max"] + 1)]
    c, k = min(costs)
    return k, c, p["Q"] / k < theta


def grid(ms=(0, 0.05, 0.1, 0.2, 0.5, 1, 2, 5), deltas=(0.5, 2, 4, 10, 30, 120), **p) -> pl.DataFrame:
    rows = []
    for d in deltas:
        for m in ms:
            k, c, stealth = best_k(m, d, **p)
            rows.append({"delta_s": d, "m": m, "k_star": k, "cost": c, "stealth": stealth})
    return pl.DataFrame(rows)


def check_lemmas(df: pl.DataFrame) -> dict:
    """Lemma 2: stealth is monotone in m (once stealth, stays stealth). Lemma 3: the stealth
    threshold m-bar is non-decreasing in delta."""
    ok_mono, mbar = True, {}
    for (d,), g in df.sort("m").group_by("delta_s", maintain_order=True):
        s = g["stealth"].to_list()
        ok_mono &= all(not a or b for a, b in zip(s, s[1:]))
        first = g.filter(pl.col("stealth"))["m"]
        mbar[d] = float(first.min()) if first.len() else math.inf
    ds = sorted(mbar)
    return {"stealth_monotone_in_m": ok_mono,
            "mbar_nondecreasing_in_delta": all(mbar[a] <= mbar[b] for a, b in zip(ds, ds[1:])),
            "mbar": mbar}


if __name__ == "__main__":
    df = grid()
    out = load_config().out_dir / "model_kstar.csv"
    df.write_csv(out)
    with pl.Config(tbl_rows=60):
        print(df.pivot(on="m", index="delta_s", values="k_star"))
    print(check_lemmas(df))
    print("benchmark k0* =", best_k(0, 0)[0])

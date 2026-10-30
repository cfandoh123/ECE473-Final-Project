"""Market metadata: archive snapshot joined with Gamma (createdAt and per-market feeSchedule).

Gamma: GET https://gamma-api.polymarket.com/markets?closed=true&condition_ids=... (4,000 req / 10 s).
Responses are cached under data/raw/gamma/ so reruns do not refetch.
"""
from __future__ import annotations

import datetime as dt
import json
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import polars as pl

from common.config import load_config
from common.fees import fallback_schedule

GAMMA = "https://gamma-api.polymarket.com/markets"
BATCH = 50


def _cache_path():
    p = load_config().data_dir / "raw" / "gamma"
    p.mkdir(parents=True, exist_ok=True)
    return p / "markets.jsonl"


def _load_cache() -> dict[str, dict]:
    p = _cache_path()
    if not p.exists():
        return {}
    out = {}
    for line in p.read_text().splitlines():
        r = json.loads(line)
        out[r["conditionId"]] = r
    return out


def _get(client: httpx.Client, ids: list[str], closed: str) -> list[dict]:
    params = [("condition_ids", c) for c in ids] + [("limit", str(len(ids) * 2)), ("closed", closed)]
    for attempt in range(5):
        try:
            r = client.get(GAMMA, params=params, timeout=30)
            if r.status_code == 429:
                time.sleep(2 ** attempt)
                continue
            r.raise_for_status()
            return r.json()
        except httpx.HTTPError:
            time.sleep(2 ** attempt)
    return []


def _fetch_batch(client: httpx.Client, ids: list[str]) -> list[dict]:
    """Closed markets first (almost all of the archive), then open ones for anything missing."""
    rows = _get(client, ids, "true")
    got = {m.get("conditionId") for m in rows}
    missing = [c for c in ids if c not in got]
    return rows + (_get(client, missing, "false") if missing else [])


def fetch_markets(condition_ids: list[str]) -> dict[str, dict]:
    """Gamma rows for these conditions, using and extending the local cache."""
    cache = _load_cache()
    todo = [c for c in condition_ids if c not in cache]
    keep = ("conditionId", "createdAt", "feesEnabled", "feeSchedule", "feeType", "slug", "endDate",
            "closedTime", "umaResolutionStatus", "outcomes", "clobTokenIds")
    if todo:
        batches = [todo[i:i + BATCH] for i in range(0, len(todo), BATCH)]
        with httpx.Client() as client, ThreadPoolExecutor(8) as ex, open(_cache_path(), "a") as f:
            for rows in ex.map(lambda b: _fetch_batch(client, b), batches):
                for m in rows:
                    r = {k: m.get(k) for k in keep}
                    if r["conditionId"] and r["conditionId"] not in cache:
                        cache[r["conditionId"]] = r
                        f.write(json.dumps(r) + "\n")
    return {c: cache[c] for c in condition_ids if c in cache}


def _ms(s: str | None) -> int | None:
    if not s:
        return None
    s = s.replace("Z", "+00:00")
    if s.endswith("+00"):          # closedTime comes as "2026-03-02 04:36:55+00"
        s += ":00"
    return int(dt.datetime.fromisoformat(s).timestamp() * 1000)


def _outcome(status, winner, label_1, label_2) -> int | None:
    """1 if outcome_seq 1 won, 0 if it lost. Binary markets: either side's label decides it."""
    if status != "resolved" or winner is None:
        return None
    if label_1 is not None:
        if winner == label_1:
            return 1
        if label_2 is None or winner == label_2:
            return 0
        return None
    if label_2 is not None:
        return 0 if winner == label_2 else 1
    return None


def build_markets(meta: pl.DataFrame, use_gamma: bool = True) -> pl.DataFrame:
    """meta: output of hf_backfill.market_rows(). Returns the `markets` contract table."""
    gamma = fetch_markets(meta["condition_id"].to_list()) if use_gamma else {}
    rows = []
    for r in meta.iter_rows(named=True):
        g = gamma.get(r["condition_id"], {})
        created = _ms(g.get("createdAt")) or r["opens_ts"]
        sched = g.get("feeSchedule") or None
        if sched is not None and g.get("feesEnabled"):
            rate, expo, src = float(sched.get("rate", 0)), float(sched.get("exponent", 1)), "gamma"
        elif g and g.get("feesEnabled") is False:
            rate, expo, src = 0.0, 1.0, "gamma"
        else:
            cd = dt.datetime.fromtimestamp(created / 1000, dt.timezone.utc).date()
            (rate, expo), src = fallback_schedule(r["scope"], cd), "fallback"
        outcome = _outcome(r["resolution_status"], r["winner"], r["label_1"], r["label_2"])
        tokens = [r["token_1"], r["token_2"]]
        if None in tokens and g.get("clobTokenIds"):
            ids = json.loads(g["clobTokenIds"])  # ordered as outcomes: index 0 = outcome_seq 1
            tokens = [tokens[0] or ids[0], tokens[1] or ids[1]]
        rows.append({
            "condition_id": r["condition_id"],
            "token_ids": tokens,
            "question": r["question"], "category": r["category"], "scope": r["scope"],
            "created_ts": created, "end_ts": r["end_ts"],
            "resolved_outcome": outcome,
            # The archive's resolved_at equals Gamma closedTime where both exist (checked on 113k
            # markets) but is missing for most Jan-Feb markets, so closedTime fills the gaps.
            "resolved_ts": (r["resolved_ts"] or _ms(g.get("closedTime"))) if outcome is not None else None,
            "fee_rate": rate, "fee_exponent": expo, "fee_source": src,
        })
    return pl.DataFrame(rows, infer_schema_length=None)

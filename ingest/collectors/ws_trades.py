"""RTDS activity firehose: the only wallet-identified push feed. Records every trade with a local
receive timestamp, which is what calibrates sub-block copy latency.

wss://ws-live-data.polymarket.com, subscribe {"topic": "activity", "type": "trades"}. Messages carry
proxyWallet, conditionId, asset, side, price, size, timestamp (s), transactionHash; the envelope
timestamp is the server send time (ms). Flushes one parquet file per `flush_s` to
data/raw/live/rtds/date=.../. Run continuously:  python -m ingest.collectors.ws_trades
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import time

import polars as pl
import websockets

from common.config import load_config

URL = "wss://ws-live-data.polymarket.com"
SUB = {"action": "subscribe", "subscriptions": [{"topic": "activity", "type": "trades"}]}


def _row(msg: dict, recv_ms: int) -> dict | None:
    p = msg.get("payload") or {}
    if msg.get("type") != "trades" or not p:
        return None
    return {"recv_ms": recv_ms, "server_ms": msg.get("timestamp"), "trade_ts": p.get("timestamp"),
            "wallet": str(p.get("proxyWallet", "")).lower(), "condition_id": p.get("conditionId"),
            "token_id": p.get("asset"), "outcome_index": p.get("outcomeIndex"), "side": p.get("side"),
            "price": p.get("price"), "size": p.get("size"), "slug": p.get("slug"),
            "tx_hash": p.get("transactionHash")}


def _flush(rows: list[dict]) -> None:
    if not rows:
        return
    d = dt.datetime.fromtimestamp(rows[0]["recv_ms"] / 1000, dt.timezone.utc).date()
    p = load_config().data_dir / "raw" / "live" / "rtds" / f"date={d}"
    p.mkdir(parents=True, exist_ok=True)
    pl.DataFrame(rows, infer_schema_length=None).write_parquet(p / f"{rows[0]['recv_ms']}.parquet")


async def run(duration_s: float | None = None, flush_s: float = 60.0) -> int:
    start, total = time.time(), 0
    while duration_s is None or time.time() - start < duration_s:
        try:
            async with websockets.connect(URL, open_timeout=15, ping_interval=20) as ws:
                await ws.send(json.dumps(SUB))
                buf, last = [], time.time()
                while duration_s is None or time.time() - start < duration_s:
                    raw = await asyncio.wait_for(ws.recv(), 60)
                    recv = int(time.time() * 1000)
                    if raw and raw.strip():
                        r = _row(json.loads(raw), recv)
                        if r:
                            buf.append(r)
                    if time.time() - last >= flush_s:
                        _flush(buf)
                        total += len(buf)
                        buf, last = [], time.time()
                _flush(buf)
                total += len(buf)
        except (websockets.ConnectionClosed, asyncio.TimeoutError, OSError) as e:
            print(f"reconnect after {type(e).__name__}")
            await asyncio.sleep(2)
    return total


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--duration", type=float, default=None, help="seconds; default runs forever")
    ap.add_argument("--flush", type=float, default=60.0)
    a = ap.parse_args()
    print(asyncio.run(run(a.duration, a.flush)), "trades recorded")

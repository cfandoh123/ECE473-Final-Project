# Copy trading on Polymarket (ECE 473, project 5b)

Does copying wallets selected by a skill test beat copying leaderboard, high-volume or random
wallets, after delay, fees and price impact? And how do leaders change behaviour once followed?
Project plan: `Polymarket Copy-Trading Project Plan.md`. Milestone I status: `report/milestone1.md`.
What is done and what is left: `STATUS.md` (update it with every change).

## Quick start

```bash
make setup          # .venv with Python 3.11 (uv)
make ingest         # ~13.6 GB archive download + backfill, Jan 1 - Apr 28 2026 (~10 min)
make scores         # wallet scores, FDR selection, persistence, power        (~5 min)
make behavior       # detector validation, parent orders, copy intensity, model
make sim            # copy backtest: 6 windows x 6 delays x 4 sizes, all baselines (~15 min)
make figures        # report/out/*.png + *.csv
make test           # 20 tests; RUN_NETWORK_TESTS=1 adds the raw-tape reconciliation
```

`make sample` builds only the 1-week sample (Mar 2-8) for fast iteration.

## Layout (owner)

| Package | Owner | What it does |
|---|---|---|
| `common/` | all | config, contract schemas, I/O, windows, `trade_return`, `fee`, `exec_price` |
| `ingest/` | Calvin | archive backfill, Gamma metadata, wallet map, reconciliation, live collectors |
| `skill/` | Erik | per-event wallet payoffs, two skill nulls, FDR selection, persistence, power |
| `sim/` | Erik | copy signals, vectorised engine, baselines, grid, capacity, bootstrap CIs |
| `behavior/` | Glen | parent orders, splitting metrics, detector validation, copy intensity, model |
| `report/` | all | figures script and milestone write-up |

All data lives under `data/` (gitignored): `raw/` (archive, Gamma cache, live recordings),
`clean/` (contract tables), `derived/` (stage outputs). Every derived table is rebuilt by a script.

## Conventions every stage relies on

* **Event axis.** Prices are `p_event` (the price of outcome 1); direction `d = +1` buys the event and
  `-1` sells it (same payoff as buying outcome 2 at `1 - p_event`). The maker of a fill trades
  `-d_taker`. A position's payoff is `d * shares * (V - p)`. This avoids tracking YES/NO inventory.
* **Trade return** (`common/returns.py`): `V` is the resolved outcome if the market resolves inside the
  window, else the last trade price before window end.
* **Fees** (`common/fees.py`): `fee = shares * rate * (p(1-p))^exponent`, takers only, with the
  per-market `feeSchedule` from Gamma (fixed at market creation). 99.7% of markets have a Gamma
  schedule; the rest use the dated fallback in `config.yaml`.
* **Timestamps** are UTC milliseconds; the archive resolves to the block (1 s), so the delay grid starts
  at 2 s (one block).

## Changes from the plan (agreed contracts, please review)

| Plan | Implemented | Why |
|---|---|---|
| `fills.tx_hash, log_index` | `fill_id` (hash of row + duplicate rank) | the archive's cleaned layer has no tx hash or log index |
| `fills.fee_usdc` from the chain | recomputed with `fee()` | the archive's fee field is 10% of shares on every row, not a USDC fee |
| `fills` + `p_event`, `d_taker`, `outcome_seq`, `scope` | added | event-axis accounting |
| `markets.fee_rate_by_date` | `fee_rate`, `fee_exponent`, `fee_source` | Gamma gives one schedule per market |
| `wallet_scores.p_value` | + `p_sign`, `p_fair`, MC versions | two nulls (research report); selection needs both |
| one-sided bootstrap by market | event-level sign-flip + fair-price nulls, saddlepoint tails | see `skill/tests.py`; BH over ~40k wallets needs p ~ 1e-6 |
| `/v1/leaderboard` | `/v2/leaderboard` | v1 is frozen since Sep 4, 2026 |
| No historical order book for Jan-Sep | Dome (to Apr 28) and Dubach (Feb 21-Apr 15) archives exist | access not yet confirmed; impact stays a placeholder |
| `model.tex` | `behavior/model/model.md` | renders on GitHub; convert for the paper |

## Live collectors (start on an always-on machine now)

```bash
0 * * * *  cd <repo> && .venv/bin/python -m ingest.collectors.leaderboard   # hourly, cron
.venv/bin/python -m ingest.collectors.books --loop      # top-200 markets every 5 s
.venv/bin/python -m ingest.collectors.ws_trades         # RTDS firehose with receive timestamps
```

Each was run once to verify it (32 leaderboard boards x 1,000 rows; ~90 trades/s on RTDS). They are
not running continuously yet: that needs the VM.

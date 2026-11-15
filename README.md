# Copy trading on Polymarket (ECE 473, project 5b)

Does copying wallets selected by a skill test beat copying leaderboard, high-volume or random
wallets, after delay, fees and price impact? And how do leaders change behaviour once followed?
Project plan: `Polymarket Copy-Trading Project Plan.md`. Write-ups: `report/milestone1.md`,
`report/milestone2.md`. What is done and left: `STATUS.md`.
What is done and what is left: `STATUS.md` (update it with every change).

## Quick start

```bash
make setup          # .venv with Python 3.11 (uv)
make ingest         # ~22 GB archive download + backfill, Jan 1 - Oct 31 2026 (~30 min)
make impact         # download ~26 days of archived books, fit the impact model (~20 min)
make scores         # wallet scores, FDR selection, persistence, power        (~40 min)
make behavior       # parents, splitting, copy intensity, leaderboard rebuild, event study, model
make sim            # copy backtest: 19 windows x 6 delays x 4 sizes, all baselines, overfitting, crowding
make figures        # report/out/*.png + *.csv
make test           # 28 tests; RUN_NETWORK_TESTS=1 adds the raw-tape reconciliation
```

`make sample` builds only the 1-week sample (Mar 2-8) for fast iteration.

## Layout (owner)

| Package | Owner | What it does |
|---|---|---|
| `common/` | all | config, contract schemas, I/O, windows, `trade_return`, `fee`, `exec_price` |
| `ingest/` | Calvin | archive backfill (v1 + v2), Gamma metadata, reconciliation, fee check, impact fit, live collectors |
| `skill/` | Erik | per-event wallet payoffs, two skill nulls, FDR selection, persistence, power |
| `sim/` | Erik | copy signals, vectorised engine, baselines, grid, capacity, bootstrap CIs, overfitting checks |
| `behavior/` | Glen | parent orders, splitting metrics, copy intensity, leaderboard rebuild, event study, model |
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
  per-market `feeSchedule` from Gamma (fixed at market creation). 99.8% of markets have a Gamma
  schedule; the rest use the dated fallback in `config.yaml`. On V2 days this reproduces 98-99.8% of
  the fees charged on-chain (`ingest/fee_check.py`).
* **Impact** (`common/execution.py`, fitted by `ingest/impact/fit.py`): the copier's extra cost for
  walking the book, `exp(a) (S/1000)^b (adv/1e5)^c`, with adv the market's previous-24 h volume.
* **Scope** is set from the market slug (`ingest/hf_backfill.scope_sql`): single-game sports slugs
  (`...-YYYY-MM-DD`) and crypto price markets with a horizon of at least a day.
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
| No historical order book for Jan-Sep | impact fitted on the public `Houroux/polymarket-l2-history` book archive (Jul 22-Oct 7), applied by trailing volume | the archive appeared after Milestone I; no Dome access needed |
| Fills after Apr 28 from Dune or our own indexer | public `TimeSeventeen/Polymarket-v2` archive (same layout as v1) | free, reconciles with its raw layer to 0.003%; Oct 29 rebuilt from the raw layer |
| Scope by category | scope by market slug | the v2 archive's `category_refined` is the raw tag, so categories are not comparable across sources |
| Period Jan 1 - Sep 30 | Jan 1 - Oct 31 | the plan's Milestone II item "extend fills through October" |
| Leaderboard event study on any board | sports board only (crypto as robustness) | the crypto rebuild does not match the site's crypto board (see `behavior/leaderboard_rebuild.py`) |
| `model.tex` | `behavior/model/model.md` | renders on GitHub; convert for the paper |

## Live collectors (optional since Milestone II)

The public book and trade archives now cover what the recorders were for, so the results no longer
depend on them. They remain useful for a longer leaderboard validation series.

```bash
0 * * * *  cd <repo> && .venv/bin/python -m ingest.collectors.leaderboard   # hourly, cron
.venv/bin/python -m ingest.collectors.books --loop      # top-200 markets every 5 s
.venv/bin/python -m ingest.collectors.ws_trades         # RTDS firehose with receive timestamps
```

Each was run once to verify it (32 leaderboard boards x 1,000 rows; ~90 trades/s on RTDS). The Oct 30
leaderboard snapshot is what the rebuilt leaderboard is validated against.

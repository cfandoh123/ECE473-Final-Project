# Polymarket Copy-Trading Project Plan

## Summary

We build one shared pipeline (trades → skill scores → copy simulator → results) with frozen interfaces between stages, so Calvin, Erik and Glen can work in parallel from day one. Milestone I is Thursday 10/29, so the first 48 hours go to the data contract, the live collectors and a toy end-to-end run.

Course constraints that shape the plan ([course page](https://web3.princeton.edu/elements-of-defi/)):

- The project is 30% of the grade and the report serves as the final exam; staff expect substantial coding and system building.
- AI is encouraged for the work, but the **introduction, findings and conclusion must be written without AI**. Keep a human-written draft of those three sections from the start.
- Presentation slots run 11/17, 11/19, 12/01 and 12/03. Milestone II (11/12) lands five days before the earliest slot, so treat 11/12 as feature freeze.
- Open question: report due date and length limit are not on the page — ask the TAs (Kaya Alpturer, Niusha Moshrefi) on Ed this week.

## Research question and hypotheses

Core question: after delay, fees and price impact, does copying wallets selected by a skill test beat copying leaderboard, high-volume or random wallets on out-of-sample weeks?

| ID | Hypothesis | Test | Owner |
| --- | --- | --- | --- |
| H1 | FDR-selected wallets keep positive returns in the following 2 weeks; leaderboard rank does not persist as well | Persistence table, formation vs evaluation window | Erik |
| H2 | Copying the FDR set beats the 5 baselines net of fees and impact | Paired difference of copy PnL vs each baseline, bootstrap CI | Erik |
| H3 | Copy profit decays with delay (1 s to 10 min) and vanishes past a capacity in USDC | Decay curve per delay; capacity where net PnL crosses zero | Erik + Calvin |
| H4 | Skilled leaders split orders more after first leaderboard appearance and when copying is heavier | Event study around first listing, placebo dates | Glen |

A negative result still counts: "skill survives in-sample but copying destroys it after 30 s" is a finding if the pipeline is clean.

## Pipeline

&#91;embedded content: pipeline · 3 sources, 4 stages, owners by colour\]

Calvin's tables and pricing functions feed one shared layer; Erik's simulator also takes Glen's copying-intensity metric, and both result tracks meet in the report.

## Shared contracts

These tables and functions are the only things stages share. Agree on them by Wednesday night; after that, change them only through a PR all three approve. Store everything as Parquet, partitioned by date, timestamps in UTC milliseconds.

| Table / function | Key columns or signature | Produced by | Used by |
| --- | --- | --- | --- |
| `fills` | tx\_hash, log\_index, block\_ts, maker, taker, token\_id, condition\_id, side, price, size\_shares, usdc\_notional, fee\_usdc | Calvin | Erik, Glen |
| `markets` | condition\_id, token\_ids, question, category, fee\_rate\_by\_date, end\_date, resolved\_outcome, resolved\_ts | Calvin | All |
| `wallet_map` | proxy\_wallet, owner\_eoa, first\_seen\_ts | Calvin | All |
| `book_snapshots` (live only) | ts, token\_id, bids\[\], asks\[\] | Calvin | Calvin (impact model) |
| `leaderboard_snapshots` | snapshot\_ts, window, category, rank, wallet, pnl, volume | Calvin (live), Glen (reconstructed history) | Glen, Erik |
| `wallet_scores` | window\_id, wallet, n\_trades, mean\_ret, t\_stat, p\_value, q\_value, selected | Erik | Erik, Glen |
| `fee(token_id, price, size, ts)` | returns USDC fee for a taker fill on that date | Calvin | Erik |
| `exec_price(token_id, side, size, ts)` | returns fill price at ts, including impact | Calvin | Erik |
| `parents` | wallet, token\_id, side, parent\_id, child\_count, start\_ts, end\_ts, total\_size | Glen | Glen, Erik |

Two definitions everyone must use identically:

- **Trade return:** a fill's return is measured to market resolution if it resolves inside the evaluation window, otherwise marked to the last trade price at window end. One function, `trade_return()`, in `common/`.
- **Wallet identity:** score the proxy wallet that appears on-chain, not the signing key. Note which side (maker or taker) the wallet was on, because Akey et al. find most gains go to makers, and a copier is almost always a taker.

## Code breakdown

Five packages, one per stage plus `common/`; every package reads and writes only the contract tables, so each can be tested on the 1-week sample alone. Stack: Python 3.11, polars or pandas + pyarrow, DuckDB for ad-hoc queries, statsmodels, joblib, httpx, websockets, pytest.

Full file-by-file spec with signatures, logic and edge cases: Repo deep dive

```text
copytrade/
  config.yaml            # windows, delay grid, size grid, fdr_q, seed, paths
  Makefile               # make ingest | scores | sim | behavior | figures
  common/                # shared contracts (all three review changes)
  ingest/                # Calvin
    collectors/
    impact/
  skill/                 # Erik
  sim/                   # Erik
  behavior/              # Glen
    model/
  report/
    figures/
  tests/
  data/                  # gitignored: raw/, clean/, derived/
```

### common/ — shared by everyone

| File | Key functions | What it does |
| --- | --- | --- |
| `config.py` | `load_config() -> Config` | Reads `config.yaml` into a frozen dataclass; the only place dates and grids live |
| `schemas.py` | `SCHEMAS`, `validate(df, name)` | pyarrow schema per contract table; every writer calls `validate` before saving |
| `io.py` | `read_table(name, start, end)`, `write_table(df, name)` | Parquet partitioned by date under `data/`; hides paths from everyone |
| `windows.py` | `make_windows(start, end, formation=28, eval=14, step=14)` | Returns the rolling formation/evaluation pairs; used by skill, sim and behaviour |
| `returns.py` | `trade_return(fills, markets, window)` | Return per fill: to resolution if it resolves inside the window, else to the last trade price at window end |
| `fees.py` | `fee(token_id, price, size, ts)` | Looks up category and fee regime for that date; applies Polymarket's taker formula; 0 for fee-free categories |
| `execution.py` | `exec_price(token_id, side, size, ts, mode)` | `historical`: VWAP of real fills in \[ts, ts + 30 s\] plus modelled impact. `live`: walks the recorded book |

### ingest/ — Calvin

| File | Key functions | What it does |
| --- | --- | --- |
| `onchain_backfill.py` | `pull_fills(block_start, block_end)` | Pulls exchange fill events by block range with checkpoints, so a crash resumes instead of restarting |
| `decode.py` | `decode_fill(event) -> row` | Turns asset IDs and raw amounts (USDC has 6 decimals) into token\_id, side, price, size. The exchange can log a match once per maker order and again for the taker: confirm and keep one view, or volume doubles |
| `gamma_markets.py` | `fetch_markets()` | Market metadata: token to condition map, category, end date, resolution |
| `wallet_map.py` | `build_wallet_map(fills)` | Proxy wallet to owner, first-seen time |
| `reconcile.py` | `check_volume(fills, published)` | Monthly volume vs published figures; fails the build if off by more than 2% |
| `collectors/leaderboard.py` | `snapshot()` | Hourly cron on `/v1/leaderboard` for every window and category |
| `collectors/ws_trades.py` | `run()` | Websocket trade stream with local receive timestamps (needed for sub-block delays) |
| `collectors/books.py` | `snapshot(top_n=200)` | Order book every few seconds for the top markets by volume |
| `impact/fit.py` | `fit_impact(books, fills)` | Fits price move as a function of order size over visible depth; saves parameters |
| `impact/model.py` | `impact(token_id, side, size, ts)` | Applies the fitted model; called by `common/execution.py` |

Run the three collectors on an always-on machine (a small cloud VM), not a laptop, and alert on gaps.

### skill/ — Erik

| File | Key functions | What it does |
| --- | --- | --- |
| `wallet_returns.py` | `wallet_trades(window)` | Per-wallet trade returns in the formation window; drops wallets under 20 resolved trades |
| `tests.py` | `skill_pvalue(returns, markets)` | One-sided test of mean return > 0 with bootstrap resampling by market |
| `fdr.py` | `benjamini_hochberg(pvals, q)` | Returns q-values and the selected set |
| `select.py` | `score_window(window) -> wallet_scores` | Runs the three above for one window and writes `wallet_scores` |
| `persistence.py` | `persistence_table(scores)` | Selected vs leaderboard wallets: return in the next window |

### sim/ — Erik

| File | Key functions | What it does |
| --- | --- | --- |
| `signals.py` | `copy_signals(leaders, window)` | Leader fills in the evaluation window become copy orders (token, side, ts, leader size) |
| `engine.py` | `CopySimulator(delay, size_usdc).run(signals)` | Event loop: fills each signal at ts + delay with `exec_price` and `fee`, mirrors leader sells, settles at resolution or window end |
| `portfolio.py` | `ledger_to_pnl(ledger)` | Net PnL, return on capital, drawdown, number of trades |
| `baselines.py` | `no_trade`, `buy_and_hold`, `random_wallets(n=1000)`, `leaderboard_top(k)`, `top_volume(k)` | Every baseline emits signals that run through the same engine, so costs are identical |
| `grid.py` | `run_grid(delays, sizes)` | Parallel runs over delay x size x window (joblib) |
| `capacity.py` | `capacity(results)` | Largest size where net PnL stays above 0 |
| `stats.py` | `bootstrap_ci(results)` | CIs for each strategy and for its difference vs each baseline |

### behavior/ — Glen

| File | Key functions | What it does |
| --- | --- | --- |
| `parents.py` | `detect_parents(fills, gap_s)` | Groups same wallet, token and side fills within `gap_s` into parent orders; writes `parents` |
| `split_metrics.py` | `split_metrics(parents)` | Per wallet-week: children per parent, size dispersion, spacing |
| `synthetic.py` | `inject_splits(fills)`, `detector_recall(gap_s)` | Plants known splits in real data to pick `gap_s` and report precision and recall |
| `copy_intensity.py` | `followers(fills, leader, window_s=60)` | Distinct wallets trading the same token and side right after a leader fill |
| `leaderboard_rebuild.py` | `rebuild(fills, period)`, `validate(live_snapshots)` | Recreates historical ranks from fills; checks against live snapshots |
| `event_study.py` | `first_listing(ranks)`, `did(metrics, controls)` | Difference-in-differences with wallet and week fixed effects vs matched never-listed skilled wallets |
| `placebo.py` | `placebo_dates(n)` | Re-runs the event study on fake listing dates |
| `model/` | `model.tex`, `simulate.py` | The leader–copier model and an optional numerical illustration of its predictions |

### Run order

1. `make ingest` — backfill, decode, markets, wallet map, reconcile
2. `make scores` — windows, trade returns, skill tests, FDR, persistence
3. `make behavior` — parents, metrics, intensity, leaderboard rebuild, event study (needs only step 1)
4. `make sim` — signals, grid over delays and sizes, baselines, capacity, CIs (needs steps 1–2 and the impact fit)
5. `make figures` — every report figure from `report/figures/*.py`

### Must-have tests

- [ ] No double-counted fills: total volume on a known day matches an independent count
- [ ] No look-ahead: changing evaluation-window data leaves `wallet_scores` unchanged
- [ ] `fee()` returns 0 for fee-free categories and before each regime's start date
- [ ] `exec_price()` worsens as size or delay grows on a fixed book
- [ ] Detector recovers at least 90% of injected splits at the chosen gap
- [ ] Same seed in `config.yaml` gives identical random-wallet baselines

## Method decisions to lock now

Six choices will silently break comparisons if each person makes them differently. Proposed defaults below; argue on Wednesday, then freeze.

| Issue | Why it matters | Proposed default |
| --- | --- | --- |
| No historical order book for Jan–Sep | "Prices available at execution" cannot come from a past book | Fill at the VWAP of real fills in the 30 s after t + delay; add impact from a model fitted on live book snapshots (Oct 28 onward). State this limit in the report |
| 1 s delay is below block resolution | On-chain timestamps are per Polygon block (about 2 s), so a 1 s copy cannot be timed from history | Historical grid starts at 1 block: 1 block, 10 s, 30 s, 1 min, 5 min, 10 min. Sub-block delays only on the live websocket sample |
| Fees changed mid-sample | Taker fees began on 15-min crypto in January, sports on Feb 18, and most categories on Mar 30 2026; geopolitics stayed fee-free ([Polymarket docs](https://docs.polymarket.com/polymarket-learn/trading/maker-rebates-program), [Sacra](https://www.sacra.com/c/polymarket/)) | `fee()` keyed on category and date; copier always pays taker fee. Verify each regime against the live `/fee-rate` endpoint |
| No historical leaderboard | Glen's event study needs each wallet's first listing date; live snapshots only start this week | Rebuild the leaderboard from `fills` with the site's own rule (PnL over the same window), check it against current live snapshots and archived page captures |
| Thousands of wallets tested | Some will look skilled by luck | Minimum 20 resolved trades in formation window; Benjamini–Hochberg at q = 0.10; bootstrap by market, since trades in one market are correlated |
| Volume definition | Reported volume counts $1 face value per share, about double the USDC that changes hands ([Pine Analytics](https://pineanalytics.substack.com/p/polymarket-fee-rollout)) | Calvin's 2% check compares like with like: shares vs shares, USDC vs USDC |

Also decide: copier exits when the leader sells (else holds to resolution); split, merge and convert events that change a position outside the order book are logged but excluded from v1.

## Workstreams

Each person owns one stage and codes against the contracts above, using a 1-week sample (e.g. Mar 2–8) until the full backfill lands. Nobody waits on anybody.

### Calvin — data layer

Milestone I (10/29)

- [ ] Start live collectors today, since each lost day is gone: leaderboard every hour (all windows and categories) via the Data API `/v1/leaderboard`; CLOB websocket trades; book snapshots every few seconds for the top \~200 markets by volume
- [ ] Backfill on-chain fills Jan 1–Sep 30 (subgraph or Dune export; the Data API's paging is too slow for full history), dedupe on tx\_hash + log\_index
- [ ] Join market metadata from the Gamma API: category, end date, resolution
- [ ] Reconcile monthly volume within 2% of published figures (same volume definition)
- [ ] Ship `fee()` v1 and the 1-week sample to the shared bucket by Wednesday night

Milestone II (11/12)

- [ ] Extend `fills` through October
- [ ] Fit the impact model from live snapshots (price move vs order size and depth); ship `exec_price()`

### Erik — skill selection and simulator

Milestone I (10/29)

- [ ] Implement `trade_return()` and score wallets per rolling window (4 weeks formation, step 2 weeks)
- [ ] p-values, BH selection, persistence table (selected wallets' returns in the next window vs leaderboard wallets')
- [ ] Baselines: no trade, buy-and-hold, 1,000 random wallet draws matched on trade count. Open question: define buy-and-hold precisely (equal weight on all markets open at window start?)

Milestone II (11/12)

- [ ] Event-driven simulator: each leader fill → copier order at t + delay, priced by `exec_price()`, charged `fee()`
- [ ] Add leaderboard and top-volume baselines; run the delay × size grid; find capacity; bootstrap CIs by market

### Glen — model and behaviour

Milestone I (10/29)

- [ ] Write the leader–copier model: leader with a private signal, copiers of mass m arriving after delay δ, leader chooses how finely to split. State testable predictions, e.g. copy profit falls with δ; splitting rises with m and after disclosure; splitting falls as disclosure delay grows
- [ ] Splitting detector: group same wallet, token and side fills within a gap g into parent orders; output child count, size dispersion, spacing. Validate by injecting synthetic splits into real data and checking recall
- [ ] Copying-intensity metric: distinct wallets trading the same token and side within 60 s after a leader fill (also feeds Erik's H3)

Milestone II (11/12)

- [ ] Rebuild historical leaderboard; get each wallet's first listing date
- [ ] Event study: splitting before vs after first listing, against matched skilled wallets never listed (difference-in-differences)
- [ ] Placebo run on fake listing dates; split results by copying intensity

## Timeline

&#91;embedded content: timeline · Oct 27 to Dec 3\]

Our exact presentation slot is not yet known; plan for 11/17 until assigned.

Next 48 hours, before Milestone I:

1. Tonight: 30-minute call to agree the contracts and method defaults above; create the repo and `config.yaml`.
2. Tonight: Calvin starts all three live collectors.
3. Wednesday: Calvin ships a 1-week `fills` sample; Erik and Glen build their stage on it.
4. Wednesday night: toy end-to-end run (sample → scores → one copy delay → one number), however rough.
5. Thursday: each person submits their Milestone I items plus one paragraph on what is blocked.

## Team process

- **Repo:** one GitHub repo, folders `ingest/` (Calvin), `skill/` and `sim/` (Erik), `behavior/` (Glen), `common/` (contracts, `trade_return()`, `fee()`), `report/`. Branch per task, PR into `main`, one reviewer from another stage.
- **Data:** raw pulls are never edited; every derived table is rebuilt by a script, so anyone can regenerate it. Large files live in a shared bucket or Drive folder, not in git.
- **Config:** one `config.yaml` holds the window dates, delay grid, size grid, FDR q and random seed. No hard-coded dates in code.
- **Check-ins:** 15 minutes on Mon and Thu after lecture; each person says what shipped, what they need from someone else, and any change to a contract.
- **Writing:** each person keeps a running methods note for their stage (AI help allowed). The introduction, findings and conclusion are written by us without AI, per the course rule; draft them early and keep the history.
- **Figures:** every figure is made by a script in `report/figures/`, so reruns after a data fix update the report.

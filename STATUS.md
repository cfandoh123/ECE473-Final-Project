# Project status

Last updated: Nov 8, 2026

This file is our single record of what is done and what is left. Update it in the same commit as the work: tick the task, add a line to the change log, and change the date above.

Deadlines: Milestone II (feature freeze) Nov 12, slides Nov 17, paper Dec 15.

## Shared pipeline

The full pipeline runs end to end on Jan 1 – Apr 28, 2026, from raw fills to copy-trading results.

**Done**

- We agreed the shared data tables and keep all dates and settings in `config.yaml`.
- One command per stage rebuilds everything (`make ingest`, `scores`, `behavior`, `sim`, `figures`).
- The test suite passes (18 tests, plus one network test that runs on request).
- The Milestone I write-up is in `report/milestone1.md`, with figures in `report/out/`.

**Left**

- [ ] Rerun every stage and regenerate all figures once the fitted impact model lands.
- [ ] Each person writes a short methods note for their stage.
- [ ] We write the introduction, findings and conclusion ourselves, without AI.

## Calvin: data layer

The trade data for Jan 1 – Apr 28 is complete and checked. Later months, the impact model and continuous recording are still open.

**Done**

- Fills for Jan 1 – Apr 28 come from the public Polymarket-v1 archive: 59.4M fills in our scope, worth $5.48B.
- The cleaned fills match the raw on-chain record to within 0.0003% on the days we checked.
- Market metadata comes from Gamma, with fee schedules for 99.7% of 302,187 markets and outcomes for 98.2%.
- The fee function charges each market's own taker fee.
- The leaderboard, order-book and trade-stream recorders are written and were each run once on Oct 30.

**Left**

- [ ] Decide between a Dune export and our own indexer for fills after Apr 28, when the archive stops.
- [ ] Pull fills for Apr 28 – Sep 30.
- [ ] Put the three recorders on an always-on cloud machine, since every unrecorded hour is lost.
- [ ] Confirm access to the Dome order-book archive.
- [ ] Fit the price-impact model on recorded books and replace the placeholder in `config.yaml`.

## Erik: skill selection and copy simulator

Skill selection and a first full copy backtest are done. The backtest still needs the fitted impact model and the final statistics.

**Done**

- Wallets are scored in six rolling windows (4 weeks to select, then 2 weeks to test).
- A wallet is selected only if it passes two luck tests with false-discovery control at 10%. Market makers are excluded.
- The persistence table compares selected, top-PnL, top-volume and all wallets in the following window.
- A power analysis shows how large an edge a wallet needs to be detected.
- The copy simulator runs every strategy through the same delay, fee and price rules, over 6 delays (2 s to 10 min) and 4 sizes ($10 to $10k).
- All five baselines are in: no trade, passive buying, random wallets, top-PnL and top-volume.

**Left**

- [ ] Rerun the backtest with the fitted impact model.
- [ ] Estimate capacity, the largest size at which copying still breaks even.
- [ ] Add bootstrap confidence intervals for each strategy minus each baseline, by window.
- [ ] Decide whether to loosen selection (q = 0.2, or only wallets with at least 100 events), given the low power.
- [ ] Check whether copying maker-side or taker-side leader trades gives a stable difference.

## Glen: model and behavior

The model, the splitting detector and the copying metric are done on the full sample. The leaderboard rebuild and the event study are next.

**Done**

- The leader–copier model is written up in `behavior/model/model.md` with three testable predictions, and its results are checked numerically.
- The splitting detector finds 98.7% of planted split orders at a 60-second gap, with 82% purity.
- The detector has run on all fills: 56.4M parent orders, 18.6% of them split.
- Copying intensity is measured for each leader group. Top-PnL leaders draw about 10 times as many followers as random wallets.

**Left**

- [ ] Rebuild the historical leaderboard from fills to find each wallet's first listing date.
- [ ] Check the rebuilt leaderboard against our live snapshots.
- [ ] Run the event study of splitting before and after first listing, against similar wallets that were never listed.
- [ ] Run the placebo version on fake listing dates, including Apr 28.
- [ ] Measure parent-order duration, as the model's "race" case predicts.

## Current results

Skilled wallets exist and stay profitable, but copying them has lost money in every setting so far. All copy numbers are preliminary until the impact model is fitted.

- The test selects 9–23 wallets per window out of 35–44k.
- Selected wallets make money in the following window in all 6 windows (+0.1% to +4.7%).
- Copying them at $100 per trade returns −4.1% at a 2-second delay and −10.6% at 10 minutes.
- Copying top-PnL or top-volume wallets does about the same (−3.5% and −3.6% at 2 seconds).
- The copier pays 1.5–3.7¢ per share more than the leader did, which wipes out the leader's edge.

Full tables are in `report/milestone1.md`.

## Change log

Newest first. One line per change.

| Date | Who | What changed |
| --- | --- | --- |
| Nov 8 | Glen | Added this status file. No new code since the Oct 30 commit. |
| Oct 30 | All | Committed the Milestone I pipeline, results and write-up. |
| Oct 29 | All | Submitted the Milestone I update. |

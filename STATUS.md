# Project status

Last updated: Nov 12, 2026

This file is our single record of what is done and what is left. Update it in the same commit as the work: tick the task, add a line to the change log, and change the date above.

Deadlines: Milestone II (feature freeze) Nov 12, slides Nov 17, paper Dec 15.

## Shared pipeline

The full pipeline runs end to end on Jan 1 – Oct 31, 2026, from raw fills to copy-trading results and the event study. Milestone II is feature-complete.

**Done**

- We agreed the shared data tables and keep all dates and settings in `config.yaml`.
- One command per stage rebuilds everything (`make ingest`, `impact`, `scores`, `behavior`, `sim`, `figures`).
- The test suite passes (28 tests, plus one network test that runs on request).
- Write-ups: `report/milestone1.md` (Jan – Apr) and `report/milestone2.md` (Jan – Oct, current numbers), with figures in `report/out/`.
- Every stage was rerun on Jan 1 – Oct 31 with the fitted impact model.

**Left**

- [ ] Each person writes a short methods note for their stage (AI help allowed).
- [ ] We write the introduction, findings and conclusion ourselves, without AI.
- [ ] Slides for Nov 17.

## Calvin: data layer

**Done**

- Fills for Jan 1 – Oct 31 come from two public archives: Polymarket-v1 (to Apr 28) and Polymarket-v2 (from Apr 28). 156.5M fills in our scope, worth $14.45B.
- The cleaned fills match the raw on-chain record to within 0.003% on every day checked, before and after the Apr 28 cutover.
- The v2 archive is missing Oct 29; that day is rebuilt from the raw layer.
- Scope is now set from the market slug, so it means the same thing in both archives.
- Market metadata comes from Gamma: fee schedules for 99.8% of 1.21M markets, outcomes for 94.3%.
- Our fee function reproduces 98–99.8% of the fees actually charged on-chain.
- The price-impact model is fitted on archived order books (Jul 22 – Oct 7) and replaces the placeholder.
- The leaderboard, order-book and trade-stream recorders work. They are no longer needed for the results.

**Left**

- [ ] Methods note: data sources, reconciliation, fee check, impact fit.
- [ ] Optional: run the leaderboard recorder for a week, to validate the rebuilt leaderboard on more than one snapshot.

## Erik: skill selection and copy simulator

**Done**

- Wallets are scored in 19 rolling windows (4 weeks to select, then 2 weeks to test).
- A wallet is selected only if it passes two luck tests with false-discovery control at 10%. Market makers are excluded.
- Two robustness rules run alongside: q = 0.20, and the same test on wallets with 100+ events only.
- The persistence table compares all selection rules in the following window.
- The power analysis shows how large an edge a wallet needs to be detected.
- The copy backtest covers 19 windows, 6 delays and 4 sizes, every baseline, and the fitted impact model.
- Capacity, bootstrap CIs by market (each strategy, and selected minus each baseline), maker vs taker signals, a window-level stationary bootstrap, deflated Sharpe, PBO and the crowding regression (model prediction P3) are all in.

**Left**

- [ ] Methods note: selection tests, power, simulator, inference.

## Glen: model and behavior

**Done**

- The leader–copier model is written up in `behavior/model/model.md` with three testable predictions, checked numerically.
- The splitting detector finds 98.7% of planted split orders at a 60-second gap; it has run on all fills (145.2M parent orders, 19.3% split).
- Splitting outcomes now include parent duration and the share of children under the $10 copy threshold.
- The historical leaderboard is rebuilt daily from fills for sports and crypto. The sports board matches the recorded site board well; the crypto board does not, so the event study uses sports.
- The event study, two placebos, an any-board robustness check and the copying-intensity split are done.

**Left**

- [ ] Methods note: detector, leaderboard rebuild, event study.
- [ ] Decide, as a team, which model regime the event-study signs support.

## Current results

Full tables are in `report/milestone2.md`.

- The test selects 8–66 wallets per window out of 25–47k.
- Selected wallets make money in the following window in all 19 windows (+3.8% pooled), well above top-PnL (+1.0%) and top-volume (+0.8%) wallets.
- Copying loses money for every strategy at every delay and size: −4.8% for selected wallets at a 2-second delay and $100, −11.5% at 10 minutes. Capacity is zero.
- Once copied, selected wallets beat random wallets (+5.8 points) and passive buying (+7.4), but not the top-PnL leaderboard set (−0.1, CI includes zero). No selection rule reliably beats the others (PBO 0.94).
- Wallets that draw more followers are not worse to copy, once their own performance is controlled for.
- After a wallet first reaches the sports top 20, it splits fewer of its orders (−3.5 points) into fewer pieces (−10%), and more of its pieces fall under $10 (+2.3 points). Both placebos are null.

## Change log

Newest first. One line per change.

| Date | Who | What changed |
| --- | --- | --- |
| Nov 12 | All | Milestone II: fills through Oct 31 (v2 archive), slug scope, fitted impact, fee check, robustness rules, overfitting checks, leaderboard rebuild, event study. All results rerun; write-up in `report/milestone2.md`. |
| Nov 8 | Glen | Added this status file. No new code since the Oct 30 commit. |
| Oct 30 | All | Committed the Milestone I pipeline, results and write-up. |
| Oct 29 | All | Submitted the Milestone I update. |

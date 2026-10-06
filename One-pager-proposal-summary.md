# Copy Trading on Polymarket: Does Skill Survive Copying?

**Team:** [Member A], [Member B], [Member C] · ECE 473, Fall 2026 · Project 5b

**Objective and main result.** Polymarket exposes every wallet's trades and 366 GitHub copy-bot repositories mirror them, yet no neutral study measures how much leader edge a follower keeps. **We show that selecting leaders by an FDR-controlled, event-level skill test improves out-of-sample net copy-trading PnL, after detection latency, slippage and fees, over naive top-N leaderboard copying and random-wallet copying**, and that this margin decays with latency and copied capital.

**Scope.** Polymarket binary Sports (single-game) and Crypto (horizon ≥ 1 day) markets created from Jan 1 and resolved by Sep 30, 2026, excluding 5- and 15-minute crypto series; results split at the Mar 30 fee change and Apr 28 CLOB V2 cutover. *Stretch goals:* disclosure-delay counterfactual, multi-leader portfolio, Kalshi comparison.

**Data.** *Fills by wallet:* public Polymarket-v1 archive (1.20B fills to Apr 28, 2026), then Dune or our own Polygon indexer. *Rate limits:* Data API v2, no authentication, 300 requests/10 s on `/v2/trades`, 200 on `/v2/positions`. *User identification:* a trader is a proxy-wallet address shared by on-chain fills, the API and public profiles (Kalshi exposes no trader IDs); we snapshot the leaderboard daily because it keeps no history. *Execution:* live order-book recording calibrates an impact model; taker fee = shares × rate × p(1−p), rate 0.07 crypto, 0.05 sports.

**Literature.** Apesteguia et al. (2020) show in the lab that a copy button raises riskiest-asset holding from 32.5% to 65%, because rankings reward luck. Copying top-return leaders loses after costs (Dorfleitner et al. 2018) and followed leaders change behavior (Pelster & Hofmann 2018). Tsang & Yang (2026) document whale concentration in Polymarket's on-chain ledger; Gómez-Cram et al. (2026) find 3.2% of accounts skilled, whose skill persists while PnL rank does not; Akey et al. (2026) find the top 1% take 76.5% of gains, mostly as makers. In theory, disclosed insiders add noise (Huddart et al. 2001), leaders randomize against back-runners (Yang & Zhu 2020), and prediction-market traders bluff (Chen et al. 2010). *Gap:* no paper measures a copy rule's latency decay or capacity, or models leader obfuscation.

**Method and baselines.** Rank wallets over 4 weeks by sign-randomization p-values with FDR control, then copy them for 2 weeks (17 tests) with 1 s–10 min latency, book-walking fills and fees; scale copied size to find capacity. *Baselines:* no-trade; passive buy-and-hold; 1,000 random-wallet copy portfolios (luck); top-N PnL leaderboard; top-N volume. *Theory:* a Stackelberg disclosure game predicting that leader order splitting rises with copier count and falls with disclosure delay, tested by an event study around first leaderboard appearance.

| Schedule | Concrete goals by owner (A = data, B = statistics and backtest, C = theory) |
|---|---|
| **I, Oct 29** | **A:** Jan–Sep fill table within 2% of published counts; leaderboard, trade and book recorders live. **B:** wallet skill p-values, FDR leader set, persistence table; no-trade, passive and random baselines. **C:** written game model; order-splitting code. |
| **II, Nov 12** | **A:** fills through October; calibrated impact model. **B:** full backtest against all five baselines across latencies, capacity curve, bootstrap confidence intervals. **C:** event-study estimates with placebo checks. |

**References.** Apesteguia et al., *Mgmt. Sci.* 66; Tsang & Yang, arXiv:2603.03136; Gómez-Cram et al., SSRN 6617059; Akey et al., SSRN 6443103; Dorfleitner et al., *QREF* 70; Pelster & Hofmann, *JBF* 94; Huddart et al., *Econometrica* 69; Yang & Zhu, *RFS* 33; Chen et al., *Algorithmica* 58

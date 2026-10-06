# Timeline & Logistics:

**TODOs**

- [x] ~~**09/22 – Form groups. Groups should have 2–3 students. If you don't have a group by this date, we'll match you randomly.**~~  
- [ ] ~~**09/29 – Choose your project. If your idea isn't on the list of proposed ideas, submit a half-page proposal covering motivation, objective, and evaluation.**~~  
- [ ] **10/06 – One-pager. Include a brief literature review and a project schedule. The schedule should list concrete goals for both milestones and what each team member is responsible for.**  
- [ ] **10/29 – Milestone I due.**  
- [ ] **11/12 – Milestone II due.**  
- [ ] **11/17 – Presentation slides due. Presentations begin. Presentation slots will be assigned randomly.**  
- [ ] **12/15 – Final paper due.**

**We'll release the submission form for each deliverable (project selection, one-pager, and each milestone) during the week it's due.**

# Project Ideas:

## 1.)Domain Specialized Market making for Prediction markets

### 1a.) Domain specialized Market makers 

**Motivation:** Prediction markers provide markets in a wide variety of domains such as politics, sports, weather, etc., each with its own information sources, dynamics, and forecasting structure. Specialized odds and forecasting models are well developed in sports, but prediction-market makers generally use similar market-making mechanisms across domains despite large differences in the underlying forecasting problem.  
**Objective:** Build a specialized market maker for a domain of your choice, such as a particular sport, weather, politics, crypto, or macroeconomics. Develop a domain-specific forecasting model and compare its prices and market-making performance against appropriate strawman or general-purpose forecasting models.  
**Evaluation:** Design a rigorous historical backtest with clearly defined forecasting and market-making metrics, such as Brier/log loss, calibration, spread, PnL, and tail risk. Evaluation will emphasize backtest validity, out-of-sample performance, and improvement over baselines; theory is expected only where the proposed mechanism requires a tractability, loss, or capital-efficiency result.  
**References**: [Kalshi Liquidity Provider Program](https://kalshi.com/regulatory/liquidity-provider-program); [ParlayMarket: Automated Market Making for Parlay-style Joint Contracts](https://arxiv.org/abs/2603.22596). [Feil & Nendel, *Optimal Market Making in Prediction Markets*](https://arxiv.org/abs/2607.17991); 

### 1b.) Correlation across domains 

**Motivation:** Prediction markets generate continuously updated probability estimates across a very large state space, but venues largely treat individual markets as separate contracts rather than exposing a systematic model of dependencies across domains. Discovering relationships \- for example between political events, macroeconomic outcomes, crypto prices, weather, or other markets \- could reveal common drivers and provide information that improves forecasting beyond any individual market.  
**Objective**: Build a system that uses time-series data from prediction markets to discover statistically meaningful relationships across events in different domains. Use market data to identify candidate dependencies, distinguish persistent correlation from plausible causal relationships using temporal structure and external evidence, and test whether the discovered relationships improve forecasts of related markets.  
**Evaluation**: Evaluate the system on held-out historical data using relationship-discovery precision, statistical robustness, forecasting improvement, and economic value in a backtest. Strong projects should demonstrate several interpretable cross-domain relationships, test whether they survive alternative specifications and time periods, and quantify how much incorporating those relationships improves prediction relative to independent-market baselines.  
**References**: [Capponi, Gliozzo & Zhu, *Semantic Trading: Agentic AI for Clustering and Relationship Discovery in Prediction Markets*](https://arxiv.org/abs/2512.02436); [Rana et al., *ParlayMarket: Automated Market Making for Parlay-style Joint Contracts*](https://arxiv.org/abs/2603.22596).

## 2.)Who decides what is true 

### 2a.)  Is resolution risk priced? 

**Motivation:** Disputed Polymarket markets have already involved roughly \$972 million of trading volume in the published dispute dataset.   
**Objective:** Students build a matched incident dataset and test whether ex-ante ambiguity or eventual dispute status predicts spread, depth, coherence deviations, settlement residuals, post-event trading, or the economics of escalation bonds.  
**Evaluation:** The paper should separate event truth from oracle adjudication; experiments should pre-register matching or regression specifications and report a resolution-risk premium with confidence intervals or a well-powered null; a theory extension may model when a dispute-bond ladder deters manipulation relative to the value at stake.  
**References:** [Wen, Zhou & Huang, arXiv 2604.15674](https://arxiv.org/abs/2604.15674); [Do prediction markets price events or adjudication?, Economics Letters 2026](https://doi.org/10.1016/j.econlet.2026.113176); [UMA DVM 2.0 documentation](https://docs.uma.xyz/using-uma/voting-walkthrough/dvm-2.0).

### 2b.) Off-the-shelf LLMs as Market Resolvers

**Motivation:** Current evidence shows a sharp asymmetry: web-enabled LLMs can reproduce UMA's final vote on disputed markets at high rates after a dispute is known, yet predicting in advance which questions will be disputed remains near chance, and agreement with the vote is not the same as agreement with independently adjudicated fact.   
**Objective:** Students create a human-adjudicated benchmark for contested questions, rerun several frontier and open models, and measure both post-hoc resolution quality and ex-ante ambiguity detection across sports, politics, crypto, and other domains.  
**Evaluation:** The paper should report agreement-with-vote versus agreement-with-fact, calibration, abstention coverage, category breakdowns, and inter-annotator disagreement; experiments must freeze evidence by date to prevent leakage, and no new theory is required unless students formalize irreducible ambiguity or selective prediction guarantees.  
**References:** [Wen, Zhou & Huang, arXiv 2604.15674](https://arxiv.org/abs/2604.15674); [Kota, Multi-Agent AI Oracle Systems, arXiv 2605.30802](https://arxiv.org/abs/2605.30802); [Chainlink Prediction Markets oracle overview](https://chain.link/use-cases/prediction-markets).

### 2c.) A custom selective and attested oracle 

**Motivation:** Naive LLM committees do not automatically solve oracle reliability because model errors are correlated and deliberation can propagate confident mistakes, while selective routing already suggests that abstaining on hard cases can trade coverage for much higher accuracy  
**Objective:** Students design a three-tier oracle that auto-resolves only when a calibrated confidence rule is met, escalates disagreement or annulment candidates to a stronger process or human panel, and optionally attests the exact model and evidence pipeline using confidential-compute or verifiable-execution primitives.  
**Evaluation:** The paper should include a threat model; experiments should report a risk-coverage curve, human-escalation rate, latency and cost, plus adversarial prompt-injection or poisoned-evidence success rates; theory is valuable if it yields a finite-sample error guarantee for abstention rather than a tuned threshold.   
**References:** [Kota, arXiv 2605.30802](https://arxiv.org/abs/2605.30802); [Wen, Zhou & Huang, arXiv 2604.15674](https://arxiv.org/abs/2604.15674); [Chainlink Runtime Environment prediction-market overview](https://chain.link/blog/chainlink-cre-prediction-markets); [JudgeDeceiver, CCS 2024](https://dl.acm.org/doi/10.1145/3658644.3690291).

## 3.) New Instruments derived from Event Contracts

### 3a.) Insurance contracts from Event-contract primitives

**Motivation:** Prediction markets already trade contracts on events that are directly relevant to insurance, such as temperature, rainfall, hurricanes, or other catastrophes. But an insurance policy usually has a richer payoff, for example, a farmer may want coverage that pays progressively as rainfall falls below a threshold, rather than a binary contract that pays \$1 if rainfall is below 20 inches. Can a portfolio of event contracts be used as the building blocks for such insurance products?  
**Objective:** Design an insurance derivative layer on top of existing event contracts. Define the insurance payoff, settlement rules, and required portfolio of underlying prediction-market contracts, and study which types of insurance exposures can be replicated well and which require new contracts or market mechanisms.  
**Evaluation:** The project should identify a real exposure and settlement rule; experiments should build an executable replicating portfolio using bid/ask prices and decompose hedge error into binning, geography, settlement source, liquidity, and capital cost; theory is useful for spanning bounds or an optimal parametric payout but is not required for a strong empirical basis-risk result.  
**References:** [Luo, Prediction Markets as Weather Hedges, SSRN 7138562](https://ssrn.com/abstract=7138562); [Ross, Options and Efficiency, 1976](https://doi.org/10.2307/1886087); [Breeden & Litzenberger, 1978](https://doi.org/10.1086/296025); [Gurkaynak & Wolfers, NBER 11929](https://www.nber.org/papers/w11929).

### 3b.) Futures from Event-Contract Primitives

**Motivation:** Event markets increasingly list related contracts across multiple expiries, but each individual contract disappears once its event resolves. For example, a macro fund may want continuous exposure to the probability that the Federal Reserve cuts rates within the next three meetings; today it would need to repeatedly trade separate event contracts as each meeting passes. A derivative layer could combine and roll these contracts into a continuous product, similar to how traditional futures and constant-maturity indices are built from expiring contracts.  
**Objective:** Design a futures or term-structure derivative layer on top of event contracts. For example, construct a constant-maturity contract that continuously tracks the probability of a Fed cut over a fixed future horizon, or design a futures-style contract whose value depends on how an event probability evolves over time.  
**Evaluation:** Clearly specify the derivative payoff, roll or rebalancing rule, and settlement mechanism, then backtest it on historical event-market prices. Evaluate tracking error, roll cost, liquidity, capital requirements, and robustness around contract resolution; theory can be used where needed to establish continuity, no-arbitrage conditions, or bounded settlement risk.  
**References:** [Gurkaynak & Wolfers, NBER 11929](https://www.nber.org/papers/w11929); [Settlement-wedge preprint, arXiv 2605.31431](https://arxiv.org/abs/2605.31431).

### 3c.) Arbitrage and Relative Value Against Non-Prediction Instruments

**Motivation:** Observed price gaps exist between event contracts and listed options, sportsbooks, equities, futures, and other venues, but raw differences are not automatically arbitrage because the payoffs, settlement times, capital lock-up, fees, and risk-neutral measures differ.  
**Objective:** Students choose one pairing: BTC threshold contracts versus digital-option replication, Kalshi versus a sharp sportsbook, election probabilities versus equity or index futures, or the same event across venues. Determine whether the gap is executable arbitrage, a risk premium, or merely a forecasting signal.  
**Evaluation:** The paper should match payoff and timestamp conventions exactly; experiments should use executable prices and deduct fees, vig, gas, funding, lock-up, and size constraints while reporting both arbitrage frequency and lead-lag or price-discovery results; theory is optional but should clarify when two instruments are truly equivalent claims.  
**References:** [Gurkaynak & Wolfers, NBER 11929](https://www.nber.org/papers/w11929); [Levitt, The Economic Journal 2004](https://doi.org/10.1111/j.1468-0297.2004.00207.x); [Wolfers & Zitzewitz, Interpreting Prediction Market Prices as Probabilities](https://www.nber.org/papers/w12200); [Deribit API documentation](https://docs.deribit.com/).

## 4.) Financial instruments on Event contracts

### 4a.) Lending Against Event-Contract Positions

**Motivation:** Lending against event-contract collateral exists only at a tiny scale and is structurally harder than ordinary DeFi lending because a binary position can jump directly to zero at resolution, while regulated US event contracts remain fully collateralized and generally cannot be reused as ordinary loan collateral.  
**Objective:** Students design and test a solvency mechanism for jump-to-zero collateral and, as a complementary empirical track, determine whether the measured long-horizon settlement wedge is a unique event-market discount or simply the prevailing cost of capital.  
**Evaluation:** The paper should specify debt, haircut, horizon, oracle delay, and liquidation assumptions; experiments should replay real paths and compare over-collateralization, health-factor liquidation, and pre-resolution finality while reporting a haircut-versus-insolvency frontier and independently validating any vendor backtest claims; theory is expected for any claimed solvency guarantee.  
**References:** [Kalshi Klear Rulebook v1.4](https://kalshi-public-docs.s3.amazonaws.com/regulatory/rulebook/Kalshi%20DCO%20Rulebook%201.4.pdf); [Settlement-wedge preprint, arXiv 2605.31431](https://arxiv.org/abs/2605.31431); [NegRisk collateral-recycling evidence, arXiv 2608.00666](https://arxiv.org/abs/2608.00666).

### 4b.) Leverage and Portfolio Margin for Event Contracts

**Motivation:** The CFTC is explicitly asking whether fully collateralized event contracts should be tradable on margin and what initial-margin model should reflect concentration and liquidation costs, while existing US prediction venues keep leveraged products operationally separate from event-contract balances.   
**Objective:** Students either compute portfolio margin for correlated binary books relative to gross collateral and within-event netting or design a leveraged/perpetual event-probability product that remains solvent as the underlying approaches and finally jumps to zero or one.  
**Evaluation:** The paper should compare capital efficiency with default risk rather than treating lower margin as automatically better; experiments should stress real or synthetic portfolios under correlation error, liquidity shocks, and resolution jumps, and theory should provide a terminal-shortfall or solvency bound for any new leveraged design.   
**References:** [CME fixed-payoff margin patent US7430539B2](https://patents.google.com/patent/US7430539B2/en); [OCC STANS margin methodology](https://www.theocc.com/risk-management/margin-methodology); [CME SPAN 2 methodology](https://www.cmegroup.com/solutions/risk-management/performance-bonds-margins/span-methodology-overview.html)  
 

## 5.) Game Theory in Prediction Markets

### 5a.) Trader behavior analysis

**Motivation:** Prediction markets are strategic games. Theory says informed traders facing an automated market maker have incentives to bluff, delay, or trade against their beliefs, and that traders with a stake in the event may distort prices deliberately. On-chain venues expose orders and wallets, so these behaviors can be measured.

**Objective:** Using order- and wallet-level data from Polymarket, detect which predicted strategic behaviors actually occur — information withholding near resolution, order splitting, price-pushing before news. Formalize the observed behavior as a game and characterize its equilibrium.

**Evaluation:** Test on held-out markets and validate out-of-sample. Emphasis on identification, robustness across categories and periods, and whether the equilibrium analysis makes a falsifiable prediction.

**References:** [Chen et al., Gaming Prediction Markets](https://link.springer.com/article/10.1007/s00453-009-9323-2); [Chakraborty & Das, Trading on a Rigged Game](https://www.ijcai.org/Proceedings/16/Papers/030.pdf); [Dubach, Microstructure Evidence from the Polymarket Order Book](https://arxiv.org/abs/2604.24366); [Nechepurenko, Per-Market Information Leakage and Order-Flow Skill](https://arxiv.org/abs/2605.02287).

### 5b.) Copy trading

**Motivation:** Public leaderboards and open on-chain positions make prediction markets unusually easy to copy, and a copy-bot ecosystem already exists around Polymarket. 

**Objective:** Build a copy-trading system and the game around it. Empirically, identify leaders 

whose skill persists out-of-sample and measure how much edge survives detection lag, slippage, and impact. Theoretically, model the leader–follower interaction as a Stackelberg or signaling game: when does a leader obfuscate, and which disclosure policy (real-time, delayed, anonymized) sustains an informative equilibrium?

**Evaluation:** Backtest with realistic latency and execution, reporting net PnL, capacity (PnL decay as copied capital grows), and leader-skill persistence against a luck baseline. Test the theory's comparative statics on data — e.g. do wallets change order splitting or timing once visibly followed?

**References:** [Apesteguia, Oechssler & Weidenholzer, Copy Trading (Management Science, 2020\)](https://doi.org/10.1287/mnsc.2019.3508); [Tsang & Yang, The Anatomy of a Blockchain Prediction Market](https://arxiv.org/abs/2603.03136).

More project ideas:

* Attention prediction: analysis of popular markets: What makes them popular? Can we predict popularity?  
* Data provision for traders and data analysis  
* Market design: different prediction market AMMs, their shortcomings, and how to improve them  
* Social media and news effects on markets and vice versa


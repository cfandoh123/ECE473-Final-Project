# Leader–copier execution game

Owner: Glen. Status: draft for team review; numbers in §5 come from `simulate.py`.

## 1. Setup

A binary contract pays $v \in \{0,1\}$. A **leader** $L$ privately learns $v = 1$ (the $v=0$ case is symmetric) while the price is $p_0 < 1$, and wants to buy $Q$ shares before the information becomes public. Three other parties:

* **Liquidity** is competitive. Net order flow moves the price permanently by $\lambda$ per share (Kyle's λ, set by book depth). A child order of $q$ shares also pays a temporary walk-the-book cost $\eta q^2$, which decays before the next child if children are at least $\Delta$ apart (the book refill time). $\Delta$ is exogenous.
* **Copiers** (a mass $m \ge 0$ of bots) see each leader fill a disclosure delay $\delta$ after it happens, but only if the child is *detectable*, i.e. $q \ge \theta$. Bots skip small fills because of fees, minimum order sizes and noise. A detected child of size $q$ triggers copier buying of $\alpha m q$ shares, which moves the price by $\lambda \alpha m q$.
* **The platform** sets $\delta$ (real-time feed, delayed feed, or anonymised with $\delta = \infty$).

**Timing.** (1) The platform announces $\delta$. (2) $L$ chooses the number of children $k$ (each of size $q = Q/k$) and executes them at $0, \Delta, \dots, (k-1)\Delta$. (3) Copiers react to every detectable child. (4) The contract resolves.

$L$ also bears a per-child delay cost $c$: each extra child risks the information leaking or the market closing first.

## 2. Leader's cost

Let $n(\delta) = \lfloor \delta / \Delta \rfloor$ be the number of children $L$ completes before copiers react to a given child. The copier flow triggered by child $j$ raises the price for children $j+n+1, \dots, k-1$. Measured against $p_0$, the total execution cost is

$$
C(k; m, \delta, \theta) \;=\; \underbrace{\lambda q^2 \tfrac{k(k-1)}{2}}_{\text{own permanent impact}}
+ \underbrace{k\,\eta q^2}_{\text{temporary}}
+ \underbrace{\mathbb{1}\{q \ge \theta\}\,\lambda \alpha m\, q^2\, T(k,n)}_{\text{copier front-running}}
+ \underbrace{c\,(k-1)}_{\text{delay}},
$$

where $T(k,n) = \sum_{j=0}^{k-1} \max(0, k-1-j-n) = \tfrac{(k-1-n)(k-n)}{2}$ for $k > n+1$, and $0$ otherwise. With $q = Q/k$:

$$
C = \frac{\lambda Q^2}{2} + \Big(\eta - \frac{\lambda}{2}\Big)\frac{Q^2}{k} + c(k-1)
+ \mathbb{1}\{Q/k \ge \theta\}\,\lambda\alpha m\,\frac{Q^2}{k^2}\,T(k,n).
$$

$L$ chooses $k \in \{1, 2, \dots\}$ to minimise $C$, since its gross value $Q(1-p_0)$ does not depend on $k$.

## 3. Results

**Benchmark: no copiers ($m = 0$ or $\delta = \infty$).** Assume $\eta > \lambda/2$. Treating $k$ as continuous, the convex objective gives $k_0^* = Q\sqrt{(\eta - \lambda/2)/c}$, so $L$ splits moderately.

**Lemma 1: visible copying penalises moderate splitting.** Fix $n = 0$ (copiers react before the next child) and $q \ge \theta$. The copier term is $\lambda\alpha m Q^2 (k-1)/(2k)$. It is zero at $k=1$ and increasing in $k$ and $m$. Hence the best *visible* plan $k_v^*(m)$ is non-increasing in $m$. In the limit, $L$ either sweeps the book in one block ($k=1$), so copiers arrive after it is done, or accepts being copied on its remaining children.

**Lemma 2: stealth.** Splitting into children below the threshold ($k \ge \lceil Q/\theta \rceil$) removes the copier term entirely. Its cost $C_s = \min_{k \ge Q/\theta} C(k; 0, \cdot)$ does not depend on $m$. The best visible cost $C_v(m) = \min_{k < Q/\theta} C(k; m, \cdot)$ is continuous and non-decreasing in $m$. So there is a threshold $\bar m(\delta, \theta)$ such that $L$ goes stealth exactly when $m > \bar m$.

**Lemma 3: disclosure delay.** $T(k, n)$ is non-increasing in $n$, and $n$ is non-decreasing in $\delta$. So $C_v(m)$ is non-increasing in $\delta$, and $\bar m$ is non-decreasing in $\delta$. Once $\delta \ge (k_0^*-1)\Delta$, copiers arrive only after $L$ finishes the benchmark plan, and $L$ plays $k_0^*$ for every $m$.

**Lemma 4: copier profit.** A copier entering at $t + \delta$ pays the leader's accumulated impact plus crowding from other copiers. Per share,
$$\pi_c(\delta, m) = v - p_0 - \lambda\,Q\,\phi(\delta) - \tfrac12\lambda\alpha m q - h(\delta),$$
where $\phi(\delta) = \min(1, (n(\delta)+1)/k)$ is the share of the leader's order already filled and $h(\delta)$ is the price move from public information arriving. $\pi_c$ is non-increasing in both $\delta$ and $m$. When $L$ goes stealth, copiers detect nothing, so the copier's expected profit is non-monotone in $\theta$:
* a low $\theta$ makes stealth expensive (it would need $Q/\theta$ children), so $L$ sweeps and copiers buy after a completed order;
* a high $\theta$ makes stealth cheap, so copiers see nothing;
* in between, copiers front-run visible children.

## 4. Testable predictions and how we test them

| | Prediction | Data test | Status |
|---|---|---|---|
| P1 | As detectable copier mass rises, a skilled wallet's share of children below bot thresholds rises, and moderate visible splitting (2 ≤ k with child ≥ θ) falls. Behaviour becomes bimodal: sweeps or stealth. | Staggered event study around a wallet's first top-N leaderboard appearance (a jump in $m$). Outcomes per wallet-week: share of children < θ, share of mid-k visible parents, children per parent, `rel_clip`. Treatment intensity: excess followers (`copy_intensity`). | Done (Milestone II): `behavior/event_study.py`, results in `report/milestone2.md` §5. Parent duration is added for the race case below. |
| P2 | Longer disclosure delay weakens P1: $\bar m$ rises with δ. | Cross-market: markets with a sports/game matching delay vs none. Cross-venue stretch goal: Kalshi (anonymised, δ = ∞). | Not done: needs a clean source of per-market disclosure delay. Stretch goal. |
| P3 | Copier profit falls with delay δ and with crowding $m$. | The copy backtest's edge-versus-δ curve (H3), and copy PnL regressed on the leader's excess-follower count. | Done (Milestone II): delay grid with fitted impact (`sim/grid.py`), crowding regression (`sim/crowding.py`). |

**Calibration choices.** $\theta$: the copy-bot minimum-size filter. We use $10 USDC (`sim.min_leader_usdc`) and test $1–$50. $\Delta$: one block (about 2 s) up to the measured book-refill time from snapshots. $\lambda$, $\eta$: from the impact fit in Milestone II.

## 5. Numerical illustration

`python -m behavior.model.simulate` solves for $k^*$ over a grid of $(m, \delta)$ with $Q = 1000$, $\lambda = 10^{-5}$, $\eta = 2\times 10^{-5}$, $c = 0.05$, $\alpha = 0.5$, $\Delta = 2$ s and $\theta = 10$ shares. It reports $k^*$ and whether the plan is stealth, and checks Lemmas 1–3 on the grid. The output table is written to `report/out/model_kstar.csv`.

**Result (Milestone I run).** The benchmark is $k_0^* = 17$ children. The grid shows four regimes:

| Delay δ | Copier mass $m$ | Leader's plan | Matches |
|---|---|---|---|
| ≤ 2 s (one block or less) | small (0.2–1) | fewer visible children, $k^*$ falls from 17 to 13 | Lemma 1 |
| ≤ 2 s | large ($\ge 2$) | stealth: $k^* = 101$, all children below θ, so $\bar m = 2$ | Lemma 2 |
| 4–10 s | any | no stealth: $\bar m = \infty$ | Lemma 3 |
| 4–10 s | large | race: $k^*$ = 3–7, finishing before copiers react, i.e. $k \le n(\delta)+1$ | not yet a lemma |
| ≥ 30 s, i.e. $\ge (k_0^*-1)\Delta$ | any | the benchmark (16–17 children) | Lemma 3 |

Both checks pass on the grid:
* stealth is monotone in $m$;
* $\bar m$ is non-decreasing in δ.

The race regime is a fourth behaviour the lemmas do not yet state. It makes **P1 sharper**: at feed latencies of a few seconds, followed wallets should *compress* their parents (fewer, faster children) instead of iceberging. The event study should report both outcomes:
* the share of sub-θ children (stealth);
* the parent duration relative to the feed delay (race).

## 6. Links to the literature and limits

* The copier term is the back-running cost of Yang & Zhu (2020).
* Stealth is a discrete analogue of the dissimulation noise in Huddart, Hughes & Levine (2001).
* Unlike Chen et al. (2010) we fix $L$'s information, and ask how it executes rather than whether it bluffs.

**Limits.**
* Single leader and myopic copiers.
* $\theta$ is exogenous.
* No strategic market maker reacting to copier presence.
* Bluffing (trading against one's signal to poison copiers) is excluded. It is a natural extension that would predict negative copier profit at high $m$.

# Module 13 — Client Conversations: Talking Credibly About Performance Numbers

> **Private Markets Academy** · Level: intermediate · Reading time: ~60 min
> Prerequisite: [Module 12 — Calculation handbook](12_calculation_handbook.md). Companion: [Module 14 — How we verify](14_how_we_verify.md).

## Learning objectives

1. Answer the 25 questions GP CFOs and COOs, heads of investor relations, credit portfolio managers and LP CIOs most often ask about performance numbers, precisely and briefly.
2. For each answer, name the metric, the convention and the platform capability that proves the number.
3. Use the jargon correctly, and recognise the red flags that signal weak analytics — in our own work as well as in others'.

---

## How to answer any number question

Clients rarely doubt the arithmetic. They doubt the **inputs and the conventions**. A credible answer has four parts, in this order:

1. **The answer in one sentence**, with the number's exact label ("net IRR, USD, with the subscription line, as of 30 June").
2. **The convention** and the standard behind it (ILPA, GIPS, Basel, the LPA).
3. **The difference driver**, if the client has a different number: the one or two inputs that explain the gap.
4. **The proof**: open the number in the platform.

The platform gives you three kinds of proof. Learn to use all three live:

| Capability | What it shows | Where |
|---|---|---|
| **Explain this number** | For the specific value on screen: definition, standard, formula, the actual input rows with source file lineage, numbered calculation steps with the real numbers, an independent recomputation with a match check, and the raw → canonical → silver → gold path (ADR-011) | Popover and drawer on every figure in the apps; `GET /api/explain?metric=&table=&key=` |
| **Metric library** | The registry entry: definition, unit, formula, industry standard, gold tables, which tests verify it, where it appears in the apps (ADR-010) | `GET /api/metrics`, `GET /api/metrics/{metric}`; `semantic.metric_registry`; `model/metrics.yaml` |
| **Verification tests** | Independent reference implementations, invariants over all gold output, an end-to-end golden dataset, population checks | `tests/test_metric_reference.py`, `test_metric_invariants.py`, `test_golden_metrics.py`, `test_metric_population.py`, `test_explain.py` — see [Module 14](14_how_we_verify.md) |

> **Rule of thumb:** if a convention is marked **adopted standard** in [Module 12](12_calculation_handbook.md) (the rollout is still being verified), describe the convention and say the figure is being moved to it. Do not quote a number from the current build for that metric.

---

## The 25 questions

### GP CFO / COO

**1. "Why does our IRR differ from the administrator's?"**
Usually one of six inputs, in order of frequency: (a) **day count** — we use daily XIRR on ACT/365, which GIPS 2020 requires for since-inception money-weighted returns [95]; quarterly-bucketed IRRs differ; (b) **NAV version** — estimate vs final vs restated; (c) **flows included** — equalisation and LP-transfer legs are excluded at fund level; (d) **FX basis** — flows at monthly average, balances at month-end spot; (e) **subscription line** — our net IRR is on LP flows, so it includes the line; (f) **as-of date** of the terminal NAV. *Proof:* open "Explain this number" on `irr` — it lists every flow and the terminal NAV used and shows the NPV at the reported rate is zero. Compare the flow list line by line with the administrator's. Metric: `irr` in `gold.fund_performance_quarterly` ([Handbook §A2](12_calculation_handbook.md#a2-net-irr-realised-irr-and-multiple-irrs)).

**2. "Is the subscription line flattering our IRR?"**
Almost always, if net returns are above the line's cost: the LPs' money is outstanding for a shorter time, so IRR rises, while the interest lowers the multiple. The handbook example computes both effects for a one-year line at 6% ([Handbook §D1](12_calculation_handbook.md#d1-subscription-lines)). If the fund's return is below the line's cost, the line *reduces* IRR. ILPA asks for returns with and without the line [5], the 2025 Performance Template requires net IRR and TVPI both ways [94], and GIPS requires both unless the borrowing is repaid within 120 days from called capital and not used for distributions [95]. *Proof:* show `irr` next to TVPI and DPI; for the "without line" IRR use deal dates from `fund_gross_performance_quarterly` until the facility feeds reach gold.

**3. "How do you handle restated NAVs?"**
Every quarter keeps all its versions (`ESTIMATE`, `FINAL`, `RESTATED`); performance uses the authoritative one, `coalesce(restated, final, estimate)`, and every since-inception metric from that quarter onwards is recomputed. What was previously published stays auditable. *Proof:* `gold.nav_restatement_analysis` (`estimate_vs_final_pct`, `restatement_pct`, `days_to_final`, `was_restated`); "Explain this number" shows which version and source file was used ([Handbook Part F](12_calculation_handbook.md#part-f--data-quality-controls)).

**4. "What is actually in the gross-to-net spread?"**
Management fees, fund expenses and carried interest (paid and accrued) — **plus a timing effect**, because gross uses deal dates and net uses call dates. So the IRR spread is not a pure fee number; the multiple spread is closer to it. *Proof:* `gold.fund_gross_to_net`: `irr_gross_net_spread`, `multiple_gross_net_spread`, `cumulative_management_fees`, `cumulative_fund_expenses`, `total_carry`, `total_cost_pct_of_paid_in` ([Handbook §A4](12_calculation_handbook.md#a4-gross-vs-net-fee-and-carry-drag)).

**5. "How much carry is accrued, how much is paid, and what is our clawback exposure?"**
Accrued carry is the GP's share on a hypothetical liquidation at NAV; it sits inside NAV and can reverse. Paid carry is cash. Clawback exposure is carry paid minus what the whole-fund waterfall would allow at the test date. *Proof:* `accrued_carried_interest`, `cumulative_carried_interest_paid`, `carried_interest_change` in `fund_nav_bridge_quarterly`; the waterfall engine reproduces the split ([Handbook §A5](12_calculation_handbook.md#a5-waterfall-preferred-return-catch-up-and-clawback)).

**6. "We funded a distribution with a NAV facility. How does it show?"**
As a distribution — it raises DPI and usually IRR — tagged as facility-funded, with NAV net of the facility; the interest reduces later proceeds and total value. ILPA's 2024 guidance asks for that disclosure and LP consent where facilities fund distributions [6]. *Proof:* the cash-flow note on the distribution rows; the handbook example quantifies the DPI, TVPI and IRR effect ([Handbook §D2](12_calculation_handbook.md#d2-nav-facilities)).

**7. "Why doesn't the NAV bridge tie?"**
It does — by construction, with a visible reconciling line `other`. If `other` is material, it points to a flow type not mapped, a NAV version mismatch, or FX on a parallel vehicle. *Proof:* `other` and `other_pct_of_begin_nav` in `fund_nav_bridge_quarterly`; "Explain this number" on `other` lists the bridge inputs ([Handbook §A6](12_calculation_handbook.md#a6-nav-bridge)).

**8. "Can you give us a quarterly time-weighted return?"**
Yes: Modified Dietz per quarter with GIPS day weights (adopted standard, FND-015), linked geometrically, NULL for a quarter with no invested capital, never annualised for periods under a year (GIPS 2.A.12) [95]. Present it as the manager's return on a value series, next to — not instead of — IRR. *Proof:* `quarterly_net_return_modified_dietz` ([Handbook §A7](12_calculation_handbook.md#a7-modified-dietz-chain-linking-and-why-irr-is-not-twr)).

### Head of investor relations

**9. "Why is DPI the number LPs care about now?"**
Because it is cash, not an appraisal. Since 2022 exits slowed and distributions have run below 15% of NAV for four years (Bain, [45]), so LPs are under-distributed relative to their pacing plans and TVPI built on marks has become less persuasive. *Proof:* `dpi` and its history; `distribution_to_call_ratio_ltm` on the LP side ([Handbook §A1](12_calculation_handbook.md#a1-net-multiples-and-commitment-metrics), [§C3](12_calculation_handbook.md#c3-liquidity-pacing-and-takahashi-alexander-forecasting)).

**10. "What PME should we report?"**
KS-PME (value ratio vs the index) and Direct Alpha (annualised excess return) against a **total-return** index that matches the strategy, and name the index; they agree in sign by construction. Add LN-PME or PME+ when someone wants an IRR-vs-IRR comparison, noting that LN-PME is undefined when the replicating portfolio would be short and PME+ is unreliable outside λ ∈ [0, 10] (adopted standard). *Proof:* `ks_pme`, `direct_alpha` with one row per `benchmark_code` ([Handbook §A3](12_calculation_handbook.md#a3-the-pme-family)).

**11. "Can we say we are top quartile?"**
Only with metric, provider, vintage definition, as-of date and peer count: different choices let far more than a quarter of funds claim it [78]. We use one convention: linearly interpolated boundaries, mid-rank percentile, quartile read from the boundaries, NULL for a missing metric (adopted standard). *Proof:* `fund_peer_ranking` shows the boundaries and `peer_count` next to the quartile ([Handbook §A9](12_calculation_handbook.md#a9-peer-quartiles-and-percentile-conventions)).

**12. "Why is our unfunded different from the capital account?"**
Three usual reasons: (a) recallable distributions — the ILPA approach adds them back to remaining commitment [91], [93], while a simple commitment − paid-in does not; (b) amounts outside the commitment — equalisation interest and a secondary purchase price are LP cash but do not draw the commitment; (c) FX — commitments convert at the commitment-month spot (adopted standard). *Proof:* "Explain this number" on `unfunded` shows commitment, contributions against commitment and recallables ([Handbook §A1](12_calculation_handbook.md#a1-net-multiples-and-commitment-metrics)).

**13. "Why is this LP's IRR different from the fund's?"**
LP returns run on the LP's own notices and capital-account balance: fee discounts, a later close with equalisation, a transferred interest, side letters and currency all move it. *Proof:* `lp_fund_performance_quarterly` vs `fund_performance_quarterly`; the LP sees only its own rows (row security) ([Handbook §C1](12_calculation_handbook.md#c1-lp-level-performance-pooling-and-commitment-fx)).

**14. "What does equalisation do to my IRR?"**
Nothing to the fund's: the legs net to zero and are excluded at fund level. For you, as an earlier LP, part of your capital comes back early with interest; as a later LP you start with a catch-up plus interest. ILPA's template FAQs exclude interest paid outside the commitment from return calculations [92]; at LP level we include it because it is your cash, and we label it. *Proof:* subtypes `EQUALIZATION*` in your cash-flow list; worked example in [Handbook §C4](12_calculation_handbook.md#c4-equalisation-at-subsequent-closes).

**15. "We bought an interest on the secondary market. How are our returns measured?"**
On the price you paid — your actual cash — so a purchase at a discount shows an immediate gain; the fund's own figures are unchanged. Your capital account shows the seller's contributed capital and unfunded that you inherited (ILPA records the transfer at the NAV acquired [92]). *Proof:* `TRANSFER_IN` / `TRANSFER_OUT` legs; [Handbook §C5](12_calculation_handbook.md#c5-secondaries-lp-to-lp-transfers-and-continuation-vehicles).

**16. "Can you produce the ILPA templates?"**
The fee, expense and carry components of the Reporting Template [2] map to `fund_gross_to_net` and the NAV bridge; the Performance Template [94] needs net IRR and TVPI with and without the subscription line, which depends on the fund-finance feeds reaching gold. Say which lines are covered today and which are planned.

### Credit portfolio manager

**17. "How do you compute YTW on a unitranche?"**
Price the loan to maturity and to every quarterly date on which the borrower may prepay (at least a month's notice), at the call price in force on that date — e.g. 102 in year one, 101 in year two, par afterwards — and take the lowest yield; a loan with no protection is prepayable at par next quarter (adopted standard). Clean mark plus accrued equals the PV. *Proof:* "Explain this number" on `ytw` projects the schedule; [Handbook §E2](12_calculation_handbook.md#e2-yields-ytm-ytw-yield-to-three-years-current-yield).

**18. "How is PIK treated?"**
As non-cash interest income that increases principal, as US GAAP for investment companies and BDC practice do [99] (adopted standard, FND-016) — not as a capital gain. We disclose how much income is PIK (`pik_income_share`, `pct_par_with_pik`) and treat a PIK toggle added by amendment as a watch-list signal. *Proof:* [Handbook §E10](12_calculation_handbook.md#e10-income-vs-capital-attribution-and-pik) shows how counting PIK as capital hides a mark-down.

**19. "Which yield should we quote?"**
Say which one: contractual cash coupon; total coupon including PIK; all-in yield at par (OID and fees over three years — a quoting convention); YTM at the current mark; yield to three years; YTW. For marks above the call price, YTW is the defensible one. *Proof:* every one is a column in `loan_metrics_quarterly` ([Handbook §E1](12_calculation_handbook.md#e1-coupon-build-up)–[§E2](12_calculation_handbook.md#e2-yields-ytm-ytw-yield-to-three-years-current-yield)).

**20. "Your default rate is different from the published indices. Why?"**
Definitions differ: payment default vs any default including distressed exchanges and PIK amendments; count vs par vs cost; LTM vs annual cohort; the universe ([Module 06 §10.1](06_credit_risk_and_monitoring.md#101-why-published-default-rates-disagree)). Ours: par newly defaulted over four quarters / average par. Always pair it with the net loss rate. *Proof:* `default_rate_ltm`, `net_loss_rate_ltm` and the default event list in `credit_default_events` ([Handbook §E8](12_calculation_handbook.md#e8-non-accrual-default-loss-recovery-and-prepayment-rates)).

**21. "Is your expected loss our CECL allowance?"**
No. It is PD × LGD × EAD with illustrative rating-based PDs, seniority-based LGDs and a 50% conversion factor on undrawn amounts — a monitoring metric. CECL and IFRS 9 allowances use lifetime or 12-month losses and forward-looking scenarios; Basel's supervisory parameters also differ [96], [97]. *Proof:* [Handbook §E7](12_calculation_handbook.md#e7-pd-lgd-ead-and-expected-loss).

**22. "If a loan was repriced last year, does that change last year's numbers?"**
It must not. Each position uses the terms in force at its date, with amendments from their effective date (adopted standard; the golden-dataset case BUG-FACILITY-SCD1 records the fix, FND-016 is still being closed). *Proof:* [Handbook §E11](12_calculation_handbook.md#e11-point-in-time-loan-terms).

**23. "How do you handle the SOFR credit spread adjustment?"**
For legacy LIBOR loans the CSA (ARRC fallback 26.161 bps for 3M [18], or a negotiated 10/15/25 bps in many bilateral amendments [98]) is folded into the margin from the transition amendment; the amendment record shows old and new margin. *Proof:* `BENCHMARK_TRANSITION` amendments; `spread_bps` before and after ([Handbook §E1](12_calculation_handbook.md#e1-coupon-build-up)).

### LP CIO

**24. "How do you combine our funds — and what do we really own?"**
Pool cash flows into one stream (ratio of sums, one IRR), never average fund IRRs or TVPIs; then look through to the underlying holdings in proportion to your share of each fund. *Proof:* `lp_portfolio_performance_quarterly` (`portfolio_scope`), `lp_look_through_exposure` ([Handbook §C1](12_calculation_handbook.md#c1-lp-level-performance-pooling-and-commitment-fx)–[§C2](12_calculation_handbook.md#c2-look-through-exposure)).

**25. "How much cash will we need to fund calls next year?"**
Projected calls and distributions per fund from the Takahashi-Alexander model [83] calibrated to our fund histories, allocated to you, plus current liquidity ratios (`distribution_to_call_ratio_ltm`, `unfunded_to_nav_ratio`). It is a deterministic planning model; ask for a downside case with later distributions. *Proof:* `lp_cash_flow_forecast`, `lp_liquidity_quarterly` ([Handbook §C3](12_calculation_handbook.md#c3-liquidity-pacing-and-takahashi-alexander-forecasting)).

---

## Buzzwords, used correctly

| Term | Use it like this | Not like this |
|---|---|---|
| **DPI** | "0.6x DPI: sixty cents back in cash per dollar paid in" | As a measure of value created (that is TVPI) |
| **TVPI / MOIC** | TVPI for net LP multiples, MOIC for gross deal multiples | Mixing net TVPI with gross MOIC in one chart |
| **Net IRR** | "Net IRR, with the sub line, daily XIRR" | Without saying whether a subscription line is in it |
| **PME / KS-PME / Direct Alpha** | "KS-PME 1.08 against the global equity total-return index" | "We beat the market" without naming the index |
| **Top quartile** | "Top quartile on net TVPI vs 40 peers, 2019 vintage, provider X, Q2" | Alone |
| **J-curve** | The early negative phase of cumulative cash flow or IRR | As an excuse for a mature fund's poor returns |
| **Recallable distribution** | A distribution the GP may call again, which restores unfunded commitment | Any distribution |
| **Equalisation** | LP-to-LP true-up at a subsequent close, with interest | A fund-level cash flow |
| **NAV facility / sub line** | Fund-level borrowing against assets / against uncalled commitments | Interchangeably |
| **Continuation vehicle** | GP-led secondary: a new vehicle buys assets from an existing fund | An LP secondary sale |
| **Unitranche** | One loan combining senior and junior risk at a blended spread | Any senior loan |
| **All-in yield** | Coupon plus OID and fees amortised over three years — a quoting convention | A forecast return |
| **YTW** | The lowest yield across maturity and every call date at the price in force | Yield to the first call only |
| **PIK** | Interest paid by increasing principal; non-cash income | A capital gain |
| **Non-accrual** | Loans on which income is no longer recognised because collection is doubtful | A synonym for default |
| **Headroom** | Distance to a covenant threshold as a % of the threshold | Absolute turns of leverage without saying so |
| **Point-in-time** | Using the data and terms as they stood on the reporting date | Current terms back-filled |
| **Look-through** | Your proportional share of the underlying holdings | Fund-level exposure |
| **Level 3** | Fair value from significant unobservable inputs [100] | A synonym for "illiquid" |

## Red flags that signal weak analytics

Use these to challenge others' numbers — and to check our own before a meeting.

| Red flag | Why it matters | What good looks like |
|---|---|---|
| Averaging IRRs or TVPIs across funds | Ignores size and timing | Pooled cash flows, ratio of sums |
| IRR shown without multiples or DPI | IRR can be engineered by timing | IRR, TVPI and DPI together |
| "Top quartile" with no provider, metric, date or peer count | Cherry-picking | All four stated |
| PME against a price index, or equity index for a credit fund | Understates the benchmark / wrong risk | Total-return, strategy-matched index |
| A since-inception IRR for a two-year-old fund presented as meaningful | Dominated by fees and cost marks | Flag "not meaningful" |
| Sub-line IRR with no "without line" figure | Inflated headline | Both, per ILPA and GIPS |
| Unfunded = commitment − paid-in, always | Misses recallables | ILPA definition |
| Default rate with no loss rate, or no definition | Incomparable, possibly flattering | Both, with definition and denominator |
| PIK counted as a capital gain | Hides mark-downs | PIK as non-cash income, PIK share disclosed |
| Historical yields recomputed with today's terms | Look-ahead bias | Point-in-time terms |
| Quartile that disagrees with the boundaries shown | Two inconsistent conventions | One convention end to end |
| A number nobody can reproduce from its inputs | Untestable | Explain-this-number with an independent recomputation |
| A metric that is NULL or constant across every fund | Silent pipeline failure | Population checks (Module 14) |
| Concentration measured per loan, not per borrower | Understates concentration | Per obligor, all facilities aggregated |

## Key takeaways

* Answer first, then convention, then difference driver, then proof — and open the number in the platform rather than defending it from memory.
* Most disagreements are about inputs and conventions: NAV version, day count, flows included, FX, the sub line, the peer set.
* Name the standard (ILPA, GIPS, Basel, the LPA) and say where we chose among market practices.
* For adopted standards still being rolled out, quote the convention, not a number from the current build.

## Self-check questions

1. An LP's CFO says your fund IRR is 40 bps higher than their own calculation. Name three things you would check first.
2. A GP wants to say "top quartile". What five facts must accompany the claim?
3. Why can a subscription line reduce IRR?
4. A loan marked at 101.5 with 102/101 protection — which yield do you quote and why?
5. What does ILPA say about equalisation interest in return calculations, and how does the platform reconcile that with LP-level returns?

<details><summary>Answers</summary>

1. Day count (daily XIRR vs quarterly), NAV version (estimate / final / restated), and whether equalisation, transfer or sub-line flows are included; then FX basis and as-of date.
2. Metric (IRR, TVPI, DPI), data provider, vintage definition, as-of date, peer count.
3. When the fund's return is below the line's interest cost, the interest drag outweighs the shorter time LP money is outstanding.
4. YTW — the price is above the call prices, so the borrower's option to refinance caps the lender's return.
5. ILPA's template FAQs say interest paid outside the commitment should be excluded from return calculations; the platform excludes all equalisation legs from fund-level metrics and includes them in each LP's own returns, labelled, because they are that LP's cash.
</details>

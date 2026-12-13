# Module 11 — Hands-on Exercises (with answer keys)

> **Private Markets Academy** · Practice. Work through these after Modules 02–09.
> Conventions: queries follow `src/sql/analyst_questions.sql` — replace `${catalog}` with your catalog (e.g. `private_markets_dev`); query the governed `consumption.*` views (or `gold.*` if you have access). Build the lakehouse locally with `python tools/run_pipeline_locally.py` or use the dev workspace. Results depend on the synthetic *Halcyon Crest Capital* dataset, so answer keys explain **what to look for and why**, not exact numbers.

## Learning objectives

1. Write correct SQL against our gold/consumption tables, respecting grain (as-of date, currency basis, benchmark).
2. Reconcile metrics (TVPI = DPI + RVPI, capital account roll-forward, NAV bridge) and spot data-quality issues.
3. Interpret results in business terms for investment, finance, IR and risk stakeholders.
4. Do key calculations by hand to verify the engine.

---

## Part A — Calculations by hand (no SQL)

### A1. Multiples and IRR intuition
A fund (commitment 200) has paid-in 150, distributed 90 and NAV 135.
(a) Compute DPI, RVPI, TVPI, PIC, unfunded and exposure. (b) Is TVPI = DPI + RVPI?

<details><summary>Answer</summary>

(a) DPI = 90/150 = **0.60x**; RVPI = 135/150 = **0.90x**; TVPI = 225/150 = **1.50x**; PIC = 150/200 = **0.75**; unfunded = **50**; exposure = 135 + 50 = **185**. (b) Yes — 0.60 + 0.90 = 1.50, by construction. If a dashboard shows otherwise, the components were computed on different dates or currency bases.
</details>

### A2. Waterfall
European waterfall, $200m contributed at t=0, $340m distributed at year 4, 8% compounded pref, 20% carry, 100% catch-up. Split LP vs GP.

<details><summary>Answer</summary>

ROC 200. Pref = 200 × (1.08⁴ − 1) = **72.10**. Catch-up = 0.25 × 72.10 = **18.02** to GP. Remaining 340 − 200 − 72.10 − 18.02 = 49.88 → GP 9.98, LP 39.90. **GP 28.0** = 20% of the 140 profit; **LP 312.0**. (Check with `pm_analytics.waterfall.european_waterfall(340, 200, 72.10, FundTerms())`.)
</details>

### A3. Loan yield
A loan: 3M Term SOFR assumed 4.10%, floor 1.00%, spread 550 bps, OID 98.5, upfront fee 1.0%. (a) Cash coupon? (b) 3-year all-in yield? (c) If SOFR falls to 0.60%, the coupon?

<details><summary>Answer</summary>

(a) 4.10% + 5.50% = **9.60%**. (b) Discount 1.5% + 1.0% = 2.5% → 2.5%/3 = 0.83% → **10.43%**. (c) Floor binds: 1.00% + 5.50% = **6.50%** (`floor_in_the_money = true`).
</details>

### A4. Expected loss and EAD
A revolver (`seniority = REVOLVER`) rated 4 has $5m drawn and $15m undrawn. Using `RATING_PD` and `SENIORITY_LGD`, compute EAD and 1-year EL.

<details><summary>Answer</summary>

EAD = 5 + 0.5 × 15 = **$12.5m**; PD = 12%; LGD = 30% → EL = 0.12 × 0.30 × 12.5 = **$0.45m**. Note that EAD is 2.5× drawn — revolvers are drawn as borrowers weaken.
</details>

### A5. Covenant headroom
Max net leverage 5.75x; actual 5.30x last quarter, 5.55x this quarter. Compute headroom both quarters. Which `gold.covenant_monitoring` flags fire?

<details><summary>Answer</summary>

Last: (5.75 − 5.30)/5.75 = **7.8%**; this: (5.75 − 5.55)/5.75 = **3.5%**. `early_warning` = true both quarters (< 10%, not breached). `headroom_change` = −4.3 pts, so `deteriorating` (< −5 pts) is **false** — a reminder that thresholds are conventions you may want to tune.
</details>

---

## Part B — SQL: fund performance

### B1. One row per fund (grain discipline)
Return each fund's latest net IRR, TVPI, DPI and KS-PME vs its primary benchmark, in local currency.

```sql
WITH latest AS (
  SELECT *, row_number() OVER (PARTITION BY fund_id ORDER BY as_of_date DESC) rn
  FROM ${catalog}.consumption.fund_performance
  WHERE currency_basis = 'LOCAL' AND benchmark_code = primary_benchmark)
SELECT fund_name, strategy, sub_strategy, vintage_year, as_of_date,
       round(irr * 100, 1) AS net_irr_pct, round(tvpi, 2) AS tvpi, round(dpi, 2) AS dpi,
       round(ks_pme, 2) AS ks_pme
FROM latest WHERE rn = 1 ORDER BY vintage_year;
```

**Questions:** (1) What happens if you drop the `WHERE` filters? (2) Which funds have IRR > 10% but KS-PME < 1, and how would you explain that to an investment committee?

<details><summary>Answer</summary>

(1) You get up to 4 rows per fund per date (LOCAL/USD × primary/`GLOBAL_EQUITY_TR`) and `row_number` picks an arbitrary one — silent wrong answers. (2) Those funds earned a decent absolute return but less than the benchmark would have earned on the same cash-flow dates (typically vintages invested before strong equity rallies). The message: "good absolute, below public-market alternative"; check robustness across benchmarks with Q02.
</details>

### B2. Pooled TVPI — ratio of sums
Compute the pooled TVPI and the *average* TVPI by sub-strategy at the latest common date in USD.

```sql
WITH d AS (SELECT max(as_of_date) AS d FROM ${catalog}.consumption.fund_performance)
SELECT sub_strategy,
       round(sum(distributed + nav) / sum(paid_in), 2) AS pooled_tvpi,
       round(avg(tvpi), 2)                              AS avg_tvpi,
       count(*)                                         AS funds
FROM ${catalog}.consumption.fund_performance, d
WHERE currency_basis = 'USD' AND benchmark_code = 'GLOBAL_EQUITY_TR' AND as_of_date = d.d
GROUP BY sub_strategy;
```

**Question:** why do `pooled_tvpi` and `avg_tvpi` differ, and which belongs in an LP report? How would you get the same pooled number from the metric view?

<details><summary>Answer</summary>

The average weights every fund equally; the pooled ratio weights by paid-in capital. Programme-level reporting uses pooled ratios. In the semantic layer: `SELECT \`Sub Strategy\`, MEASURE(\`Pooled TVPI\`) FROM ${catalog}.semantic.fund_performance_metrics GROUP BY ALL` (the metric view already filters USD / `GLOBAL_EQUITY_TR`). Note: funds whose latest NAV date is earlier than the max date drop out of this query — another grain trap.
</details>

### B3. Fee and carry drag
Using `consumption.fund_gross_to_net`, list funds with the largest `irr_gross_net_spread` and their `total_cost_pct_of_paid_in` (see Q03). Which credit funds have a spread above 3 points, and is that "high"?

<details><summary>Answer</summary>

Filter `strategy = 'PRIVATE_CREDIT'` on the latest row per fund. A 3-point drag on a ~10–12% gross credit return is about a quarter of gross return — proportionally heavier than 5 points on a 25% buyout gross IRR. Remember the spread also includes timing differences (deal vs LP flow dates, sub lines).
</details>

### B4. J-curve comparison
Compare cumulative net cash flow (% of commitment) at fund age 8 and 16 quarters across funds.

```sql
SELECT fund_id,
       max(CASE WHEN fund_age_quarters = 8  THEN round(cum_net_cash_flow_pct * 100, 1) END) AS q8_pct,
       max(CASE WHEN fund_age_quarters = 16 THEN round(cum_net_cash_flow_pct * 100, 1) END) AS q16_pct
FROM ${catalog}.consumption.fund_jcurve
GROUP BY fund_id ORDER BY q8_pct;
```

**Question:** which sub-strategies would you expect to have the least negative values, and why? Join to `consumption.fund_performance` for names and `sub_strategy` to test it.

<details><summary>Answer</summary>

Credit and secondaries funds: income or early distributions start quickly, so the trough is shallower. Buyout and venture are deepest. Comparing at equal age removes the vintage-age bias.
</details>

### B5. NAV bridge control
Find fund-quarters where the unexplained residual exceeds 1% of beginning NAV.

```sql
SELECT fund_name, as_of_date, round(begin_nav/1e6,1) AS begin_nav_mm, round(other/1e6,2) AS other_mm,
       round(other_pct_of_begin_nav * 100, 2) AS other_pct
FROM ${catalog}.consumption.fund_nav_bridge
WHERE abs(other_pct_of_begin_nav) > 0.01
ORDER BY abs(other_pct_of_begin_nav) DESC;
```

**Question:** list three legitimate causes of a large `other`, and one that indicates a data error.

<details><summary>Answer</summary>

Legitimate: timing (cash flows recorded in a different quarter than the NAV reflects), income/expenses not captured as fees (e.g. interest on a sub line), FX on non-local holdings, carry true-ups. Data error: a restated NAV for the prior quarter (beginning NAV changed), a missing/duplicated cash flow, units or sign errors.
</details>

### B6. NAV estimate reliability
Run Q26. Then answer: if an LP uses estimates for its own quarter-end reporting, which funds should it treat with caution?

<details><summary>Answer</summary>

Funds with high `avg_abs_estimate_error_pct`, any `was_restated`, and long `avg_days_to_final`. Recommend using the prior quarter's final NAV rolled forward for those, or a documented estimate-error allowance.
</details>

---

## Part C — SQL: LPs

### C1. LP-level vs fund-level IRR
For one fund, compare its fund-level net IRR with each LP's IRR at the same as-of date.

```sql
WITH f AS (
  SELECT fund_id, as_of_date, irr AS fund_irr FROM ${catalog}.consumption.fund_performance
  WHERE currency_basis = 'LOCAL' AND benchmark_code = primary_benchmark)
SELECT l.investor_id, l.fund_name, l.as_of_date, round(l.irr*100,2) AS lp_irr_pct, round(f.fund_irr*100,2) AS fund_irr_pct,
       round((l.irr - f.fund_irr)*100, 2) AS diff_pts
FROM ${catalog}.consumption.lp_fund_performance l
JOIN f ON l.fund_id = f.fund_id AND l.as_of_date = f.as_of_date
ORDER BY abs(l.irr - f.fund_irr) DESC LIMIT 20;
```

**Question:** give three reasons an LP's IRR differs from the fund's.

<details><summary>Answer</summary>

Fee discounts (`fee_discount_pct`), different closing dates/equalisation, excused investments or side-letter terms, and the GP commitment (no fees/carry) being included in fund-level flows. Small differences are normal; large ones warrant a check of `silver.dq_investor_allocation_reconciliation`.
</details>

### C2. Capital account roll-forward check
Using `consumption.lp_capital_account`, find statements that fail to roll forward.

```sql
SELECT investor_id, fund_id, period_end_date, beginning_balance, contributions_investments,
       contributions_management_fees, contributions_expenses, distributions, net_investment_income_and_gains, ending_balance,
       beginning_balance + contributions_investments + contributions_management_fees + contributions_expenses
         - distributions + net_investment_income_and_gains - ending_balance AS break_amount
FROM ${catalog}.consumption.lp_capital_account
WHERE abs(beginning_balance + contributions_investments + contributions_management_fees + contributions_expenses
          - distributions + net_investment_income_and_gains - ending_balance) >= 1.0;
```

**Question:** how does this relate to the silver expectation `balance_rolls_forward`, and should we "fix" breaks?

<details><summary>Answer</summary>

It is the same test (the expectation uses `contributions_total`), recorded as a warning. Do not fix silently: breaks go back to the administrator; the statement is the LP's legal record.
</details>

### C3. Liquidity stress
Run Q15. Which LPs have `distribution_to_call_ratio_ltm` < 1 **and** `unfunded_to_nav_ratio` > 0.5? What would you tell their relationship managers?

<details><summary>Answer</summary>

These LPs are net payers into the programme with large future calls relative to current assets. Suggest reviewing pacing (Module 08), checking `gold.lp_cash_flow_forecast` for the next 12 quarters, and considering secondaries or slower commitments.
</details>

---

## Part D — SQL: private credit

### D1. Book snapshot
Run Q17. For each credit fund, explain the gap between `all_in_yield_pct`, `ytm_pct` and `ytw_pct`.

<details><summary>Answer</summary>

All-in yield is the origination convention at par (coupon + fees/3). YTM uses today's marks: if loans are marked below par, YTM > coupon; if above par, YTM < coupon. YTW ≤ YTM and drops sharply for loans priced above their call price (prepayment risk). A large gap between all-in yield and YTM signals mark changes since origination.
</details>

### D2. Floors and falling rates
Using `consumption.loan_metrics`, compute the share of open par whose floor is in the money, and the par-weighted cash coupon, by fund, at the latest date.

```sql
WITH latest AS (
  SELECT * FROM ${catalog}.consumption.loan_metrics
  WHERE is_open AND as_of_date = (SELECT max(as_of_date) FROM ${catalog}.consumption.loan_metrics))
SELECT fund_name,
       round(sum(CASE WHEN floor_in_the_money THEN principal_outstanding ELSE 0 END) / sum(principal_outstanding) * 100, 1) AS pct_par_floor_itm,
       round(sum(cash_coupon * principal_outstanding) / sum(principal_outstanding) * 100, 2) AS wa_cash_coupon_pct,
       round(sum(pik_coupon * principal_outstanding) / sum(principal_outstanding) * 100, 2) AS wa_pik_coupon_pct
FROM latest GROUP BY fund_name ORDER BY pct_par_floor_itm DESC;
```

**Question:** with base rates above most floors, what would a 300 bps cut do to coupon income?

<details><summary>Answer</summary>

Coupons fall nearly one-for-one with the base rate until each loan's floor binds; income falls by up to ~3 points on loans whose floors are far below the base rate. Floors limit the fall only where they are close to the current base rate. (Compare with `pct_floors_in_the_money` in `consumption.credit_portfolio`.)
</details>

### D3. Early warning list
Run Q19. Then add the loan's latest rating and leverage trend:

```sql
WITH lm AS (
  SELECT loan_id, internal_risk_rating, rating_change_qoq, leverage_change_vs_entry, fair_value_price,
         row_number() OVER (PARTITION BY loan_id ORDER BY as_of_date DESC) rn
  FROM ${catalog}.consumption.loan_metrics WHERE is_open)
SELECT c.borrower_name, c.covenant_type, round(c.headroom_pct*100,1) AS headroom_pct, c.deteriorating,
       lm.internal_risk_rating, lm.rating_change_qoq, round(lm.leverage_change_vs_entry,2) AS lev_change, lm.fair_value_price
FROM ${catalog}.consumption.covenant_monitoring c
JOIN lm ON c.loan_id = lm.loan_id AND lm.rn = 1
WHERE c.early_warning OR c.is_breach
ORDER BY c.headroom_pct;
```

**Question:** which combination would make you raise a valuation question with the valuation team?

<details><summary>Answer</summary>

Headroom shrinking or breached, rating downgraded and leverage up vs entry, while `fair_value_price` is still ~99–100. Marks should normally reflect credit deterioration (Module 07).
</details>

### D4. Expected loss concentration
Run Q23. Then compute the share of total EL in the top 10 borrowers.

```sql
WITH latest AS (
  SELECT * FROM ${catalog}.consumption.loan_metrics
  WHERE is_open AND as_of_date = (SELECT max(as_of_date) FROM ${catalog}.consumption.loan_metrics)),
b AS (SELECT borrower_name, sum(expected_loss_1y) AS el FROM latest GROUP BY borrower_name)
SELECT round(sum(CASE WHEN rk <= 10 THEN el END) / sum(el) * 100, 1) AS top10_el_share_pct
FROM (SELECT *, row_number() OVER (ORDER BY el DESC) rk FROM b);
```

**Question:** is EL concentration higher or lower than par concentration (`top10_obligor_concentration`), and why?

<details><summary>Answer</summary>

Usually much higher: EL is driven by the few loans with poor ratings (PD 12–35%, or 100% once non-accrual), so a handful of names dominates EL even if they are small by par.
</details>

### D5. Back-testing LGD
Run Q20. If realised LGD for `UNITRANCHE` is materially above `modelled_lgd` (40%), what are the implications?

<details><summary>Answer</summary>

`credit.SENIORITY_LGD` is too optimistic for unitranche, so `expected_loss_1y` understates risk. Check sample size (`defaults` count), time to resolution, and whether defaults are still unresolved (recoveries not yet received) before recalibrating. Cross-check with market evidence (Module 06: recent first-lien recoveries below post-GFC averages).
</details>

### D6. Vintages at equal age
Run Q21. Which vintage defaults fastest at quarter 8? Why must you compare at equal `quarters_since_origination`?

<details><summary>Answer</summary>

Young vintages have had little time to default; comparing cumulative rates at different ages mistakes youth for quality. Note that the curve is truncated at each vintage's observed age (NULLs for older quarters).
</details>

### D7. A "Fitch-style" default count
Build a broader default measure: loans that entered non-accrual **or** had a PIK toggle or maturity extension in the last four quarters.

```sql
WITH latest_date AS (SELECT max(as_of_date) AS d FROM ${catalog}.consumption.loan_metrics),
na AS (
  SELECT DISTINCT m.loan_id FROM ${catalog}.consumption.loan_metrics m, latest_date
  WHERE m.loan_status = 'NON_ACCRUAL' AND m.as_of_date > add_months(latest_date.d, -12)),
am AS (
  SELECT DISTINCT a.loan_id FROM ${catalog}.canonical.facility_amendment a, latest_date
  WHERE a.amendment_type IN ('PIK_TOGGLE', 'MATURITY_EXTENSION') AND a.effective_date > add_months(latest_date.d, -12))
SELECT (SELECT count(*) FROM na) AS non_accrual_loans,
       (SELECT count(*) FROM am WHERE loan_id NOT IN (SELECT loan_id FROM na)) AS amendment_only_loans;
```

**Question:** why will this exceed `default_rate_ltm`, and how should you present both to IR?

<details><summary>Answer</summary>

`default_rate_ltm` counts only new non-accruals (par-weighted); this broader measure adds stress amendments, mirroring definitions like Fitch's PCDR where PIK/deferral and stressed extensions are most events (Module 06). Present both, clearly labelled, with the definition. (Not every PIK toggle or extension is distressed — refine with rating or headroom filters.) If `facility_amendment` is empty for a client (optional entity), say so rather than report zero.
</details>

### D8. Income vs capital
Run Q24. A fund has `income_return_ltm` of 10% and `capital_return_ltm` of −4%. Explain to a non-specialist.

<details><summary>Answer</summary>

Borrowers paid about 10% in interest and fees over the year, but the estimated value of the loans fell by about 4% (wider market spreads or weaker borrowers), so the total gross return was roughly 6%. Income is contractual; capital moves can reverse if loans are repaid at par.
</details>

---

## Part E — Mini case (cross-functional)

**Scenario.** It is quarter-end + 50 days. IR asks for a one-page summary for an LP: net IRR, TVPI, DPI, KS-PME for the two funds it holds, the LP's own IRR, and credit fund health (non-accruals, PIK share, early-warning count). Final NAVs have arrived for one fund; the other has only an estimate.

**Tasks:** (1) list the tables you will query; (2) name two caveats you must print on the page; (3) state how the LP could pull the same numbers itself.

<details><summary>Answer</summary>

(1) `consumption.fund_performance`, `consumption.lp_fund_performance`, `consumption.credit_portfolio`, `consumption.covenant_monitoring`, `consumption.nav_restatements` (status) — all row-secured where LP-level. (2) One fund's NAV is an ESTIMATE (subject to change; show historical estimate error); IRR includes subscription-line effects; PME depends on benchmark choice; default/non-accrual definition. (3) Through Delta Sharing — `consumption.shared_lp_fund_performance`, `shared_lp_capital_account`, `shared_lp_cash_flows`, filtered by `current_recipient('investor_id')`.
</details>

---

## Key takeaways

* Always fix the grain: `as_of_date`, `currency_basis`, `benchmark_code`, latest row per entity.
* Portfolio metrics are ratios of sums; compare vintages at equal age.
* Reconcile (TVPI = DPI + RVPI, capital account roll-forward, NAV bridge residual) before interpreting.
* Every number shown to a stakeholder needs its definition and data status (estimate vs final).

## Self-check questions

1. Which three filters make `consumption.fund_performance` one row per fund per quarter?
2. What is the difference between `default_rate_ltm` and a "PIK-inclusive" default rate?
3. Where would an LP find its own capital account through Delta Sharing?

<details><summary>Answers</summary>

1. `currency_basis`, `benchmark_code`, and `as_of_date` (or a latest-row window per `fund_id`).
2. The first counts par entering non-accrual; the second adds loans with PIK toggles (and often stressed extensions).
3. `consumption.shared_lp_capital_account`.
</details>

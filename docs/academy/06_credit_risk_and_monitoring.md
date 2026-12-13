# Module 06 — Credit Risk and Portfolio Monitoring

> **Private Markets Academy** · Level: intermediate → advanced · Reading time: ~60 min
> Prerequisite: [Module 05](05_loan_economics_and_terms.md). Next: [Module 07 — Valuation and accounting](07_valuation_and_accounting.md)

## Learning objectives

1. Explain internal risk ratings, watchlists and non-accrual status, and how they are used in monitoring.
2. Distinguish default from loss, and relate recovery to seniority and documentation.
3. Compute PD × LGD × EAD expected loss and annualised default rates, and interpret vintage loss curves and rating-migration matrices.
4. Use covenant headroom and trend signals as early-warning indicators.
5. Measure concentration (top-N, HHI) and run a simple stress test.
6. Discuss the current (2025–2026) credit cycle in private credit — defaults, PIK, liability management, liquidity of evergreen vehicles — with dated sources, and explain why published default rates disagree.
7. Find all of this in `gold.loan_metrics_quarterly`, `gold.credit_portfolio_quarterly`, `gold.covenant_monitoring`, `gold.credit_default_events`, `gold.credit_vintage_loss_curve` and `gold.credit_rating_migration`.

---

## 1. The monitoring cycle

```mermaid
flowchart LR
    CC[Quarterly compliance certificate<br/>& management accounts] --> FIN[Borrower financials<br/>leverage, ICR, FCCR, LTV]
    FIN --> COV[Covenant tests<br/>headroom, breaches]
    FIN --> RAT[Internal rating review]
    COV --> RAT
    RAT --> WL{Watchlist?}
    WL -->|yes| WO[Enhanced monitoring /<br/>workout team]
    WO --> NA{Non-accrual?}
    NA -->|yes| RES[Restructuring, recovery,<br/>write-off]
    RAT --> VAL[Valuation / mark]
    RAT --> EL["PD x LGD x EAD = expected loss"]
```

Private lenders, unlike bond investors, receive **private information** (monthly or quarterly financials, budgets, board access) and hold maintenance covenants. Good monitoring turns that information advantage into early action.

## 2. Internal ratings, watchlist and non-accrual

**Internal risk ratings** summarise a borrower's credit quality on the manager's own scale. Scales vary (1–5, 1–10, letter grades); BDCs typically disclose a 1–4 or 1–5 scale where 1 = performing above expectations and the worst grade = non-accrual / expected loss of principal. Ratings combine quantitative factors (leverage, coverage, liquidity, trend vs plan) and qualitative judgement (sponsor support, market position).

| Status | Meaning | Typical triggers |
|---|---|---|
| **Performing** | Paying as agreed | — |
| **Watchlist** | Performing but under heightened monitoring | Rating 4+, covenant headroom < 10%, missed budget, liquidity squeeze, sponsor fatigue |
| **Non-accrual** | Interest income no longer recognised because collection is doubtful; often ≥ 90 days past due or a specific judgement | Payment default, restructuring, bankruptcy |
| **Resolved** | Default worked out: restructured (lender may own equity) or loss realised | Workout complete |

> **In our platform:** `loan_position.internal_risk_rating` (integer, scale 1–5 in our data), `loan_status` (`PERFORMING`, `WATCHLIST`, `NON_ACCRUAL`, `REPAID`, `RESOLVED_RESTRUCTURED`, `RESOLVED_LOSS`), `non_accrual_flag`, `days_past_due` → `silver.fact_loan_position` (`lifecycle_bucket`, `is_open`). Loan level in `gold.loan_metrics_quarterly`: `prev_rating`, `rating_4q_ago`, `rating_change_qoq`, `is_downgrade`. Portfolio in `gold.credit_portfolio_quarterly`: `wa_risk_rating`, `pct_rated_4_or_5`, `pct_downgraded_qoq`, `watchlist_rate`, `non_accrual_rate_cost`, `non_accrual_rate_fv`. Q18.

> **Pitfall — non-accrual at cost vs at fair value:** a non-accrual rate of 2% at cost may be 0.8% at fair value because the loans are marked down. Both are legitimate; BDC disclosures often show both. Always label which (`non_accrual_rate_cost` vs `non_accrual_rate_fv`).

## 3. Default vs loss; recovery by seniority

**Default** is an event (missed payment, bankruptcy, distressed exchange, or — depending on the definition — a covenant breach or a PIK switch to avoid a payment default). **Loss** is what you ultimately do not get back:

$$\text{Loss} = \text{EAD} \times \text{LGD}, \qquad \text{LGD} = 1 - \text{recovery rate}$$

Recoveries depend on **seniority**, **collateral**, **documentation** (covenants, lien protections) and **time** to resolution. Rating-agency studies show first-lien loans recovering much more than unsecured or subordinated debt, and covenanted loans more than cov-lite: Moody's data reported in 2025 show first-lien recoveries of 57% for cov-lite vs 66% for covenanted loans over 2023–mid-2025, below post-GFC averages of 64% and 75% respectively [63]. KBRA DLD reports an implied direct-lending recovery of roughly 54% in its September 2026 data [55]. (Long-run Moody's/S&P recovery tables by seniority sit behind paywalls; we did not verify them for this curriculum — ask Risk for the licensed study.)

> **In our platform:** `credit.SENIORITY_LGD` (illustrative modelling assumptions): `REVOLVER` 30%, `FIRST_LIEN` 35%, `UNITRANCHE` 40%, `SECOND_LIEN` 60%, `MEZZANINE` / `SUBORDINATED` 75%. Realised outcomes per default in `gold.credit_default_events`: `default_date`, `par_at_default`, `recovery_amount`, `write_off_amount`, `recovery_rate`, `realized_lgd`, `modelled_lgd`, `months_to_resolution`, `leverage_at_default`, `icr_at_default`, `rating_before_default`. Q20 compares realised with modelled LGD by seniority — a key back-test.

## 4. PD, LGD, EAD and expected loss

* **PD** — probability of default over a horizon (usually 1 year).
* **LGD** — loss given default, as a fraction of exposure.
* **EAD** — exposure at default: drawn principal plus the part of undrawn commitments likely to be drawn before default (revolvers and DDTLs are drawn as borrowers weaken).
* **Expected loss** EL = PD × LGD × EAD.

**Worked example.** A unitranche loan rated 3 has $40m drawn and $10m undrawn DDTL.

* PD (rating 3) = 4.0% (our `RATING_PD` table); LGD (unitranche) = 40%
* EAD = 40 + 50% × 10 = **$45m**
* EL (1 year) = 0.04 × 0.40 × 45 = **$0.72m** (1.6% of EAD)
* Over 3 years, cumulative PD = 1 − (1 − 0.04)³ = **11.5%**

> **In our platform:** `pm_analytics.credit.RATING_PD` = {1: 0.5%, 2: 1.5%, 3: 4%, 4: 12%, 5: 35%} (illustrative through-the-cycle PDs; PD = 100% once non-accrual), `expected_loss(pd, lgd, ead, horizon)`. In `gold.loan_metrics_quarterly`: `pd_1y`, `lgd`, `ead = principal + 50% × undrawn`, `expected_loss_1y`, `expected_loss_pct`; portfolio `expected_loss_1y`, `expected_loss_rate` in `gold.credit_portfolio_quarterly`. An ML alternative — gradient-boosted P(non-accrual within 4 quarters) — writes `model_pd_4q`, `model_expected_loss` to `gold.loan_pd_predictions` (`notebooks/31_ml_credit_default_model.py`). Q23.

> **Stakeholder lens (Risk / Finance):** EL here is a monitoring metric, not an accounting allowance. Banks and insurers holding loans at amortised cost compute CECL / IFRS 9 allowances with lifetime or 12-month ECL and forward-looking scenarios — similar building blocks, different rules.

## 5. Default rates, loss rates and vintage curves

**Default rate** = defaulted par in a period / average par outstanding. To annualise a multi-period figure: 1 − (1 − cumulative rate)^(1/years). Example: $6m defaulted on $200m average par in one year → **3.0%**; $9m over two years → 1 − (1 − 0.045)^0.5 = **2.28%** a year (`credit.annualised_default_rate`).

**Net loss rate** = (write-offs − recoveries) / average par — what matters for returns. Default rates can be high while loss rates stay low if recoveries are strong.

**Vintage (static-pool) loss curves** group loans by origination year and track cumulative defaults and losses by age. Comparing vintages *at the same age* avoids the illusion that young portfolios are safe simply because loans have not had time to default.

> **In our platform:** `gold.credit_portfolio_quarterly`: `defaulted_par_in_quarter`, `default_rate_ltm` (Σ 4 quarters' defaulted par / average par), `net_loss_rate_ltm`, `prepayment_rate_ltm`, `realized_losses_in_quarter`, `recoveries_in_quarter`. `gold.credit_vintage_loss_curve`: by `sub_strategy × origination_vintage × quarters_since_origination` — `cumulative_default_rate`, `cumulative_net_loss_rate` (% of originated commitment), `cumulative_defaults`, truncated at each vintage's observed age. Q21 compares vintages at 8, 12 and 20 quarters.

## 6. Rating migration

A **migration (transition) matrix** shows, for loans in rating *i* at the start of a year, the share in each state a year later (ratings 1–5, DEFAULT, REPAID). Good rating systems show high diagonal stability for good ratings, monotonic default probabilities by rating, and few "jump to default" from good grades. Illustrative row:

| From \ to | 1 | 2 | 3 | 4 | 5 | DEFAULT | REPAID |
|---|---|---|---|---|---|---|---|
| 3 | 2% | 10% | 55% | 12% | 3% | 4% | 14% |

> **In our platform:** `gold.credit_rating_migration`: `from_rating`, `to_state`, `loan_count`, `par`, `transition_probability`, by year (`from_year`) and pooled (`is_pooled_all_years`). Q22. If the observed DEFAULT column for rating 3 differs materially from `RATING_PD[3]` = 4%, the PD table needs recalibration.

## 7. Covenant early warning

Covenants are the private lender's smoke detectors. Signals ranked roughly by lead time:

1. **Shrinking headroom** quarter after quarter (even while passing).
2. **Headroom < 10%** (our `early_warning`).
3. **Waivers and resets** — each one buys time but may signal a structural problem.
4. **Breach** (`is_breach`) → negotiation: equity cure, fee, repricing, tighter terms, or default.
5. **PIK toggle / amendment** and **maturity extension** to avoid payment default.

> **In our platform:** `gold.covenant_monitoring` (latest per loan and covenant): `headroom_pct`, `headroom_change`, `breaches_last_4`, `waivers_last_4`, `early_warning`, `deteriorating`; loan level `min_covenant_headroom`, `covenant_breach_flag`, `covenant_waiver_flag`; portfolio `pct_in_covenant_breach`. Q19. Board-commentary signals (`gold.company_commentary_insights`, `ai_extract` of `liquidity_or_covenant_concerns`) can flag issues before numbers do.

> **Pitfall — cov-lite blind spot:** cov-lite loans (`covenant_lite = true`) have no maintenance tests, so `covenant_monitoring` is silent for them. Monitor leverage and coverage trends directly (`leverage_change_vs_entry`, `interest_coverage` in `gold.loan_metrics_quarterly`).

## 8. Concentration

* **Top-N obligor share:** share of par in the largest N borrowers (`top10_obligor_concentration`).
* **Herfindahl-Hirschman Index (HHI)** = Σ wᵢ² of portfolio weights. Its inverse is the "effective number" of exposures. Example: ten loans weighted 20, 15, 15, 10, 10, 10, 5, 5, 5, 5% → HHI = **0.125** → effective number = 8 (an equal-weighted 10-loan book has HHI 0.10).
* **Sector HHI and largest sector weight** — software concentration has become a market-wide topic in 2026 (Section 10).

> **In our platform:** `credit.herfindahl`; `obligor_hhi`, `sector_hhi`, `largest_sector_weight`, `top10_obligor_concentration` in `gold.credit_portfolio_quarterly`; PE equivalents `nav_hhi`, `top5_nav_concentration` in `gold.fund_portfolio_risk`.

## 9. Stress testing

A simple, transparent stress test re-computes expected loss under shocked PDs, LGDs and ratings. Example: a $1,000m first-lien book (LGD 35%) with par by rating 1: 100, 2: 300, 3: 400, 4: 150, 5: 50 (using `RATING_PD`):

| Scenario | Assumption | 1-year EL |
|---|---|---:|
| Base | PDs as tabled, LGD 35% | **$19.8m** (2.0%) |
| One-notch downgrade | Every loan moves down one grade (5 stays 5), LGD 35% | **$46.0m** (4.6%) |
| Severe | PDs × 2 (cap 100%), LGD 45% | **$50.9m** (5.1%) |

Official-sector stress exercises use similar building blocks: the ECB's May 2026 analysis applied 10% PD / 50% LGD generally and 30% PD / 80% LGD to software exposures [36]; the Bank of England is running a system-wide exploratory scenario on private markets (launched December 2025, scenario published June 2026, final report expected early 2027) [37]. Add rate shocks too: higher base rates lower interest coverage for floating-rate borrowers; lower base rates cut lender income (watch floors, `floor_in_the_money`).

## 10. The current credit cycle (as of December 2026)

> Everything in this section is time-sensitive. Figures are quoted with the date and source; several come from secondary reporting of paywalled research and are flagged.

### 10.1 Why published default rates disagree

| Measure (latest seen) | Value | As of | What it counts |
|---|---:|---|---|
| Fitch U.S. Private Credit Default Rate (PCDR) | **6.2%** (Sep: 6.3%) | TTM Oct 2026 | Broad: ~49% of events were interest deferral / PIK in place of cash, 38% stressed maturity extensions, only ~13% payment defaults or bankruptcies; small borrowers (EBITDA < $25m) 10.7% [61] *(secondary)* |
| Moody's (MM CLO borrowers) | **4.0%** reported; **5.8%** incl. PIK amendments and distressed extensions | 12 months to Jun 2026 | Shows the definitional gap directly [62] *(secondary)* |
| Proskauer Private Credit Default Index | **2.41%** (Q2: 2.51%; Q4 2025: 2.46%) | Q3 2026 | Senior secured/unitranche loans of participating lenders [57, 58] |
| KBRA DLD direct lending | **2.2%** | Sep 2026 | Closer to payment default; LGD ~1% of par, implied recovery ~54% [55] |
| KBRA Middle Market Default Monitor | 3.6% by count / 2.4% by debt | LTM Sep 2026 | Forward-looking, includes imminent defaults [56] |
| Lincoln International covenant default rate | 2.7% (Q1: 3.1%) | Q2 2026 | Covenant defaults in Lincoln's valued portfolio [59] |

**Lesson for the data team:** a "default rate" is meaningless without its definition (payment vs covenant vs PIK/extension), weighting (issuer count vs par), universe (borrower size, sponsor vs non-sponsored) and window. Our `default_rate_ltm` counts **par entering non-accrual** — closest to the narrower measures — so it will not match Fitch's PCDR, and should not be expected to.

### 10.2 PIK and "shadow defaults"

* Lincoln: PIK present in **11.1%** of loans in Q2 2026; PIK **11.3%** of interest income; "bad PIK" (PIK added after closing) **55.4%** of PIK loans = **6.2%** of all loans — Lincoln calls this a "shadow default rate" [59].
* Boston Fed: share of BDC loans with PIK rose from about 6% (early 2022) to about 10% (early 2026) [34].
* The Fed's November 2026 Financial Stability Report: "elevated usage of PIK indicates some degree of potential repayment difficulties"; it describes the private credit default rate as at the upper end of its short historical distribution [32].
* The Alternative Credit Council, using a different denominator, puts amended PIK at 1.6% of total interest dollars in Q2 2026 [60].

> **In our platform:** separate PIK by origin — `pik_rate > 0` at origination on `dim_loan_facility` vs `facility_amendment.amendment_type = 'PIK_TOGGLE'` later. `pik_income_share` and `pct_par_with_pik` give the portfolio view; a "bad PIK" share is a natural new gold metric.

### 10.3 Liability management and amendments

In the broadly syndicated market, liability-management exercises (LMEs: distressed exchanges, drop-downs, uptiers) became a major default type; PitchBook LCD's issuer-count default rate including LMEs was about 3.0% versus a payment-only rate near 0.6% by principal (late 2026, as summarised secondarily) [64]. In private credit the equivalent is quieter: PIK amendments and maturity extensions negotiated in a small lender group, which is why the Fitch and Moody's adjusted figures above are higher than payment-based indices.

### 10.4 Software, AI disruption and marks

The BIS estimates SaaS loans by private credit at more than $500bn at end-2025, 19% of direct loans, and noted software equities fell ~30% and BDCs ~10% between October 2025 and February 2026 [39]. The IMF (April 2026) estimates about one-fifth of direct-lending loans are to software companies and warned selective-default rates could rise two to three times under stress [28]. Lincoln reported software loans with LTV above 50% marked at 87.1% of par in Q2 2026 [59].

### 10.5 Liquidity of evergreen vehicles

In 2026 several large non-traded BDCs received redemption requests above their 5%-of-NAV quarterly caps and pro-rated withdrawals (e.g. requests of 11.2% at one large fund in Q1 2026 [67]; about $5.4bn of requests across two funds at another manager [68]); Fitch reported average requests of 9.8% of shares at 13 of 15 perpetual non-traded BDCs in Q3 2026, down from 10.3% in Q2 [66]. The IMF estimated some perpetual BDCs could meet 5% quarterly redemptions for 9–11 quarters under mild stress [28].

### 10.6 Episodes and system links

The September–October 2025 failures of subprime auto lender Tricolor and auto-parts maker First Brands prompted public warnings about hidden credit risk ("when you see one cockroach, there are probably more", J.P. Morgan's CEO, October 2025), although commentators noted most First Brands debt sat with banks and public markets rather than private credit funds [69]. Regulators increasingly focus on interconnections: the Fed reports bank commitments to non-banks above $2.8tn [32]; the IMF reports US bank loans to non-bank financial institutions up 18% in 2026 [29]; the FSB published a dedicated report on private credit vulnerabilities in May 2026 [35].

### 10.7 Rates

After cutting rates in 2024 and 2025 (to a 3.50–3.75% target range by December 2025), the Federal Reserve **raised** the federal funds target range in September 2026 and again on 9–10 December 2026 to **4.00–4.25%** [33]. For floating-rate borrowers this reverses some of the interest-coverage relief of 2024–25; for lenders it supports income. Check the latest decision before relying on this.

> **Stakeholder lens (IR / Investment committee):** expect questions like "What is our default rate on Fitch's definition?" Prepare a reconciliation: payment defaults (non-accrual), plus PIK amendments, plus distressed maturity extensions — all derivable from `loan_position` and `facility_amendment`.

---

## Key takeaways

* Ratings, watchlists and non-accrual are the manager's judgement layer; track their changes (downgrades, migration) not just levels.
* Default ≠ loss: loss = EAD × LGD; recovery depends on seniority, covenants and time.
* EL = PD × LGD × EAD; EAD includes expected drawing of undrawn commitments.
* Compare vintages at equal age; back-test modelled PD/LGD against realised outcomes.
* Covenant headroom trends and amendments (waivers, PIK toggles, extensions) are the earliest warnings.
* As of late 2026, private credit default rates range from ~2% to ~6%+ depending on definition; PIK usage and amendments are elevated; software concentration and evergreen-vehicle liquidity are the market's main debates.

## Self-check questions

1. A first-lien loan rated 4 has $25m drawn and no undrawn commitment. What is its 1-year EL in our model?
2. Why can `non_accrual_rate_fv` be lower than `non_accrual_rate_cost`?
3. A vintage shows 1.5% cumulative defaults after 8 quarters, an older vintage 2.5% after 20 quarters. Which is worse?
4. Compute HHI for four loans weighted 40/30/20/10%. What is the effective number of names?
5. Why does Fitch's PCDR exceed Proskauer's index by a factor of ~2.5?
6. Which table and columns would you use to test whether our LGD assumptions are too optimistic?

<details><summary>Answers</summary>

1. 0.12 × 0.35 × 25 = **$1.05m**.
2. Non-accrual loans are marked well below cost, so their share of total fair value is smaller than their share of cost.
3. Cannot tell from these numbers — compare at the same age (e.g. both at 8 quarters, Q21). If the older vintage was 0.8% at quarter 8, the newer one is worse.
4. 0.16 + 0.09 + 0.04 + 0.01 = **0.30**; effective number ≈ 3.3.
5. Fitch counts PIK switches/deferrals and stressed maturity extensions (~87% of its events) as defaults and its universe skews to smaller borrowers; Proskauer is closer to payment/bankruptcy defaults of larger senior loans.
6. `gold.credit_default_events`: `realized_lgd` vs `modelled_lgd` by `seniority` (Q20), plus `months_to_resolution`.
</details>

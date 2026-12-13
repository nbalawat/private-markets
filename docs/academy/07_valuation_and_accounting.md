# Module 07 — Valuation and Accounting

> **Private Markets Academy** · Level: intermediate · Reading time: ~45 min
> Prerequisite: Modules [02](02_fund_mechanics.md), [05](05_loan_economics_and_terms.md). Next: [Module 08 — The LP perspective](08_lp_perspective.md)

## Learning objectives

1. Define fair value under ASC 820 / IFRS 13 and explain the Level 1–3 hierarchy.
2. Describe the IPEV Valuation Guidelines and what changed in the 2025 edition.
3. Apply the main valuation techniques: market comparables with calibration, DCF, recent transaction, and yield (discount-rate) analysis for loans.
4. Explain valuation governance: policies, committees, independent valuation agents, auditors, and for registered funds and BDCs SEC Rule 2a-5.
5. Distinguish NAV estimates, final NAVs and restatements and analyse their reliability with our data.
6. Map every concept to `valuation`, `loan_position`, `fund_nav_report` and the gold tables that use them.

---

## 1. Why valuation is the heart of private markets reporting

Every unrealised figure we compute — NAV, RVPI, TVPI, IRR, PME, LTV, expected loss weights, exposure — rests on a **valuation** that is an estimate, not a traded price. Investment companies (funds) report investments at **fair value** through profit or loss rather than at cost: under US GAAP via ASC 946 (investment companies) and ASC 820 (fair value measurement); under IFRS, IFRS 10's investment-entity exception requires qualifying investment entities to measure subsidiaries at fair value through profit or loss rather than consolidate them (amendments issued October 2012, effective 2014) [12].

## 2. Fair value and the hierarchy

**Fair value** is the price that would be received to sell an asset in an **orderly transaction between market participants** at the measurement date — an *exit price*, from the perspective of market participants, not the holder's intent to hold [10, 11].

| Level | Inputs | Private markets examples |
|---|---|---|
| Level 1 | Quoted prices in active markets for identical assets | A portfolio company after IPO (listed shares) |
| Level 2 | Observable inputs other than Level 1 quotes | A broadly syndicated loan with dealer quotes; FX forwards |
| **Level 3** | **Unobservable inputs** (the entity's own assumptions about what market participants would use) | Nearly all private equity holdings and direct loans |

Level 3 disclosures require the valuation technique, significant unobservable inputs and their ranges (e.g. "EV/EBITDA multiple 9.0x–14.5x, weighted average 11.8x"; "discount rate 9.5%–14.0%"), and a roll-forward of Level 3 balances.

> **Pitfall:** "Level 3" does not mean "unreliable" or "made up". It means the inputs are unobservable and therefore judgement-heavy — which is why governance and calibration matter.

## 3. The IPEV Valuation Guidelines

The **International Private Equity and Venture Capital (IPEV) Valuation Guidelines** translate fair-value accounting into practice for private capital. Key principles:

* Measure **fair value at each measurement date** (not just at cost until exit); cost or the price of a recent investment can be a starting point but must be tested for changes since.
* **Calibration:** at the transaction date, the valuation model's inputs should reproduce the transaction price; subsequent valuations roll that calibration forward with market and company changes.
* Use **market participant** assumptions, consider the **unit of account** and the whole instrument (including rights and preferences).
* Apply a **consistent** approach, with judgement and documentation.

The **2025 edition was published on 11 December 2025**, superseding the 2022 edition; advisers report it applies to reporting periods beginning on or after 1 April 2026 with early adoption encouraged. The core fair-value principles are unchanged; additions include guidance on convertible and hybrid instruments and more on calibration [8]. The AICPA's *Valuation of Portfolio Company Investments of Venture Capital and Private Equity Funds and Other Investment Companies* guide (2019) is the main non-authoritative US practice aid [9].

> **Stakeholder lens (Valuation committee / auditors):** "Which edition of IPEV does our policy reference, and has the policy been updated for the 2025 edition?" is a reasonable question to ask the finance team in 2026.

## 4. Valuation techniques

### 4.1 Market approach — comparables with calibration (most common for PE)

EV = (company metric) × (multiple from comparable listed companies or transactions) ± adjustments; equity = EV − net debt; the fund's value = ownership × equity (subject to the instrument's rights in the waterfall of the company's capital structure).

**Worked example (fictional *Bluefin Clinical Services*).** At entry the fund paid **11.0x** EBITDA when the listed peer median was **13.0x**, implying a calibrated discount to peers of 11/13 = 0.846. Today: LTM EBITDA = **50**, peer median = **12.0x**, net debt = **250**, ownership **80%**.

* Calibrated multiple = 12.0 × 0.846 = **10.15x**
* EV = 50 × 10.15 = **507.7**; equity = 507.7 − 250 = **257.7**
* Fund's fair value = 0.80 × 257.7 = **206.2**

Without calibration (applying 12.0x directly) EV would be 600 and the fund's value 280 — a 36% difference that comes only from method choice. That is why auditors focus on calibration.

### 4.2 Income approach — discounted cash flow (DCF)

PV of projected free cash flows at a risk-adjusted discount rate plus a terminal value. Used as a cross-check, or as primary method for infrastructure, real assets and some later-stage companies. Highly sensitive to discount rate and terminal assumptions.

### 4.3 Price of recent investment / recent transaction

A new financing round or secondary transaction provides evidence of value — common in venture capital. IPEV cautions that it must be assessed for whether it is orderly, the rights attached to the new instrument, and changes since the transaction.

### 4.4 Yield (discount-rate) analysis — the standard for private loans

For a performing loan held by a credit fund, fair value is typically the PV of the loan's contractual cash flows discounted at a **market yield** that a market participant would require today for a loan of similar credit risk, structure and tenor. The market yield is derived by **calibrating** to the origination yield and then adjusting for (a) changes in market spreads (e.g. leveraged loan or direct lending spread indices) and (b) changes in the borrower's credit profile (leverage, coverage, rating). Credit-impaired loans move to **recovery / enterprise value** analysis (what the lender would receive from the borrower's EV in a restructuring).

**Worked example.** A loan has 4 years remaining, a 9.00% coupon (floating, current), 1% annual amortisation, quarterly payments.

| Required market yield | Fair value price | Interpretation |
|---|---:|---|
| 9.00% (unchanged since origination) | **100.00** | Coupon = required yield |
| 10.00% (spreads widened 100 bps) | **96.79** | Market-wide repricing |
| 11.50% (borrower downgraded and spreads wider) | **92.21** | Credit-specific deterioration |

(Prices computed with `pm_analytics.credit.price_from_yield`.) Note that because the coupon floats, base-rate moves do not change the price much — the **spread** component of the discount rate drives value, which is why we label `modified_duration` as spread duration.

> **In our platform (PE):** `valuation` → `silver.fact_valuation` (latest `version` per `investment_id, valuation_date` wins; `was_restated` flag): `fair_value`, `cost_basis`, `ownership_pct`, `enterprise_value`, `net_debt`, `equity_value`, `valuation_multiple`, `valuation_metric`, `valuation_method` (vocabulary `MARKET_COMPARABLES`, `DCF`, `RECENT_TRANSACTION`, `EXIT_PRICE`). Gold uses them in `gold.investment_performance_quarterly` / `_current`, `gold.portfolio_company_kpis_quarterly` (`ev_to_ebitda`, `multiple_change_since_entry`) and exposure by `INSTRUMENT_OR_METHOD` in `gold.fund_exposure_quarterly`.

> **In our platform (credit):** `loan_position` → `silver.fact_loan_position` holds `fair_value_price` (% of par), `fair_value`, `amortized_cost`, `accrued_interest`, `principal_outstanding`. Gross value for credit funds is Σ(`fair_value` + `accrued_interest`). `unrealized_gain_loss` and `wa_price` are in `gold.credit_portfolio_quarterly`; YTM at the mark (`ytm`) is effectively the market yield implied by the valuation.

> **Pitfall — marks vs model yields:** if `ytm` (implied by the mark) is far below what credit stats suggest (e.g. a loan with rising leverage and falling ICR still at 99–100), the mark may be stale. Compare `fair_value_price` changes with `rating_change_qoq` and `leverage_change_vs_entry` in `gold.loan_metrics_quarterly`.

## 5. Valuation governance

| Element | What good looks like |
|---|---|
| Valuation policy | Written, approved, references ASC 820/IFRS 13 and IPEV; defines methods by asset type, frequency, overrides |
| Valuation committee | Independent of deal teams; minutes and challenge documented |
| Independent valuation agents | Third parties review or perform valuations for a rotating subset or all Level 3 assets, often quarterly for credit |
| Audit | Annual audit of fund financial statements, testing valuations |
| Back-testing | Compare exit prices with the last marks before exit; investigate systematic gaps |
| Regulation | US registered funds and BDCs: **SEC Rule 2a-5** (adopted December 2020, compliance from 8 September 2022) defines "good faith" fair value determinations, allowing the board to designate a "valuation designee" (often the adviser) subject to oversight [22] |

Research shows why governance matters: Brown, Gredil and Kaplan find some underperforming GPs inflate NAVs while fundraising (though investors largely see through it), while top performers tend to understate [84]; Jenkinson, Sousa and Stucke find NAVs are conservative on average over a fund's life but inflated around fundraising [85].

> **Stakeholder lens (Risk / regulators):** dispersion in how different lenders mark the *same* loan has drawn supervisory and media attention in the private credit market; see Module 06 for dated commentary. Our data can measure this when several funds hold the same `borrower_id`.

## 6. NAV estimates, finals and restatements

Fund administrators and GPs often produce:

1. An **estimate** ("flash") NAV shortly after quarter end, using prior-quarter marks rolled forward for cash flows and listed prices;
2. The **final** NAV 45–90+ days after quarter end, when portfolio company financials and the valuation committee are complete;
3. Occasionally a **restated** NAV correcting an error after final.

LPs who need timely quarter-end numbers (e.g. for their own reporting) often use "lagged" NAVs (prior quarter's final, rolled forward for cash flows). Mixing lagged and current NAVs across a portfolio is a common source of inconsistency.

> **In our platform:** `fund_nav_report.report_status` ∈ `ESTIMATE`, `FINAL`, `RESTATED` with `reported_at`. `silver.fact_fund_nav` keeps the latest per `(fund_id, period_end_date)` with precedence RESTATED > FINAL > ESTIMATE (AUTO CDC SCD1 sequenced by `status_rank`, `reported_at`); `silver.fund_nav_report_history` keeps all versions. `gold.nav_restatement_analysis` (view `consumption.nav_restatements`) computes `estimate_nav`, `final_nav`, `restated_nav`, `estimate_vs_final_pct = estimate/final − 1`, `restatement_pct`, `was_restated`, `report_versions`, `days_to_final`. Q26 ranks funds by average absolute estimate error. PE valuations are versioned the same way (`valuation.version`, highest wins).

**Example:** estimate NAV 102.0, final NAV 100.0 → `estimate_vs_final_pct` = +2.0%. If an LP reported 102.0 to its board, it must true-up next quarter.

> **Pitfall — "what did we report?":** because silver keeps the *latest* NAV, re-running history overwrites what was originally reported. For audit trails, query `silver.fund_nav_report_history` or use Delta time travel on gold tables; never assume today's gold equals last quarter's published report.

## 7. Accounting touchpoints a data team meets

| Topic | Practical implication |
|---|---|
| Fair value vs amortised cost (loans) | Credit funds report fair value; banks and some insurers hold loans at amortised cost with expected-credit-loss allowances (CECL / IFRS 9). Our `loan_position` carries both `fair_value` and `amortized_cost`. |
| Accrued interest | Part of value but separately reported; we add `accrued_interest` to loan fair value for gross value. |
| Non-accrual | Interest income stops being recognised when collection is doubtful; see Module 06. |
| Unrealised vs realised gains | Capital account `net_investment_income_and_gains` combines both; NAV bridge splits gross value change, fees and carry. |
| Accrued carry | Liability on hypothetical liquidation; reverses if values fall (Module 02). |
| Functional currency | Funds report in their currency; LP aggregation in USD uses spot for balances and average for flows (our `currency_basis = 'USD'`). |

---

## Key takeaways

* Fair value is an exit price under market-participant assumptions; almost all private holdings are Level 3.
* IPEV provides the practical framework; the 2025 edition (published 11 December 2025) keeps the principles and adds guidance on hybrids and calibration.
* Calibration to the entry price is the single most important discipline in comparables and yield analysis.
* Loans are valued by discounting contractual cash flows at a calibrated market yield; spreads, not base rates, drive floater values.
* Governance (policy, committee, independent agents, audit, Rule 2a-5 for registered funds/BDCs) underpins credibility.
* NAV versions (estimate/final/restated) are first-class data in our platform; measure their reliability rather than hide it.

## Self-check questions

1. Why is a direct loan typically Level 3 while a broadly syndicated loan may be Level 2?
2. Re-do the Bluefin example if the peer median rises to 14.0x. What is the fund's fair value?
3. A loan's mark stays at 99.5 while its rating moves from 2 to 4 and leverage rises 1.5x. What would you check, in which table?
4. What does `estimate_vs_final_pct = −3%` mean, and who should care?
5. Under Rule 2a-5, who may perform fair value determinations for a BDC?

<details><summary>Answers</summary>

1. No observable quotes for the direct loan; BSL loans have dealer quotes/observable trades.
2. 14.0 × 0.846 = 11.85x; EV = 592.3; equity = 342.3; × 0.8 = **273.8**.
3. `gold.loan_metrics_quarterly`: `fair_value_price` trend vs `rating_change_qoq`, `leverage_change_vs_entry`, `interest_coverage`, `ytm` (implied yield too low for the risk?), and `gold.covenant_monitoring` headroom. Raise with the valuation team.
4. The estimate was 3% below the final NAV; LPs and IR who used the estimate understated value; persistent bias suggests the estimation process needs improving.
5. The board, which may designate a valuation designee (typically the investment adviser) subject to board oversight and reporting.
</details>

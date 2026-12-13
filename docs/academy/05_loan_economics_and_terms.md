# Module 05 — Loan Economics and Terms

> **Private Markets Academy** · Level: intermediate · Reading time: ~55 min
> Prerequisite: [Module 04](04_private_credit_fundamentals.md). Next: [Module 06 — Credit risk and monitoring](06_credit_risk_and_monitoring.md)

## Learning objectives

1. Build up a floating-rate loan coupon from base rate, floor and spread, and add PIK.
2. Explain OID and upfront fees and convert them into yield using the market's "3-year" convention.
3. Describe call protection, amortisation, delayed-draw and revolving facilities, and how each changes the cash-flow profile.
4. Distinguish maintenance from incurrence covenants, define leverage, ICR and FCCR, and compute covenant headroom.
5. Explain amendments, waivers, PIK toggles and amend-and-extend, and how they show up in data.
6. Compute all-in yield, YTM, YTW, duration and WAL for a worked example and reproduce them with the platform's code.

---

## 1. Anatomy of a direct loan

A typical sponsor-backed direct loan is a **senior secured, floating-rate term loan** (often **unitranche**) of 5–7 years, sometimes with a **revolver** and a **delayed-draw term loan (DDTL)** for acquisitions. The terms are set in a credit agreement negotiated between the lender(s) and the borrower (and its private equity sponsor).

```mermaid
flowchart LR
    S[PE sponsor] -->|equity 40-60% of EV| H[HoldCo]
    H --> B[Borrower OpCo]
    L1[Direct lender / club] -->|Unitranche term loan + DDTL| B
    L2[Bank or lender] -->|Revolver, super-senior| B
    B -->|quarterly interest + amortisation| L1
    B -->|compliance certificate: EBITDA, leverage, ICR| L1
```

> **In our platform:** the facility is the canonical `loan_facility` → `silver.dim_loan_facility` (one row per `loan_id`, latest terms, SCD1 on `last_modified`): `facility_type` (`FIRST_LIEN_TERM_LOAN`, `UNITRANCHE`, `SECOND_LIEN_TERM_LOAN`, `REVOLVER`, `DELAYED_DRAW_TERM_LOAN`, `MEZZANINE_NOTE`, `RESCUE_FINANCING`, `DISTRESSED_PURCHASE`), `seniority`, `commitment_amount`, `origination_date`, `maturity_date`, `rate_type`, `reference_rate`, `spread_bps`, `floor_bps`, `fixed_coupon`, `pik_rate`, `oid_price`, `upfront_fee_pct`, `amortization_pct_annual`, `call_protection`, `covenant_lite`, `max_net_leverage_covenant`, `min_interest_coverage_covenant`, entry metrics (`entry_senior_leverage`, `entry_total_leverage`, `entry_ltv`, `entry_ev_multiple`) and `internal_rating_at_close`. Quarter-end state is `loan_position` → `silver.fact_loan_position`.

## 2. Floating-rate mechanics

### 2.1 Base rates

* **USD:** loans reference **Term SOFR** (typically 1- or 3-month), published by CME based on the Secured Overnight Financing Rate administered by the Federal Reserve Bank of New York (first published April 2018) [16].
* **EUR:** **EURIBOR** (administered by EMMI); overnight €STR published by the ECB since October 2019 [17].
* **GBP:** SONIA (compounded in arrears).

USD LIBOR panel settings ended after 30 June 2023 and the last synthetic USD LIBOR settings after 30 September 2024 [19]. Legacy loans that transitioned often added a **credit spread adjustment (CSA)**; the ARRC/ISDA fallback spread for 3-month LIBOR is **26.161 bps** (1M: 11.448 bps; 6M: 42.826 bps) [18]. In new deals CSAs have largely disappeared into the spread.

> **In our platform:** base rates come from `market_data/reference_rates` → `silver.market_reference_rate_monthly` keyed by `(rate_code, month_end)`; vocabulary `reference_rate` currently includes `USD_3M_TERM_RATE` and `EUR_3M_INTERBANK` (open vocabulary — extend it for SONIA, 1M Term SOFR, etc.).

### 2.2 Coupon build-up

$$\text{cash coupon} = \max(\text{base rate},\ \text{floor}) + \text{spread}, \qquad \text{total coupon} = \text{cash coupon} + \text{PIK rate}$$

A **floor** protects the lender if base rates fall: with SOFR at 0.50% and a 0.75% floor, the loan pays 0.75% + spread. Floors were valuable in the 2010s zero-rate era; with base rates well above floors since 2022 they are "out of the money", but they come back into play if rates are cut sharply.

> **In our platform:** `pm_analytics.credit.current_coupon` → in `gold.loan_metrics_quarterly`: `effective_base_rate = max(base_rate, floor)`, `floor_in_the_money`, `cash_coupon`, `pik_coupon`, `total_coupon`, `pik_share_of_coupon`. Portfolio roll-ups in `gold.credit_portfolio_quarterly`: `wa_cash_coupon`, `wa_total_coupon`, `wa_spread_bps`, `pct_floating_rate`, `pct_floors_in_the_money`. Q25 lists loans exposed to falling rates.

## 3. OID and upfront fees

Lenders often fund a loan at a discount — **original issue discount (OID)**, e.g. a price of 98.0 means the lender wires $98 for every $100 of par — and/or charge an **upfront (closing) fee** (e.g. 1–2%). Economically both increase the lender's yield. The market quotes an **all-in yield** that spreads the discount over an assumed **3-year** life (because most direct loans are refinanced or repaid well before maturity):

$$\text{all-in yield at par} = \text{total coupon} + \frac{(100 - \text{OID price})/100 + \text{upfront fee}}{3}$$

> **In our platform:** `pm_analytics.credit.all_in_yield(total_coupon, oid_price, upfront_fee_pct, assumed_life_years=3.0)` → `all_in_yield_at_par` in `gold.loan_metrics_quarterly`, `wa_all_in_yield_at_par` in `gold.credit_portfolio_quarterly`. At funding, retained OID/fees are a loan transaction of type `UPFRONT_FEE_AND_OID` (inflow).

> **Pitfall (accounting vs analytics):** under US GAAP the OID and most origination fees are deferred and accreted into interest income over the loan's life (effective interest method), which is why `amortized_cost` on `loan_position` differs from par. Analytics "all-in yield" conventions are not accounting income.

## 4. PIK and PIK toggles

**Payment-in-kind (PIK)** interest is not paid in cash; it is added to principal and compounds. A **PIK toggle** lets the borrower elect PIK instead of cash for some periods (sometimes at a higher rate). Example: $100.0m principal with 2% PIK compounding quarterly for 3 years grows to 100 × (1 + 0.02/4)¹² = **$106.17m**.

PIK at origination is a deliberate structure (e.g. high-growth software borrowers with recurring revenue but little free cash flow). PIK introduced *by amendment* after a borrower struggles to pay cash interest is a credit warning sign (Module 06 discusses market data on this).

> **In our platform:** facility `pik_rate`; amendment type `PIK_TOGGLE` with boolean `pik_toggle` on `facility_amendment`; non-cash loan transaction `PIK_CAPITALIZATION` (classified `NON_CASH` in `silver.fact_loan_transaction` and **excluded from IRR** because no cash moved); portfolio `pik_income_share` and `pct_par_with_pik` in `gold.credit_portfolio_quarterly`. Q17 shows `pik_income_pct`.

## 5. Repayment profile: amortisation, prepayment and call protection

* **Amortisation:** scheduled principal repayment, typically 1% a year for sponsor-backed term loans (bullet at maturity for the rest); more for non-sponsored or asset-based loans. Field: `amortization_pct_annual`; transaction `SCHEDULED_AMORTIZATION`.
* **Prepayment:** most private loans can be repaid early (refinancing, sale of the company). Transactions `PREPAYMENT`, `REPAYMENT_AT_MATURITY`.
* **Call protection:** a prepayment premium for early repayment, quoted like **"102/101"** — 2% premium in year 1, 1% in year 2, par thereafter — or "non-call" periods. Field: `call_protection`; transaction `PREPAYMENT_PREMIUM`.

### 5.1 Delayed-draw and revolvers

* **DDTL:** committed but undrawn for an availability period (e.g. 18–24 months) to fund acquisitions; the lender earns a **ticking fee** on undrawn amounts.
* **Revolver:** drawn and repaid repeatedly; the lender earns interest on drawn and a **commitment fee** on undrawn amounts. Revolvers are typically super-senior and are drawn heavily just before defaults — the reason exposure at default (EAD) includes part of undrawn commitments (Module 06).

> **In our platform:** `loan_position.unfunded_commitment`; transactions `REVOLVER_DRAW`, `REVOLVER_REPAYMENT`, `COMMITMENT_FEE`; `ead = principal + 50% × undrawn` in `gold.loan_metrics_quarterly`.

## 6. Covenants

**Covenants** are promises by the borrower. **Financial maintenance covenants** are tested every quarter (from the compliance certificate) regardless of what the borrower does; **incurrence covenants** are tested only when the borrower takes an action (raising debt, paying a dividend, making an acquisition). Loans with only incurrence covenants are **covenant-lite** ("cov-lite") — dominant in the broadly syndicated loan market; less so, but growing, in the upper middle market. Maintenance covenants give private lenders an early seat at the table: a breach lets them reprice, demand equity cures or tighten terms long before a payment default.

| Covenant | Definition | Direction | Typical setting (illustrative) |
|---|---|---|---|
| Max (net) leverage | (Net) debt / EBITDA | MAX | set with ~25–35% cushion to the sponsor's model |
| Min interest coverage (ICR) | EBITDA / cash interest | MIN | e.g. ≥ 1.5–2.0x |
| Min fixed-charge coverage (FCCR) | (EBITDA − capex [− taxes]) / (interest + scheduled principal) | MIN | e.g. ≥ 1.0–1.25x |
| Max capex | Capital expenditure | MAX | budget + carry-forward |
| Min liquidity | Cash + revolver availability | MIN | common in recurring-revenue (ARR) loans |

**EBITDA definitions matter enormously**: "adjusted EBITDA" with add-backs (synergies, cost savings, one-offs) can be 20–30% above reported EBITDA, so a "5.0x" deal may be 6.5x on reported numbers. Recurring-revenue loans may test leverage on ARR instead of EBITDA.

**Headroom** (also called cushion) is the distance to the threshold as a % of the threshold:

* MAX covenant: (threshold − actual) / threshold. Max leverage 6.00x, actual 5.50x → **8.3%** headroom.
* MIN covenant: (actual − threshold) / threshold. Min ICR 2.00x, actual 2.30x → **15.0%** headroom.

> **In our platform:** borrower statistics from the compliance certificate: `borrower_financials` → `silver.fact_borrower_financials` with derived `net_debt`, `net_leverage = net_debt/EBITDA`, `senior_leverage`, `interest_coverage = EBITDA/interest`, `fixed_charge_coverage = (EBITDA − capex)/interest` (a simplified FCCR: denominator is interest only), `loan_to_value = total debt / EV`. Tests: `covenant_test` → `silver.fact_covenant_test` (`covenant_type` ∈ `MAX_NET_LEVERAGE`, `MIN_INTEREST_COVERAGE`, `MIN_FIXED_CHARGE_COVERAGE`, `MAX_CAPEX`, `MIN_LIQUIDITY`; `threshold`, `actual_value`, `direction` MAX/MIN, `test_result` PASS/BREACH, `waiver_granted`), with `headroom_pct` and `is_breach` computed by `pm_analytics.credit.covenant_headroom`. `gold.covenant_monitoring` flags `early_warning` (headroom < 10% and not breached) and `deteriorating` (headroom down by more than 5 points q/q). In the example above the leverage test would be an **early warning**. Q19.

## 7. Amendments, waivers and amend-and-extend

Private loans are amended frequently — far more than bonds — because there is a small group of lenders to negotiate with:

| Amendment | What changes | Why it matters for data |
|---|---|---|
| Covenant waiver | One-off forgiveness of a breach (usually for a fee) | `waiver_granted` on the test; `AMENDMENT_FEE` transaction |
| Covenant reset | New thresholds going forward | Historical headroom must use the threshold *in force at the test date* |
| Repricing | Spread up (stress) or down (strong borrower / competitive market) | `old_spread_bps` → `new_spread_bps` |
| Maturity extension / amend-and-extend (A&E) | Maturity pushed out, often with higher spread or fees | `old_maturity_date` → `new_maturity_date`; changes WAL, YTM |
| PIK toggle | Cash interest switched to PIK | `pik_toggle`; affects cash yield and non-accrual judgement |
| Incremental / accordion | Additional commitment | `incremental_commitment` |

> **In our platform:** canonical `facility_amendment` (`amendment_type` vocabulary: `COVENANT_RESET`, `COVENANT_WAIVER`, `MATURITY_EXTENSION`, `REPRICING`, `PIK_TOGGLE`, `INCREMENTAL`), passed through as `canonical.facility_amendment`. Because `dim_loan_facility` holds **latest** terms (SCD1), point-in-time analyses ("what was the spread when we reported Q2 2024?") must replay amendments by `effective_date`.

> **Pitfall:** an "amend-and-extend" that adds PIK and pushes maturity can keep a loan "performing" on paper while economic value falls. Analysts should track amendment counts per borrower alongside ratings and marks; Module 06 covers how the market views this.

## 8. Worked example: from term sheet to YTM, YTW, duration and WAL

*Alder Ridge Software, Inc.* (fictional) borrows a **$100m unitranche**:

| Term | Value |
|---|---|
| Base rate | 3M Term SOFR, assumed **3.75%** for this example (illustrative, not a market quote) |
| Floor / spread | 0.75% / **525 bps** |
| OID / upfront fee | **98.0** / **1.0%** |
| Maturity / amortisation | **5 years** / **1% per year**, quarterly payments, bullet at maturity |
| Call protection | **102/101** |

**Step 1 — coupon.** max(3.75%, 0.75%) + 5.25% = **9.00%** cash coupon (no PIK). If SOFR fell to 0.50%, the floor would bind: 0.75% + 5.25% = 6.00%.

**Step 2 — all-in yield at par (3-year convention).** Discount = (100 − 98)/100 + 1.0% = 3.0%; 3.0% / 3 = 1.00% → **10.00%**.

**Step 3 — yield to maturity (YTM).** The lender effectively pays 97.0 (98.0 OID less the 1% fee) for quarterly coupons of 9.00% on a balance amortising 0.25% per quarter and a bullet at year 5. Solving price = PV(cash flows) with quarterly compounding gives **YTM ≈ 9.78%**. Assuming repayment at par after 3 years (the convention behind Step 2) gives a **yield to 3 years ≈ 10.19%**. Why does the "3-year" rule of thumb (10.00%) differ from both? Because it is a straight-line approximation that ignores compounding and amortisation; treat it as a quoting convention, not a precise yield.

**Step 4 — duration and WAL at issue (at YTM 9.78%).**

| Measure | Value | Meaning |
|---|---:|---|
| Macaulay duration | 3.97 years | PV-weighted average time of cash flows |
| Modified duration | 3.88 | % price change for a 1% change in **yield** — for a floater this is **spread duration** (sensitivity to credit spread), because the base rate resets every quarter |
| Interest-rate duration of a floater | ≈ 0.25 years | Time to next reset (not computed in our tables) |
| Weighted-average life (WAL) | 4.88 years | Principal-weighted average time to repayment |

**Step 5 — secondary mark and yield to worst (YTW).** Eighteen months later (3.5 years remaining) the loan is marked at **101.0** because the borrower has performed well and spreads have tightened. The 102/101 protection means a par call becomes possible at the 2-year anniversary (0.5 years from now). Yields:

| Scenario | Yield |
|---|---:|
| YTM (held to maturity) | **8.66%** |
| Yield if repaid at par in 0.5 years (end of call protection) | **6.95%** |
| **YTW** = minimum | **6.95%** |

At a price of **99.0** instead, YTM = YTW = **9.34%** — calls only "hurt" when the loan trades above the call price.

All figures above were reproduced with `pm_analytics.credit` (`current_coupon`, `all_in_yield`, `yield_from_price`, `durations`, `credit_yield_frame`).

> **In our platform:** `gold.loan_metrics_quarterly`: `ytm`, `ytw`, `yield_to_3yr`, `spread_to_maturity_bps = ytm − base_rate`, `current_yield = total_coupon / price`, `macaulay_duration`, `modified_duration`, `wal_years`, `years_to_maturity`, `years_since_origination`, computed by `credit_yield_frame` via `mapInPandas`. Conventions: prices in % of par, quarterly compounding, call schedule parsed from `call_protection` ("102/101"); loans **without** call protection are assumed freely prepayable at par next quarter for YTW. Portfolio (fair-value-weighted) `wa_ytm`, `wa_ytw`, `wa_yield_to_3yr`, `wa_spread_duration`, `wa_wal_years`, `wa_remaining_life_years` in `gold.credit_portfolio_quarterly`. Q17, Q25.

> **Pitfall — the modelled schedule:** `credit._schedule` projects cash flows using the *current* total coupon held flat and no defaults. It is a market convention, not a forecast; amendments, PIK capitalisation and prepayments make actual cash flows differ.

> **Stakeholder lens (Investment team / Risk):** "yield" is overloaded. Ask which one: contractual cash coupon, all-in yield at origination (3-year convention), YTM at current mark, YTW, or the fund's realised income return. Our gold layer has a column for each — label dashboards precisely.

---

## Key takeaways

* Floating coupon = max(base, floor) + spread (+ PIK). SOFR replaced LIBOR for USD; CSAs are legacy.
* OID and upfront fees raise yield; the "3-year" all-in yield is a quoting convention, distinct from YTM.
* PIK compounds principal and is non-cash; PIK added by amendment is a stress signal.
* Call protection caps upside when loans trade above par: YTW ≤ YTM.
* Maintenance covenants (leverage, ICR, FCCR, liquidity) are tested quarterly; headroom < 10% is our early-warning threshold.
* Floaters have near-zero rate duration but meaningful spread duration; WAL tells you when principal comes back.
* Amendments are frequent and must be replayed by effective date for point-in-time history.

## Self-check questions

1. A loan pays SOFR + 600 with a 1.00% floor; SOFR is 0.80%. What is the cash coupon? What does `floor_in_the_money` show?
2. Compute the 3-year all-in yield of a 9.5% coupon loan issued at 98.5 with a 1.5% upfront fee.
3. Why does our `ytw` assume loans without call protection may be repaid at par next quarter?
4. A borrower's net debt is 330 and EBITDA 60; the covenant is max 6.0x. Compute leverage and headroom. Is this an early warning?
5. What is the difference between `modified_duration` in our tables and a floater's interest-rate duration?
6. Which transaction type is excluded from loan IRR, and why?

<details><summary>Answers</summary>

1. max(0.80%, 1.00%) + 6.00% = **7.00%**; `floor_in_the_money` = true.
2. Discount = 1.5% + 1.5% = 3.0% → 9.5% + 1.0% = **10.5%**.
3. Most private loans are freely prepayable at par after any protection period; YTW takes the worst case for the lender, which for an above-par price is the earliest par repayment.
4. 330/60 = 5.50x; headroom = (6.0 − 5.5)/6.0 = **8.3%** → yes, below 10% and not breached → `early_warning`.
5. Ours discounts the projected coupon stream at the yield, i.e. sensitivity to the *discount yield/spread* (spread duration ~3–4 years); the base-rate sensitivity of a floater is only until the next reset (~0.25 years).
6. `PIK_CAPITALIZATION` (and `WRITE_OFF`) — non-cash events; IRR uses cash flows only, and PIK value is captured in principal/fair value instead.
</details>

# Module 02 — Fund Mechanics: Commitments, Cash Flows, Fees, Carry and NAV

> **Private Markets Academy** · Level: foundation → intermediate · Reading time: ~45 min
> Prerequisite: [Module 01](01_private_markets_landscape.md). Next: [Module 03 — Performance measurement](03_performance_measurement.md)

## Learning objectives

By the end of this module you will be able to:

1. Explain the life of an LP's money in a closed-end fund: commitment → capital call → investment → distribution → (possibly) recall.
2. Distinguish management fees, fee offsets and partnership expenses, and say who bears each.
3. Work a European (whole-of-fund) and an American (deal-by-deal) carried-interest waterfall by hand, including preferred return, catch-up and clawback.
4. Read an LP capital account statement and reconcile it to cash flows and NAV.
5. Describe what the ILPA reporting templates standardise and why LPs care.
6. Name the canonical entities, silver tables and gold columns in our platform that hold each concept.

---

## 1. The commitment: a promise, not a payment

A closed-end private fund does not take the investor's money on day one. Instead the **limited partner (LP)** signs a subscription agreement and the limited partnership agreement (LPA), legally **committing** to provide up to a fixed amount when asked. The **general partner (GP)** then **calls** capital as it finds investments, typically over a 3–6 year **investment period**, and returns money as investments are realised.

| Term | Meaning | Typical numbers (illustrative) |
|---|---|---|
| Commitment | Maximum the LP is obliged to contribute | e.g. $25m to a $1bn fund |
| Capital call (drawdown) | A notice requiring the LP to wire part of its commitment, usually with 10 business days' notice | 5–25% of commitment per call |
| Paid-in capital (PI) | Cumulative capital actually contributed (including fees and expenses called) | — |
| Unfunded commitment ("dry powder" from the LP's side) | Commitment − paid-in (+ any recallable amounts) | — |
| Investment period | Window in which new investments may be made | 4–6 years for buyout, often 2–4 for direct lending |
| Fund term | Legal life, usually with extension options | 10 years + 2×1-year extensions for buyout; shorter (6–8 years) for many credit funds |
| Closing(s) | Dates when LPs are admitted; later-close LPs pay an equalisation amount (often with interest) to put them on par with earlier ones | First close to final close often 12–18 months |

Default by an LP on a call is rare but serious: LPAs impose penalties such as forfeiture of part of the interest or forced sale. This is why GPs and their lenders care about LP credit quality (see subscription lines below).

> **In our platform:** the LP's promise is the canonical entity `commitment` (`model/canonical/fund_administration.yaml`), conformed to `silver.fact_commitment` with `commitment_amount`, `commitment_date`, `close_number`, `fee_discount_pct` and `is_gp_commitment` (the GP's own "skin in the game" commitment, typically 1–3% of the fund). Fund-level terms (`investment_period_end_date`, `term_end_date`, `fund_size`, `target_size`, `first_close_date`, `final_close_date`) live on `fund` → `silver.dim_fund` (SCD Type 2, current row where `__END_AT IS NULL`). In the gold layer `unfunded = max(commitment − paid_in, 0)` and `pic = paid_in / commitment` in `gold.fund_performance_quarterly` (code: `pm_analytics.fund_metrics.multiples`).

> **Pitfall — "commitment" at fund level:** `gold.fund_performance_quarterly.commitment` is the fund's `fund_size` (sum of all LP commitments, including the GP's). At LP level (`gold.lp_fund_performance_quarterly`) it is the LP's own `commitment_amount` from the capital account. Do not divide an LP's paid-in by the fund size.

## 2. Cash flows between LPs and the fund

```mermaid
sequenceDiagram
    participant LP as Limited Partner
    participant F as Fund (LP vehicle)
    participant GP as GP / Manager
    participant PC as Portfolio company / Borrower
    LP->>F: Capital call (investment + fee + expense)
    F->>GP: Management fee
    F->>PC: Equity investment / loan funding
    PC-->>F: Dividends, interest, exit proceeds, repayments
    F-->>GP: Carried interest (per waterfall)
    F-->>LP: Distribution (return of capital, income, gains)
```

### 2.1 Capital calls

A call notice tells each LP its share (pro rata to commitment, adjusted for fee discounts or excuse rights) and the purpose: an investment, management fees, or partnership expenses. Many GPs now bridge calls with a **subscription line** (Section 6), so LPs see fewer, larger, later calls.

### 2.2 Distributions

Distributions return cash to LPs. Their **character** matters for tax and for analytics: return of capital, realised gain, dividend income, interest income. Distributions in kind (shares of a listed company after an IPO) also occur; they are valued at a stated price on the distribution date.

### 2.3 Recallable distributions and recycling

Many LPAs let the GP **recall** certain distributions — typically amounts returned within a short window after investment (e.g. a bridge investment syndicated down), or proceeds up to the amount of fees, so that more of the commitment ends up invested ("recycling"). A recallable distribution increases the LP's unfunded commitment again.

> **In our platform:** the canonical `fund_transaction` (→ `silver.fact_fund_cash_flow`) carries `direction` (`CALL` / `DISTRIBUTION`, vocabulary `cash_flow_direction`), `transaction_type` (`CAPITAL_CALL`, `MANAGEMENT_FEE`, `FUND_EXPENSES`, `DISTRIBUTION`), `transaction_subtype` (`INVESTMENT`, `RETURN_OF_CAPITAL`, `REALIZED_GAIN`, `DIVIDEND_INCOME`, `INCOME` …), a strictly positive `amount` (rule `amount > 0`), `notice_date` vs `transaction_date` (renamed `flow_date` in silver) and the boolean `recallable`. Silver derives LP-perspective `contribution`, `distribution`, `net_cash_flow = distribution − contribution` (plus `_usd` versions at monthly average FX), `quarter_end` and `is_fee_or_expense`. The LP-level twin is `investor_transaction` → `silver.fact_investor_cash_flow`, reconciled to the fund ledger in `silver.dq_investor_allocation_reconciliation` (`is_break` when |Σ LP allocations − fund amount| > 1.00).

> **Pitfall — recallables and unfunded:** the gold formula `unfunded = max(commitment − paid_in, 0)` does **not** add back recallable distributions. For funds that recycle heavily, the capital account's `unfunded_commitment` (from the administrator) is the authoritative figure; differences between the two are a useful data-quality signal, not a bug to "fix" silently.

> **Pitfall — signs:** in source files amounts are positive and the *direction* carries the sign. In return calculations, contributions are negative and distributions positive (LP perspective). Mixing a feed that is already signed with one that is not produces paid-in figures that net to near zero — a classic onboarding bug, which is why the canonical contract requires `amount > 0`.

## 3. Management fees, offsets and expenses

### 3.1 Management fees

The management fee pays for the GP's team and operations. The classic structure for a buyout fund is:

* **During the investment period:** a percentage of **commitments** (historically ~2%; larger funds often 1.5–1.75%).
* **After the investment period:** a lower rate (e.g. 1.5%) on **invested capital** (cost of unrealised investments, net of write-offs) or sometimes NAV.

Direct lending funds commonly charge fees on **invested capital** or **gross assets** (including assets financed with fund-level leverage) rather than commitments, at lower rates (often 0.75–1.5%) — so the fee basis must be modelled per fund. Larger LPs negotiate discounts (early-close or size breaks).

**Worked example.** A $500m buyout fund charges 2.0% on commitments for 5 years, then 1.5% on invested capital. In year 7 invested capital (cost of unrealised deals) is $280m.

* Year 1–5 annual fee: 2.0% × $500m = **$10.0m**.
* Year 7 fee: 1.5% × $280m = **$4.2m**.

An LP with a $25m commitment (5% of the fund) and a 10% `fee_discount_pct` pays 5% × $10.0m × 0.9 = **$0.45m** per year in the investment period.

### 3.2 Fee offsets

GPs often receive **transaction, monitoring, director or break-up fees** from portfolio companies. Under a **management fee offset** a share (today commonly 100%) of those fees reduces the management fee LPs pay. Offsets are one reason the "fee" line on a capital account can differ from rate × base.

### 3.3 Partnership (fund) expenses

Legal, audit, administration, fund-level borrowing costs and similar costs of the partnership are charged to the fund (and thus to LPs) on top of the management fee; organisational expenses are usually capped. What may be charged is defined in the LPA and has been an area of regulatory focus (US SEC examinations have repeatedly cited fee and expense allocation issues) [20].

> **In our platform:** fee terms live on `silver.dim_fund` — `management_fee_rate`, `post_ip_management_fee_rate`, `fee_basis_investment_period` (vocabulary `fee_basis`: `COMMITMENT` / `INVESTED_CAPITAL`). The fee calculator is `pm_analytics.waterfall.management_fee` (commitment-based during the investment period, `post_ip_fee_rate` on invested capital / NAV / commitment afterwards). Actual fees and expenses are cash flows with `transaction_type = 'MANAGEMENT_FEE'` / `'FUND_EXPENSES'`; they are summed into `cumulative_management_fees` and `cumulative_fund_expenses` in `gold.fund_gross_to_net`, and into `fees_and_expenses` in `gold.fund_nav_bridge_quarterly`. On the LP capital account they appear as `contributions_management_fees` and `contributions_expenses`.

> **Stakeholder lens (Finance / Fund accounting):** "Fees called" and "fees earned" differ. A fee can be called in advance (semi-annually) but earned (accrued) daily. Our cash-flow-based fee figures are *called* fees; the administrator's financial statements show *earned* fees. Be explicit about which one a report shows.

## 4. Carried interest and the distribution waterfall

**Carried interest ("carry")** is the GP's share of fund profits — classically 20% for buyout and venture, often 10–15% for direct lending — paid only after LPs have received their capital back and, usually, a **preferred return** ("hurdle", classically 8% p.a. compounding for buyout; often 5–7% for credit). The order in which distributable cash is split is the **waterfall**.

```mermaid
flowchart TD
    A[Distributable proceeds] --> B{1. Return of capital<br/>100% to LPs until all<br/>contributed capital returned}
    B --> C{2. Preferred return<br/>100% to LPs until 8% p.a.<br/>compounded hurdle paid}
    C --> D{"3. GP catch-up<br/>100% or e.g. 80% to GP until GP<br/>has 20% of cumulative profit"}
    D --> E[4. Carried interest split<br/>80% LPs / 20% GP thereafter]
```

### 4.1 European (whole-of-fund) waterfall — worked example

Assumptions (deliberately simple): LPs contribute **$100m** on day 0; the fund distributes **$180m** in total at the end of year 5; carry 20%, pref 8% compounded annually, full (100%) catch-up.

| Step | Calculation | LPs | GP |
|---|---|---:|---:|
| 1. Return of capital | first $100m | 100.00 | — |
| 2. Preferred return | $100m × (1.08⁵ − 1) = $46.93m | 46.93 | — |
| 3. GP catch-up | GP takes 100% until it holds 20% of profit distributed so far: X = 0.20 × (46.93 + X) → X = 0.25 × 46.93 = 11.73 | — | 11.73 |
| 4. 80/20 split | remaining 180 − 100 − 46.93 − 11.73 = 21.34 → 80% / 20% | 17.07 | 4.27 |
| **Total** | | **164.00** | **16.00** |

Check: total profit = 180 − 100 = $80m; GP share = 16.00 / 80 = **20%**. The catch-up has fully "caught up", so the hurdle only affects *timing* of the GP's carry, not its final share. With a smaller result the picture changes:

| Total distributed | LP pref received | GP catch-up | GP total | GP % of profit |
|---:|---:|---:|---:|---:|
| $140m | 40.00 (pref not fully met) | 0 | 0 | 0% |
| $155m | 46.93 | 8.07 (catch-up partial) | 8.07 | 14.7% |
| $180m | 46.93 | 11.73 | 16.00 | 20.0% |

> **In our platform:** exactly this logic is `pm_analytics.waterfall.european_waterfall(total_distributable, paid_in, pref_accrued, terms)`; the outstanding compounded hurdle comes from `accrued_preferred_return` (ACT/365 year fractions, so with real dates you get $46.99m instead of $46.93m for a five-year period that includes a leap day). Waterfall terms are on `silver.dim_fund`: `carried_interest_rate`, `preferred_return_rate`, `catch_up_rate`, `waterfall_type` (`EUROPEAN` / `AMERICAN`). Because the function works on *cumulative* proceeds, it can be evaluated on actual distributions (carry paid) or on a hypothetical liquidation at NAV (carry accrued).

### 4.2 American (deal-by-deal) waterfall and clawback

In an **American** waterfall the GP can earn carry on each realised deal once that deal's capital (and often a share of fees and any written-down deals) plus pref has been returned. This pays the GP earlier but risks over-payment if later deals lose money — hence the **clawback**: at the end of the fund (sometimes at interim test dates) the GP must return carry in excess of what the whole-of-fund calculation would allow, usually net of taxes the GP paid on it, often backed by individual partner guarantees or an escrow/holdback.

Worked example (no fees, 20% carry, 8% pref, 100% catch-up). A $100m fund invests $50m in Deal A and $50m in Deal B on day 0.

1. **Year 2:** Deal A is sold for **$100m**. Deal-by-deal: LPs get $50m capital + $50m × (1.08² − 1) = $8.32m pref; GP catch-up = 0.25 × 8.32 = $2.08m; the remaining $39.60m splits 80/20 → LPs $31.68m, GP $7.92m. **GP receives $10.0m** (20% of Deal A's $50m profit); LPs receive $90.0m.
2. **Year 4:** Deal B fails and returns **$20m**, all to LPs.
3. **Whole-of-fund test at year 4:** total distributions $120m vs $100m contributed. LPs' compounded hurdle on the net capital outstanding over time = 100 × (1.08⁴ − 1) − 90 × (1.08² − 1) = 36.05 − 14.98 = **$21.07m**. The $20m of profit does not even cover the hurdle, so the GP's whole-of-fund entitlement is **$0**.
4. **Clawback = $10.0m** (before any tax adjustment). Had the fund been European, the GP would never have received it.

> **Stakeholder lens (LP / IR):** LPs ask "how much carry has been *paid*, how much is *accrued*, and what is the GP's clawback exposure?" Accrued carry is a liability inside NAV computed on a hypothetical liquidation; it can reverse if values fall.

> **In our platform:** carry paid by date is the canonical `carried_interest_payment` → `silver.fact_carried_interest_payment` (`carried_interest_paid`). The NAV report carries `accrued_carried_interest` and `cumulative_carried_interest_paid` (canonical `fund_nav_report`). `gold.fund_gross_to_net.total_carry = accrued + paid` and `gold.fund_nav_bridge_quarterly.carried_interest_change = −(Δ accrued carry + carry paid in quarter)`. Q03 in `src/sql/analyst_questions.sql` shows carry and fee drag by fund.

### 4.3 Variations you will meet

* **Catch-up below 100%** (e.g. 80/20 catch-up): the GP catches up more slowly; our `european_waterfall` sizes the catch-up tranche as `carry × pref / (catch_up_rate − carry)`.
* **No catch-up** ("hard hurdle"): carry applies only to profits above the hurdle.
* **Tiered carry** (e.g. 20% above 8%, 25% above a 3.0x multiple or 20% IRR) — common in some growth and venture funds.
* **Credit funds**: carry is often on income and gains with a hurdle, sometimes calculated and paid annually for evergreen vehicles (an "incentive fee" in BDC language, split into an income incentive fee and a capital-gains incentive fee).

## 5. NAV and the capital account

### 5.1 NAV

A fund's **net asset value (NAV)** is the fair value of its investments plus cash and other assets, minus liabilities (including fund-level borrowings and accrued carry). NAVs are produced quarterly (some evergreen funds monthly), typically 45–90 days after quarter end for the *final* figure, often preceded by an *estimate* (Module 07).

```
Gross asset value (investments at fair value + cash + receivables)
− liabilities (sub line drawn, payables, accrued fees)
− accrued carried interest (hypothetical liquidation)
= Net asset value attributable to LPs
```

> **In our platform:** `fund_nav_report` → `silver.fact_fund_nav` (latest version per `fund_id, period_end_date`; precedence RESTATED > FINAL > ESTIMATE via `status_rank`) and the full history in `silver.fund_nav_report_history`. Columns: `gross_asset_value`, `cash_and_equivalents`, `accrued_carried_interest`, `cumulative_carried_interest_paid`, `net_asset_value`, `report_status`, `reported_at`.

### 5.2 The NAV roll-forward (bridge)

Every quarter's NAV movement must be explained:

```
Begin NAV + contributions − distributions + investment gains/losses (realised + unrealised)
 + income − management fees − expenses − change in accrued carry = End NAV
```

> **In our platform:** `gold.fund_nav_bridge_quarterly` (consumption view `consumption.fund_nav_bridge`) computes `begin_nav + contributions − distributions + gross_value_change + fees_and_expenses + carried_interest_change + other = end_nav`. `other` is the unexplained residual; `other_pct_of_begin_nav` is monitored as a control. Q06 shows the latest bridge per fund.

### 5.3 The LP capital account

Each LP receives a **capital account statement** — its own roll-forward:

| Line | Example (LP with $25m commitment), $m |
|---|---:|
| Beginning balance | 18.40 |
| + Contributions — investments | 1.50 |
| + Contributions — management fees | 0.11 |
| + Contributions — expenses | 0.02 |
| − Distributions | (2.10) |
| + Net investment income and realised/unrealised gains (after fees, expenses and carry allocation) | 0.75 |
| **Ending balance** | **18.68** |
| Commitment / cumulative contributions / unfunded | 25.00 / 17.30 / 7.70 |

Check: 18.40 + 1.50 + 0.11 + 0.02 − 2.10 + 0.75 = **18.68**.

> **In our platform:** `capital_account_statement` → `silver.fact_capital_account` (`beginning_balance`, `contributions_investments`, `contributions_management_fees`, `contributions_expenses`, `distributions`, `net_investment_income_and_gains`, `ending_balance`, `commitment_amount`, `cumulative_contributions`, `unfunded_commitment`). The silver expectation `balance_rolls_forward` checks |begin + contributions − distributions + income & gains − end| < 1.0. LP-level returns in `gold.lp_fund_performance_quarterly` use the LP's notices plus the capital account `ending_balance` as terminal value; LPs see them through the row-secured view `consumption.lp_fund_performance` and Delta Sharing (Module 08).

> **Pitfall — fund NAV × ownership ≠ LP balance.** LP balances differ from a pro-rata share of fund NAV because of fee discounts, different closing dates (equalisation), excused investments, side letters and carry allocation. Always use the capital account for LP-level reporting.

## 6. Fund-level financing: subscription lines and NAV facilities

* **Subscription (capital call) line** — a revolving bank facility secured on LPs' *uncalled commitments*. Used to bridge calls (operational convenience) and, increasingly, to delay calls for months, which raises reported IRR (Module 03) [5].
* **NAV facility** — a loan secured on the fund's portfolio *value*, used later in the fund's life for liquidity, follow-ons or (controversially) distributions. ILPA published guidance on NAV-based facilities in 2024 [6].
* **Asset-backed leverage** — common in credit funds: an SPV holding the loans borrows against them (advance rate, borrowing base).

> **In our platform:** the optional `fund_finance` domain (`model/canonical/fund_finance.yaml`): `fund_financing_facility` (`facility_type` ∈ `SUBSCRIPTION_LINE`, `NAV_FACILITY`, `ASSET_BACKED_LEVERAGE`, `HYBRID`; `commitment_amount`, `spread_bps`, `reference_rate`, `advance_rate`, `max_ltv`) and `fund_financing_balance` (`drawn_amount`, `borrowing_base`, `interest_paid`, `ltv` per `as_of_date`). These are passed through as `canonical.fund_financing_facility` / `canonical.fund_financing_balance`.

## 7. ILPA templates and principles

The **Institutional Limited Partners Association (ILPA)** publishes industry best-practice documents that LPs reference in negotiations and that shape what data we must model [1, 2, 3]:

| Document | What it standardises | Why the data team cares |
|---|---|---|
| ILPA Principles 3.0 (2019) | Alignment of interest, governance, transparency (fees, carry, clawback, sub lines) | Explains *why* LPs ask for granular fee and carry data |
| ILPA Reporting Template (2016) | Quarterly schedule of fees, expenses, carried interest and offsets, at fund and LP level | Defines line items we must be able to produce |
| ILPA Reporting Template v2.0 and new Performance Template (released 22 January 2025) | Expanded fee/expense/carry detail; standard performance metrics (gross and net IRR, TVPI/MOIC, DPI, RVPI), with and without the impact of fund-level subscription facilities; two calculation methodologies — **Granular** (itemised fund-to-investor cash flows) and **Gross Up** | Voluntary; implementation from Q1 2026 (Reporting Template for funds still in their investment period in Q1 2026 or launched on/after 1 Jan 2026; Performance Template for funds commencing on/after 1 Jan 2026) [3]. Our gold tables should be able to reproduce these figures |
| ILPA Capital Call & Distribution Template v2.0 (September 2025) [4] | Standard fields on call and distribution notices, aligned to the new templates | Maps to `fund_transaction` / `investor_transaction` |

> **Stakeholder lens (IR):** when an LP says "please complete the ILPA template", they want fees, expenses, offsets and carry split exactly as the template defines them — for the quarter, year-to-date and since inception, for the fund and for *their* interest. A reporting platform that cannot reconcile these to the capital account will lose credibility quickly.

## 8. Putting it together: the life of a fund

```mermaid
gantt
    title Illustrative 10-year buyout fund timeline
    dateFormat  YYYY
    axisFormat  %Y
    section Fundraising
    First to final close      :2020, 1y
    section Investing
    Investment period (calls) :2020, 5y
    section Holding/Harvesting
    Value creation & exits    :2023, 7y
    section Wind-down
    Extensions / tail / CV    :2030, 2y
```

The fund-status vocabulary in our model mirrors this: `FUNDRAISING → INVESTING → HOLDING → HARVESTING → LIQUIDATED` (`fund_status`, on `silver.dim_fund`).

---

## Key takeaways

* A commitment is an obligation; paid-in is what has actually moved. Unfunded = commitment − paid-in (+ recallables).
* Calls fund investments, fees and expenses; distributions have a character (capital, gain, income) that matters for tax and analytics.
* Fees are defined by rate × basis × period, minus offsets; the basis often changes after the investment period. Credit funds frequently charge on invested or gross assets.
* The European waterfall pays carry only after all capital plus pref is returned; the American pays per deal and relies on clawback. With a full catch-up, the GP ends at its headline carry share if the fund clears the hurdle with room to spare.
* NAV includes accrued carry as a liability; LP capital accounts, not pro-rata NAV, are the source of truth for LP balances.
* Our platform models all of this explicitly: `dim_fund` terms, `fact_fund_cash_flow` / `fact_investor_cash_flow`, `fact_fund_nav`, `fact_capital_account`, `fact_carried_interest_payment`, and the `pm_analytics.waterfall` functions.

## Self-check questions

1. An LP committed $40m; it has contributed $28m, received $10m of distributions of which $3m are recallable. What is its unfunded commitment? What would our gold `unfunded` column show?
2. A fund charges 1.75% on commitments of $800m during the investment period, with 80% fee offset. In a year it receives $2.5m of transaction fees. What net management fee do LPs bear?
3. In the European example above, how much would the GP receive if total distributions were $200m? (Hint: compute the 80/20 split on the excess after catch-up.)
4. Why does a deal-by-deal waterfall need a clawback, and why is the clawback often calculated net of tax?
5. Which column(s) would you check to see whether the NAV bridge for a fund "balances"?
6. Name two reasons an LP's capital account balance differs from its pro-rata share of fund NAV.

<details><summary>Answers</summary>

1. 40 − 28 + 3 = **$15m** unfunded. Our gold `unfunded = max(40 − 28, 0) = $12m` because it ignores recallables; the capital account `unfunded_commitment` should show $15m.
2. Gross fee 1.75% × 800 = $14.0m; offset 80% × 2.5 = $2.0m; net **$12.0m**.
3. ROC 100, pref 46.93, catch-up 11.73, remaining 200 − 158.66 = 41.34 → GP 8.27, LP 33.07. GP total **$20.0m** = 20% of $100m profit.
4. Early deals may pay carry that later losses show was not earned on a whole-fund basis; the GP has already paid tax on carry received, so LPAs typically cap the giveback at after-tax amounts.
5. `other` and `other_pct_of_begin_nav` in `gold.fund_nav_bridge_quarterly` (the residual after contributions, distributions, gross value change, fees and carry change).
6. Fee discounts, closing/equalisation timing, excused investments, side-letter terms, different carry allocations.
</details>

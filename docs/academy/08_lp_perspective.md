# Module 08 — The LP Perspective: Portfolio Construction, Pacing, Liquidity and Reporting

> **Private Markets Academy** · Level: intermediate · Reading time: ~45 min
> Prerequisites: Modules [02](02_fund_mechanics.md), [03](03_performance_measurement.md). Next: [Module 09 — Data and operating model](09_data_and_operating_model.md)

## Learning objectives

1. Explain how LPs build private markets programmes: strategic allocation, diversification by strategy, vintage, manager and geography.
2. Explain commitment pacing and the "denominator effect", and estimate a steady-state commitment budget.
3. Describe the Takahashi-Alexander (Yale) cash-flow model and use it to forecast calls, distributions and NAV.
4. Compute look-through exposure and liquidity metrics for an LP.
5. Describe how secondaries serve LPs (portfolio management, liquidity) and what pricing at a discount to NAV means.
6. List LPs' reporting expectations and explain how we deliver data securely with Delta Sharing.

---

## 1. How LPs think

An LP — a pension fund, insurer, endowment, sovereign fund or wealth platform — sees each fund as one line in a **programme**. Its questions are different from the GP's:

| GP question | LP question |
|---|---|
| How is *this fund* performing? | How is my *whole programme* performing vs my policy benchmark and vs public markets? |
| When do I call capital? | Will I have the cash when calls come? |
| What is the NAV? | What am I *really* exposed to (sector, region, single names) across all my funds? |
| How do we report? | Can I load your data automatically, consistently with my other 50 managers? |

### 1.1 Portfolio construction

* **Strategic allocation:** target NAV as a % of total assets (e.g. 10–20% private equity, 5–10% private credit), with ranges.
* **Diversification:** by strategy (buyout/growth/venture/credit), **vintage year** (commit every year — "vintage diversification" — rather than timing the market), manager, geography and sector.
* **Access route:** primary funds, co-investments (fee savings, concentration), secondaries (shorter duration, discount), SMAs, evergreen funds.
* **Manager selection:** performance persistence is weaker than often assumed for buyout [77], so due diligence focuses on team, strategy, process and alignment as well as track record.

## 2. Commitment pacing and liquidity

Because capital is called over years and returned later, an LP that commits $100m will never have $100m invested at once. To reach and maintain a target NAV it must **over-commit** relative to the target and commit steadily every year.

### 2.1 The Takahashi-Alexander model

Takahashi and Alexander (Yale Investments Office; *Journal of Portfolio Management*, 2002) proposed a simple deterministic model that is still the industry's default pacing tool [83]:

* Contributions: C_t = RC_t × (Commitment − Paid-in_{t−1}) — a rate of contribution applied to *unfunded* commitment
* Distributions: D_t = RD_t × NAV_{t−1} × (1 + G), with RD_t = max(Y, (t/L)^B) — rising with age t, life L, "bow" B
* NAV: NAV_t = NAV_{t−1} × (1 + G) + C_t − D_t

Parameters: RC (by year), B (bow — higher = later distributions), G (growth), Y (yield — minimum distribution rate), L (life).

> **In our platform:** `pm_analytics.forecasting` — `TAParams(rate_of_contribution=[0.25, 0.33, 0.50, 0.50, 0.50], bow=2.5, growth=0.12, yield_=0.0, life_years=12.0)` default; quarterly formulation in `project()`; per-`sub_strategy` calibration by grid search (`calibrate`) against `gold.fund_cash_flow_jcurve` + `silver.fact_fund_nav` histories (`notebooks/30_ml_cashflow_forecasting.py`, MLflow, UC model `ml.ta_cash_flow_model@champion`). Outputs: `gold.fund_cash_flow_forecast` (12 quarters of `contribution`, `distribution`, `nav`, `unfunded` per active fund) and `gold.lp_cash_flow_forecast` (allocated to LPs, USD).

**Worked example — one $100m commitment with the default parameters** (computed with `forecasting.project`; year-end figures, $m):

| Year | Calls | Distributions | NAV (end) | Unfunded (end) |
|---:|---:|---:|---:|---:|
| 1 | 25.0 | 0.0 | 26.2 | 75.0 |
| 2 | 24.8 | 0.3 | 54.9 | 50.2 |
| 3 | 25.1 | 1.7 | 86.2 | 25.1 |
| 4 | 12.6 | 5.1 | 104.5 | 12.6 |
| 5 | 6.3 | 10.8 | **112.4** (peak) | 6.3 |
| 6 | 3.1 | 18.6 | 109.9 | 3.1 |
| 7 | 1.6 | 27.1 | 96.5 | 1.6 |
| 8 | 0.8 | 33.7 | 73.9 | 0.8 |
| 9 | 0.4 | 34.9 | 46.6 | 0.4 |
| 10 | 0.2 | 29.0 | 22.1 | 0.2 |
| 11–12 | 0.1 | 24.3 | ~0 | ~0 |
| **Total** | **100.0** | **185.5** | | |

Implied TVPI ≈ 1.86x. Peak NAV is ~1.1x commitment in year 5 — NAV can exceed the commitment because of growth.

### 2.2 Steady-state pacing

If the LP commits the same amount X every year, steady-state NAV ≈ X × (sum of year-end NAV per $1 committed over the fund's life). With the table above, Σ NAV ≈ 7.40 per $1, so to hold **$1.0bn** of NAV the LP needs to commit ≈ 1,000 / 7.40 ≈ **$135m a year**, and will carry about **$237m** of unfunded commitments (Σ unfunded ≈ 1.75 per $1 × 135). Real pacing models add growth of the total portfolio, scenario ranges (slow exits, fast calls), and existing commitments.

> **Pitfall:** TA is deterministic and calibrated to averages. In a slow-exit environment (Bain reports distributions at ~14% of NAV for 2025, below 15% for four years [45]) distributions arrive later than the model says, NAV and unfunded stay higher, and liquidity is tighter. Always run downside scenarios (e.g. bow +1, growth −5%).

### 2.3 The denominator effect

If public markets fall 20% and private NAVs (reported with a lag and smoothed) fall less, the private allocation's *share* of the total jumps — perhaps above policy range — even though nothing was bought. LPs then slow new commitments or sell in the secondary market. This happened in 2022–23 and is a recurring LP-side driver of market activity.

### 2.4 LP liquidity metrics

| Metric | Formula | Gold column (`gold.lp_liquidity_quarterly`) |
|---|---|---|
| Calls / distributions | quarterly and LTM sums | `calls_usd`, `distributions_usd`, `calls_ltm_usd`, `distributions_ltm_usd`, `net_cash_flow_usd` |
| Distribution-to-call ratio | distributions LTM / calls LTM (≥ 1 → self-funding) | `distribution_to_call_ratio_ltm` |
| Unfunded-to-NAV | unfunded / NAV — size of future calls relative to current assets | `unfunded_to_nav_ratio` |
| Total exposure | NAV + unfunded | `total_exposure_usd` |

Q15 ranks LPs by `unfunded_to_nav_ratio` — a liquidity stress indicator. Row-level security applies: `consumption.lp_liquidity` shows only entitled LPs.

## 3. Look-through exposure

An LP holding ten funds owns slices of hundreds of companies or loans. **Look-through** exposure aggregates the underlying holdings in proportion to the LP's share of each fund.

**Example:** LP001 committed $50m to a $1bn fund (5%). The fund's software exposure is $200m of fair value → LP001's look-through software exposure from this fund = 5% × $200m = **$10m**. Repeat for every fund and sum.

> **In our platform:** `gold.fund_exposure_quarterly` (long format: `dimension` ∈ `SECTOR`, `REGION`, `COUNTRY`, `INSTRUMENT_OR_METHOD`; `fair_value_usd`, `weight`) and `gold.lp_look_through_exposure` = Σ fund exposure × (LP commitment / fund size) (`look_through_value_usd`, `weight`). Q16.

> **Pitfall — commitment share vs ownership share:** commitment / fund size is a good proxy for ownership of fund NAV, but it is wrong when LPs have excused investments, different closes or side-letter carve-outs. For precision, use the LP's share of fund NAV from capital accounts (`ending_balance / fund NAV`).

> **Stakeholder lens (LP risk teams):** look-through is how LPs discover that three "different" managers all lend to the same software sponsors. Our knowledge-graph edges (`LENDS_TO`, `INVESTED_IN`, `SPONSORED_BY`, `IN_SECTOR`) make such overlaps queryable.

## 4. Programme performance

* **Per fund, per LP:** `gold.lp_fund_performance_quarterly` (LP notices + capital-account `ending_balance`) — IRR, TVPI, DPI, PME for the LP's own interest; differs from fund-level net because of fee discounts, closing dates and side letters.
* **Pooled programme:** `gold.lp_portfolio_performance_quarterly` — one IRR on the union of all the LP's USD cash flows with Σ USD NAV; `portfolio_scope` ∈ `ALL`, `PRIVATE_EQUITY`, `PRIVATE_CREDIT`; benchmark `GLOBAL_EQUITY_TR`. Q14.

> **Pitfall:** never average fund IRRs to get a programme IRR; pool the cash flows (Module 03). And keep currency consistent: the USD basis converts flows at monthly **average** FX and balances at month-end **spot** (`silver.market_fx_rate_monthly`).

## 5. Secondaries from the LP's side

LPs sell fund interests to rebalance (denominator effect), get liquidity, reduce manager count or exit tail-end funds; buyers (secondary funds) price portfolios relative to the last reported NAV. Jefferies reports LP portfolios priced at an average **87% of NAV** in H1 2026, in a record $118bn half-year market where GP-led deals (mostly continuation vehicles) were 53% of volume [48]. For the selling LP, a sale at a discount crystallises a loss versus NAV but frees capital and removes unfunded commitments.

| Data implication | What to model |
|---|---|
| Transfer of an LP interest | Commitment transferred (seller → buyer) with effective date; historical cash flows stay with the seller for performance |
| Purchase price vs NAV | Discount/premium and deferred payment terms |
| Continuation vehicle | Asset exit from the old fund; new fund with roll-over LPs (Module 01) |

> **In our platform:** `deal_type = LP_INTEREST_PURCHASE` exists for secondaries funds' purchases; LP-to-LP transfers are not yet modelled in `commitment` (no transfer date / counterparty) — a gap to raise when onboarding a secondaries client.

## 6. Reporting expectations and data delivery

LPs expect, typically within 45–60 days of quarter end (90–120 for year-end audited):

1. Capital account statement (their own).
2. Quarterly report: NAV, performance (gross and net IRR, multiples), portfolio company or loan updates.
3. ILPA-format fee, expense and carry reporting; increasingly the ILPA Performance Template (Module 02) [3].
4. Capital call and distribution notices in a consistent format [4].
5. Look-through and ESG data on request; regulatory data (e.g. Solvency II look-through for insurers).
6. Machine-readable delivery so they can load data into their own systems without re-keying PDFs.

### 6.1 Delta Sharing

**Delta Sharing** is an open protocol for sharing live tables across organisations and platforms, announced by Databricks in May 2021 and donated to the Linux Foundation [15]. The provider grants a **recipient** access to a **share** of tables or views; the recipient reads them from Databricks, Spark, pandas, Power BI and other clients without copying files by email.

> **In our platform:** `notebooks/60_delta_sharing.py` creates the share `pm_lp_reporting_<catalog>` with three views — `consumption.shared_lp_fund_performance`, `consumption.shared_lp_capital_account`, `consumption.shared_lp_cash_flows` — each filtered by `WHERE investor_id = current_recipient('investor_id')`, so each recipient (created with property `investor_id`) sees only its own rows. Internally, `consumption.lp_*` views apply `governance.investor_row_visible(investor_id)` and PII masking (`governance.mask_pii`).

```mermaid
flowchart LR
    G[gold.lp_fund_performance_quarterly] --> V["consumption.shared_lp_fund_performance<br/>WHERE investor_id = current_recipient(investor_id)"]
    CA[silver.fact_capital_account] --> V2[consumption.shared_lp_capital_account]
    CF[silver.fact_investor_cash_flow] --> V3[consumption.shared_lp_cash_flows]
    V & V2 & V3 --> S[("Share pm_lp_reporting")]
    S -->|recipient property investor_id = LP001| LP1[LP001 tools: Databricks / pandas / BI]
    S -->|investor_id = LP002| LP2[LP002]
```

> **Stakeholder lens (IR / Legal / InfoSec):** a share exposes data continuously, not as a one-off report. Agree with IR which `report_status` (estimate vs final NAV) recipients may see, versioning expectations ("does last quarter's number change after a restatement?"), and recipient lifecycle (revocation when an LP exits).

---

## Key takeaways

* LPs manage programmes: allocation, vintage diversification, pacing, liquidity and look-through matter as much as single-fund returns.
* Takahashi-Alexander models calls as a share of unfunded and distributions as a rising share of NAV; with our default parameters ~$135m/year of commitments sustains ~$1bn NAV.
* The denominator effect and slow distributions drive LP behaviour, including secondary sales at discounts to NAV.
* Look-through = Σ fund exposure × LP share; LP-level performance must come from LP cash flows and capital accounts.
* Delta Sharing with `current_recipient('investor_id')` lets each LP pull its own governed data directly.

## Self-check questions

1. Why must an LP over-commit relative to its target NAV?
2. In the TA model, what happens to the distribution curve if the bow B increases?
3. An LP's distribution-to-call ratio LTM is 0.6 and unfunded-to-NAV is 0.9. What does that suggest?
4. LP002 committed $30m to a $600m fund whose healthcare exposure is $120m. What is LP002's look-through healthcare exposure?
5. An LP sells a $40m NAV fund interest at 87% of NAV. What cash does it receive and what loss vs NAV does it book?
6. How does the platform ensure LP001 cannot see LP002's data through Delta Sharing?

<details><summary>Answers</summary>

1. Capital is called gradually and returned before all is called, so invested NAV per $ committed stays below 1 for most of a fund's life; steady commitments are needed to reach and hold a target.
2. (t/L)^B is smaller for t < L, so distributions are pushed later (more back-ended).
3. The programme is a net cash user (calls exceed distributions) with large future calls relative to assets — liquidity planning needed.
4. (30/600) × 120 = **$6m**.
5. $34.8m cash; loss vs NAV of $5.2m (13%).
6. Shared views filter `investor_id = current_recipient('investor_id')`, and each recipient is created with its own `investor_id` property.
</details>

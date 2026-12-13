# Metrics Catalog — raw data → bronze → silver → gold → questions

Every calculation in the platform is documented in the same four parts:

| | |
|---|---|
| **(a) Raw data** | which source feed(s) and fields (files under `data/raw/<system>/<feed>/`) |
| **(b) Bronze & silver** | how the data is landed (bronze) and cleansed / conformed (silver) |
| **(c) Gold computation** | the formula, the gold table + columns, and the code that computes it |
| **(d) Questions** | the business questions it answers (with runnable SQL ids from `src/sql/analyst_questions.sql`) |

Conventions used everywhere:
* **LP-perspective signs** — contributions (calls) are cash *out* (negative), distributions are cash *in* (positive); NAV at the as-of date is treated as a terminal inflow.
* **As-of time series** — every since-inception metric is recomputed at *every* quarter end, so trends, J-curves and "what did we report in 2022" are all queryable.
* **Currency** — `currency_basis = LOCAL` (fund currency) or `USD` (flows at monthly average FX, balances at month-end spot).
* **One engine** — all return metrics are produced by `pm_analytics.performance_summary` (unit-tested in `tests/test_metrics.py`) executed at scale with Spark `applyInPandas` (`pm_analytics.spark_udfs.run_performance_engine`).

---

## 0. Shared foundations (used by many metrics)

### 0.1 Bronze landing (all feeds)
* **Raw**: 27 feeds from 5 systems — fund administration, portfolio monitoring, loan servicing, market data, reference. CSV and JSON (incl. nested JSON capital accounts) delivered as quarterly drops (`*_2024Q3.csv`).
* **Bronze**: `src/pipelines/bronze/ingest_raw.py` — metadata-driven Auto Loader (`cloudFiles`) streaming tables `bronze.<feed>`; **all columns as STRING**, `_rescued_data` for unparseable fields, lineage columns `_source_system`, `_source_file`, `_file_modified_at`, `_ingested_at`. Exactly-once, incremental, schema evolution by `addNewColumns`.
* **Silver conventions**: ANSI-safe parsing helpers (`pm_analytics.lakeflow_config.parse_date / dbl / int_`) accept ISO and US date formats and never fail a load; expectations drop or flag bad rows; quarantine twins keep rejected rows with the failing rule names.

### 0.2 Market data (PME, credit pricing, FX)
* **Raw**: `market_data/index_levels` (daily levels for 7 indices), `index_metadata`, `reference_rates` (monthly 3M base rates USD/EUR), `fx_rates` (monthly spot & average EUR/GBP→USD), `peer_benchmarks` (peer universe IRR/TVPI/DPI by strategy & vintage).
* **Silver**:
  * `silver.market_index_level_daily` — de-duplicated, then **gap-filled onto a calendar-day grid** (forward fill) so any cash-flow date joins exactly; `is_filled` flags synthetic days. Expectation `positive_level` (fail).
  * `silver.market_reference_rate_monthly` — keyed by `(rate_code, month_end)`.
  * `silver.market_fx_rate_monthly` — keyed by `(currency, month_end)` and **includes USD = 1** so conversion is a plain join.
  * `silver.market_peer_benchmark` — typed peer universe.
  * `silver.dim_calendar_quarter` — quarter-end spine.

### 0.3 Fund & LP master data
* **Raw**: `fund_admin/funds` (3 snapshots over time: terms, status, benchmark), `fund_admin/investors` (incl. PII), `fund_admin/commitments`.
* **Silver**: `silver.dim_fund` and `silver.dim_investor` are **SCD Type 2** via `AUTO CDC` (`__START_AT`, `__END_AT`; current row = `__END_AT IS NULL`); `silver.fact_commitment` adds USD at commitment-month spot.
* **Governance**: PII (`tax_id`, `contact_email`) masked in `consumption.investors` via `governance.mask_pii`; LP rows filtered by `governance.investor_row_visible`.

---

## 1. Private equity & fund-level performance (applies to PE *and* credit funds)

### 1.1 Paid-in capital, distributions, NAV, unfunded, PIC, exposure
* **(a) Raw** — `fund_admin/fund_cash_flows` (`transaction_id, fund_id, transaction_date, notice_date, direction CALL/DISTRIBUTION, transaction_type, transaction_subtype, amount, currency`); `fund_admin/fund_nav_reports` (`net_asset_value, report_status ESTIMATE/FINAL/RESTATED, reported_at`); fund size from `funds`.
* **(b) Bronze/silver** — `silver.fact_fund_cash_flow`: duplicates removed (exact & by `transaction_id`, latest ingest wins), dates parsed from ISO or `MM/dd/yyyy`, expectations `amount_present, amount_positive, date_parseable, known_fund, valid_direction` (drop) with rejected rows in `silver.fact_fund_cash_flow_quarantine`; columns `contribution`, `distribution`, `net_cash_flow` (+ `_usd` at monthly average FX), `quarter_end`, `is_fee_or_expense`. `silver.fact_fund_nav`: **AUTO CDC SCD1** keyed `(fund_id, period_end_date)` sequenced by `(status_rank, reported_at)` → RESTATED beats FINAL beats ESTIMATE.
* **(c) Gold** — `gold.fund_performance_quarterly` (grain: fund × as_of_date × currency_basis × benchmark):
  `paid_in = Σ contributions ≤ T`, `distributed = Σ distributions ≤ T`, `nav = NAV_T`, `unfunded = max(commitment − paid_in, 0)`, `pic = paid_in / commitment`, `exposure = nav + unfunded`, `total_value = distributed + nav`, `net_gain = total_value − paid_in`. Code: `fund_metrics.multiples`.
* **(d) Questions** — How much capital has been called / returned? How much dry powder remains (Q07)? What is our total exposure including unfunded commitments? How fast is each fund deploying (PIC by age)?

### 1.2 TVPI, DPI, RVPI (MOIC)
* **(a) Raw / (b) silver** — as 1.1.
* **(c) Gold** — `tvpi = (distributed + nav) / paid_in`, `dpi = distributed / paid_in`, `rvpi = nav / paid_in` in `gold.fund_performance_quarterly`. Pooled (portfolio) versions are **ratios of sums** in metric view `semantic.fund_performance_metrics` (`Pooled TVPI`, `Pooled DPI`, `Pooled RVPI`).
* **(d) Questions** — Which funds have returned the most cash (DPI) vs paper gains (RVPI)? Is TVPI converting into DPI as funds age? What is the pooled TVPI of the buyout programme (Q01, Q07)?

### 1.3 Net IRR (since inception, as-of each quarter) and realized IRR
* **(a) Raw / (b) silver** — as 1.1 (dated flows + NAV).
* **(c) Gold** — `irr` = XIRR of `{(t_i, distribution_i − contribution_i)} ∪ {(T, NAV_T)}` (ACT/365, Newton with bisection fallback; NaN if flows don't change sign). `realized_irr` = XIRR of cash flows only (no NAV). Code: `cashflows.xirr`, tested against the Excel reference. Column `irr` in `gold.fund_performance_quarterly`; commitment-weighted average in the metric view.
* **(d) Questions** — What is each fund's net IRR today and how has it evolved (Q01)? How much of IRR is realized vs dependent on NAV? Which vintages are maturing fastest?

### 1.4 Gross IRR / gross MOIC and gross-to-net (fee & carry drag)
* **(a) Raw** — deal level: `portfolio_monitoring/investment_transactions` (INITIAL / FOLLOW_ON investments, PARTIAL / FULL realisations, DIVIDEND, WRITE_OFF) and `valuations` (fair value per investment per quarter, versioned); credit: `loan_servicing/loan_transactions`, `loan_positions` (fair value + accrued interest); fund level: management fee & expense calls, `nav_reports.accrued_carried_interest`, `cumulative_carried_interest_paid`, `carried_interest/carried_interest_payments`.
* **(b) Silver** — `silver.fact_investment_transaction` (investments → `contribution`, proceeds → `distribution`); `silver.fact_valuation` (latest version per investment-quarter wins; `was_restated` flag); `silver.fact_loan_transaction` (classified FUNDING / INCOME / PRINCIPAL / NON_CASH — PIK capitalisation & write-offs are non-cash and excluded from IRR); `silver.fact_loan_position`.
* **(c) Gold** — `gold.fund_gross_performance_quarterly`: same engine on deal/loan flows + Σ fair value → `gross_irr`, `gross_moic`, `gross_invested`, `gross_realized`, `gross_unrealized_value`. `gold.fund_gross_to_net`: `irr_gross_net_spread = gross_irr − net_irr`, `multiple_gross_net_spread`, `cumulative_management_fees`, `cumulative_fund_expenses`, `total_carry = accrued + paid`, `fees_pct_of_commitment`, `total_cost_pct_of_paid_in`.
* **(d) Questions** — How much return is lost to fees, expenses and carry (Q03)? Is the fee drag in line with peers (typ. 4–7 pts for buyout)? How much carry is accrued but unpaid (clawback exposure)?

### 1.5 Public Market Equivalents — KS-PME, Direct Alpha, LN-PME, PME+, index-equivalent IRR
* **(a) Raw** — fund cash flows & NAV (1.1) + `market_data/index_levels`; benchmark per fund from `funds.primary_benchmark` (plus a universal `GLOBAL_EQUITY_TR`).
* **(b) Silver** — `silver.market_index_level_daily` (calendar-day, forward-filled) joined on flow date and as-of date (`spark_udfs.attach_index_levels`).
* **(c) Gold** — in `gold.fund_performance_quarterly` (one row per benchmark), with `g_t = I_T / I_t`:
  * `ks_pme = (Σ D_t·g_t + NAV_T) / Σ C_t·g_t` (> 1 = outperformed)
  * `direct_alpha` = XIRR of `(D_t − C_t)·g_t` with terminal NAV; `direct_alpha_continuous = ln(1 + direct_alpha)`
  * `ln_pme_irr` = XIRR of fund flows with terminal value `ln_pme_nav = Σ (C_t − D_t)·g_t` (Long-Nickels)
  * `pme_plus_irr` = XIRR of `(λ·D_t − C_t)` with terminal NAV, `λ = (Σ C_t g_t − NAV)/Σ D_t g_t` (Rouvinez PME+)
  * `index_irr_equivalent` = IRR of investing only the contributions in the index; `irr_excess_vs_ln_pme = irr − ln_pme_irr`
  Code: `pme.compute_pme` (unit-tested: KS-PME = 1 and alpha = 0 when the fund tracks the index).
* **(d) Questions** — Did we beat public markets (Q01)? Is the conclusion robust across benchmarks and PME methods (Q02)? How much annualised alpha did each strategy generate? Which LPs' programmes beat a global equity alternative (Q14)?

### 1.6 Peer quartile ranking
* **(a) Raw** — `market_data/peer_benchmarks` (peer net IRR, TVPI, DPI by `sub_strategy`, `vintage_year`, `as_of_date`).
* **(b) Silver** — `silver.market_peer_benchmark` (typed, `valid_tvpi` expectation).
* **(c) Gold** — `gold.fund_peer_ranking`: join fund (LOCAL, primary benchmark) to peers on (sub-strategy, vintage, as-of); `peer_irr_{lower_quartile, median, upper_quartile}` via `percentile_approx`; `irr_percentile = % of peers below the fund`; `irr_quartile = 1 if ≥75, 2 if ≥50, 3 if ≥25, else 4` (same for TVPI, DPI); `irr_vs_median`.
* **(d) Questions** — Which funds are top quartile (Q04)? Has a fund moved between quartiles over time? Is a strong IRR masking a weak DPI vs peers?

### 1.7 J-curve, break-even, capital duration
* **(a) Raw / (b) silver** — fund cash flows (1.1).
* **(c) Gold** — `gold.fund_performance_quarterly`: `trough_net_cash_flow` (minimum cumulative net cash flow), `trough_date`, `breakeven_date` (first date cumulative net cash flow ≥ 0 after the trough), `years_to_breakeven`, `capital_duration_years` (distribution-weighted minus contribution-weighted time, unrealised capital assumed held to T). `gold.fund_cash_flow_jcurve`: cumulative contributions / distributions / net cash flow as % of commitment by `fund_age_quarters`. Code: `fund_metrics.j_curve`, `capital_weighted_duration`.
* **(d) Questions** — How deep and long was each J-curve (Q05)? Do newer funds return capital faster than older ones at the same age? What is the effective duration of the programme for liquidity planning?

### 1.8 NAV bridge (roll-forward) and quarterly Modified Dietz return
* **(a) Raw** — NAV reports (`net_asset_value`, `gross_asset_value`, `cash_and_equivalents`, `accrued_carried_interest`, `cumulative_carried_interest_paid`), fund cash flows, deal/loan transactions.
* **(b) Silver** — `silver.fact_fund_nav`, `silver.fact_fund_cash_flow`, `silver.fact_investment_transaction`, `silver.fact_loan_transaction`.
* **(c) Gold** — `gold.fund_nav_bridge_quarterly`: `begin_nav + contributions − distributions + gross_value_change + fees_and_expenses + carried_interest_change + other = end_nav` where `gross_value_change = Δ(investments at value, i.e. GAV ex cash) − gross investments + gross proceeds`, `fees_and_expenses = −(mgmt fees + expenses)`, `carried_interest_change = −(Δ accrued carry + carry paid)`, `other` = reconciling residual (timing; `other_pct_of_begin_nav` is monitored in the DQ scorecard). `quarterly_net_return_modified_dietz = net_value_change / (begin_nav + ½·(contrib − dist))`.
* **(d) Questions** — What drove NAV this quarter (Q06)? How much of the change is investment performance vs fees vs carry? Are there unexplained movements (control)?

### 1.9 Firm AUM and dry powder
* **(a)/(b)** — as 1.1 (USD basis).
* **(c) Gold** — `gold.firm_aum_quarterly` by `as_of_date × strategy × sub_strategy`: `nav_usd`, `dry_powder_usd = Σ unfunded`, `aum_usd = Σ (nav + unfunded)`, `commitments_usd`, `paid_in_usd`, `distributed_usd`, `fund_count`.
* **(d) Questions** — How has AUM grown by strategy (Q07)? How much capital is available to deploy?

### 1.10 Cash-flow forecasting (Takahashi-Alexander) — ML
* **(a) Raw** — fund cash flows, NAV, fund size and strategy.
* **(b) Silver/Gold inputs** — `gold.fund_cash_flow_jcurve` + `silver.fact_fund_nav` → calibration panel (cumulative contributions, distributions, NAV as % of commitment by fund age; `pm_analytics.ml.ta_history_from_jcurve`).
* **(c) Gold** — `notebooks/30_ml_cashflow_forecasting.py`: per sub-strategy grid-search calibration of `(rate of contribution by year, bow B, growth G, life L)`; model `C_t = RC_t·(Commitment − PI_{t−1})`, `D_t = RD_t·NAV_{t−1}(1+G)`, `RD_t = (age/L)^B`; logged to MLflow, registered as UC model `ml.ta_cash_flow_model@champion`. Outputs `gold.fund_cash_flow_forecast` (12 quarters of `contribution, distribution, nav, unfunded` per active fund) and `gold.lp_cash_flow_forecast` (allocated to LPs, USD).
* **(d) Questions** — How much will be called and distributed over the next 3 years? Which LPs face the largest net outflows? How much new commitment can we make without over-committing?

---

## 2. Deal & portfolio company analytics (private equity)

### 2.1 Deal gross MOIC, gross IRR, holding period, realisation status
* **(a) Raw** — `portfolio_monitoring/investments` (entry date, ownership, entry EV / equity / net debt / revenue / EBITDA / multiple), `investment_transactions`, `valuations`, `companies`.
* **(b) Silver** — `silver.fact_investment`, `silver.fact_investment_transaction`, `silver.fact_valuation` (latest version), `silver.dim_company` (sector, region, country names).
* **(c) Gold** — `gold.investment_performance_quarterly` (engine per investment × quarter: `invested_capital`, `realized_proceeds`, `unrealized_value`, `gross_moic`, `gross_irr`, PME vs fund benchmark). `gold.investment_performance_current`: latest snapshot + `realization_status` (UNREALIZED / PARTIALLY_REALIZED / REALIZED / WRITTEN_OFF), `holding_period_years`, `value_gain`, `is_loss`, `moic_bucket`, `had_follow_on`.
* **(d) Questions** — Which deals created the most value (Q08)? What is the MOIC distribution of realised vs unrealised deals? How long do we hold winners vs losers?

### 2.2 Value-creation bridge
* **(a) Raw** — entry operating metrics (`investments.entry_*`), latest/exit `valuations` (`ownership_pct`, `valuation_multiple`, `net_debt`), `company_financials` (`revenue_ltm`, `ebitda_ltm`).
* **(b) Silver** — `fact_company_financials` (units-error auto-correction: values ≥100× a neighbouring quarter are divided by 1,000 and flagged `dq_units_error_corrected`), `fact_valuation`.
* **(c) Gold** — `investment_performance_current.vc_*` via `value_creation.value_creation_bridge` (exact decomposition, ownership-weighted): `vc_revenue_growth = w·(R1−R0)·m0·x0`, `vc_margin_expansion = w·R1·(m1−m0)·x0`, `vc_multiple_expansion = w·EBITDA1·(x1−x0)`, `vc_deleveraging = w·(ND0−ND1)`, `vc_other = actual gain − explained` (fees, dividends, dilution, marking). Revenue-valued (venture) deals use EV/Revenue and no margin term. Aggregated per fund in `gold.fund_portfolio_risk`.
* **(d) Questions** — Is value creation operational or financial engineering (Q09)? Which sectors rely most on multiple expansion (risk if multiples compress)?

### 2.3 Portfolio company operating KPIs
* **(a) Raw** — `company_financials` (LTM revenue, EBITDA, net debt, cash, capex, employees), `valuations` (EV, multiple).
* **(b) Silver** — `silver.fact_company_financials` (+ USD), `ebitda_reported` expectation (warn).
* **(c) Gold** — `gold.portfolio_company_kpis_quarterly`: `revenue_growth_yoy` (vs 4 quarters prior), `ebitda_growth_yoy`, `ebitda_margin`, `ebitda_margin_change_yoy_bps`, `net_leverage = net_debt/EBITDA`, `capex_intensity`, `rule_of_40 = (growth + margin)·100`, `revenue_per_employee`, `ev_to_ebitda`, `ev_to_revenue`, `revenue_cagr_since_entry`, `ebitda_cagr_since_entry`, `multiple_change_since_entry`, `is_held`.
* **(d) Questions** — Which held companies are deteriorating (Q12)? Which companies pass the rule of 40? How do marks (EV/EBITDA) compare with operating momentum?

### 2.4 Loss ratio, batting average, dispersion, concentration
* **(a)/(b)** — as 2.1.
* **(c) Gold** — `gold.fund_portfolio_risk`: `loss_ratio = Σ(cost − value | value < cost) / Σ cost`, `impaired_capital_share`, `batting_average = share of deals with value ≥ cost`, `home_run_rate = share with MOIC ≥ 3x`, `write_off_count`, `median_deal_moic`, `p90_deal_moic`, `deal_moic_stddev`, `avg_holding_period_years`, `top5_nav_concentration`, `nav_hhi = Σ w_i²`. Metric view `semantic.deal_performance_metrics` re-aggregates by sector / region / entry year.
* **(d) Questions** — Which sectors have the worst loss ratios (Q10)? How concentrated is each fund's remaining NAV (Q11)? Is performance driven by a few outliers?

### 2.5 Exposure (fund) and look-through exposure (LP)
* **(a) Raw** — valuations + companies (PE), loan positions + facilities + borrowers (credit), commitments.
* **(b) Silver** — `fact_valuation`, `dim_company`, `fact_loan_position`, `dim_loan_facility`, `dim_borrower`, `fact_commitment`.
* **(c) Gold** — `gold.fund_exposure_quarterly` (long format: `dimension ∈ {SECTOR, REGION, COUNTRY, INSTRUMENT_OR_METHOD}`, `fair_value_usd`, `weight`). `gold.lp_look_through_exposure`: `Σ fund exposure × (LP commitment / fund size)`.
* **(d) Questions** — What is the firm's sector/region exposure (Q13)? What is a given LP's true underlying exposure (Q16)?

### 2.6 AI-derived company signals (GenAI)
* **(a) Raw** — `portfolio_monitoring/board_commentary` (free-text board updates, JSON).
* **(b) Silver** — `silver.fact_board_commentary`.
* **(c) Gold** — `notebooks/40_ai_enrichment.py` → `gold.company_commentary_insights`: `ai_analyze_sentiment`, `ai_classify(on_track/watch/at_risk)`, `ai_summarize`, `ai_extract(risks, management_changes, liquidity_or_covenant_concerns, growth_drivers)`; `gold.fund_quarterly_commentary` (LLM-drafted LP letter paragraphs via `ai_query`, status DRAFT). Optional Vector Search index for semantic search.
* **(d) Questions** — Which companies' board narratives signal risk before KPIs do? Which companies mention covenant or liquidity concerns? Draft this quarter's LP letter commentary.

---

## 3. Limited partner (investor) analytics

### 3.1 LP net performance per fund
* **(a) Raw** — `fund_admin/investor_cash_flows` (per-LP notices referencing fund transactions), `capital_account_statements` (nested JSON: beginning/ending balance, contributions split, distributions, income & gains, commitment, unfunded), `commitments`.
* **(b) Silver** — `silver.fact_investor_cash_flow` (de-duplicated, + USD), `silver.fact_capital_account` (flattened JSON; `balance_rolls_forward` expectation), control `silver.dq_investor_allocation_reconciliation` (Σ LP notices vs fund transaction, `is_break` if > 1.00).
* **(c) Gold** — `gold.lp_fund_performance_quarterly` (engine on LP notices + capital account ending balance; all of 1.1–1.5 at LP × fund × quarter). Row-secured in `consumption.lp_fund_performance`; shared to LPs through Delta Sharing (`consumption.shared_lp_fund_performance` filtered by `current_recipient('investor_id')`).
* **(d) Questions** — What is my (the LP's) IRR / TVPI in each fund? Do LP-level returns differ from fund-level (fee discounts, timing)? Do all LP allocations reconcile to the fund ledger?

### 3.2 Pooled LP programme performance
* **(a)/(b)** — as 3.1, converted to USD.
* **(c) Gold** — `gold.lp_portfolio_performance_quarterly`: engine on the union of all the LP's USD flows with Σ USD NAV, `portfolio_scope ∈ {ALL, PRIVATE_EQUITY, PRIVATE_CREDIT}`, benchmark GLOBAL_EQUITY_TR.
* **(d) Questions** — Which LPs have the best programmes (Q14)? Did the LP's private markets allocation beat global equities?

### 3.3 LP liquidity
* **(a)/(b)** — LP notices + capital accounts.
* **(c) Gold** — `gold.lp_liquidity_quarterly`: quarterly & LTM `calls_usd`, `distributions_usd`, `net_cash_flow_usd`, `distribution_to_call_ratio_ltm`, `nav_usd`, `unfunded_usd`, `total_exposure_usd`, `unfunded_to_nav_ratio`; forward view in `gold.lp_cash_flow_forecast` (1.10).
* **(d) Questions** — Which LPs face the largest future calls relative to NAV (Q15)? Is the programme self-funding (distributions ≥ calls)?

---

## 4. Private credit analytics

### 4.1 Coupon build-up and all-in yield
* **(a) Raw** — `loan_servicing/loan_facilities` (`rate_type, reference_rate, spread_bps, floor_bps, fixed_coupon, pik_rate, oid_price, upfront_fee_pct`), `market_data/reference_rates`.
* **(b) Silver** — `silver.dim_loan_facility` (typed; `maturity_after_origination`, `valid_commitment` expectations), `silver.market_reference_rate_monthly`.
* **(c) Gold** — `gold.loan_metrics_quarterly`: `effective_base_rate = max(base_rate, floor)`, `floor_in_the_money`, `cash_coupon = effective_base_rate + spread` (or fixed), `pik_coupon`, `total_coupon`, `pik_share_of_coupon`, `all_in_yield_at_par = total_coupon + (OID discount + upfront fee)/3` (3-year convention), `current_yield = total_coupon / price`. Portfolio: `wa_cash_coupon`, `wa_total_coupon`, `wa_all_in_yield_at_par`, `wa_spread_bps`, `pct_floors_in_the_money`, `pik_income_share` in `gold.credit_portfolio_quarterly`.
* **(d) Questions** — What yield are we earning and how much is PIK (Q17)? How exposed are coupons to falling base rates / floors (Q25)?

### 4.2 Yield to maturity, yield to worst, yield-to-3-year, spread to maturity
* **(a) Raw** — `loan_positions.fair_value_price`, facility maturity, amortisation, `call_protection` ("102/101").
* **(b) Silver** — `silver.fact_loan_position` (price-range expectation), `dim_loan_facility`.
* **(c) Gold** — `loan_metrics_quarterly.ytm` (solve price = PV of quarterly coupons + amortisation + bullet), `ytw` (min of YTM and yield to each call date at its call price; freely prepayable loans assume par call next quarter), `yield_to_3yr`, `spread_to_maturity_bps = ytm − base_rate`. Code: `credit.yield_from_price`, `yield_to_worst`, `credit_yield_frame` via `mapInPandas`. FV-weighted `wa_ytm`, `wa_ytw`, `wa_yield_to_3yr` in `credit_portfolio_quarterly`.
* **(d) Questions** — What is the market-implied yield of the book vs its contractual yield (Q17)? Where is call risk compressing yields (YTW < YTM)?

### 4.3 Duration and weighted-average life
* **(c) Gold** — `macaulay_duration`, `modified_duration` (spread duration for floaters), `wal_years`, `years_to_maturity`, `years_since_origination`; `wa_spread_duration`, `wa_wal_years`, `wa_remaining_life_years` at portfolio level. Code: `credit.durations`.
* **(d) Questions** — How sensitive is the book's value to spread widening (Q25)? When will capital come back (WAL)?

### 4.4 Borrower credit statistics: leverage, coverage, LTV
* **(a) Raw** — `loan_servicing/borrower_financials` (LTM revenue, EBITDA, total & senior debt, cash, interest expense, capex, EV estimate).
* **(b) Silver** — `silver.fact_borrower_financials`: `net_debt`, `net_leverage = net_debt/EBITDA`, `senior_leverage`, `interest_coverage = EBITDA/interest`, `fixed_charge_coverage = (EBITDA − capex)/interest`, `loan_to_value = total debt / EV` (`ebitda_positive` expectation, warn).
* **(c) Gold** — carried onto each loan in `loan_metrics_quarterly` (+ `leverage_change_vs_entry`); par-weighted `wa_net_leverage`, `wa_senior_leverage`, `wa_interest_coverage`, `wa_fixed_charge_coverage`, `wa_ltv` in `credit_portfolio_quarterly` and metric view `semantic.credit_portfolio_metrics`.
* **(d) Questions** — How levered is the book and how has interest coverage moved through the rate cycle (Q17, Q18)? Which borrowers have levered up since close?

### 4.5 Covenant headroom, breaches and waivers
* **(a) Raw** — `loan_servicing/covenant_tests` (`covenant_type, threshold, actual_value, direction, test_result, waiver_granted`), facility covenant levels.
* **(b) Silver** — `silver.fact_covenant_test`: `headroom_pct = (threshold − actual)/threshold` for MAX covenants, `(actual − threshold)/threshold` for MIN; `is_breach`.
* **(c) Gold** — `gold.covenant_monitoring` (latest per loan & covenant): `headroom_pct`, `headroom_change`, `breaches_last_4`, `waivers_last_4`, `early_warning` (headroom < 10% and not breached), `deteriorating` (headroom −5 pts q/q). Loan level `min_covenant_headroom`, `covenant_breach_flag`; portfolio `pct_in_covenant_breach`, `pct_covenant_lite`.
* **(d) Questions** — Who is closest to breaching and getting worse (Q19)? How often do we waive breaches?

### 4.6 Internal ratings, downgrades and migration matrix
* **(a) Raw** — `loan_positions.internal_risk_rating`, `loan_status`.
* **(b) Silver** — `fact_loan_position` (`rating_present_when_open` expectation; nullable-int parsing handles "3.0").
* **(c) Gold** — loan level `prev_rating`, `rating_4q_ago`, `rating_change_qoq`, `is_downgrade`; portfolio `wa_risk_rating`, `pct_rated_4_or_5`, `pct_downgraded_qoq`; `gold.credit_rating_migration` — 1-year transition matrix from each year-end rating to the state 4 quarters later (1–5, DEFAULT, REPAID): `loan_count`, `par`, `transition_probability`, by year and pooled.
* **(d) Questions** — How stable are ratings and how predictive is a rating of default (Q22)?

### 4.7 PD, LGD, EAD and expected loss (rule-based and ML)
* **(a) Raw** — ratings, status, principal, unfunded commitments, seniority.
* **(b) Silver** — `fact_loan_position`, `dim_loan_facility`.
* **(c) Gold** — rule-based in `loan_metrics_quarterly`: `pd_1y` (rating table `credit.RATING_PD`; 100% once non-accrual), `lgd` (by seniority, `credit.SENIORITY_LGD`), `ead = principal + 50%·undrawn`, `expected_loss_1y = PD·LGD·EAD`, `expected_loss_pct`; portfolio `expected_loss_1y`, `expected_loss_rate`. ML (`notebooks/31_ml_credit_default_model.py`): gradient-boosted P(non-accrual within 4 quarters) on leverage, coverage, LTV, headroom, rating momentum, pricing, seniority, sector; out-of-time validation (AUC ≈ 0.88 on the synthetic data); UC model `ml.loan_default_pd_model@champion`; scores in `gold.loan_pd_predictions` (`model_pd_4q`, `model_expected_loss`, realised label) monitored by Lakehouse Monitoring.
* **(d) Questions** — Where is expected loss concentrated (Q23)? Does the ML model flag loans the rating system misses? Is realised default experience consistent with modelled PD?

### 4.8 Non-accrual, watchlist, default, loss, recovery and prepayment rates
* **(a) Raw** — `loan_positions` (status, non-accrual flag, days past due), `loan_transactions` (RECOVERY, WRITE_OFF, PREPAYMENT).
* **(b) Silver** — `fact_loan_position` (`lifecycle_bucket`), `fact_loan_transaction`.
* **(c) Gold** — `credit_portfolio_quarterly`: `non_accrual_rate_cost`, `non_accrual_rate_fv`, `watchlist_rate`, `defaulted_par_in_quarter`, `default_rate_ltm = Σ 4q defaulted par / avg par`, `net_loss_rate_ltm`, `prepayment_rate_ltm`, `realized_losses_in_quarter`, `recoveries_in_quarter`. `gold.credit_default_events` (one row per default): `par_at_default`, `recovery_amount`, `write_off_amount`, `recovery_rate`, `realized_lgd`, `months_to_resolution`, `leverage_at_default`, `icr_at_default`.
* **(d) Questions** — How did non-accruals and defaults trend through COVID and the 2022–23 rate shock (Q18)? What do recoveries look like by seniority vs our LGD assumptions (Q20)?

### 4.9 Vintage loss curves
* **(c) Gold** — `gold.credit_vintage_loss_curve` by `sub_strategy × origination_vintage × quarters_since_origination`: `cumulative_default_rate`, `cumulative_net_loss_rate` (as % of originated commitment), `cumulative_defaults`, truncated at each vintage's observed age.
* **(d) Questions** — Are recent vintages defaulting faster than older ones at the same age (Q21)?

### 4.10 Portfolio composition and concentration
* **(c) Gold** — `credit_portfolio_quarterly`: `pct_first_lien`, `pct_floating_rate`, `pct_covenant_lite`, `pct_sponsor_backed`, `pct_par_with_pik`, `top10_obligor_concentration`, `obligor_hhi`, `sector_hhi`, `largest_sector_weight`, `open_loan_count`, `borrower_count`, `unrealized_gain_loss`.
* **(d) Questions** — How diversified is each credit fund and how much is first-lien, sponsor-backed and covenant-protected?

### 4.11 Income vs capital return attribution
* **(a) Raw** — loan transactions & positions.
* **(c) Gold** — `gold.credit_return_attribution_quarterly`: Modified Dietz on beginning fair value — `income_return = income / avg capital`, `capital_return = (ΔFV − fundings + principal returned)/avg capital`, `total_gross_return`, and geometric LTM versions.
* **(d) Questions** — How much of credit returns came from coupons vs mark-to-market (Q24)?

### 4.12 Loan-level IRR / MOIC
* **(c) Gold** — `gold.loan_performance_quarterly` (engine on loan cash flows + FV + accrued): `loan_irr`, `moic`, `funded_amount`, `cash_received`, `ks_pme`, `direct_alpha` vs the fund benchmark (leveraged loan / HY index).
* **(d) Questions** — Which loans delivered the best risk-adjusted returns, and did the fund beat the leveraged loan index?

---

## 5. Data quality & reporting controls (metrics about the data)
* **(a) Raw** — all feeds; injected defects documented in `data/raw/_manifest/data_quality_defects.json` (duplicates, null amounts, US date formats, orphan fund ids, units errors, sign errors, restated valuations, NAV estimates & restatements, missing index days).
* **(b) Silver** — expectations (drop / warn / fail), quarantine table, auto-corrections with flags, reconciliation control, NAV report history.
* **(c) Gold** — `gold.nav_restatement_analysis` (`estimate_vs_final_pct`, `restatement_pct`, `days_to_final`), `gold.dq_expectation_results` (from the pipeline event log), `gold.dq_scorecard` (PASS/FAIL per control per run), Lakehouse Monitoring profiles on `credit_portfolio_quarterly` and `loan_pd_predictions`.
* **(d) Questions** — How reliable are preliminary NAV estimates (Q26)? Did any control fail this quarter? Which source system produces the most quarantined records?

---

### Where each metric surfaces

| Experience | Reads | Security |
|---|---|---|
| AI/BI dashboard (`src/dashboards/…lvdash.json`) | `consumption.*` | UC permissions |
| Genie space (`notebooks/70_genie_space.py`) | `consumption.*`, `semantic.*` metric views | row filters & masks apply |
| Databricks Apps (`src/apps/pm_platform`: LP portal + GP workbench) | `consumption.*` with on-behalf-of-user auth | per-viewer row filters |
| Delta Sharing to LPs (`notebooks/60_delta_sharing.py`) | `consumption.shared_lp_*` | `current_recipient('investor_id')` |
| SQL / notebooks / BI tools | `semantic.*` with `MEASURE()` | UC permissions |

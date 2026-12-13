# Databricks notebook source
# MAGIC %md
# MAGIC # 20 · Semantic layer – Unity Catalog metric views
# MAGIC One governed definition of each KPI, reusable from SQL (`MEASURE()`), AI/BI dashboards,
# MAGIC Genie and the Databricks App. Ratio KPIs are defined as **ratios of sums** so they
# MAGIC aggregate correctly to any level (fund → strategy → firm; loan → fund → sector).
# MAGIC
# MAGIC ```sql
# MAGIC SELECT strategy, MEASURE(`Pooled TVPI`), MEASURE(`Paid In (USD)`)
# MAGIC FROM semantic.fund_performance_metrics
# MAGIC WHERE `As Of Date` = '2026-09-30'
# MAGIC GROUP BY ALL
# MAGIC ```

# COMMAND ----------

dbutils.widgets.text("catalog", "private_markets_dev")
C = dbutils.widgets.get("catalog")

METRIC_VIEWS = {
    "fund_performance_metrics": f"""
version: 0.1
source: {C}.consumption.fund_performance
filter: currency_basis = 'USD' AND benchmark_code = 'GLOBAL_EQUITY_TR'
dimensions:
  - name: As Of Date
    expr: as_of_date
  - name: Fund
    expr: fund_name
  - name: Strategy
    expr: strategy
  - name: Sub Strategy
    expr: sub_strategy
  - name: Vintage Year
    expr: vintage_year
  - name: Region
    expr: primary_region
  - name: Fund Status
    expr: fund_status
measures:
  - name: Commitments (USD)
    expr: SUM(commitment)
  - name: Paid In (USD)
    expr: SUM(paid_in)
  - name: Distributed (USD)
    expr: SUM(distributed)
  - name: NAV (USD)
    expr: SUM(nav)
  - name: Unfunded (USD)
    expr: SUM(unfunded)
  - name: Total Exposure (USD)
    expr: SUM(exposure)
  - name: Pooled TVPI
    expr: (SUM(distributed) + SUM(nav)) / NULLIF(SUM(paid_in), 0)
  - name: Pooled DPI
    expr: SUM(distributed) / NULLIF(SUM(paid_in), 0)
  - name: Pooled RVPI
    expr: SUM(nav) / NULLIF(SUM(paid_in), 0)
  - name: Paid-In Ratio
    expr: SUM(paid_in) / NULLIF(SUM(commitment), 0)
  - name: Commitment-Weighted Net IRR
    expr: SUM(irr * commitment) / NULLIF(SUM(CASE WHEN irr IS NOT NULL THEN commitment END), 0)
  - name: Paid-In-Weighted KS-PME
    expr: SUM(ks_pme * paid_in) / NULLIF(SUM(CASE WHEN ks_pme IS NOT NULL THEN paid_in END), 0)
  - name: Fund Count
    expr: COUNT(DISTINCT fund_id)
""",
    "credit_portfolio_metrics": f"""
version: 0.1
source: {C}.consumption.loan_metrics
filter: is_open
dimensions:
  - name: As Of Date
    expr: as_of_date
  - name: Fund
    expr: fund_name
  - name: Sub Strategy
    expr: sub_strategy
  - name: Sector
    expr: sector
  - name: Seniority
    expr: seniority
  - name: Facility Type
    expr: facility_type
  - name: Internal Rating
    expr: internal_risk_rating
  - name: Loan Status
    expr: loan_status
  - name: Sponsor Backed
    expr: sponsor_backed
  - name: Origination Vintage
    expr: origination_vintage
measures:
  - name: Par Outstanding (USD)
    expr: SUM(principal_outstanding_usd)
  - name: Fair Value (USD)
    expr: SUM(fair_value_usd)
  - name: Loan Count
    expr: COUNT(DISTINCT loan_id)
  - name: Weighted Avg Price
    expr: SUM(fair_value) * 100 / NULLIF(SUM(principal_outstanding), 0)
  - name: Weighted Avg Spread (bps)
    expr: SUM(spread_bps * principal_outstanding) / NULLIF(SUM(CASE WHEN spread_bps IS NOT NULL THEN principal_outstanding END), 0)
  - name: Weighted Avg All-In Yield
    expr: SUM(all_in_yield_at_par * principal_outstanding) / NULLIF(SUM(principal_outstanding), 0)
  - name: Weighted Avg YTM (FV)
    expr: SUM(ytm * fair_value) / NULLIF(SUM(CASE WHEN ytm IS NOT NULL THEN fair_value END), 0)
  - name: Weighted Avg Net Leverage
    expr: SUM(net_leverage * principal_outstanding) / NULLIF(SUM(CASE WHEN net_leverage IS NOT NULL THEN principal_outstanding END), 0)
  - name: Weighted Avg Interest Coverage
    expr: SUM(interest_coverage * principal_outstanding) / NULLIF(SUM(CASE WHEN interest_coverage IS NOT NULL THEN principal_outstanding END), 0)
  - name: Weighted Avg LTV
    expr: SUM(loan_to_value * principal_outstanding) / NULLIF(SUM(CASE WHEN loan_to_value IS NOT NULL THEN principal_outstanding END), 0)
  - name: Non-Accrual Rate (Cost)
    expr: SUM(CASE WHEN loan_status = 'NON_ACCRUAL' THEN amortized_cost ELSE 0 END) / NULLIF(SUM(amortized_cost), 0)
  - name: Watchlist Rate
    expr: SUM(CASE WHEN loan_status = 'WATCHLIST' THEN principal_outstanding ELSE 0 END) / NULLIF(SUM(principal_outstanding), 0)
  - name: Expected Loss (1y)
    expr: SUM(expected_loss_1y)
  - name: Expected Loss Rate
    expr: SUM(expected_loss_1y) / NULLIF(SUM(ead), 0)
  - name: PIK Income Share
    expr: SUM(principal_outstanding * pik_coupon) / NULLIF(SUM(principal_outstanding * total_coupon), 0)
""",
    "deal_performance_metrics": f"""
version: 0.1
source: {C}.consumption.deal_performance
dimensions:
  - name: Fund
    expr: fund_name
  - name: Sub Strategy
    expr: sub_strategy
  - name: Sector
    expr: sector
  - name: Region
    expr: region
  - name: Realization Status
    expr: realization_status
  - name: Deal Type
    expr: deal_type
  - name: Entry Year
    expr: YEAR(investment_date)
  - name: MOIC Bucket
    expr: moic_bucket
measures:
  - name: Deal Count
    expr: COUNT(*)
  - name: Invested Capital
    expr: SUM(invested_capital)
  - name: Total Value
    expr: SUM(total_value)
  - name: Pooled Gross MOIC
    expr: SUM(total_value) / NULLIF(SUM(invested_capital), 0)
  - name: Loss Ratio
    expr: SUM(CASE WHEN is_loss THEN invested_capital - total_value ELSE 0 END) / NULLIF(SUM(invested_capital), 0)
  - name: Batting Average
    expr: AVG(CASE WHEN is_loss THEN 0 ELSE 1 END)
  - name: Median Gross IRR
    expr: PERCENTILE(gross_irr, 0.5)
  - name: Avg Holding Period (Years)
    expr: AVG(holding_period_years)
  - name: Value Creation - Revenue Growth
    expr: SUM(vc_revenue_growth)
  - name: Value Creation - Margin Expansion
    expr: SUM(vc_margin_expansion)
  - name: Value Creation - Multiple Expansion
    expr: SUM(vc_multiple_expansion)
  - name: Value Creation - Deleveraging
    expr: SUM(vc_deleveraging)
""",
    "lp_performance_metrics": f"""
version: 0.1
source: {C}.consumption.lp_fund_performance
dimensions:
  - name: As Of Date
    expr: as_of_date
  - name: Investor
    expr: investor_name
  - name: Investor Type
    expr: investor_type
  - name: Fund
    expr: fund_name
  - name: Strategy
    expr: strategy
  - name: Vintage Year
    expr: vintage_year
measures:
  - name: Commitment
    expr: SUM(commitment)
  - name: Paid In
    expr: SUM(paid_in)
  - name: Distributed
    expr: SUM(distributed)
  - name: NAV
    expr: SUM(nav)
  - name: Unfunded
    expr: SUM(unfunded)
  - name: Pooled TVPI
    expr: (SUM(distributed) + SUM(nav)) / NULLIF(SUM(paid_in), 0)
  - name: Pooled DPI
    expr: SUM(distributed) / NULLIF(SUM(paid_in), 0)
""",
}

for name, yaml in METRIC_VIEWS.items():
    spark.sql(f"CREATE OR REPLACE VIEW {C}.semantic.{name} WITH METRICS LANGUAGE YAML AS $${yaml}$$")
    print(f"created metric view {C}.semantic.{name}")

# COMMAND ----------

display(spark.sql(f"""
SELECT `Strategy`, MEASURE(`Paid In (USD)`) AS paid_in, MEASURE(`Pooled TVPI`) AS tvpi, MEASURE(`Pooled DPI`) AS dpi,
       MEASURE(`Commitment-Weighted Net IRR`) AS irr
FROM {C}.semantic.fund_performance_metrics
WHERE `As Of Date` = (SELECT max(as_of_date) FROM {C}.gold.fund_performance_quarterly)
GROUP BY ALL
"""))

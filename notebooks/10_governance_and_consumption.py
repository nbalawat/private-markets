# Databricks notebook source
# MAGIC %md
# MAGIC # 10 · Governance & secured consumption layer
# MAGIC Gold tables are the *computation* layer. Everything people and tools touch goes through
# MAGIC `consumption.*` views, which enforce:
# MAGIC * **Row-level security** on LP data (`governance.investor_row_visible`) – an LP user sees only
# MAGIC   their own capital accounts and returns; admins / investor relations see all.
# MAGIC * **Column masking** of PII (`governance.mask_pii`) – tax ids and emails.
# MAGIC * Business-friendly **column comments** (used by Genie and the metric views).
# MAGIC
# MAGIC Unity Catalog lineage automatically links every view back to bronze files.

# COMMAND ----------

dbutils.widgets.text("catalog", "private_markets_dev")
dbutils.widgets.text("admin_group", "pm_admins")
dbutils.widgets.text("analyst_group", "pm_analysts")
dbutils.widgets.text("investor_relations_group", "pm_investor_relations")
C = dbutils.widgets.get("catalog")
G = f"{C}.gold"
GOV = f"{C}.governance"


def run(sql, optional=False):
    try:
        spark.sql(sql)
    except Exception as e:  # noqa: BLE001
        if not optional:
            raise
        print(f"[skipped] {sql.strip().splitlines()[0][:100]} -> {str(e).splitlines()[0][:160]}")


# COMMAND ----------

# MAGIC %md ### Investor-facing (row-secured & masked) views

# COMMAND ----------

run(f"""
CREATE OR REPLACE VIEW {C}.consumption.investors
COMMENT 'Limited partners (current version). PII masked unless admin / investor relations.'
AS SELECT investor_id, investor_name, investor_type, domicile_country, region, aum_band, relationship_manager,
          {GOV}.mask_pii(tax_id) AS tax_id, {GOV}.mask_pii(contact_email) AS contact_email
FROM {C}.silver.dim_investor
WHERE __END_AT IS NULL AND {GOV}.investor_row_visible(investor_id)
""")

for name, src, comment in [
    ("lp_fund_performance", "lp_fund_performance_quarterly", "Each LP's net IRR / TVPI / DPI / PME per fund and quarter (row-secured)"),
    ("lp_portfolio_performance", "lp_portfolio_performance_quarterly", "Pooled LP programme performance in USD (row-secured)"),
    ("lp_look_through_exposure", "lp_look_through_exposure", "LP look-through exposure by sector / region / country (row-secured)"),
    ("lp_liquidity", "lp_liquidity_quarterly", "LP calls, distributions, unfunded and NAV (row-secured)"),
]:
    run(f"CREATE OR REPLACE VIEW {C}.consumption.{name} COMMENT '{comment}' AS SELECT * FROM {G}.{src} WHERE {GOV}.investor_row_visible(investor_id)")

run(f"""
CREATE OR REPLACE VIEW {C}.consumption.lp_commitments
COMMENT 'LP commitments with fund and investor attributes (row-secured)'
AS SELECT c.investor_id, i.investor_name, c.fund_id, f.fund_name, f.strategy, f.sub_strategy, f.fund_currency,
          c.commitment_date, c.commitment_amount, c.commitment_amount_usd, c.fee_discount_pct, c.is_gp_commitment
FROM {C}.silver.fact_commitment c
JOIN {C}.silver.dim_fund f ON f.fund_id = c.fund_id AND f.__END_AT IS NULL
JOIN {C}.silver.dim_investor i ON i.investor_id = c.investor_id AND i.__END_AT IS NULL
WHERE {GOV}.investor_row_visible(c.investor_id)
""")

run(f"""
CREATE OR REPLACE VIEW {C}.consumption.lp_cash_flows
COMMENT 'LP-level capital calls and distributions (row-secured)'
AS SELECT investor_transaction_id, investor_id, fund_id, flow_date, direction, transaction_type, transaction_subtype,
          amount, currency, contribution, distribution, contribution_usd, distribution_usd
FROM {C}.silver.fact_investor_cash_flow WHERE {GOV}.investor_row_visible(investor_id)
""")

# ML / AI / DQ outputs used by the apps; created optionally because the producing notebooks (30/31/40/50) run
# after this one on the first deployment - the job re-runs this task after them on every refresh.
for name, src, comment in [
    ("fund_cash_flow_forecast", "fund_cash_flow_forecast", "Fund-level cash-flow forecast (Takahashi-Alexander model, MLflow champion)"),
    ("loan_pd_predictions", "loan_pd_predictions", "Loan probability-of-default predictions (MLflow champion model)"),
    ("dq_scorecard", "dq_scorecard", "Data-quality control scorecard per run"),
    ("fund_commentary_drafts", "fund_quarterly_commentary", "AI-drafted quarterly fund commentary (ai_query) for human review"),
]:
    run(f"CREATE OR REPLACE VIEW {C}.consumption.{name} COMMENT '{comment}' AS SELECT * FROM {G}.{src}", optional=True)
run(f"""CREATE OR REPLACE VIEW {C}.consumption.lp_cash_flow_forecast
COMMENT 'LP cash-flow forecast by fund (row-secured)'
AS SELECT * FROM {G}.lp_cash_flow_forecast WHERE {GOV}.investor_row_visible(investor_id)""", optional=True)

run(f"""
CREATE OR REPLACE VIEW {C}.consumption.lp_capital_account
COMMENT 'LP capital account statements (row-secured)'
AS SELECT * FROM {C}.silver.fact_capital_account WHERE {GOV}.investor_row_visible(investor_id)
""")

# COMMAND ----------

# MAGIC %md ### Firm-level views (no investor-level data → no row filter)

# COMMAND ----------

FIRM_VIEWS = {
    "fund_performance": ("fund_performance_quarterly", "Net fund performance per quarter, currency basis and benchmark"),
    "fund_gross_to_net": ("fund_gross_to_net", "Gross vs net returns, fees and carried interest"),
    "fund_peer_ranking": ("fund_peer_ranking", "Peer quartile ranks"),
    "fund_nav_bridge": ("fund_nav_bridge_quarterly", "Quarterly NAV roll-forward"),
    "fund_jcurve": ("fund_cash_flow_jcurve", "Cumulative cash flows by fund age"),
    "firm_aum": ("firm_aum_quarterly", "AUM, NAV and dry powder by strategy"),
    "deal_performance": ("investment_performance_current", "Deal-level performance and value creation"),
    "portfolio_company_kpis": ("portfolio_company_kpis_quarterly", "Operating KPIs per portfolio company"),
    "fund_portfolio_risk": ("fund_portfolio_risk", "Loss ratio, batting average, concentration"),
    "fund_exposure": ("fund_exposure_quarterly", "Fund exposure by sector / region"),
    "loan_metrics": ("loan_metrics_quarterly", "Loan-level credit analytics"),
    "credit_portfolio": ("credit_portfolio_quarterly", "Credit fund portfolio KPIs"),
    "credit_default_events": ("credit_default_events", "Defaults and recoveries"),
    "credit_vintage_loss_curve": ("credit_vintage_loss_curve", "Cumulative default / loss curves"),
    "credit_rating_migration": ("credit_rating_migration", "Rating transition matrix"),
    "covenant_monitoring": ("covenant_monitoring", "Covenant headroom & early warning"),
    "credit_return_attribution": ("credit_return_attribution_quarterly", "Income vs capital return"),
    "nav_restatements": ("nav_restatement_analysis", "Estimate vs final vs restated NAV"),
}
for v, (src, comment) in FIRM_VIEWS.items():
    run(f"CREATE OR REPLACE VIEW {C}.consumption.{v} COMMENT '{comment}' AS SELECT * FROM {G}.{src}")

# COMMAND ----------

# MAGIC %md ### Tags (PII classification, domains) & certification

# COMMAND ----------

run(f"ALTER VIEW {C}.consumption.investors ALTER COLUMN tax_id SET TAGS ('pii' = 'tax_identifier')", optional=True)
run(f"ALTER VIEW {C}.consumption.investors ALTER COLUMN contact_email SET TAGS ('pii' = 'email')", optional=True)
for v in list(FIRM_VIEWS) + ["lp_fund_performance", "lp_portfolio_performance", "lp_liquidity", "lp_look_through_exposure", "investors", "lp_capital_account"]:
    run(f"ALTER VIEW {C}.consumption.{v} SET TAGS ('domain' = 'private_markets', 'certified' = 'true')", optional=True)

display(spark.sql(f"SHOW VIEWS IN {C}.consumption"))

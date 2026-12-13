# Databricks notebook source
# MAGIC %md
# MAGIC # 50 · Data quality & model monitoring
# MAGIC * **Pipeline expectations** → `gold.dq_expectation_results` from the Lakeflow event log
# MAGIC * **DQ scorecard** → `gold.dq_scorecard` (quarantine, reconciliation breaks, restatements,
# MAGIC   auto-corrections) – one row per control per run
# MAGIC * **Lakehouse Monitoring** – snapshot profile on the credit book, inference profile on the
# MAGIC   PD model (drift + realised performance once labels arrive)

# COMMAND ----------

# MAGIC %pip install -q "databricks-sdk>=0.50"
# MAGIC %restart_python

# COMMAND ----------

dbutils.widgets.text("catalog", "private_markets_dev")
C = dbutils.widgets.get("catalog")

# COMMAND ----------

try:
    spark.sql(f"""
    CREATE OR REPLACE TABLE {C}.gold.dq_expectation_results
    COMMENT 'Data-quality expectation outcomes per dataset and rule, from the Lakeflow pipeline event log.' AS
    SELECT timestamp, origin.flow_name AS dataset, e.name AS expectation, e.dataset AS target,
           e.passed_records, e.failed_records,
           e.failed_records / nullif(e.passed_records + e.failed_records, 0) AS failure_rate
    FROM event_log(TABLE({C}.silver.fact_fund_cash_flow))
    LATERAL VIEW explode(from_json(details:flow_progress:data_quality:expectations,
        'array<struct<name:string,dataset:string,passed_records:bigint,failed_records:bigint>>')) x AS e
    WHERE event_type = 'flow_progress' AND details:flow_progress:data_quality IS NOT NULL
    """)
except Exception as err:  # noqa: BLE001
    print("event_log() not available for this pipeline/workspace:", str(err)[:200])

# COMMAND ----------

spark.sql(f"""
CREATE TABLE IF NOT EXISTS {C}.gold.dq_scorecard (run_at TIMESTAMP, control STRING, domain STRING, metric DOUBLE, threshold DOUBLE, status STRING, detail STRING)
COMMENT 'Run-by-run data-quality controls for the private markets platform.'
""")
spark.sql(f"""
INSERT INTO {C}.gold.dq_scorecard
SELECT current_timestamp(), control, domain, metric, threshold, CASE WHEN metric <= threshold THEN 'PASS' ELSE 'FAIL' END, detail FROM (
  SELECT 'fund_cash_flow_quarantined_rows' control, 'fund_admin' domain, CAST(count(*) AS DOUBLE) metric, 10.0 threshold,
         concat_ws(',', collect_set(array_join(failed_rules, '|'))) detail
  FROM {C}.silver.fact_fund_cash_flow_quarantine
  UNION ALL
  SELECT 'lp_allocation_reconciliation_breaks', 'fund_admin', CAST(sum(CAST(is_break AS INT)) AS DOUBLE), 0.0, 'LP notices not summing to fund transaction (+/-1.00)'
  FROM {C}.silver.dq_investor_allocation_reconciliation
  UNION ALL
  SELECT 'nav_restatement_rate', 'fund_admin', avg(CAST(was_restated AS DOUBLE)), 0.10, 'share of fund-quarters restated after FINAL'
  FROM {C}.gold.nav_restatement_analysis
  UNION ALL
  SELECT 'max_abs_estimate_vs_final_nav_pct', 'fund_admin', max(abs(estimate_vs_final_pct)), 0.05, 'largest estimate vs final NAV deviation'
  FROM {C}.gold.nav_restatement_analysis
  UNION ALL
  SELECT 'company_financials_units_corrected', 'portfolio_monitoring', CAST(sum(CAST(dq_units_error_corrected AS INT)) AS DOUBLE), 5.0, 'revenue values auto-divided by 1,000'
  FROM {C}.silver.fact_company_financials
  UNION ALL
  SELECT 'loan_position_sign_corrected', 'loan_servicing', CAST(sum(CAST(dq_sign_corrected AS INT)) AS DOUBLE), 5.0, 'negative principal flipped'
  FROM {C}.silver.fact_loan_position
  UNION ALL
  SELECT 'nav_bridge_unexplained_pct_max', 'fund_admin', max(abs(other_pct_of_begin_nav)), 0.05, 'largest unexplained NAV roll-forward residual vs begin NAV'
  FROM {C}.gold.fund_nav_bridge_quarterly WHERE begin_nav > 1e6
)
""")
display(spark.sql(f"SELECT * FROM {C}.gold.dq_scorecard QUALIFY run_at = max(run_at) OVER ()"))

# COMMAND ----------

# MAGIC %md ### Lakehouse Monitoring

# COMMAND ----------

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.catalog import MonitorInferenceLog, MonitorInferenceLogProblemType, MonitorSnapshot

w = WorkspaceClient()
user = spark.sql("select current_user()").first()[0]
assets = f"/Workspace/Users/{user}/pm_monitoring"

monitors = [
    dict(table_name=f"{C}.gold.loan_pd_predictions",
         inference_log=MonitorInferenceLog(problem_type=MonitorInferenceLogProblemType.PROBLEM_TYPE_CLASSIFICATION,
                                           prediction_col="model_pd_4q", label_col="default_next_4q", timestamp_col="scored_at",
                                           model_id_col="model_version", granularities=["1 day"]),
         slicing_exprs=["fund_id", "seniority", "sector"]),
    dict(table_name=f"{C}.gold.credit_portfolio_quarterly", snapshot=MonitorSnapshot(), slicing_exprs=["fund_id"]),
]
for m in monitors:
    try:
        w.quality_monitors.create(assets_dir=assets, output_schema_name=f"{C}.gold", **m)
        print("created monitor on", m["table_name"])
    except Exception as err:  # noqa: BLE001
        msg = str(err)
        if "already exist" in msg.lower():
            w.quality_monitors.run_refresh(table_name=m["table_name"])
            print("refreshed monitor on", m["table_name"])
        else:
            print("monitor not created for", m["table_name"], "->", msg[:200])

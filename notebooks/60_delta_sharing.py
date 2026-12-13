# Databricks notebook source
# MAGIC %md
# MAGIC # 60 · Delta Sharing – live LP reporting without file transfers
# MAGIC One share; each LP recipient carries an `investor_id` property and a **dynamic view**
# MAGIC filtered with `current_recipient('investor_id')` so every LP sees only its own capital
# MAGIC accounts, cash flows and returns – the same governed numbers the GP uses internally.

# COMMAND ----------

dbutils.widgets.text("catalog", "private_markets_dev")
dbutils.widgets.text("demo_investor_id", "LP001")
C = dbutils.widgets.get("catalog")
LP = dbutils.widgets.get("demo_investor_id")
SHARE = f"pm_lp_reporting_{C}"

# COMMAND ----------

spark.sql(f"""
CREATE OR REPLACE VIEW {C}.consumption.shared_lp_fund_performance
COMMENT 'Delta Sharing view: an LP recipient sees only rows for its own investor_id'
AS SELECT investor_id, fund_id, fund_name, strategy, vintage_year, as_of_date, commitment, paid_in, distributed, nav, unfunded,
          tvpi, dpi, rvpi, irr, ks_pme, direct_alpha, benchmark_code
FROM {C}.gold.lp_fund_performance_quarterly
WHERE investor_id = current_recipient('investor_id')
""")
spark.sql(f"""
CREATE OR REPLACE VIEW {C}.consumption.shared_lp_capital_account
COMMENT 'Delta Sharing view of capital account statements filtered to the recipient LP'
AS SELECT * EXCEPT (fx_spot_to_usd) FROM {C}.silver.fact_capital_account
WHERE investor_id = current_recipient('investor_id')
""")
spark.sql(f"""
CREATE OR REPLACE VIEW {C}.consumption.shared_lp_cash_flows
COMMENT 'Delta Sharing view of LP call & distribution notices filtered to the recipient LP'
AS SELECT investor_transaction_id, fund_id, flow_date, direction, transaction_type, transaction_subtype, amount, currency
FROM {C}.silver.fact_investor_cash_flow
WHERE investor_id = current_recipient('investor_id')
""")

# COMMAND ----------

try:
    spark.sql(f"CREATE SHARE IF NOT EXISTS {SHARE} COMMENT 'Quarterly LP reporting - performance, capital accounts and cash flows'")
    for v in ("shared_lp_fund_performance", "shared_lp_capital_account", "shared_lp_cash_flows"):
        try:
            spark.sql(f"ALTER SHARE {SHARE} ADD VIEW {C}.consumption.{v}")
        except Exception as err:  # noqa: BLE001
            if "already" not in str(err).lower():
                raise
    recipient = f"lp_{LP.lower()}_{C}"
    spark.sql(f"CREATE RECIPIENT IF NOT EXISTS {recipient} COMMENT 'Demo LP recipient (open sharing)' PROPERTIES ('investor_id' = '{LP}')")
    spark.sql(f"GRANT SELECT ON SHARE {SHARE} TO RECIPIENT {recipient}")
    display(spark.sql(f"DESCRIBE RECIPIENT {recipient}"))
    print("Send the activation link above to the LP. For Databricks-to-Databricks sharing use: CREATE RECIPIENT ... USING ID '<metastore-id>'.")
except Exception as err:  # noqa: BLE001
    print("Delta Sharing not enabled on this metastore or insufficient privileges (CREATE SHARE / CREATE RECIPIENT):", str(err)[:300])

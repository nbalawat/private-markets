# Databricks notebook source
# MAGIC %md
# MAGIC # 70 · AI/BI Genie space – natural-language analytics over the governed layer
# MAGIC Creates (or prints the recipe for) a Genie space on the **consumption** views and
# MAGIC **metric views**, with curated instructions (`src/genie/instructions.md`), sample
# MAGIC questions and verified example SQL. Because Genie queries the secured views, LP-level
# MAGIC row filters and PII masks apply to every answer.

# COMMAND ----------

# MAGIC %pip install -q "databricks-sdk>=0.50"
# MAGIC %restart_python

# COMMAND ----------

import json
import os
import uuid

from databricks.sdk import WorkspaceClient

dbutils.widgets.text("catalog", "private_markets_dev")
dbutils.widgets.text("warehouse_id", "")
C = dbutils.widgets.get("catalog")
WAREHOUSE = dbutils.widgets.get("warehouse_id")
instructions = open(os.path.abspath(os.path.join(os.getcwd(), "..", "src", "genie", "instructions.md"))).read()

TABLES = [f"{C}.consumption.{t}" for t in (
    "fund_performance", "fund_gross_to_net", "fund_peer_ranking", "fund_nav_bridge", "firm_aum", "deal_performance",
    "portfolio_company_kpis", "fund_portfolio_risk", "loan_metrics", "credit_portfolio", "credit_default_events",
    "covenant_monitoring", "lp_fund_performance", "lp_liquidity", "investors")] + [
    f"{C}.semantic.fund_performance_metrics", f"{C}.semantic.credit_portfolio_metrics", f"{C}.semantic.deal_performance_metrics"]

SAMPLE_QUESTIONS = [
    "Which funds are top quartile on net IRR versus peers of the same vintage?",
    "Show net IRR, TVPI, DPI and KS-PME for every fund as of the latest quarter",
    "What is the gross-to-net IRR spread by fund and how much carry has been accrued?",
    "Which unrealized deals have the highest gross MOIC and what drove their value creation?",
    "What is the non-accrual rate and weighted average spread of each credit fund over the last 8 quarters?",
    "Which loans have covenant headroom below 10% and are deteriorating?",
    "How much dry powder do we have by strategy?",
    "Which sectors have the highest loss ratio across realized deals?",
]
EXAMPLE_SQL = [
    ("Latest net performance per fund", f"""SELECT fund_name, sub_strategy, vintage_year, as_of_date, irr, tvpi, dpi, ks_pme
FROM {C}.consumption.fund_performance
WHERE currency_basis = 'LOCAL' AND benchmark_code = primary_benchmark
QUALIFY row_number() OVER (PARTITION BY fund_id ORDER BY as_of_date DESC) = 1"""),
    ("Pooled TVPI by strategy (latest quarter)", f"""SELECT `Strategy`, MEASURE(`Pooled TVPI`) AS pooled_tvpi, MEASURE(`Paid In (USD)`) AS paid_in_usd
FROM {C}.semantic.fund_performance_metrics
WHERE `As Of Date` = (SELECT max(as_of_date) FROM {C}.consumption.fund_performance) GROUP BY ALL"""),
    ("Credit non-accrual trend", f"""SELECT as_of_date, fund_name, non_accrual_rate_cost, wa_spread_bps, default_rate_ltm
FROM {C}.consumption.credit_portfolio ORDER BY fund_name, as_of_date"""),
]

serialized = {
    "version": 1,
    "config": {"sample_questions": [{"id": uuid.uuid4().hex, "question": [q]} for q in SAMPLE_QUESTIONS]},
    "data_sources": {"tables": [{"identifier": t} for t in sorted(TABLES)]},
    "instructions": {
        "text_instructions": [{"id": uuid.uuid4().hex, "content": [instructions]}],
        "example_question_sqls": [{"id": uuid.uuid4().hex, "question": [q], "sql": [s]} for q, s in EXAMPLE_SQL],
    },
}

# COMMAND ----------

w = WorkspaceClient()
try:
    resp = w.api_client.do(
        "POST",
        "/api/2.0/genie/spaces",
        body={"title": f"Private Markets Performance ({C})", "description": "Ask questions about fund, deal, credit and LP performance.",
              "warehouse_id": WAREHOUSE, "serialized_space": json.dumps(serialized)},
    )
    print("Created Genie space:", resp.get("space_id"), resp)
except Exception as err:  # noqa: BLE001
    print("Genie management API not available in this workspace; create the space in the UI with:")
    print("  Tables:", *TABLES, sep="\n   - ")
    print("  Instructions: src/genie/instructions.md")
    print("  Sample questions:", *SAMPLE_QUESTIONS, sep="\n   - ")
    print("error:", str(err)[:300])

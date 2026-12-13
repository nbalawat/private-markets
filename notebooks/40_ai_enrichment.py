# Databricks notebook source
# MAGIC %md
# MAGIC # 40 · GenAI enrichment with Databricks AI Functions
# MAGIC 1. **Board commentary intelligence** – sentiment, risk-flag extraction, classification and
# MAGIC    summaries over unstructured board updates → `gold.company_commentary_insights`
# MAGIC 2. **Automated fund commentary** – `ai_query` drafts a quarterly LP letter paragraph per
# MAGIC    fund from the gold metrics → `gold.fund_quarterly_commentary` (human review required)
# MAGIC 3. (optional) **Vector Search** index over commentary for RAG / semantic search
# MAGIC
# MAGIC Incremental: only documents / fund-quarters not yet processed are sent to the models.

# COMMAND ----------

dbutils.widgets.text("catalog", "private_markets_dev")
dbutils.widgets.text("serving_model", "databricks-claude-sonnet-4-5")
dbutils.widgets.dropdown("create_vector_index", "false", ["true", "false"])
C = dbutils.widgets.get("catalog")
MODEL = dbutils.widgets.get("serving_model")

# COMMAND ----------

spark.sql(f"""
CREATE TABLE IF NOT EXISTS {C}.gold.company_commentary_insights (
  document_id STRING, company_id STRING, investment_id STRING, period_end_date DATE, title STRING,
  sentiment STRING, health_classification STRING, summary STRING,
  extracted STRUCT<risks: STRING, management_changes: STRING, liquidity_or_covenant_concerns: STRING, growth_drivers: STRING>,
  processed_at TIMESTAMP)
COMMENT 'AI-derived signals from portfolio company board updates (ai_analyze_sentiment, ai_classify, ai_extract, ai_summarize). Grain: document_id.'
""")

spark.sql(f"""
INSERT INTO {C}.gold.company_commentary_insights
SELECT d.document_id, d.company_id, d.investment_id, d.period_end_date, d.title,
       ai_analyze_sentiment(d.body)                                                       AS sentiment,
       ai_classify(d.body, ARRAY('on_track', 'watch', 'at_risk'))                         AS health_classification,
       ai_summarize(d.body, 40)                                                           AS summary,
       ai_extract(d.body, ARRAY('risks', 'management_changes', 'liquidity_or_covenant_concerns', 'growth_drivers')) AS extracted,
       current_timestamp()
FROM {C}.silver.fact_board_commentary d
LEFT ANTI JOIN {C}.gold.company_commentary_insights i ON i.document_id = d.document_id
""")

display(spark.sql(f"""
SELECT health_classification, sentiment, count(*) docs FROM {C}.gold.company_commentary_insights GROUP BY ALL ORDER BY docs DESC"""))

# COMMAND ----------

# MAGIC %md ### Early-warning cross-check: AI health signal vs hard KPIs

# COMMAND ----------

display(spark.sql(f"""
SELECT i.title, i.health_classification, i.sentiment, k.revenue_growth_yoy, k.ebitda_margin, k.net_leverage, d.gross_moic
FROM {C}.gold.company_commentary_insights i
JOIN {C}.gold.portfolio_company_kpis_quarterly k ON k.company_id = i.company_id AND k.period_end_date = i.period_end_date
JOIN {C}.gold.investment_performance_current d ON d.investment_id = i.investment_id
WHERE i.health_classification = 'at_risk' AND d.realization_status = 'UNREALIZED'
ORDER BY i.period_end_date DESC"""))

# COMMAND ----------

# MAGIC %md ### Draft quarterly fund commentary with `ai_query`

# COMMAND ----------

spark.sql(f"""
CREATE TABLE IF NOT EXISTS {C}.gold.fund_quarterly_commentary (
  fund_id STRING, as_of_date DATE, model STRING, draft_commentary STRING, generated_at TIMESTAMP, review_status STRING)
COMMENT 'LLM-drafted quarterly fund commentary from gold metrics (draft - requires IR review). Grain: fund_id x as_of_date.'
""")
spark.sql(f"""
INSERT INTO {C}.gold.fund_quarterly_commentary
WITH latest AS (
  SELECT p.*, g.gross_irr, g.irr_gross_net_spread, r.irr_quartile, r.peer_irr_median,
         b.net_value_change, b.gross_value_change, b.distributions AS q_distributions, b.contributions AS q_contributions
  FROM {C}.gold.fund_performance_quarterly p
  LEFT JOIN {C}.gold.fund_gross_to_net g USING (fund_id, as_of_date)
  LEFT JOIN {C}.gold.fund_nav_bridge_quarterly b USING (fund_id, as_of_date)
  LEFT JOIN (SELECT * FROM {C}.gold.fund_peer_ranking QUALIFY row_number() OVER (PARTITION BY fund_id ORDER BY as_of_date DESC) = 1) r USING (fund_id)
  WHERE p.currency_basis = 'LOCAL' AND p.benchmark_code = p.primary_benchmark
  QUALIFY row_number() OVER (PARTITION BY p.fund_id ORDER BY p.as_of_date DESC) = 1)
SELECT l.fund_id, l.as_of_date, '{MODEL}',
  ai_query('{MODEL}',
    concat('You are writing the performance paragraph of a quarterly letter to limited partners. ',
           'Be factual, concise (120 words), professional; no promises about future returns. Use only these figures. ',
           'Fund: ', l.fund_name, ' (', l.sub_strategy, ', vintage ', l.vintage_year, '). As of ', CAST(l.as_of_date AS STRING), '. ',
           'Net IRR ', format_number(l.irr * 100, 1), '%, gross IRR ', format_number(l.gross_irr * 100, 1), '%, ',
           'TVPI ', format_number(l.tvpi, 2), 'x, DPI ', format_number(l.dpi, 2), 'x, KS-PME ', format_number(l.ks_pme, 2), ' vs ', l.benchmark_code, '. ',
           'Quarter: contributions ', format_number(l.q_contributions / 1e6, 1), 'm, distributions ', format_number(l.q_distributions / 1e6, 1),
           'm, net value change ', format_number(l.net_value_change / 1e6, 1), 'm. Peer IRR quartile: ', coalesce(CAST(l.irr_quartile AS STRING), 'n/a'), '.')) AS draft_commentary,
  current_timestamp(), 'DRAFT'
FROM latest l
LEFT ANTI JOIN {C}.gold.fund_quarterly_commentary c ON c.fund_id = l.fund_id AND c.as_of_date = l.as_of_date
""")
display(spark.table(f"{C}.gold.fund_quarterly_commentary"))

# COMMAND ----------

# MAGIC %md ### Optional: Vector Search index for semantic search / RAG over board updates

# COMMAND ----------

if dbutils.widgets.get("create_vector_index") == "true":
    from databricks.vector_search.client import VectorSearchClient

    spark.sql(f"ALTER TABLE {C}.silver.fact_board_commentary SET TBLPROPERTIES (delta.enableChangeDataFeed = true)")
    vsc = VectorSearchClient()
    endpoint = "pm_vector_search"
    if endpoint not in [e["name"] for e in vsc.list_endpoints().get("endpoints", [])]:
        vsc.create_endpoint(name=endpoint, endpoint_type="STANDARD")
    vsc.create_delta_sync_index(
        endpoint_name=endpoint,
        index_name=f"{C}.gold.board_commentary_vs_index",
        source_table_name=f"{C}.silver.fact_board_commentary",
        pipeline_type="TRIGGERED",
        primary_key="document_id",
        embedding_source_column="body",
        embedding_model_endpoint_name="databricks-gte-large-en",
    )

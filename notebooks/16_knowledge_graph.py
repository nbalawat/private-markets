# Databricks notebook source
# MAGIC %md
# MAGIC # 16 · Knowledge graph — security, traversal functions, curation
# MAGIC The graph itself (`kg.nodes`, `kg.edges`, `kg.ontology_*`, `kg.graph_quality`) is hydrated by the Lakeflow
# MAGIC pipeline (`src/pipelines/kg/build_graph.py`) from conformed silver / gold, driven by `model/ontology.yaml`.
# MAGIC This notebook publishes what people and agents use:
# MAGIC
# MAGIC 1. **Row-secured graph views** `kg.nodes_secured` / `kg.edges_secured` — the same LP entitlement as the
# MAGIC    `consumption.lp_*` views, so no graph tool can reveal another LP's commitments or stakes.
# MAGIC 2. **Traversal functions** (UC SQL table functions, defined once in `pm_canonical.graph_queries`) —
# MAGIC    governed, lineage-tracked, callable from SQL / Genie / dashboards and as **agent tools** (UC function tools,
# MAGIC    managed MCP server for UC functions).
# MAGIC 3. **Curation** — `kg.curated_assertions` (human-confirmed or rejected candidate edges, e.g. name-matched
# MAGIC    entity resolution, AI-extracted relations) and the effective view `kg.edges_curated`.
# MAGIC 4. **Grants** for analysts / IR / LP-facing service principals.
# MAGIC
# MAGIC Design rationale and research: `docs/knowledge_graph.md`, `docs/research/kg_*.md`.

# COMMAND ----------

import os
import sys

dbutils.widgets.text("catalog", "private_markets_dev")
dbutils.widgets.text("analyst_group", "pm_analysts")
dbutils.widgets.text("investor_relations_group", "pm_investor_relations")
C = dbutils.widgets.get("catalog")
KG, GOV = f"{C}.kg", f"{C}.governance"

ROOT = os.path.abspath(os.path.join(os.getcwd(), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from pm_canonical.graph_queries import FUNCTIONS, secured_view_sql  # noqa: E402

# COMMAND ----------

# MAGIC %md ### 1 · Row-secured views

# COMMAND ----------

for sql in secured_view_sql(KG, GOV):
    spark.sql(sql)

# COMMAND ----------

# MAGIC %md ### 2 · Traversal functions (agent tools)

# COMMAND ----------

for f in FUNCTIONS:
    spark.sql(f.create_sql(KG))
    print(f"created {KG}.{f.name}: {f.description[:90]}")

display(spark.sql(f"SHOW USER FUNCTIONS IN {KG}"))

# COMMAND ----------

# MAGIC %md ### 3 · Curation: human-in-the-loop assertions
# MAGIC Candidate edges (`method` in `name_match`, `ai_extraction`) carry confidence < 1. Curators confirm or reject
# MAGIC them (GP app → Data quality → Graph curation, or SQL); the decision is stored with who / when / why and
# MAGIC survives every re-hydration because it is keyed by the deterministic `edge_id`.

# COMMAND ----------

spark.sql(f"""
CREATE TABLE IF NOT EXISTS {KG}.curated_assertions (
  edge_id STRING NOT NULL COMMENT 'Deterministic id of the asserted edge (kg.edges.edge_id) or of a manually added edge',
  edge_type STRING COMMENT 'Relation, e.g. SAME_ENTITY_AS', src_id STRING, dst_id STRING,
  decision STRING NOT NULL COMMENT 'CONFIRMED | REJECTED | ADDED',
  rationale STRING, evidence STRING COMMENT 'Document id / span or source record supporting the decision',
  decided_by STRING, decided_at TIMESTAMP)
COMMENT 'Human curation decisions on knowledge-graph edges (entity resolution, AI-extracted relations).'
""")

spark.sql(f"""
CREATE OR REPLACE VIEW {KG}.edges_curated
COMMENT 'Effective graph edges: deterministic edges, plus candidates unless rejected (confirmed candidates get confidence 1.0), plus manually added edges.'
AS
SELECT e.* EXCEPT (confidence, method),
       CASE WHEN a.decision = 'CONFIRMED' THEN 1.0 ELSE e.confidence END AS confidence,
       CASE WHEN a.decision = 'CONFIRMED' THEN 'curated' ELSE e.method END AS method
FROM {KG}.edges e
LEFT JOIN (SELECT * FROM {KG}.curated_assertions QUALIFY row_number() OVER (PARTITION BY edge_id ORDER BY decided_at DESC) = 1) a
  ON a.edge_id = e.edge_id
WHERE coalesce(a.decision, '') <> 'REJECTED'
""")

display(spark.sql(f"""
SELECT edge_type, method, count(*) AS edges, round(avg(confidence), 2) AS avg_confidence
FROM {KG}.edges WHERE method <> 'sql_mapping' GROUP BY ALL ORDER BY edges DESC"""))

# COMMAND ----------

# MAGIC %md ### 4 · Grants

# COMMAND ----------

for grp in (dbutils.widgets.get("analyst_group"), dbutils.widgets.get("investor_relations_group")):
    for obj in ("VIEW nodes_secured", "VIEW edges_secured", "VIEW edges_curated", "TABLE ontology_classes", "TABLE ontology_relations"):
        kind, name = obj.split(" ")
        try:
            spark.sql(f"GRANT SELECT ON {kind} {KG}.{name} TO `{grp}`")
        except Exception as e:  # noqa: BLE001
            print(f"[skipped] grant {name} -> {grp}: {str(e).splitlines()[0][:120]}")
    for f in FUNCTIONS:
        try:
            spark.sql(f"GRANT EXECUTE ON FUNCTION {KG}.{f.name} TO `{grp}`")
        except Exception as e:  # noqa: BLE001
            print(f"[skipped] grant {f.name} -> {grp}: {str(e).splitlines()[0][:120]}")

# COMMAND ----------

# MAGIC %md ### 5 · Smoke test (as the current user — entitlements apply)

# COMMAND ----------

as_of = spark.sql(f"SELECT max(as_of_date) FROM {KG}.edges WHERE edge_type = 'LENDS_TO'").first()[0]
display(spark.sql(f"SELECT * FROM {KG}.sponsor_exposure(DATE'{as_of}') ORDER BY exposure_usd DESC LIMIT 10"))
display(spark.sql(f"SELECT * FROM {KG}.obligor_overlap(DATE'{as_of}') ORDER BY exposure_usd DESC LIMIT 10"))
display(spark.sql(f"SELECT * FROM {KG}.explain_column('unfunded_commitment')"))

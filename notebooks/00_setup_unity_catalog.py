# Databricks notebook source
# MAGIC %md
# MAGIC # 00 · Unity Catalog setup (idempotent)
# MAGIC Creates the catalog, the medallion + serving schemas, the landing volume, governance
# MAGIC objects (entitlements table, masking functions) and baseline grants & tags.
# MAGIC
# MAGIC | schema | purpose |
# MAGIC |---|---|
# MAGIC | `landing` | UC Volume `raw` – files exactly as delivered by source systems |
# MAGIC | `bronze` | Auto Loader streaming tables (strings + lineage) |
# MAGIC | `silver` | typed, de-duplicated, conformed, SCD2 dimensions, quarantine |
# MAGIC | `gold` | metric marts computed by the performance engine |
# MAGIC | `semantic` | Unity Catalog **metric views** (governed KPI definitions) |
# MAGIC | `consumption` | secured views (row filters / masks) for BI, Genie, Apps, Sharing |
# MAGIC | `ml` | registered models (UC model registry) & feature tables |
# MAGIC | `governance` | entitlements & policy functions |

# COMMAND ----------

dbutils.widgets.text("catalog", "private_markets_dev")
dbutils.widgets.text("admin_group", "pm_admins")
dbutils.widgets.text("analyst_group", "pm_analysts")
dbutils.widgets.text("investor_relations_group", "pm_investor_relations")
C = dbutils.widgets.get("catalog")
ADMIN, ANALYST, IR = (dbutils.widgets.get(k) for k in ("admin_group", "analyst_group", "investor_relations_group"))


def run(sql: str, optional: bool = False):
    try:
        spark.sql(sql)
    except Exception as e:  # noqa: BLE001
        if not optional:
            raise
        print(f"[skipped] {sql.strip().splitlines()[0][:110]} -> {str(e).splitlines()[0][:160]}")


# COMMAND ----------

run(f"CREATE CATALOG IF NOT EXISTS {C} COMMENT 'Private markets (PE + private credit) performance & reporting platform'")
schemas = {
    "landing": "Raw files from fund admin, portfolio monitoring, loan servicing and market data providers",
    "bronze": "Raw, append-only, replayable copies of each source feed (Auto Loader)",
    "canonical": "Private Markets Canonical Data Model (PM-CDM): client feeds mapped to standard entities - the product contract boundary",
    "silver": "Cleansed, typed, de-duplicated and conformed entities; SCD2 dimensions; quarantine tables",
    "gold": "Performance & risk metric marts (IRR, TVPI, PME, credit yields, EL, ...)",
    "semantic": "Governed metric views - single definition of every KPI",
    "consumption": "Secured views for BI, Genie, apps and Delta Sharing",
    "ml": "Models and feature tables",
    "governance": "Entitlements, masking and row-filter functions",
    "kg": "Knowledge graph: ontology, nodes and edges (time-versioned) and graph traversal functions",
}
for s, comment in schemas.items():
    run(f"CREATE SCHEMA IF NOT EXISTS {C}.{s} COMMENT '{comment}'")
run(f"CREATE VOLUME IF NOT EXISTS {C}.landing.raw COMMENT 'Landing zone; one folder per source system / feed'")

# COMMAND ----------

# MAGIC %md ### Governance objects

# COMMAND ----------

run(f"""
CREATE TABLE IF NOT EXISTS {C}.governance.investor_entitlements (
  principal STRING COMMENT 'user email or service principal application id',
  investor_id STRING COMMENT 'LP the principal may see',
  granted_by STRING, granted_at TIMESTAMP)
COMMENT 'Which external/LP-facing users may see which investor rows (drives row-level security)'
""")
me = spark.sql("SELECT current_user()").first()[0]
run(f"""
MERGE INTO {C}.governance.investor_entitlements t
USING (SELECT '{me}' AS principal, 'LP001' AS investor_id) s
ON t.principal = s.principal AND t.investor_id = s.investor_id
WHEN NOT MATCHED THEN INSERT (principal, investor_id, granted_by, granted_at) VALUES (s.principal, s.investor_id, '{me}', current_timestamp())
""")

run(f"""
CREATE OR REPLACE FUNCTION {C}.governance.can_see_all_investors()
RETURNS BOOLEAN
COMMENT 'TRUE for platform admins and investor relations'
RETURN is_account_group_member('{ADMIN}') OR is_account_group_member('{IR}')
""")
run(f"""
CREATE OR REPLACE FUNCTION {C}.governance.gp_role()
RETURNS STRING
COMMENT 'Role of the current user in the GP organisation: ADMIN, INVESTOR_RELATIONS, ANALYST or NULL (not GP staff). Used by the GP workbench app.'
RETURN CASE WHEN is_account_group_member('{ADMIN}') THEN 'ADMIN'
            WHEN is_account_group_member('{IR}') THEN 'INVESTOR_RELATIONS'
            WHEN is_account_group_member('{ANALYST}') THEN 'ANALYST' END
""")
run(f"""
CREATE OR REPLACE FUNCTION {C}.governance.investor_row_visible(investor_id STRING)
RETURNS BOOLEAN
COMMENT 'Row filter: admins / IR see all LPs; everyone else only LPs they are entitled to'
RETURN {C}.governance.can_see_all_investors()
  OR EXISTS (SELECT 1 FROM {C}.governance.investor_entitlements e WHERE e.investor_id = investor_row_visible.investor_id AND e.principal = current_user())
""")
run(f"""
CREATE OR REPLACE FUNCTION {C}.governance.mask_pii(value STRING)
RETURNS STRING
COMMENT 'Column mask for PII: clear text for admins / IR, redacted otherwise'
RETURN CASE WHEN {C}.governance.can_see_all_investors() THEN value ELSE concat('***', right(coalesce(value, ''), 2)) END
""")

# COMMAND ----------

# MAGIC %md ### Grants & tags (skipped gracefully if the groups do not exist yet)

# COMMAND ----------

for grp in (ADMIN, ANALYST, IR):
    run(f"GRANT USE CATALOG ON CATALOG {C} TO `{grp}`", optional=True)
for s in ("gold", "semantic", "consumption"):
    for grp in (ANALYST, IR):
        run(f"GRANT USE SCHEMA, SELECT ON SCHEMA {C}.{s} TO `{grp}`", optional=True)
run(f"GRANT ALL PRIVILEGES ON CATALOG {C} TO `{ADMIN}`", optional=True)
run(f"GRANT EXECUTE ON SCHEMA {C}.governance TO `{ANALYST}`", optional=True)

for s, layer in (("bronze", "bronze"), ("silver", "silver"), ("gold", "gold"), ("semantic", "semantic")):
    run(f"ALTER SCHEMA {C}.{s} SET TAGS ('domain' = 'private_markets', 'medallion_layer' = '{layer}')", optional=True)

display(spark.sql(f"SHOW SCHEMAS IN {C}"))

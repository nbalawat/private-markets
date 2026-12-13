# Databricks notebook source
# MAGIC %md
# MAGIC # 15 · Semantic metadata → Unity Catalog
# MAGIC Every definition in the model is written into Unity Catalog, so Genie, AI/BI, Catalog Explorer,
# MAGIC SQL editors, agents and external tools all see the same business meaning:
# MAGIC
# MAGIC | What | Where in UC | Source |
# MAGIC |---|---|---|
# MAGIC | Column comments (definition · unit · formula · code list) | every column of every table / view in bronze, canonical, silver, gold, consumption, kg, ml | `model/glossary.yaml` |
# MAGIC | Table comments | canonical entities | `model/canonical/*.yaml` |
# MAGIC | Governed tags `pm_layer`, `pm_unit`, `pm_vocabulary`, `pm_pii`, `pm_undefined` | columns | glossary + model |
# MAGIC | Table tags `pm_layer`, `pm_domain`, `pm_cdm_version` | tables | model |
# MAGIC | Informational PK / FK (`RELY`) | conformed silver dimensions and facts | canonical keys & references |
# MAGIC | `semantic.glossary`, `semantic.column_dictionary`, `semantic.vocabularies`, `semantic.canonical_entities`, `semantic.canonical_relationships` | Delta tables | model |
# MAGIC | `semantic.metadata_coverage` | Delta table (history of every run) | this notebook |
# MAGIC
# MAGIC Idempotent: run after every pipeline refresh (job task `apply_semantic_metadata`). Statements a
# MAGIC securable type does not support are retried with the alternative syntax and otherwise logged, never
# MAGIC fatal; the coverage table shows exactly what was applied.

# COMMAND ----------

import os
import sys
from datetime import datetime, timezone

dbutils.widgets.text("catalog", "private_markets_dev")
dbutils.widgets.text("schemas", "bronze,canonical,silver,gold,consumption,kg,ml")
dbutils.widgets.dropdown("apply_comments", "true", ["true", "false"])
dbutils.widgets.dropdown("apply_tags", "true", ["true", "false"])
dbutils.widgets.dropdown("apply_constraints", "true", ["true", "false"])
C = dbutils.widgets.get("catalog")
SCHEMAS = [s.strip() for s in dbutils.widgets.get("schemas").split(",") if s.strip()]

# bundle deploys the repo next to the notebooks: <root>/notebooks, <root>/src, <root>/model
ROOT = os.path.abspath(os.path.join(os.getcwd(), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from pm_canonical import load_model  # noqa: E402
from pm_canonical import uc_metadata as um  # noqa: E402

MODEL = load_model(os.path.join(ROOT, "model"))
RUN_AT = datetime.now(timezone.utc)
print(f"PM-CDM {MODEL.version}: {len(MODEL.entities)} entities, {len(MODEL.glossary['terms'])} glossary terms, {len(MODEL.vocabularies)} vocabularies")

# COMMAND ----------

LOG = []


def run(stmts, target, kind):
    """Try alternatives in order; log the outcome."""
    err = None
    for sql in stmts if isinstance(stmts, list) else [stmts]:
        try:
            spark.sql(sql)
            LOG.append((target, kind, "applied", None))
            return True
        except Exception as e:  # noqa: BLE001
            err = str(e).splitlines()[0][:300]
    LOG.append((target, kind, "skipped", err))
    return False


tables = spark.sql(f"""
  SELECT table_schema, table_name, table_type FROM {C}.information_schema.tables
  WHERE table_schema IN ({", ".join(repr(s) for s in SCHEMAS)})
""").collect()
kinds = {(r.table_schema, r.table_name): r.table_type for r in tables}
columns = [(r.table_schema, r.table_name, r.column_name) for r in spark.sql(f"""
  SELECT table_schema, table_name, column_name FROM {C}.information_schema.columns
  WHERE table_schema IN ({", ".join(repr(s) for s in SCHEMAS)})
""").collect()]
metas = um.plan_columns(MODEL, columns)
print(f"{len(tables)} tables/views, {len(metas)} columns in scope")


def alter_kinds(schema, table):
    t = (kinds.get((schema, table)) or "").upper()
    if "VIEW" in t and "MATERIALIZED" not in t:
        return ["VIEW"]
    if "MATERIALIZED" in t:
        return ["MATERIALIZED VIEW", "TABLE"]
    if "STREAMING" in t:
        return ["STREAMING TABLE", "TABLE"]
    return ["TABLE"]

# COMMAND ----------

# MAGIC %md ### Column comments & tags

# COMMAND ----------

if dbutils.widgets.get("apply_comments") == "true":
    for m in metas:
        stmts = [um.comment_sql(C, m)] + [um.comment_sql_alter(C, m, k) for k in alter_kinds(m.schema, m.table)]
        run(stmts, f"{m.schema}.{m.table}.{m.column}", "column_comment")

if dbutils.widgets.get("apply_tags") == "true":
    for m in metas:
        run([um.column_tags_sql(C, m, k) for k in alter_kinds(m.schema, m.table)], f"{m.schema}.{m.table}.{m.column}", "column_tags")

# COMMAND ----------

# MAGIC %md ### Table comments & tags

# COMMAND ----------

for (schema, table), _ in kinds.items():
    tags = {"pm_layer": schema, "pm_cdm_version": str(MODEL.version)}
    if schema == "canonical" and table in MODEL.entities:
        e = MODEL.entity(table)
        tags["pm_domain"] = e.domain
        tags["pm_entity_status"] = e.status
        run(um.table_comment_sql(C, schema, table, um.canonical_table_comment(MODEL, table)), f"{schema}.{table}", "table_comment")
    run([um.table_tags_sql(C, schema, table, tags, k) for k in alter_kinds(schema, table)], f"{schema}.{table}", "table_tags")

# COMMAND ----------

# MAGIC %md ### Informational primary / foreign keys
# MAGIC Declared on the conformed silver tables the canonical entities conform into (`conformed_as`),
# MAGIC with `RELY` so the optimizer and BI tools (and Genie's join inference) can use them.

# COMMAND ----------

if dbutils.widgets.get("apply_constraints") == "true":
    table_of = {k: v for k, v in um.conformed_tables(MODEL).items() if v in kinds}
    for entity in table_of:
        for sql in um.key_constraint_sql(C, MODEL, entity, table_of):
            run(sql, ".".join(table_of[entity]), "constraint")

# COMMAND ----------

# MAGIC %md ### Dictionary tables in `semantic`

# COMMAND ----------

spark.sql(f"CREATE SCHEMA IF NOT EXISTS {C}.semantic")


def save(rows, name, comment):
    if not rows:
        return
    import pandas as pd

    spark.createDataFrame(pd.DataFrame(rows).astype(object).where(lambda d: d.notna(), None)).write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{C}.semantic.{name}")
    spark.sql(f"COMMENT ON TABLE {C}.semantic.{name} IS {um._q(comment)}")


save(um.glossary_rows(MODEL), "glossary", "Business glossary: exact terms and naming patterns with definition, unit, formula and code list (model/glossary.yaml).")
save(um.vocabulary_rows(MODEL), "vocabularies", "Controlled vocabularies (code lists) of the canonical model with value descriptions (model/vocabularies.yaml).")
save(um.entity_rows(MODEL), "canonical_entities", "Canonical data model (PM-CDM) entities: domain, grain, keys, status and conformed table.")
save(um.relationships(MODEL), "canonical_relationships", "Foreign-key relationships between canonical entities (the ontology's structural edges).")
save([{"table_schema": m.schema, "table_name": m.table, "column_name": m.column, "defined": m.resolved, "definition": m.definition, "unit": m.unit,
       "formula": m.formula, "vocabulary": m.vocabulary, "pii": m.pii, "comment": m.comment} for m in metas],
     "column_dictionary", "Every column of every governed table/view with its resolved business definition - the lookup table for agents and analysts.")

# Metric registry (model/metrics.yaml): the product's catalogue of calculations - standard, tier, verifying tests, surfaces.
import yaml as _yaml  # noqa: E402

_reg = _yaml.safe_load(open(os.path.join(ROOT, "model", "metrics.yaml")))["metrics"]
save([{"metric": r["metric"], "family": r["family"] if isinstance(r["family"], str) else " / ".join(r["family"]), "kind": r["kind"], "tier": r["tier"],
       "definition": r["definition"], "unit": r["unit"], "formula": r["formula"], "standard": r["standard"],
       "gold_tables": ",".join(r["gold_tables"]), "verified_by": ",".join(r["verified_by"]), "verification_count": len(r["verified_by"])} for r in _reg],
     "metric_registry", "Metric registry: every gold metric with definition, formula, industry standard, tier and the automated tests that verify it (model/metrics.yaml).")

# COMMAND ----------

# MAGIC %md ### Coverage report

# COMMAND ----------

import pandas as pd  # noqa: E402

cov = um.coverage(metas)
log = pd.DataFrame(LOG, columns=["target", "kind", "outcome", "error"])
summary = log.groupby(["kind", "outcome"]).size().unstack(fill_value=0)
display(summary)
rows = [{"run_at": RUN_AT, "layer": layer, "columns": v["columns"], "defined": v["defined"], "coverage": v["coverage"],
         "comments_applied": int(((log.kind == "column_comment") & (log.outcome == "applied") & log.target.str.startswith(layer + ".")).sum()),
         "tags_applied": int(((log.kind == "column_tags") & (log.outcome == "applied") & log.target.str.startswith(layer + ".")).sum())}
        for layer, v in cov["by_layer"].items()]
spark.createDataFrame(pd.DataFrame(rows)).write.mode("append").saveAsTable(f"{C}.semantic.metadata_coverage")
display(pd.DataFrame(rows))
skipped = log[log.outcome == "skipped"]
if len(skipped):
    print("Skipped statements (first 25):")
    display(skipped.head(25))
if cov["undefined"]:
    print(f"{len(cov['undefined'])} columns without a glossary definition (tagged pm_undefined=true):", cov["undefined"][:50])

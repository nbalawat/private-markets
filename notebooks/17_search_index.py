# Databricks notebook source
# MAGIC %md
# MAGIC # 17 · Semantic search index
# MAGIC Builds what the apps' semantic search reads (`/api/search/semantic`, `pmapp/search.py`):
# MAGIC
# MAGIC * `gold.search_documents`: one row per searchable thing (knowledge-graph entities described with their
# MAGIC   governed gold numbers, board commentary, the 388 metrics, glossary, calculation conventions, academy,
# MAGIC   decisions register, app screens), with **who may see it** (`audience`, `investor_ids` from the graph's
# MAGIC   commitment paths) and a sentence **embedding**;
# MAGIC * `gold.search_vocabulary`: the governed domain vocabulary (`model/search_vocabulary.yaml`).
# MAGIC
# MAGIC Same code as local / CI (`src/pm_search/documents.py`, `tools/build_search_index.py`) and the same encoder
# MAGIC (`pmapp/embeddings.py`, BAAI/bge-small-en-v1.5 via fastembed, or a Model Serving endpoint when
# MAGIC `PM_EMBEDDING_ENDPOINT` is set for both this notebook and the App). The App compares the model recorded in
# MAGIC `embedding_model` with its own before using vectors.
# MAGIC
# MAGIC Security: the App enforces visibility per user before ranking. Grant `SELECT` on these two tables to the App's
# MAGIC service principal only; LP users must not query them directly (the `investor_ids` column is the entitlement,
# MAGIC not a row filter). Optional at scale: a Databricks Vector Search delta-sync index on `search_documents`
# MAGIC (see the last cell); the App then takes meaning candidates from the index and still applies its own filter.
# MAGIC
# MAGIC Not yet run in a workspace: built and tested locally against the same tables (tests/test_search.py).

# COMMAND ----------

# MAGIC %pip install -q "fastembed>=0.10"

# COMMAND ----------

import os
import sys

import pandas as pd

dbutils.widgets.text("catalog", "private_markets_dev")
dbutils.widgets.text("app_service_principal", "")
C = dbutils.widgets.get("catalog")
SP = dbutils.widgets.get("app_service_principal")

ROOT = os.path.abspath(os.path.join(os.getcwd(), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "src", "apps", "pm_platform"))
from pm_search.documents import build_documents, build_vocabulary  # noqa: E402
from pmapp.embeddings import get_encoder  # noqa: E402


def read(table: str) -> pd.DataFrame:
    return spark.table(f"{C}.{table}").toPandas()


# COMMAND ----------

docs = build_documents(read, ROOT)
enc = get_encoder()
assert enc is not None, "no embedding runtime: fastembed failed to load (or PM_EMBEDDING_ENDPOINT is wrong)"
vecs = enc.passages(docs["text"].tolist())
docs["embedding"] = [v.astype("float32").tolist() for v in vecs]
docs["embedding_model"] = enc.name
print(f"{len(docs)} documents, {vecs.shape[1]}-d {enc.name}")
display(docs.groupby(["doc_type", "audience"]).size().reset_index(name="documents"))

# COMMAND ----------

(spark.createDataFrame(docs).write.mode("overwrite").option("overwriteSchema", "true")
 .saveAsTable(f"{C}.gold.search_documents"))
(spark.createDataFrame(build_vocabulary(ROOT)).write.mode("overwrite").option("overwriteSchema", "true")
 .saveAsTable(f"{C}.gold.search_vocabulary"))
spark.sql(f"COMMENT ON TABLE {C}.gold.search_documents IS 'Semantic search corpus (notebook 17 / src/pm_search). investor_ids is an entitlement list enforced by the App; not for direct LP access.'")
if SP:
    for t in ("search_documents", "search_vocabulary"):
        spark.sql(f"GRANT SELECT ON TABLE {C}.gold.{t} TO `{SP}`")

# COMMAND ----------

# MAGIC %md
# MAGIC ### Optional: Vector Search index (when the corpus outgrows in-App ranking)
# MAGIC The corpus here is a few thousand rows, which the App ranks in memory in milliseconds. For a much larger corpus
# MAGIC (documents, notices, data-room files) create a delta-sync index with self-managed embeddings:
# MAGIC ```python
# MAGIC from databricks.vector_search.client import VectorSearchClient
# MAGIC spark.sql(f"ALTER TABLE {C}.gold.search_documents SET TBLPROPERTIES (delta.enableChangeDataFeed = true)")
# MAGIC VectorSearchClient().create_delta_sync_index(
# MAGIC     endpoint_name="pm_search", index_name=f"{C}.gold.search_documents_index",
# MAGIC     source_table_name=f"{C}.gold.search_documents", primary_key="doc_id", pipeline_type="TRIGGERED",
# MAGIC     embedding_dimension=384, embedding_vector_column="embedding")
# MAGIC ```
# MAGIC and query it with `query_type="HYBRID"`; keep the App's visibility filter as the authority.

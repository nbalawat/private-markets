"""KNOWLEDGE GRAPH — hydrated from conformed silver + gold and the model, driven by model/ontology.yaml.

kg.ontology_classes / kg.ontology_relations   the graph schema (the ontology itself, queryable)
kg.nodes / kg.edges                            property graph as Delta tables (time-versioned edges)
kg.graph_quality                               integrity checks: dangling edges, domain/range violations

Because hydration reads only the standard (conformed) layers, every client gets the same graph.
Traversal happens in SQL (UC table functions, notebooks/16_knowledge_graph.py); GraphFrames or an
external graph database can be layered on the same two tables when graph algorithms are needed.
"""

from functools import reduce

from pyspark import pipelines as dp
from pyspark.sql import functions as F

from pm_analytics.lakeflow_config import load_config
from pm_canonical import load_model
from pm_canonical.graph import EDGE_COLS, NODE_COLS, edge_queries, load_ontology, node_queries, ontology_rows, semantic_elements

try:
    spark  # noqa: B018
except NameError:  # pragma: no cover
    from pyspark.sql import SparkSession

    spark = SparkSession.getActiveSession()

cfg = load_config(spark)
MODEL_DIR = cfg.model_path or None
MODEL = load_model(MODEL_DIR) if MODEL_DIR else load_model()
ONT = load_ontology(MODEL_DIR) if MODEL_DIR else load_ontology()
SILVER, GOLD = f"{cfg.catalog}.{cfg.silver}", f"{cfg.catalog}.{cfg.gold}"
KG = f"{cfg.catalog}.kg"
PROPS = {"quality": "kg", "delta.enableChangeDataFeed": "true"}

NODE_SCHEMA = "node_id STRING, node_type STRING, node_key STRING, label STRING, properties MAP<STRING,STRING>, layer STRING, source STRING, method STRING, confidence DOUBLE"
EDGE_SCHEMA = ("edge_id STRING, edge_type STRING, src_id STRING, src_type STRING, dst_id STRING, dst_type STRING, valid_from DATE, valid_to DATE, "
               "as_of_date DATE, amount_usd DOUBLE, share DOUBLE, properties MAP<STRING,STRING>, layer STRING, source STRING, method STRING, confidence DOUBLE")


@dp.materialized_view(name=f"{KG}.ontology_classes", comment="Ontology classes (node types) of the private markets knowledge graph, with FIBO alignment.", table_properties=PROPS)
def ontology_classes():
    return spark.createDataFrame(ontology_rows(ONT)[0], "class STRING, description STRING, layer STRING, fibo_ref STRING, fibo_match STRING")


@dp.materialized_view(name=f"{KG}.ontology_relations", comment="Ontology relations (edge types) with domain and range classes.", table_properties=PROPS)
def ontology_relations():
    return spark.createDataFrame(ontology_rows(ONT)[1], "relation STRING, domain STRING, range STRING, description STRING, measured STRING")


@dp.materialized_view(
    name=f"{KG}.nodes",
    comment="Knowledge graph nodes. node_id = '<Class>:<key>'. Business nodes from conformed silver; semantic nodes (entities, attributes, terms, vocabularies) from the model. Provenance: source, method, confidence.",
    table_properties=PROPS,
    cluster_by=["node_type"],
)
def nodes():
    parts = [spark.sql(q) for _, q in node_queries(ONT, SILVER, GOLD)]
    sem_nodes, _ = semantic_elements(MODEL)
    parts.append(spark.createDataFrame(sem_nodes, NODE_SCHEMA))
    df = reduce(lambda a, b: a.unionByName(b), [p.select(*NODE_COLS) for p in parts])
    # no current_timestamp(): it would force a full recompute on every refresh (incremental MV refresh rule);
    # refresh time is available from the pipeline event log / table history
    return df.dropDuplicates(["node_id"])


@dp.materialized_view(
    name=f"{KG}.edges",
    comment="Knowledge graph edges (property graph). Static edges carry valid_from/valid_to; measured edges carry as_of_date with amount_usd and share. Provenance: source, method, confidence.",
    table_properties=PROPS,
    cluster_by=["edge_type", "src_id"],
)
def edges():
    parts = [spark.sql(q) for _, q in edge_queries(ONT, SILVER, GOLD)]
    _, sem_edges = semantic_elements(MODEL)
    parts.append(spark.createDataFrame(sem_edges, EDGE_SCHEMA))
    df = reduce(lambda a, b: a.unionByName(b), [p.select(*EDGE_COLS) for p in parts])
    return df.dropDuplicates(["edge_id"])


@dp.materialized_view(name=f"{KG}.graph_quality", comment="Graph integrity per edge type: edges, dangling endpoints (no node), and domain/range violations. Must be 0 for a healthy graph.", table_properties=PROPS)
def graph_quality():
    e = spark.read.table(f"{KG}.edges")
    n = spark.read.table(f"{KG}.nodes").select("node_id", "node_type")
    rel = spark.read.table(f"{KG}.ontology_relations")
    j = (e.join(n.withColumnRenamed("node_id", "src_id").withColumnRenamed("node_type", "_src_node_type"), "src_id", "left")
          .join(n.withColumnRenamed("node_id", "dst_id").withColumnRenamed("node_type", "_dst_node_type"), "dst_id", "left")
          .join(rel.select(F.col("relation").alias("edge_type"), F.col("domain").alias("src_type"), F.col("range").alias("dst_type"), F.lit(True).alias("_typed_ok")),
                ["edge_type", "src_type", "dst_type"], "left"))
    return j.groupBy("edge_type").agg(
        F.count("*").alias("edges"),
        F.sum(F.when(F.col("_src_node_type").isNull(), 1).otherwise(0)).alias("dangling_src"),
        F.sum(F.when(F.col("_dst_node_type").isNull(), 1).otherwise(0)).alias("dangling_dst"),
        F.sum(F.when(F.col("_typed_ok").isNull(), 1).otherwise(0)).alias("domain_range_violations"),
        F.countDistinct("as_of_date").alias("as_of_dates"),
    )

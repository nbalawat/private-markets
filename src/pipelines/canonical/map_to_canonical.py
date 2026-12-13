"""CANONICAL — client bronze feeds mapped onto the Private Markets Canonical Data Model (PM-CDM).

This layer is the product's *contract boundary*:
* Below it (landing, bronze) everything is client-specific: file formats, column names, codes,
  date formats, units, sign conventions.
* From it upwards (conformed silver, gold, semantic, consumption, knowledge graph, apps) everything
  is the standard product and is identical for every client.

One streaming table per canonical entity (``<catalog>.canonical.<entity>``), generated from
model/canonical/*.yaml and the client's declarative mappings (clients/<client>/mappings/*.yaml):
* columns, types and order exactly as the model defines them;
* contract expectations generated from the model (primary keys, required columns, closed
  vocabularies, rules) - recorded as warnings here; silver decides drop / quarantine;
* lineage on every row: _source_feed, _source_file, _ingested_at, _source_record (original row as
  JSON), _mapping_version;
* optional entities the client does not deliver are published as typed empty tables, so the
  product's downstream code never has to special-case a client.
"""

from pyspark import pipelines as dp

from pm_analytics.lakeflow_config import load_config
from pm_canonical import expectations_for, load_client, load_model
from pm_canonical.mapping import empty_canonical, map_to_canonical, plan

try:
    spark  # noqa: B018
except NameError:  # pragma: no cover
    from pyspark.sql import SparkSession

    spark = SparkSession.getActiveSession()

cfg = load_config(spark)
MODEL = load_model(cfg.model_path) if cfg.model_path else load_model()
CLIENT = load_client(cfg.client_path)


def _props(entity) -> dict:
    return {
        "quality": "canonical",
        "pm_cdm.entity": entity.name,
        "pm_cdm.domain": entity.domain,
        "pm_cdm.version": MODEL.version,
        "pm_cdm.client": CLIENT.client_id,
        "delta.enableChangeDataFeed": "true",
    }


def _comment(entity, mapped: bool) -> str:
    src = f"mapped from bronze.{CLIENT.mappings[entity.name]['source']}" if mapped else "not delivered by this client (empty, typed)"
    return f"PM-CDM {MODEL.version} canonical entity '{entity.name}': {entity.description} Grain: {entity.grain}. Primary key: {', '.join(entity.primary_key)}. {src}."


def _make_mapped(entity, mapping):
    @dp.table(name=cfg.c(entity.name), comment=_comment(entity, True), table_properties=_props(entity))
    @dp.expect_all(expectations_for(entity, MODEL))
    def _canonical():
        return map_to_canonical(spark.readStream.table(cfg.b(mapping["source"])), entity, mapping, mapping_version=str(mapping.get("version", "1")))

    return _canonical


def _make_empty(entity):
    @dp.materialized_view(name=cfg.c(entity.name), comment=_comment(entity, False), table_properties=_props(entity))
    def _canonical_empty():
        return empty_canonical(spark, entity)

    return _canonical_empty


for _entity, _mapping in plan(MODEL, CLIENT):
    if _mapping is not None:
        _make_mapped(_entity, _mapping)
    elif _entity.status == "optional":
        _make_empty(_entity)
    else:
        raise ValueError(f"Client {CLIENT.client_id} has no mapping for core canonical entity '{_entity.name}'")

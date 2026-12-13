"""BRONZE — metadata-driven, incremental ingestion of every raw feed with Auto Loader.

Design principles
* One streaming table per source feed of the CLIENT, created from clients/<client>/client.yaml
  (onboarding a new client or feed = configuration, not code).
* Data is kept *as delivered*: every column lands as STRING (no type inference),
  nested JSON is kept as-is, unparseable fields go to ``_rescued_data``. Mapping to the
  canonical model happens in the canonical layer, so bronze is a faithful, replayable
  audit copy of what each source system sent.
* Lineage columns on every row: source system, source file path, file
  modification time, ingestion timestamp.
* Auto Loader tracks processed files (exactly-once) and evolves schemas by
  rescuing new columns, so quarterly drops are processed incrementally.
"""

from pyspark import pipelines as dp
from pyspark.sql import functions as F

from pm_analytics.lakeflow_config import load_config
from pm_canonical import load_client

try:
    spark  # noqa: B018  (injected by the pipeline runtime)
except NameError:  # pragma: no cover
    from pyspark.sql import SparkSession

    spark = SparkSession.getActiveSession()

cfg = load_config(spark)

# Feeds are client-specific and come from clients/<client>/client.yaml (pipeline setting pm.client_path).
CLIENT = load_client(cfg.client_path)
SOURCES = [(f.name, f.system, f.folder, f.format, f.description) for f in CLIENT.feeds]


def _make_bronze(name: str, system: str, folder: str, fmt: str, description: str):
    @dp.table(
        name=cfg.b(name),
        comment=f"BRONZE raw feed from {system}: {description}. All columns as delivered (strings).",
        table_properties={
            "quality": "bronze",
            "source_system": system,
            "delta.enableChangeDataFeed": "true",
            "pipelines.reset.allowed": "true",
        },
    )
    def _bronze():
        reader = (
            spark.readStream.format("cloudFiles")
            .option("cloudFiles.format", fmt)
            .option("cloudFiles.inferColumnTypes", "false")
            .option("cloudFiles.schemaEvolutionMode", "addNewColumns")
            .option("rescuedDataColumn", "_rescued_data")
        )
        if fmt == "csv":
            reader = reader.option("header", "true").option("multiLine", "false")
        df = reader.load(f"{cfg.landing_path}/{folder}")
        return df.select(
            "*",
            F.lit(system).alias("_source_system"),
            F.col("_metadata.file_path").alias("_source_file"),
            F.col("_metadata.file_modification_time").alias("_file_modified_at"),
            F.current_timestamp().alias("_ingested_at"),
        )

    return _bronze


for _n, _s, _f, _fmt, _d in SOURCES:
    _make_bronze(_n, _s, _f, _fmt, _d)

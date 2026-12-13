"""Naming & configuration shared by every Lakeflow (Spark Declarative Pipeline) source file.

Pipeline configuration keys (set in resources/pm_pipeline.yml):
    pm.catalog         Unity Catalog catalog                (e.g. private_markets_dev)
    pm.bronze_schema   schema for raw streaming tables      (bronze)       - client-specific
    pm.canonical_schema schema for canonical entities      (canonical)    - PM-CDM contract
    pm.silver_schema   schema for conformed tables          (silver)
    pm.gold_schema     schema for metric / mart tables      (gold)
    pm.landing_path    UC Volume path holding raw files     (/Volumes/<cat>/landing/raw)
    pm.client_path     folder with client.yaml + mappings/ (clients/<client>)
    pm.model_path      folder with the canonical model      (model/)
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PMConfig:
    catalog: str
    bronze: str
    silver: str
    gold: str
    landing_path: str
    canonical: str = "canonical"
    client_path: str = "halcyon_crest"
    model_path: str | None = None

    def c(self, entity: str) -> str:
        """Canonical entity table (PM-CDM)."""
        return f"{self.catalog}.{self.canonical}.{entity}"

    def b(self, name: str) -> str:
        return f"{self.catalog}.{self.bronze}.{name}"

    def s(self, name: str) -> str:
        return f"{self.catalog}.{self.silver}.{name}"

    def g(self, name: str) -> str:
        return f"{self.catalog}.{self.gold}.{name}"


def load_config(spark) -> PMConfig:
    c = spark.conf
    catalog = c.get("pm.catalog", "private_markets")
    return PMConfig(
        catalog=catalog,
        bronze=c.get("pm.bronze_schema", "bronze"),
        silver=c.get("pm.silver_schema", "silver"),
        gold=c.get("pm.gold_schema", "gold"),
        landing_path=c.get("pm.landing_path", f"/Volumes/{catalog}/landing/raw"),
        canonical=c.get("pm.canonical_schema", "canonical"),
        client_path=c.get("pm.client_path", "halcyon_crest"),
        model_path=c.get("pm.model_path", None),
    )


# ---------------------------------------------------------------------------
# Column expression helpers (ANSI-safe parsing used throughout silver)
# ---------------------------------------------------------------------------
def parse_date(col: str):
    """Accept ISO (yyyy-MM-dd), US (MM/dd/yyyy) and timestamp strings; never fail."""
    from pyspark.sql import functions as F

    s = f"CAST({col} AS STRING)"
    return F.coalesce(
        F.expr(f"CAST(try_to_timestamp(substr({s}, 1, 10), 'yyyy-MM-dd') AS DATE)"),
        F.expr(f"CAST(try_to_timestamp({s}, 'MM/dd/yyyy') AS DATE)"),
        F.expr(f"CAST(try_to_timestamp({s}, 'dd-MMM-yyyy') AS DATE)"),
    )


def parse_ts(col: str):
    from pyspark.sql import functions as F

    s = f"CAST({col} AS STRING)"
    return F.coalesce(F.expr(f"try_to_timestamp({s}, 'yyyy-MM-dd HH:mm:ss')"), F.expr(f"try_to_timestamp({s})"))


def dbl(col: str):
    from pyspark.sql import functions as F

    return F.expr(f"try_cast(regexp_replace(CAST({col} AS STRING), ',', '') AS DOUBLE)")


def dec(col: str, p: int = 22, s: int = 2):
    from pyspark.sql import functions as F

    return F.expr(f"try_cast(regexp_replace(CAST({col} AS STRING), ',', '') AS DECIMAL({p},{s}))")


def int_(col: str):
    from pyspark.sql import functions as F

    # via DOUBLE so "3.0" (pandas/Excel exports of nullable ints) parses as 3
    return F.expr(f"try_cast(try_cast(CAST({col} AS STRING) AS DOUBLE) AS INT)")


def bool_(col: str):
    from pyspark.sql import functions as F

    return F.expr(f"try_cast(lower(CAST({col} AS STRING)) AS BOOLEAN)")


# ---------------------------------------------------------------------------
# Row lineage carried from canonical into silver (see model/glossary.yaml)
# ---------------------------------------------------------------------------
LINEAGE_COLUMNS = ("_source_feed", "_source_file", "_mapping_version")
# every lineage / audit column a silver table may carry; gold drops them so mart schemas stay metric-only
SILVER_AUDIT_COLUMNS = LINEAGE_COLUMNS + ("_ingested_at", "source_record")

# Fund transaction subtypes that move capital between LPs (subsequent-close equalisation legs and LP-to-LP transfers of
# an interest). They are LP-level cash flows only: fund-level gold excludes them, LP-level gold keeps them.
LP_TO_LP_SUBTYPES = ("EQUALIZATION", "EQUALIZATION_RETURN", "EQUALIZATION_INTEREST", "TRANSFER_IN", "TRANSFER_OUT")


def lineage():
    """The canonical row-lineage columns, to append to a silver select over a canonical entity: which client
    feed, which landed file and which mapping version produced the row (kept for the surviving row through
    de-duplication, latest-wins and forward fills)."""
    from pyspark.sql import functions as F

    return [F.col(c) for c in LINEAGE_COLUMNS]

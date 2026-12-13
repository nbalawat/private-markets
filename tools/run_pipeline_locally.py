"""Run the whole Lakeflow medallion pipeline on a laptop (local Spark, no Databricks).

Why: fast feedback on pipeline logic. This harness emulates the subset of the
``pyspark.pipelines`` API the project uses:

* @dp.table / @dp.materialized_view / @dp.temporary_view          -> evaluated & saved
* dp.create_streaming_table + dp.create_auto_cdc_flow (SCD1/SCD2) -> emulated in batch
* @dp.expect / expect_or_drop / expect_or_fail / expect_all*      -> enforced + reported
* bronze Auto Loader                                                -> replaced by batch
  reads of the client's raw feeds (clients/<client>/client.yaml) with every column as STRING
  + lineage columns
* canonical layer (mapping engine + generated contracts), conformed silver, gold -> real modules

Tables are written as parquet in a local warehouse under ``spark_catalog.<schema>``.
Usage:
    JAVA_HOME=... python tools/run_pipeline_locally.py [--client halcyon_crest] [--raw data/raw]
                                                       [--stop-after bronze|canonical] [--warehouse DIR]
Requires: pyspark>=4.0, pandas, pyarrow, a JDK 17.
"""

from __future__ import annotations

import argparse
import builtins
import os
import sys
import time
import traceback
import types

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))

from pyspark.sql import DataFrame, SparkSession, Window  # noqa: E402
from pyspark.sql import functions as F  # noqa: E402

# --------------------------------------------------------------------------------------
# Fake pyspark.pipelines
# --------------------------------------------------------------------------------------
REGISTRY: list[dict] = []
EXPECT_REPORT: list[dict] = []
CDC_FLOWS: dict[str, dict] = {}
TEMP_VIEWS: dict[str, callable] = {}


def _expectations(fn):
    return getattr(fn, "_pm_expectations", [])


def _add_exp(kind, rules):
    def deco(fn):
        fn._pm_expectations = _expectations(fn) + [(kind, name, cond) for name, cond in rules.items()]
        return fn

    return deco


def _dataset_deco(kind):
    def outer(fn=None, *, name=None, **kw):
        def register(f):
            REGISTRY.append({"kind": kind, "name": name or f.__name__, "fn": f, "module": f.__module__})
            if kind == "temporary_view":
                TEMP_VIEWS[name or f.__name__] = f
            return f

        return register(fn) if fn is not None else register

    return outer


dp = types.ModuleType("pyspark.pipelines")
dp.table = _dataset_deco("table")
dp.materialized_view = _dataset_deco("materialized_view")
dp.temporary_view = _dataset_deco("temporary_view")
dp.expect = lambda name, cond: _add_exp("warn", {name: cond})
dp.expect_or_drop = lambda name, cond: _add_exp("drop", {name: cond})
dp.expect_or_fail = lambda name, cond: _add_exp("fail", {name: cond})
dp.expect_all = lambda rules: _add_exp("warn", rules)
dp.expect_all_or_drop = lambda rules: _add_exp("drop", rules)
dp.expect_all_or_fail = lambda rules: _add_exp("fail", rules)


def create_streaming_table(name, comment=None, table_properties=None, expect_all_or_drop=None, **kw):
    CDC_FLOWS.setdefault(name, {})["expect_drop"] = expect_all_or_drop or {}
    REGISTRY.append({"kind": "cdc_target", "name": name, "fn": None, "module": "cdc"})


def create_auto_cdc_flow(target, source, keys, sequence_by, stored_as_scd_type=1, **kw):
    CDC_FLOWS.setdefault(target, {}).update(source=source, keys=keys, sequence_by=sequence_by, scd=int(stored_as_scd_type))


dp.create_streaming_table = create_streaming_table
dp.create_auto_cdc_flow = create_auto_cdc_flow
sys.modules["pyspark.pipelines"] = dp
import pyspark  # noqa: E402

pyspark.pipelines = dp


# --------------------------------------------------------------------------------------
# Spark proxy: readStream.table -> read.table
# --------------------------------------------------------------------------------------
class _StreamReader:
    def __init__(self, spark):
        self._s = spark

    def table(self, name):
        return self._s.read.table(name)


class SparkProxy:
    def __init__(self, spark):
        self._spark = spark

    @property
    def readStream(self):  # noqa: N802
        return _StreamReader(self._spark)

    def __getattr__(self, item):
        return getattr(self._spark, item)


def apply_expectations(df: DataFrame, fn, name: str) -> DataFrame:
    for kind, rule, cond in _expectations(fn):
        ok = F.coalesce(F.expr(cond), F.lit(False))
        bad = df.where(~ok).count()
        EXPECT_REPORT.append({"dataset": name, "rule": rule, "action": kind, "failed_rows": bad})
        if kind == "drop":
            df = df.where(ok)
        elif kind == "fail" and bad:
            raise RuntimeError(f"expect_or_fail '{rule}' failed on {bad} rows of {name}")
    return df


def save(spark, df: DataFrame, name: str):
    df.write.mode("overwrite").format("parquet").saveAsTable(name)
    return spark.read.table(name).count()


def run(raw: str, only: str | None, client: str = "halcyon_crest", warehouse: str | None = None):
    os.environ.setdefault("PYSPARK_PYTHON", sys.executable)
    # Python workers need the metric engine (on Databricks: pipeline environment dependency)
    os.environ["PYTHONPATH"] = os.path.join(ROOT, "src") + os.pathsep + os.environ.get("PYTHONPATH", "")
    import shutil

    wh = warehouse or os.path.join(ROOT, ".local_warehouse")
    shutil.rmtree(wh, ignore_errors=True)  # in-memory catalog: rebuild from scratch every run
    spark = (
        SparkSession.builder.master("local[4]")
        .appName("pm-local-pipeline")
        .config("spark.sql.warehouse.dir", wh)
        .config("spark.sql.shuffle.partitions", "8")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.execution.arrow.pyspark.enabled", "true")
        .config("spark.driver.memory", "4g")
        .config("pm.catalog", "spark_catalog")
        .config("pm.landing_path", raw)
        .config("pm.client_path", client)
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("ERROR")
    for s in ("bronze", "canonical", "silver", "gold", "kg"):
        spark.sql(f"CREATE DATABASE IF NOT EXISTS {s}")
    builtins.spark = SparkProxy(spark)

    # ---- bronze: the client's feeds, exactly as the real bronze module reads them
    from pm_canonical import load_client

    sources = [(f.name, f.system, f.folder, f.format, f.description) for f in load_client(client).feeds]
    if True:
        for name, system, folder, fmt, _ in sources:
            path = os.path.join(raw, folder)
            if fmt == "csv":
                df = spark.read.option("header", "true").option("inferSchema", "false").csv(path)
            else:
                df = spark.read.option("primitivesAsString", "true").json(path)
                # Auto Loader with inferColumnTypes=false keeps nested JSON as strings
                for f in df.schema.fields:
                    if f.dataType.typeName() in ("struct", "array", "map"):
                        df = df.withColumn(f.name, F.to_json(F.col(f.name)))
            df = df.select("*", F.lit(system).alias("_source_system"), F.col("_metadata.file_path").alias("_source_file"),
                           F.col("_metadata.file_modification_time").alias("_file_modified_at"), F.current_timestamp().alias("_ingested_at"),
                           F.lit(None).cast("string").alias("_rescued_data"))
            n = save(spark, df, f"spark_catalog.bronze.{name}")
            print(f"  bronze.{name:32s} {n:>9,d} rows")

    # ---- silver + gold modules
    order = [
        "canonical/map_to_canonical.py",
        "silver/market_reference.py", "silver/fund_admin.py", "silver/portfolio_monitoring.py", "silver/loan_servicing.py",
        "gold/fund_performance.py", "gold/private_equity.py", "gold/private_credit.py", "gold/investors.py",
        "kg/build_graph.py",
    ]
    if only == "bronze":
        return
    if only == "canonical":
        order = order[:1]
    for rel in order:
        code = open(os.path.join(ROOT, "src/pipelines", rel)).read()
        ns = {"__name__": rel, "spark": builtins.spark}
        exec(compile(code, rel, "exec"), ns)

    pending = [r for r in REGISTRY if r["kind"] in ("table", "materialized_view", "cdc_target")]
    results, failures = [], {}
    for attempt in range(8):
        nxt = []
        for r in pending:
            t0 = time.time()
            try:
                if r["kind"] == "cdc_target":
                    flow = CDC_FLOWS[r["name"]]
                    vf = TEMP_VIEWS[flow["source"]]
                    df = apply_expectations(vf(), vf, flow["source"])
                    seq = flow["sequence_by"]
                    df = df.withColumn("__seq", seq)
                    w = Window.partitionBy(*flow["keys"]).orderBy(F.col("__seq"))
                    if flow["scd"] == 1:
                        df = df.withColumn("__rn", F.row_number().over(Window.partitionBy(*flow["keys"]).orderBy(F.col("__seq").desc()))).where("__rn = 1").drop("__rn", "__seq")
                    else:
                        df = df.withColumn("__START_AT", F.col("__seq")).withColumn("__END_AT", F.lead("__seq").over(w)).drop("__seq")
                    for rule, cond in flow.get("expect_drop", {}).items():
                        df = df.where(F.coalesce(F.expr(cond), F.lit(False)))
                else:
                    df = apply_expectations(r["fn"](), r["fn"], r["name"])
                n = save(spark, df, r["name"])
                results.append((r["name"], n, time.time() - t0))
                print(f"  {r['name']:62s} {n:>9,d} rows  {time.time() - t0:6.1f}s")
            except Exception as e:  # noqa: BLE001
                msg = str(e)
                if "TABLE_OR_VIEW_NOT_FOUND" in msg or "cannot be found" in msg:
                    nxt.append(r)
                    failures[r["name"]] = msg.splitlines()[0]
                else:
                    print(f"  !! {r['name']} FAILED: {msg.splitlines()[0][:400]}")
                    traceback.print_exc(limit=3)
                    failures[r["name"]] = msg
        pending = nxt
        if not pending:
            break
    print("\nExpectation results (rows failing each rule):")
    for e in EXPECT_REPORT:
        if e["failed_rows"]:
            print(f"  {e['dataset']:60s} {e['rule']:32s} {e['action']:5s} {e['failed_rows']:>6d}")
    hard = [k for k in failures if k not in [x[0] for x in results]]
    if hard:
        print("\nFAILED datasets:")
        for k in hard:
            print(f"  {k}: {failures[k][:300]}")
        sys.exit(1)
    print(f"\nOK: {len(results)} datasets built.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=os.path.join(ROOT, "data/raw"))
    ap.add_argument("--client", default="halcyon_crest", help="client id under clients/ or a path to a client folder")
    ap.add_argument("--stop-after", dest="only", choices=["bronze", "canonical"], default=None)
    ap.add_argument("--warehouse", default=None, help="local warehouse folder (default .local_warehouse)")
    a = ap.parse_args()
    run(os.path.abspath(a.raw), a.only, a.client, os.path.abspath(a.warehouse) if a.warehouse else None)

"""Declarative mapping engine: client bronze feed -> canonical entity.

Mapping spec (clients/<client>/mappings/*.yaml):

    mappings:
      - entity: fund_transaction          # canonical entity
        source: fund_cash_flows            # bronze feed of this client
        mode: identity                     # identity: unlisted canonical columns map from same-named source columns
        filter: "TxnStatus <> 'VOID'"      # optional SQL predicate on the source
        columns:
          transaction_date: {from: TradeDate, date_formats: [dd/MM/yyyy]}
          direction: {expr: "CASE WHEN NetAmount < 0 THEN 'CALL' ELSE 'DISTRIBUTION' END"}
          amount: {expr: "abs(NetAmount)"}
          transaction_type: {from: Category, value_map: {CC: CAPITAL_CALL, MF: MANAGEMENT_FEE}, unmapped: keep}
          gross_asset_value: {from: GAV_000s, scale: 1000}
          recallable: {from: RecallableFlag, value_map: {Y: true, N: false}}

Column rule keys: from | expr | const, plus optional value_map (+ unmapped: keep|null), date_formats,
scale, trim (default true), upper. The engine casts every column to its canonical type with ANSI-safe
try_ functions (a value that cannot be parsed becomes NULL and is caught by the contract expectations),
and keeps lineage: _source_feed, _source_file, _ingested_at, _source_record (original row as JSON),
_mapping_version.
"""

from __future__ import annotations

from pyspark.sql import Column as SparkColumn
from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from .client import ClientConfig
from .model import CanonicalModel, Entity

DEFAULT_DATE_FORMATS = ["yyyy-MM-dd", "MM/dd/yyyy", "dd-MMM-yyyy"]
LINEAGE = ["_source_file", "_ingested_at"]


def _q(name: str) -> str:
    return f"`{name}`"


def _lit_sql(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)):
        return repr(v)
    return "'" + str(v).replace("'", "''") + "'"


def _source_expr(rule: dict, col_name: str) -> str:
    if "expr" in rule:
        return f"({rule['expr']})"
    if "const" in rule:
        return _lit_sql(rule["const"])
    return _q(rule.get("from", col_name))


def _typed(sql: str, ctype: str, rule: dict) -> str:
    s = f"CAST({sql} AS STRING)"
    if rule.get("trim", True):
        s = f"trim({s})"
    s = f"nullif({s}, '')"
    if rule.get("upper"):
        s = f"upper({s})"
    if "value_map" in rule:
        cases = " ".join(f"WHEN {_lit_sql(str(k))} THEN {_lit_sql(v)}" for k, v in rule["value_map"].items())
        fallback = "NULL" if rule.get("unmapped", "keep") == "null" else s
        s = f"CAST((CASE {s} {cases} ELSE {fallback} END) AS STRING)"
    if ctype == "string":
        return s
    if ctype == "date":
        fmts = rule.get("date_formats", DEFAULT_DATE_FORMATS)
        parts = [f"CAST(try_to_timestamp(substr({s}, 1, 10), '{f}') AS DATE)" if f == "yyyy-MM-dd" else f"CAST(try_to_timestamp({s}, '{f}') AS DATE)" for f in fmts]
        return f"coalesce({', '.join(parts)})"
    if ctype == "timestamp":
        return f"coalesce(try_to_timestamp({s}, 'yyyy-MM-dd HH:mm:ss'), try_to_timestamp({s}))"
    if ctype in ("double", "integer"):
        num = f"try_cast(regexp_replace({s}, ',', '') AS DOUBLE)"
        if "scale" in rule:
            num = f"({num} * {float(rule['scale'])})"
        return num if ctype == "double" else f"try_cast({num} AS INT)"
    if ctype == "boolean":
        return f"try_cast(lower({s}) AS BOOLEAN)"
    raise ValueError(ctype)


def column_expressions(entity: Entity, mapping: dict, source_columns: list[str]) -> list[SparkColumn]:
    rules = mapping.get("columns", {}) or {}
    unknown = set(rules) - set(entity.column_names)
    if unknown:
        raise ValueError(f"mapping for {entity.name} targets unknown canonical columns {sorted(unknown)}")
    identity = mapping.get("mode", "identity") == "identity"
    exprs = []
    for c in entity.columns:
        if c.name in rules:
            rule = rules[c.name] or {}
            sql = _typed(_source_expr(rule, c.name), c.type, rule)
        elif identity and c.name in source_columns:
            sql = _typed(_q(c.name), c.type, {})
        else:
            sql = f"CAST(NULL AS {_spark_type(c.type)})"
        exprs.append(F.expr(sql).alias(c.name))
    return exprs


def _spark_type(t: str) -> str:
    return {"string": "STRING", "double": "DOUBLE", "integer": "INT", "boolean": "BOOLEAN", "date": "DATE", "timestamp": "TIMESTAMP"}[t]


def map_to_canonical(df: DataFrame, entity: Entity, mapping: dict, mapping_version: str = "1") -> DataFrame:
    """Transform one client bronze DataFrame into the canonical shape of ``entity`` (row-wise, streaming-safe)."""
    if mapping.get("filter"):
        df = df.where(mapping["filter"])
    src_cols = [c for c in df.columns if not c.startswith("_")]
    lineage = [F.col(c) for c in LINEAGE if c in df.columns]
    record = F.to_json(F.struct(*[F.col(_q(c)) for c in src_cols])).alias("_source_record")
    return df.select(
        *column_expressions(entity, mapping, df.columns),
        F.lit(mapping["source"]).alias("_source_feed"),
        *lineage,
        record,
        F.lit(mapping_version).alias("_mapping_version"),
    )


def empty_canonical(spark, entity: Entity) -> DataFrame:
    """Typed empty frame for an optional entity the client does not (yet) deliver."""
    return spark.createDataFrame([], entity.ddl())


def plan(model: CanonicalModel, client: ClientConfig) -> list[tuple[Entity, dict | None]]:
    """Every canonical entity with the client's mapping (or None when not delivered)."""
    return [(e, client.mappings.get(e.name)) for e in model.entities.values()]

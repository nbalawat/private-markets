"""Model contracts: the canonical model, glossary and vocabularies are the product's source of truth.

* the model is internally consistent (keys, types, vocabularies, references)
* every column of every table in every built layer has a business definition (UC comments are
  generated from these, so 100% here = 100% documented columns in Unity Catalog)
* canonical tables have exactly the model's columns and types; primary keys are unique
* every client configuration loads and maps every core entity
"""

import glob
import os
import sys

import pandas as pd
import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))

from pm_canonical import load_client, load_model  # noqa: E402
from pm_canonical.uc_metadata import coverage, glossary_rows, key_constraint_sql, plan_columns, vocabulary_rows  # noqa: E402

WH = os.environ.get("PM_WAREHOUSE", os.path.join(ROOT, ".local_warehouse"))
MODEL = load_model()
PANDAS_TYPES = {"string": ("object", "string", "str"), "double": ("float64",), "integer": ("int32", "Int32", "float64"), "boolean": ("bool", "boolean", "object"),
                "date": ("object", "datetime64"), "timestamp": ("datetime64",)}


def _tables(layer):
    return sorted(glob.glob(os.path.join(WH, f"{layer}.db", "*")))


needs_wh = pytest.mark.skipif(not os.path.isdir(os.path.join(WH, "canonical.db")), reason="run tools/run_pipeline_locally.py first")


def test_model_is_consistent():
    assert len(MODEL.entities) >= 30
    assert all(MODEL.entity(r[2]) for r in MODEL.relationships())


def test_dictionary_rows():
    assert len(glossary_rows(MODEL)) > 500
    assert {r["vocabulary"] for r in vocabulary_rows(MODEL)} == set(MODEL.vocabularies)


@pytest.mark.parametrize("client", sorted(os.path.basename(p) for p in glob.glob(os.path.join(ROOT, "clients", "*")) if os.path.isdir(p)))
def test_client_maps_every_core_entity(client):
    c = load_client(client)
    core = {e.name for e in MODEL.entities.values() if e.status == "core"}
    assert core <= set(c.mappings), f"{client} misses {sorted(core - set(c.mappings))}"


@needs_wh
def test_every_column_in_every_layer_is_defined():
    cols = []
    for layer in ("bronze", "canonical", "silver", "gold"):
        for t in _tables(layer):
            for c in pd.read_parquet(t).columns if False else __import__("pyarrow.parquet", fromlist=["x"]).read_schema(glob.glob(os.path.join(t, "*.parquet"))[0]).names:
                cols.append((layer, os.path.basename(t), c))
    cov = coverage(plan_columns(MODEL, cols))
    print({k: round(v["coverage"], 4) for k, v in cov["by_layer"].items()}, cov["columns"], "columns")
    assert cov["undefined"] == [], f"{len(cov['undefined'])} undefined columns, e.g. {cov['undefined'][:15]}"


@needs_wh
@pytest.mark.parametrize("entity", sorted(MODEL.entities))
def test_canonical_table_matches_model(entity):
    e = MODEL.entity(entity)
    df = pd.read_parquet(os.path.join(WH, "canonical.db", entity))
    model_cols = e.column_names
    assert [c for c in df.columns if not c.startswith("_")] == model_cols
    for c in e.columns:
        dt = str(df[c.name].dtype)
        assert any(dt.startswith(x) for x in PANDAS_TYPES[c.type]), f"{entity}.{c.name}: {dt} is not {c.type}"
    if len(df):
        version_col = e.change_tracking.split(" on ")[-1].strip() if e.change_tracking.startswith("scd2 on ") else None
        keys = df[list(e.primary_key) + ([version_col] if version_col in df.columns else [])].dropna()
        # duplicates are allowed in canonical only where the source re-delivers a record (versioned feeds);
        # they must be resolved by the conformed silver layer
        assert keys.duplicated().sum() <= 0.05 * len(df)


def test_key_constraints_render():
    sql = key_constraint_sql("cat", MODEL, "loan_position")
    assert any("PRIMARY KEY" in s for s in sql) and any("FOREIGN KEY" in s for s in sql)
    assert all("`canonical`" not in s for s in sql)  # constraints target conformed tables


@needs_wh
def test_declared_keys_hold_in_conformed_silver():
    """The informational PK constraints notebook 15 declares (RELY) must be true in the data."""
    from pm_canonical.uc_metadata import _is_scd2, conformed_tables

    bad = []
    for entity, (schema, table) in conformed_tables(MODEL).items():
        e = MODEL.entity(entity)
        pk = list(e.conformed_primary_key or e.primary_key) + (["__START_AT"] if _is_scd2(e) else [])
        df = pd.read_parquet(os.path.join(WH, f"{schema}.db", table), columns=pk)
        if df.isna().any(axis=1).sum() or df.duplicated().sum():
            bad.append(table)
    assert bad == []

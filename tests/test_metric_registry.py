"""Metric registry (model/metrics.yaml) is complete, defined, standards-referenced and verified.

The registry is the product's catalogue of calculations. These tests make it a contract: a new gold metric
cannot ship unregistered or undefined, and a headline metric cannot ship without an automated verification
test that names it. Regenerate with tools/build_metric_registry.py.
"""

import glob
import os

import pytest
import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
WH = os.environ.get("PM_WAREHOUSE", os.path.join(ROOT, ".local_warehouse"))
REG = yaml.safe_load(open(os.path.join(ROOT, "model", "metrics.yaml")))
M = {m["metric"]: m for m in REG["metrics"]}
NUMERIC = ("DOUBLE", "FLOAT", "DECIMAL", "BIGINT", "INTEGER", "BOOLEAN", "SMALLINT", "TINYINT")


def test_every_metric_is_defined():
    missing = [k for k, m in M.items() if not m.get("definition") or not m.get("unit")]
    assert not missing, f"metrics without definition/unit in model/glossary.yaml: {missing}"


def test_headline_metrics_have_formula():
    missing = [k for k, m in M.items() if m["tier"] == "headline" and m["kind"] != "input" and not m.get("formula")]
    assert not missing, f"headline metrics without a formula in model/glossary.yaml: {missing}"


def test_headline_metrics_have_standard():
    missing = [k for k, m in M.items() if m["tier"] == "headline" and not m.get("standard")]
    assert not missing, f"headline metrics without an industry standard reference: {missing}"


def test_headline_metrics_are_verified():
    missing = sorted(k for k, m in M.items() if m["tier"] == "headline" and not m.get("verified_by"))
    assert not missing, f"headline metrics with no verification test naming them: {missing}"


@pytest.mark.skipif(not os.path.isdir(os.path.join(WH, "gold.db")), reason="no local warehouse")
def test_every_gold_metric_is_registered():
    import duckdb

    con, unregistered = duckdb.connect(), []
    for d in sorted(glob.glob(os.path.join(WH, "gold.db", "*"))):
        for c, t, *_ in con.sql(f"DESCRIBE SELECT * FROM read_parquet('{d}/**/*.parquet')").fetchall():
            if t.split("(")[0] in NUMERIC and not c.endswith("_id") and not c.startswith("_") and c not in M:
                if c not in {"vintage_year", "origination_vintage", "from_year", "model_version", "horizon_q", "fund_size"}:
                    unregistered.append(f"{os.path.basename(d)}.{c}")
    assert not unregistered, f"gold metrics missing from model/metrics.yaml (run tools/build_metric_registry.py): {unregistered}"


def test_every_metric_is_verified():
    """The product bar: every metric in gold - analytic, aggregate, flag and carried input - is checked against an
    independently known value by at least one verification test or golden-dataset expectation."""
    missing = sorted(f"{m['kind']}:{k}" for k, m in M.items() if not m.get("verified_by"))
    assert not missing, f"{len(missing)} of {len(M)} metrics with no verification: {missing}"

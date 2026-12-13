"""Knowledge graph: ontology validity, graph integrity, and every traversal function executed on the
local graph (same SQL that notebooks/16_knowledge_graph.py deploys as UC table functions), with
answers reconciled to gold where a gold equivalent exists."""

import glob
import os
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from pm_canonical.graph import load_ontology  # noqa: E402
from pm_canonical.graph_queries import FUNCTIONS, function, secured_view_sql  # noqa: E402

WH = os.environ.get("PM_WAREHOUSE", os.path.join(ROOT, ".local_warehouse"))
duckdb = pytest.importorskip("duckdb")
needs_wh = pytest.mark.skipif(not os.path.isdir(os.path.join(WH, "kg.db", "edges")), reason="run tools/run_pipeline_locally.py first")


def test_ontology_valid():
    ont = load_ontology()
    assert {"Investor", "Fund", "Borrower", "Loan", "Sponsor"} <= set(ont["classes"])
    for r, spec in ont["relations"].items():
        assert spec.get("description"), r


def test_functions_have_questions_and_render():
    for f in FUNCTIONS:
        assert f.competency_questions, f.name
        sql = f.create_sql("cat.kg")
        assert "cat.kg.edges_secured" in sql or "cat.kg.nodes_secured" in sql, f.name
        assert "cat.kg.edges " not in sql and "cat.kg.edges\n" not in sql, f"{f.name} reads unsecured edges"
    assert all("investor_row_visible" in s for s in secured_view_sql("cat.kg", "cat.governance"))


@pytest.fixture(scope="module")
def con():
    c = duckdb.connect()
    c.sql("CREATE SCHEMA kg; CREATE SCHEMA gold; CREATE SCHEMA silver")
    for layer in ("kg", "gold", "silver"):
        for t in glob.glob(os.path.join(WH, f"{layer}.db", "*")):
            c.sql(f"CREATE VIEW {layer}.{os.path.basename(t)} AS SELECT * FROM read_parquet('{t}/*.parquet')")
    # Spark SQL -> DuckDB shims for the few functions that differ
    c.sql("CREATE MACRO substring_index(s, d, n) AS CASE WHEN n < 0 THEN split_part(s, d, len(string_split(s, d))) ELSE split_part(s, d, 1) END")
    c.sql("CREATE MACRO collect_set(x) AS list_distinct(list(x))")
    c.sql("CREATE MACRO sort_array(x) AS list_sort(x)")
    c.sql("CREATE MACRO array_union(a, b) AS list_distinct(list_concat(a, b))")
    return c


def scalar(con, sql):
    return con.sql(sql).fetchall()[0][0]


def run(con, name, **kw):
    return con.sql(function(name).bind("kg", **kw)).df()


@needs_wh
def test_graph_integrity(con):
    q = scalar(con, "SELECT sum(dangling_src + dangling_dst + domain_range_violations) AS bad FROM kg.graph_quality")
    assert q == 0


@needs_wh
def test_neighbors(con):
    df = run(con, "neighbors", node_id="Fund:F001", as_of="2024-12-31")
    assert {"MANAGED_BY", "COMMITTED_TO", "BENCHMARKED_AGAINST"} <= set(df.edge_type)


@needs_wh
def test_lp_look_through_reconciles_to_gold(con):
    as_of = scalar(con, "SELECT max(as_of_date) FROM kg.edges WHERE edge_type='HAS_STAKE_IN'")
    df = run(con, "lp_look_through", investor_id="LP001", as_of=str(as_of))
    assert len(df) > 0 and (df.look_through_usd >= 0).all()
    gold = con.sql(f"""SELECT sum(look_through_value_usd) FROM gold.lp_look_through_exposure
                       WHERE investor_id='LP001' AND dimension='SECTOR' AND as_of_date = DATE '{as_of}'""").fetchall()[0][0]
    assert gold, "gold look-through missing"
    # the graph path (investor stake x asset value) must equal gold's look-through exposure exactly
    assert abs(df.look_through_usd.sum() / gold - 1) < 1e-6, (df.look_through_usd.sum(), gold)


@needs_wh
def test_sponsor_and_overlap(con):
    as_of = scalar(con, "SELECT max(as_of_date) FROM kg.edges WHERE edge_type='LENDS_TO'")
    sp = run(con, "sponsor_exposure", as_of=str(as_of))
    assert len(sp) > 0 and sp.exposure_usd.sum() > 0
    ov = run(con, "obligor_overlap", as_of=str(as_of))
    assert set(ov.overlap_type) <= {"MULTI_FUND_OBLIGOR", "EQUITY_AND_DEBT"}


@needs_wh
def test_sector_exposure_by_lp(con):
    as_of = scalar(con, "SELECT max(as_of_date) FROM kg.edges WHERE edge_type='HAS_STAKE_IN'")
    sector = scalar(con, "SELECT dst_id FROM kg.edges WHERE edge_type='IN_SECTOR' LIMIT 1").split(":", 1)[1]
    df = run(con, "sector_exposure_by_lp", sector=sector, as_of=str(as_of))
    assert len(df) > 0 and ((df.equity_usd + df.credit_usd - df.total_usd).abs() < 1e-3).all()


@needs_wh
def test_explain_column(con):
    df = run(con, "explain_column", column_name="seniority")
    assert len(df) >= 1 and df.vocabulary.notna().any() and df.definition.notna().all()

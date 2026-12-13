"""Executes every query in src/sql/analyst_questions.sql against the locally built lakehouse.

Prerequisite: `python tools/run_pipeline_locally.py` (creates .local_warehouse). Skipped when
pyspark or the local warehouse is not available.
"""

import os
import re

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
WH = os.environ.get("PM_WAREHOUSE", os.path.join(ROOT, ".local_warehouse"))
pyspark = pytest.importorskip("pyspark")
if not os.path.isdir(os.path.join(WH, "gold.db")):
    pytest.skip("run tools/run_pipeline_locally.py first", allow_module_level=True)

# consumption view -> (schema, table) as created by notebooks/10_governance_and_consumption.py
VIEWS = {
    "fund_performance": "gold.fund_performance_quarterly",
    "fund_gross_to_net": "gold.fund_gross_to_net",
    "fund_peer_ranking": "gold.fund_peer_ranking",
    "fund_nav_bridge": "gold.fund_nav_bridge_quarterly",
    "fund_jcurve": "gold.fund_cash_flow_jcurve",
    "firm_aum": "gold.firm_aum_quarterly",
    "deal_performance": "gold.investment_performance_current",
    "portfolio_company_kpis": "gold.portfolio_company_kpis_quarterly",
    "fund_portfolio_risk": "gold.fund_portfolio_risk",
    "fund_exposure": "gold.fund_exposure_quarterly",
    "loan_metrics": "gold.loan_metrics_quarterly",
    "credit_portfolio": "gold.credit_portfolio_quarterly",
    "credit_default_events": "gold.credit_default_events",
    "credit_vintage_loss_curve": "gold.credit_vintage_loss_curve",
    "credit_rating_migration": "gold.credit_rating_migration",
    "covenant_monitoring": "gold.covenant_monitoring",
    "credit_return_attribution": "gold.credit_return_attribution_quarterly",
    "nav_restatements": "gold.nav_restatement_analysis",
    "lp_fund_performance": "gold.lp_fund_performance_quarterly",
    "lp_portfolio_performance": "gold.lp_portfolio_performance_quarterly",
    "lp_look_through_exposure": "gold.lp_look_through_exposure",
    "lp_liquidity": "gold.lp_liquidity_quarterly",
}


def _queries():
    text = open(os.path.join(ROOT, "src/sql/analyst_questions.sql")).read()
    blocks = re.split(r"^-- (Q\d+) \| ", text, flags=re.M)[1:]
    return [(blocks[i], blocks[i + 1].split("\n", 1)[0], blocks[i + 1].split("\n", 1)[1].strip().rstrip(";")) for i in range(0, len(blocks), 2)]


@pytest.fixture(scope="module")
def spark():
    from pyspark.sql import SparkSession

    s = SparkSession.builder.master("local[2]").config("spark.sql.shuffle.partitions", "4").getOrCreate()
    s.sql("CREATE DATABASE IF NOT EXISTS consumption")
    for view, table in VIEWS.items():
        schema, name = table.split(".")
        s.read.parquet(os.path.join(WH, f"{schema}.db", name)).createOrReplaceTempView(f"__{view}")
    yield s


@pytest.mark.parametrize("qid,title,sql", _queries(), ids=lambda x: x if isinstance(x, str) and x.startswith("Q") else None)
def test_question_runs(spark, qid, title, sql):
    for view in VIEWS:
        sql = sql.replace(f"${{catalog}}.consumption.{view}", f"__{view}")
    rows = spark.sql(sql).collect()
    assert len(rows) > 0, f"{qid} ({title}) returned no rows"


def _dashboard_datasets():
    import json

    d = json.load(open(os.path.join(ROOT, "src/dashboards/private_markets_performance.lvdash.json")))
    return [(ds["name"], "".join(ds["queryLines"])) for ds in d["datasets"]]


@pytest.mark.parametrize("name,sql", _dashboard_datasets(), ids=lambda x: x if isinstance(x, str) and " " not in x else None)
def test_dashboard_dataset_runs(spark, name, sql):
    for view in sorted(VIEWS, key=len, reverse=True):
        sql = re.sub(rf"\bconsumption\.{view}\b", f"__{view}", sql)
    assert spark.sql(sql).limit(5).count() > 0, f"dashboard dataset {name} returned no rows"

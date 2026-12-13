"""Every metric shows up with a real, calculated value on the realistic dataset.

The apps never show mock-ups: every number on screen comes from gold. So the synthetic dataset must be rich
enough that every registered metric is populated, varies across entities, and forms a complete time series.
Each exception needs a business reason here; an unexplained empty, constant or gapped metric fails the build
(a data-generator gap or a pipeline bug).
"""

import glob
import os

import pytest
import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
WH = os.environ.get("PM_WAREHOUSE", os.path.join(ROOT, ".local_warehouse"))
GOLD = os.path.join(WH, "gold.db")
REG = {m["metric"]: m for m in yaml.safe_load(open(os.path.join(ROOT, "model", "metrics.yaml")))["metrics"]}

pytestmark = pytest.mark.skipif(not os.path.isdir(GOLD), reason="no local warehouse")

# Legitimately sparse: populated only when the business event exists. (metric -> reason)
SPARSE_BY_DESIGN = {
    "years_to_breakeven": "only once cumulative distributions exceed contributions",
    "realized_irr": "only for investments / funds with realised proceeds",
    "pme_plus_lambda": "PME+ scaling factor is undefined until there are distributions",
    "pme_plus_irr": "PME+ is NULL (pme_plus_reliable = false) without distributions and when lambda is outside [0, 10]; most deals have no realisation yet",
    "fixed_coupon": "only fixed-rate loans",
    "restated_nav": "only NAV periods that were restated",
    "restatement_pct": "only NAV periods that were restated",
}
# Legitimately constant across the dataset. (table.metric -> reason)
CONSTANT_BY_DESIGN = {
    "fund_cash_flow_forecast.model_version": "one champion model version per run",
    "loan_pd_predictions.model_version": "one champion model version per run",
    "fund_gross_performance_quarterly.gross_irr_has_multiple_roots": "warning flag for streams with several IRRs; every stream in this dataset has a unique IRR in [-99%, 1e6%)",
    "fund_gross_to_net.gross_irr_has_multiple_roots": "warning flag for streams with several IRRs; every stream in this dataset has a unique IRR in [-99%, 1e6%)",
    "fund_performance_quarterly.irr_has_multiple_roots": "warning flag for streams with several IRRs; every stream in this dataset has a unique IRR in [-99%, 1e6%)",
    "investment_performance_current.gross_irr_has_multiple_roots": "warning flag for streams with several IRRs; every stream in this dataset has a unique IRR in [-99%, 1e6%)",
    "investment_performance_quarterly.gross_irr_has_multiple_roots": "warning flag for streams with several IRRs; every stream in this dataset has a unique IRR in [-99%, 1e6%)",
    "lp_fund_performance_quarterly.irr_has_multiple_roots": "warning flag for streams with several IRRs; every stream in this dataset has a unique IRR in [-99%, 1e6%)",
    "lp_portfolio_performance_quarterly.irr_has_multiple_roots": "warning flag for streams with several IRRs; every stream in this dataset has a unique IRR in [-99%, 1e6%)",
    "loan_performance_quarterly.loan_irr_has_multiple_roots": "warning flag for streams with several IRRs; every stream in this dataset has a unique IRR in [-99%, 1e6%)",
}
MIN_POPULATED = 0.20  # share of rows; below this a metric must be justified above


def _tables():
    return sorted(glob.glob(os.path.join(GOLD, "*")))


@pytest.fixture(scope="module")
def con():
    import duckdb

    return duckdb.connect()


def _src(d):
    return f"read_parquet('{d}/**/*.parquet')"


def _stats(con):
    out = []
    for d in _tables():
        t = os.path.basename(d)
        n = con.sql(f"SELECT count(*) FROM {_src(d)}").fetchall()[0][0]
        for c, typ, *_ in con.sql(f"DESCRIBE SELECT * FROM {_src(d)}").fetchall():
            if c not in REG:
                continue
            e = f'CAST("{c}" AS DOUBLE)'
            nn, dist = con.sql(f"SELECT count({e}), count(DISTINCT {e}) FROM {_src(d)}").fetchall()[0]
            out.append((t, c, n, nn, dist))
    return out


@pytest.fixture(scope="module")
def stats(con):
    return _stats(con)


def test_every_gold_table_has_rows(con):
    empty = [os.path.basename(d) for d in _tables() if con.sql(f"SELECT count(*) FROM {_src(d)}").fetchall()[0][0] == 0]
    assert not empty, f"empty gold tables: {empty}"


def test_every_metric_is_populated(stats):
    empty = [f"{t}.{c}" for t, c, n, nn, _ in stats if n and nn == 0]
    assert not empty, f"metrics that never have a value (dataset gap or pipeline bug): {empty}"


def test_sparse_metrics_are_justified(stats):
    sparse = [f"{t}.{c} ({nn}/{n})" for t, c, n, nn, _ in stats if n and 0 < nn / n < MIN_POPULATED and c not in SPARSE_BY_DESIGN]
    assert not sparse, f"metrics populated on < {MIN_POPULATED:.0%} of rows without a business reason: {sparse}"


def test_metrics_vary_across_entities(stats):
    flat = [f"{t}.{c}" for t, c, n, nn, dist in stats if nn > 1 and dist <= 1 and f"{t}.{c}" not in CONSTANT_BY_DESIGN]
    assert not flat, f"metrics with a single value across the whole dataset (unrealistic data): {flat}"


SERIES = [  # (table, entity key, date column)
    ("fund_performance_quarterly", "fund_id, currency_basis, benchmark_code", "as_of_date"),
    ("lp_fund_performance_quarterly", "investor_id, fund_id, currency_basis, benchmark_code", "as_of_date"),
    ("lp_portfolio_performance_quarterly", "investor_id, currency_basis, benchmark_code", "as_of_date"),
    ("investment_performance_quarterly", "investment_id, currency_basis, benchmark_code", "as_of_date"),
    ("fund_nav_bridge_quarterly", "fund_id", "as_of_date"),
    ("credit_portfolio_quarterly", "fund_id", "as_of_date"),
    ("loan_metrics_quarterly", "loan_id", "as_of_date"),
    ("portfolio_company_kpis_quarterly", "company_id, fund_id", "period_end_date"),
    ("lp_liquidity_quarterly", "investor_id", "as_of_date"),
    ("firm_aum_quarterly", "strategy", "as_of_date"),
]


@pytest.mark.parametrize("table,key,date", SERIES, ids=[s[0] for s in SERIES])
def test_time_series_have_no_missing_quarters(con, table, key, date):
    d = os.path.join(GOLD, table)
    if not os.path.isdir(d):
        pytest.skip(f"{table} not built")
    cols = {c[0] for c in con.sql(f"DESCRIBE SELECT * FROM {_src(d)}").fetchall()}
    keys = ", ".join(k.strip() for k in key.split(",") if k.strip() in cols)
    date = date if date in cols else "as_of_date"
    gaps = con.sql(f"""SELECT {keys}, count(DISTINCT {date}) AS n, date_diff('month', min({date}), max({date})) / 3 + 1 AS expected
                       FROM {_src(d)} GROUP BY {keys} HAVING count(DISTINCT {date}) <> date_diff('month', min({date}), max({date})) / 3 + 1""").fetchall()
    assert not gaps, f"{table}: {len(gaps)} series with missing quarters, e.g. {gaps[:3]}"


def test_comparison_metrics_cover_every_fund(con):
    """Every fund is compared with public markets on its primary benchmark at its latest quarter; every fund in a peer
    cohort has a quartile."""
    perf = _src(os.path.join(GOLD, "fund_performance_quarterly"))
    no_pme = con.sql(f"""SELECT fund_id FROM {perf} WHERE currency_basis = 'USD' AND benchmark_code = primary_benchmark
                         QUALIFY row_number() OVER (PARTITION BY fund_id ORDER BY as_of_date DESC) = 1 AND ks_pme IS NULL""").fetchall()
    assert not no_pme, f"funds without a public-market comparison at the latest quarter: {no_pme}"
    peer = _src(os.path.join(GOLD, "fund_peer_ranking"))
    no_q = con.sql(f"SELECT fund_id, as_of_date FROM {peer} WHERE peer_count > 0 AND irr IS NOT NULL AND irr_quartile IS NULL").fetchall()
    assert not no_q, f"funds with a peer cohort but no quartile: {no_q[:5]}"


def test_registry_categories_are_all_exercised():
    """Every comparison basis and both temporal kinds exist in the registry (the test classes above cover each)."""
    bases = {m.get("comparison") for m in REG.values()} - {None}
    assert {"vs peers", "vs public markets", "gross vs net", "over time", "vs covenant", "estimate vs final"} <= bases, bases
    assert {m.get("temporal") for m in REG.values()} == {"time_series", "point_in_time"}

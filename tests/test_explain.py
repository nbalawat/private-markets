"""Explain this number (GET /api/explain): every registered metric is explained from the data behind it.

For EVERY metric in model/metrics.yaml and every gold table it is published in, a real populated row is
picked and explained; the explanation must return the stored gold value, a definition, a formula or
steps, inputs with source lineage, a worked example, and - where a specialised explainer recomputes the
row from its raw inputs - a recomputed value equal to gold within the stated tolerance.

Also: entitlements (an LP cannot explain another LP's values, firm-wide marts are GP-only), GP-internal
documents never reach an LP, every worked example is reproduced by the analytics engine, and the app's
self-contained math kernel (server/explain_math.py) agrees with pm_analytics.
"""

import glob
import json
import os
import sys
import tempfile
from functools import lru_cache

import numpy as np
import pandas as pd
import pytest
import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
APP = os.path.join(ROOT, "src", "apps", "pm_platform")
WH = os.environ.get("PM_WAREHOUSE", os.path.join(ROOT, ".local_warehouse"))
os.environ.setdefault("PM_LOCAL_WAREHOUSE", WH)


def _warehouse_ready() -> tuple[bool, str]:
    """The explain API needs a warehouse built by the current pipeline code (silver row lineage, point-in-time loan terms)."""
    if not os.path.isdir(os.path.join(WH, "gold.db")):
        return False, "run tools/run_pipeline_locally.py first"
    if not os.path.isdir(os.path.join(WH, "silver.db", "dim_loan_facility_history")):
        return False, f"{WH} was built by older pipeline code: rebuild with tools/run_pipeline_locally.py"
    try:
        import pyarrow.parquet as pq

        files = glob.glob(os.path.join(WH, "silver.db", "fact_fund_cash_flow", "**", "*.parquet"), recursive=True)
        if not files or "_source_feed" not in pq.read_schema(files[0]).names:
            return False, f"{WH} has no silver row lineage: rebuild with tools/run_pipeline_locally.py"
    except ImportError:
        pass
    if not os.path.isdir(os.path.join(WH, "gold.db", "loan_pd_predictions")):
        return False, "run tools/build_local_app_data.py first"
    return True, ""


HAVE_WH, WH_REASON = _warehouse_ready()
pytest.importorskip("fastapi")
pytest.importorskip("httpx")
duckdb = pytest.importorskip("duckdb")

os.environ["PM_APP_MODE"] = "local"
os.environ.setdefault("PM_LOCAL_OPS_DB", os.path.join(tempfile.mkdtemp(), "ops.sqlite"))
sys.path.insert(0, APP)
sys.path.insert(0, os.path.join(ROOT, "src"))

from server import explain as X  # noqa: E402
from server import explain_math as EM  # noqa: E402

LP1 = {"X-PM-Demo-User": "cio@northbridge-pension.example"}  # LP001
LP2 = {"X-PM-Demo-User": "investments@aster-foundation.example"}  # LP002
ADMIN = {"X-PM-Demo-User": "maria.chen@halcyon-crest.example"}
ANALYST = {"X-PM-Demo-User": "priya.raman@halcyon-crest.example"}
OUTSIDER = {"X-PM-Demo-User": "outsider@example.com"}

REGISTRY = yaml.safe_load(open(os.path.join(ROOT, "model", "metrics.yaml")))
METRICS = REGISTRY["metrics"] if isinstance(REGISTRY, dict) else REGISTRY
needs_wh = pytest.mark.skipif(not HAVE_WH, reason=WH_REASON)


# --------------------------------------------------------------------------------- case selection
@lru_cache(maxsize=1)
def _con():
    con = duckdb.connect()
    for d in sorted(glob.glob(os.path.join(WH, "gold.db", "*"))):
        files = sorted(glob.glob(os.path.join(d, "**", "*.parquet"), recursive=True))
        if files:
            con.execute(f"CREATE VIEW {os.path.basename(d)} AS SELECT * FROM read_parquet({files!r}, union_by_name=true)")
    return con


def _pick(metric: str, table: str, pos: str = "mid"):
    """A real row of ``table`` where ``metric`` is populated and the grain is unique (middle of the ordered rows)."""
    grain = X.GRAIN[table]
    con = _con()
    cols = [r[0] for r in con.execute(f"DESCRIBE {table}").fetchall()]
    if metric not in cols:
        return None
    g = ", ".join(grain)
    typ = dict((r[0], r[1]) for r in con.execute(f"DESCRIBE {table}").fetchall())[metric]
    prefer = f"CASE WHEN CAST({metric} AS BOOLEAN) THEN 0 ELSE 1 END, " if typ == "BOOLEAN" else ""
    uniq = "" if table in X.LATEST_BY else f"QUALIFY count(*) OVER (PARTITION BY {g}) = 1"
    rows = con.execute(f"SELECT {g} FROM {table} WHERE {metric} IS NOT NULL {uniq} ORDER BY {prefer}{g}").fetchall()
    if not rows:
        rows = con.execute(f"SELECT {g} FROM {table} {uniq} ORDER BY {g}").fetchall()
    if not rows:
        return None
    row = rows[0] if prefer else {"first": rows[0], "mid": rows[len(rows) // 2], "last": rows[-1]}.get(pos, rows[len(rows) // 2])
    return {k: (v.isoformat()[:10] if hasattr(v, "isoformat") else v) for k, v in zip(grain, row)}


def cases(pos: str = "mid"):
    out = []
    for m in METRICS:
        for t in m.get("gold_tables") or []:
            if t in X.GRAIN:
                k = _pick(m["metric"], t, pos)
                if k is not None:
                    out.append((m["metric"], t, k))
    return out


# ------------------------------------------------------------------------------------- client
@lru_cache(maxsize=1)
def client():
    from fastapi.testclient import TestClient

    from server.main import app

    return TestClient(app)


def get(metric, table, key, headers=ADMIN):
    return client().get("/api/explain", params={"metric": metric, "table": table, "key": json.dumps(key)}, headers=headers)


def gold_value(metric, table, key):
    import re

    def cond(k, v):
        if v is None:
            return f"{k} IS NULL"
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(v)):
            return f"CAST({k} AS DATE) = DATE '{v}'"
        return f"CAST({k} AS VARCHAR) = '{v}'"

    where = " AND ".join(cond(k, v) for k, v in key.items())
    order = f" ORDER BY {X.LATEST_BY[table]} DESC" if table in X.LATEST_BY else ""
    r = _con().execute(f"SELECT {metric} FROM {table} WHERE {where}{order} LIMIT 1").fetchall()
    v = r[0][0]
    return v.isoformat()[:10] if hasattr(v, "isoformat") else v


# ------------------------------------------------------------------------------- every metric
def test_every_metric_has_a_gold_table_with_a_grain():
    missing = {(m["metric"], t) for m in METRICS for t in m.get("gold_tables") or [] if t not in X.GRAIN}
    assert not missing, missing


@needs_wh
def test_every_metric_is_explained():
    cs = cases()
    covered = {m for m, _, _ in cs}
    assert covered == {m["metric"] for m in METRICS}, {m["metric"] for m in METRICS} - covered
    failures, spec = [], 0
    for metric, table, key in cs:
        r = get(metric, table, key)
        if r.status_code != 200:
            failures.append((metric, table, key, r.status_code, r.text[:200]))
            continue
        j = r.json()
        problems = []
        if not X.close(j["value"], gold_value(metric, table, key)):
            problems.append(f"value {j['value']} != gold")
        if not j["definition"]:
            problems.append("no definition")
        if not (j["formula"] or j["steps"]):
            problems.append("no formula / steps")
        if not j["inputs"] or not all((i.get("source") or {}).get("table") for i in j["inputs"]):
            problems.append("inputs without source")
        if not j["example"] or not j["example"].get("steps"):
            problems.append("no worked example")
        if not j["lineage"] and j["explainer"] == "specialised":
            problems.append("no lineage")
        if j["explainer"] == "specialised":
            spec += 1
            if j["matches"] is not True:
                problems.append(f"recomputed {j['recomputed']} != gold {j['value']}")
        elif j["matches"] is False:
            problems.append(f"formula evaluates to {j['recomputed']} != gold {j['value']}")
        if any("failed" in n for n in j["notes"]):
            problems.append(j["notes"])
        if problems:
            failures.append((metric, table, key, problems))
    assert not failures, "\n".join(map(str, failures[:40])) + f"\n{len(failures)} failures"
    assert spec >= 0.8 * len(cs), f"only {spec} of {len(cs)} explanations are recomputed from raw inputs"


@needs_wh
def test_fund_irr_explanation_shows_flows_terminal_value_and_npv_check():
    k = _pick("irr", "fund_performance_quarterly")
    j = get("irr", "fund_performance_quarterly", k).json()
    cf = j["input_rows"]["cash_flows"]
    assert cf["rows"][-1]["transaction_type"].startswith("TERMINAL VALUE") and cf["source"]["table"] == "silver.fact_fund_cash_flow"
    assert cf["source"]["feed"] and cf["source"]["file"]
    assert abs(j["steps"][-1]["result"]) < 1e-3 * max(1.0, abs(j["inputs"][0]["value"] or 1))  # NPV at the solved rate ~ 0
    assert any(e["canonical"] == "canonical.fund_transaction" and e["silver"] == "silver.fact_fund_cash_flow" for e in j["lineage"])
    assert j["matches"] and j["tolerance"]["absolute"] == X.TOL_ABS


@needs_wh
def test_pme_explanation_lists_index_levels_per_flow_date():
    k = _pick("ks_pme", "fund_performance_quarterly")
    j = get("ks_pme", "fund_performance_quarterly", k).json()
    assert "index_levels" in j["input_rows"] and j["input_rows"]["index_levels"]["row_count"] > 0
    assert all(r.get("index_at_flow") is not None for r in j["input_rows"]["cash_flows"]["rows"])
    assert j["matches"]


@needs_wh
def test_loan_ytm_explanation_projects_the_schedule():
    k = _pick("ytm", "loan_metrics_quarterly")
    j = get("ytm", "loan_metrics_quarterly", k).json()
    assert j["input_rows"]["projected_cash_flows"]["row_count"] > 0 and j["matches"]


@needs_wh
def test_bad_requests():
    assert get("not_a_metric", "fund_performance_quarterly", {}).status_code == 404
    assert get("irr", "loan_metrics_quarterly", {"loan_id": "x", "as_of_date": "2020-01-01"}).status_code == 400
    assert get("irr", "fund_performance_quarterly", {"fund_id": "F001"}).status_code == 400
    r = client().get("/api/explain", params={"metric": "irr", "table": "fund_performance_quarterly", "key": "not json"}, headers=ADMIN)
    assert r.status_code == 400
    assert get("irr", "fund_performance_quarterly", {"fund_id": "NOPE", "as_of_date": "2020-03-31", "currency_basis": "USD", "benchmark_code": "X"}).status_code == 404


# ------------------------------------------------------------------------------- entitlements
def _lp_rows(investor):
    return _con().execute(f"SELECT DISTINCT fund_id FROM lp_fund_performance_quarterly WHERE investor_id = '{investor}' ORDER BY fund_id").fetchall()


@needs_wh
def test_lp_cannot_explain_another_lps_values():
    k = _pick("irr", "lp_fund_performance_quarterly")
    own = _con().execute("SELECT investor_id, fund_id, CAST(as_of_date AS VARCHAR) FROM lp_fund_performance_quarterly WHERE investor_id = 'LP001' AND irr IS NOT NULL ORDER BY as_of_date DESC LIMIT 1").fetchall()[0]
    other = _con().execute("SELECT investor_id, fund_id, CAST(as_of_date AS VARCHAR) FROM lp_fund_performance_quarterly WHERE investor_id = 'LP002' AND irr IS NOT NULL ORDER BY as_of_date DESC LIMIT 1").fetchall()[0]
    key = lambda t: {"investor_id": t[0], "fund_id": t[1], "as_of_date": t[2]}  # noqa: E731
    assert k is not None
    j = get("irr", "lp_fund_performance_quarterly", key(own), LP1)
    assert j.status_code == 200 and j.json()["matches"]
    assert get("irr", "lp_fund_performance_quarterly", key(other), LP1).status_code == 403
    assert get("irr", "lp_fund_performance_quarterly", key(own), LP2).status_code == 403
    assert get("nav_usd", "lp_liquidity_quarterly", {"investor_id": "LP002", "as_of_date": own[2]}, LP1).status_code == 403
    # funds the LP is not committed to
    lp1_funds = {r[0] for r in _lp_rows("LP001")}
    foreign = _con().execute("SELECT fund_id, CAST(as_of_date AS VARCHAR), currency_basis, benchmark_code FROM fund_performance_quarterly ORDER BY fund_id DESC").fetchall()
    foreign = next(r for r in foreign if r[0] not in lp1_funds)
    fk = {"fund_id": foreign[0], "as_of_date": foreign[1], "currency_basis": foreign[2], "benchmark_code": foreign[3]}
    assert get("tvpi", "fund_performance_quarterly", fk, LP1).status_code == 403
    assert get("tvpi", "fund_performance_quarterly", fk, ADMIN).status_code == 200
    # firm-wide / cross-fund marts are GP-only; investor-level rows need an approver role
    assert get("aum_usd", "firm_aum_quarterly", _pick("aum_usd", "firm_aum_quarterly"), LP1).status_code == 403
    assert get("irr", "lp_fund_performance_quarterly", key(own), ANALYST).status_code == 403
    assert get("tvpi", "fund_performance_quarterly", fk, OUTSIDER).status_code == 403


@needs_wh
def test_gp_internal_documents_never_reach_an_lp():
    own = _con().execute("SELECT investor_id, fund_id, CAST(as_of_date AS VARCHAR) FROM lp_fund_performance_quarterly WHERE investor_id = 'LP001' AND irr IS NOT NULL ORDER BY as_of_date DESC LIMIT 1").fetchall()[0]
    fund = own[1]
    deal = _con().execute(f"SELECT investment_id FROM investment_performance_current WHERE fund_id = '{fund}' ORDER BY investment_id LIMIT 1").fetchall()
    calls = [("irr", "lp_fund_performance_quarterly", {"investor_id": own[0], "fund_id": fund, "as_of_date": own[2]})]
    if deal:
        calls.append(("vc_multiple_expansion", "investment_performance_current", {"investment_id": deal[0][0]}))
    for metric, table, key in calls:
        r = get(metric, table, key, LP1)
        assert r.status_code == 200, r.text[:300]
        body = r.text
        assert "fact_board_commentary" not in body and "board_document" not in body and "source_record" not in body
        j = r.json()
        assert all(i["source"]["table"] not in X.GP_INTERNAL_SOURCES for i in j["inputs"])


# --------------------------------------------------------------------------------- examples
def test_worked_examples_are_reproduced_by_the_engine():
    import importlib.util

    spec = importlib.util.spec_from_file_location("build_metric_examples", os.path.join(ROOT, "tools", "build_metric_examples.py"))
    B = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(B)

    stored = yaml.safe_load(open(os.path.join(ROOT, "model", "metric_examples.yaml")))
    fresh = B.build()
    assert set(stored["examples"]) == set(fresh["examples"])
    for eid, ex in fresh["examples"].items():
        for k, v in ex["result"].items():
            s = stored["examples"][eid]["result"][k]
            assert X.close(s, v), (eid, k, s, v)
    # every registry metric is mapped to an existing example
    assert set(stored["metric_example"]) == {m["metric"] for m in METRICS}
    assert set(stored["metric_example"].values()) <= set(stored["examples"])
    # the app's bundled copy is in sync
    bundled = json.load(open(os.path.join(APP, "server", "metric_examples.json")))
    assert bundled == json.loads(json.dumps(stored, default=str))


# ----------------------------------------------------------------- math kernel == pm_analytics
def test_app_engine_is_a_verbatim_copy_of_pm_analytics():
    """server/engine vendors the pm_analytics modules the gold layer runs (tools/sync_app_engine.py)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("sync_app_engine", os.path.join(ROOT, "tools", "sync_app_engine.py"))
    S = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(S)
    stale = [m for m in S.MODULES if open(os.path.join(S.SRC, m)).read() != open(os.path.join(S.DST, m)).read()]
    assert not stale, f"server/engine is stale for {stale}: run python tools/sync_app_engine.py"


def test_explain_math_matches_pm_analytics():
    from pm_analytics import credit as C
    from pm_analytics import fund_metrics as P

    rng = np.random.default_rng(7)
    for _ in range(10):
        n = int(rng.integers(3, 25))
        dates = sorted(pd.Timestamp("2015-01-15") + pd.to_timedelta(rng.integers(0, 3000, n), unit="D"))
        c = np.where(rng.random(n) < 0.6, rng.uniform(1, 100, n), 0.0)
        x = np.where(c == 0, rng.uniform(1, 150, n), 0.0)
        idx = rng.uniform(80, 200, n)
        a = EM.performance_summary(dates, c, x, 50.0, pd.Timestamp("2024-06-30"), commitment=500.0, index_at_flow=idx, index_at_asof=150.0)
        b = P.performance_summary(dates, c, x, 50.0, pd.Timestamp("2024-06-30"), commitment=500.0, index_at_flow=idx, index_at_asof=150.0)
        assert a.keys() == b.keys()
        for k in a:
            assert (pd.isna(a[k]) and pd.isna(b[k])) if not isinstance(a[k], (bool, np.bool_)) and pd.isna(a[k]) else a[k] == b[k], k
    y = EM.loan_yields(97.5, 0.09, 4.25, 0.01, "102/101", 0.5)
    ref = C.credit_yield_frame(pd.DataFrame([{"price_pct": 97.5, "total_coupon": 0.09, "years_to_maturity": 4.25, "amort_rate": 0.01,
                                              "years_since_origination": 0.5, "call_protection": "102/101"}])).iloc[0]
    assert all(abs(y[k] - ref[k]) < 1e-12 for k in ("ytm", "ytw", "yield_to_3yr", "macaulay_duration", "modified_duration", "wal_years"))


def test_spark_semantics_ports():
    assert EM.months_between("2024-03-31", "2023-12-31") == 3.0
    assert EM.months_between("2024-03-15", "2024-01-15") == 2.0
    assert abs(EM.months_between("2024-03-20", "2024-01-15") - (2 + 5 / 31)) < 1e-8
    assert EM.percentile_approx([4, 1, 3, 2], 0.5) == 2 and EM.percentile_approx([4, 1, 3, 2], 0.75) == 3


def test_generic_formula_evaluator():
    ok, v = X.evaluate_formula("a / b - 1", {"a": 3.0, "b": 2.0})
    assert ok and v == 0.5
    ok, v = X.evaluate_formula("x > 0 ? x : 0", {"x": -2})
    assert ok and v == 0
    ok, v = X.evaluate_formula("coalesce(a, 0) + b", {"a": None, "b": 1})
    assert ok and v == 1
    ok, v = X.evaluate_formula("a + b", {"a": None, "b": 1})
    assert ok and v is None
    assert X.evaluate_formula("sum(a) / count(b)", {"a": 1, "b": 1})[0] is False
    assert X.evaluate_formula("__import__('os')", {})[0] is False

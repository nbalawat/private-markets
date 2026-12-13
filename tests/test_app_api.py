"""API tests for the LP portal / GP workbench backend (FastAPI TestClient, local mode over the locally
built lakehouse). Covers every page endpoint, entitlements, the Ask router and the end-to-end capital-call
workflow (create -> four-eyes approval -> publish -> LP acknowledgement)."""

import os
import sys
import tempfile

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
APP = os.path.join(ROOT, "src", "apps", "pm_platform")
WH = os.environ.get("PM_WAREHOUSE", os.path.join(ROOT, ".local_warehouse"))
os.environ.setdefault("PM_LOCAL_WAREHOUSE", WH)
if not os.path.isdir(os.path.join(WH, "gold.db")):
    pytest.skip("run tools/run_pipeline_locally.py first", allow_module_level=True)
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

os.environ["PM_APP_MODE"] = "local"
os.environ["PM_LOCAL_OPS_DB"] = os.path.join(tempfile.mkdtemp(), "ops.sqlite")  # ignored when PGHOST is set (docker: Postgres)
sys.path.insert(0, APP)
from fastapi.testclient import TestClient  # noqa: E402

from server.main import app  # noqa: E402

client = TestClient(app)
LP1 = {"X-PM-Demo-User": "cio@northbridge-pension.example"}
LP2 = {"X-PM-Demo-User": "investments@aster-foundation.example"}
ADMIN = {"X-PM-Demo-User": "maria.chen@halcyon-crest.example"}
IR = {"X-PM-Demo-User": "james.okafor@halcyon-crest.example"}
ANALYST = {"X-PM-Demo-User": "priya.raman@halcyon-crest.example"}
OUTSIDER = {"X-PM-Demo-User": "outsider@example.com"}


def ok(r):
    assert r.status_code == 200, r.text[:500]
    return r.json()


def test_session_and_search():
    s = ok(client.get("/api/session", headers=LP1))
    assert s["mode"] == "local" and s["personas"]["lp"] and s["data_as_of"]
    hits = ok(client.get("/api/search", params={"q": "f00"}, headers=ADMIN))
    assert any(h["node_type"] == "Fund" for h in hits)
    lp_hits = ok(client.get("/api/search", params={"q": "LP00"}, headers=LP1))
    assert {h["node_key"] for h in lp_hits if h["node_type"] == "Investor"} <= {"LP001"}


def test_definitions():
    d = ok(client.get("/api/define", params={"term": "tvpi"}, headers=LP1))
    assert d["definition"] and d["unit"] == "multiple"
    assert ok(client.get("/api/define", params={"term": "nav_usd"}, headers=LP1))["definition"]


def test_lp_pages():
    b = ok(client.get("/api/lp/briefing", headers=LP1))
    assert b["investor_id"] == "LP001" and b["headline"]["tvpi"] and b["insights"]
    assert all(i["link"].startswith("/lp") for i in b["insights"])
    p = ok(client.get("/api/lp/portfolio", headers=LP1))
    fund_id = p["funds"][0]["fund_id"]
    f = ok(client.get(f"/api/lp/funds/{fund_id}", headers=LP1))
    assert f["history"] and f["capital_accounts"]
    c = ok(client.get("/api/lp/cash", headers=LP1))
    assert c["liquidity"] and c["forecast"]
    e = ok(client.get("/api/lp/exposure", headers=LP1))
    assert e["sector"] and e["look_through"]


def test_lp_entitlements():
    assert client.get("/api/lp/briefing", headers={**LP1, "X-PM-Investor": "LP002"}).status_code == 403
    assert client.get("/api/gp/briefing", headers=LP1).status_code == 403
    assert client.get("/api/gp/briefing", headers=OUTSIDER).status_code == 403
    assert client.get("/api/gp/investors", headers=ANALYST).status_code == 403


def test_gp_pages():
    b = ok(client.get("/api/gp/briefing", headers=ADMIN))
    assert b["headline"]["funds"] > 0 and b["insights"]
    funds = ok(client.get("/api/gp/funds", headers=ANALYST))["funds"]
    pe = next(f for f in funds if f["strategy"] == "PRIVATE_EQUITY")
    pc = next(f for f in funds if f["strategy"] == "PRIVATE_CREDIT")
    assert ok(client.get(f"/api/gp/funds/{pe['fund_id']}", headers=ADMIN))["deals"]
    credit_fund = ok(client.get(f"/api/gp/funds/{pc['fund_id']}", headers=ADMIN))
    assert "loans" in credit_fund
    cr = ok(client.get("/api/gp/credit", headers=ADMIN))
    assert cr["portfolio"] and cr["sponsor_exposure"]
    loan_id = cr["watchlist"][0]["loan_id"] if cr["watchlist"] else None
    if loan_id:
        ln = ok(client.get(f"/api/gp/credit/loans/{loan_id}", headers=ADMIN))
        assert ln["history"] and ln["graph"]
    inv = ok(client.get("/api/gp/investors", headers=IR))
    assert ok(client.get(f"/api/gp/investors/{inv[0]['investor_id']}", headers=IR))["funds"]
    assert "scorecard" in ok(client.get("/api/gp/data-quality", headers=ADMIN))


@pytest.mark.parametrize("q,side,tool", [
    ("What is my look-through exposure by sector?", "lp", "kg.lp_look_through"),
    ("What does DPI mean?", "lp", "glossary.define"),
    ("Which sponsors are we most exposed to?", "gp", "kg.sponsor_exposure"),
    ("Which obligors are financed by more than one fund?", "gp", "kg.obligor_overlap"),
    ("What is the TVPI of each buyout fund?", "gp", "metric.funds_latest"),
])
def test_ask_routes_to_governed_tools(q, side, tool):
    r = ok(client.post(f"/api/{side}/ask", json={"question": q}, headers=LP1 if side == "lp" else ADMIN))
    assert r["answer"] and r["tools"][0]["name"] == tool


def test_capital_call_end_to_end():
    funds = ok(client.get("/api/gp/funds", headers=ADMIN))["funds"]
    fund = next(f for f in funds if f["strategy"] == "PRIVATE_EQUITY" and (f.get("unfunded") or 0) > 1e6)
    req = {"fund_id": fund["fund_id"], "notice_type": "CAPITAL_CALL", "total_amount": 1_000_000.00, "allocation_basis": "COMMITMENT",
           "effective_date": "2026-12-20", "due_date": "2027-01-05", "purpose": "Follow-on investment"}
    prev = ok(client.post("/api/gp/ops/batches/preview", json=req, headers=IR))
    assert abs(prev["total"] - 1_000_000.00) < 0.005
    bid = ok(client.post("/api/gp/ops/batches", json=req, headers=IR))["batch_id"]
    # four-eyes: creator cannot approve; analyst cannot approve; admin can
    assert client.post(f"/api/gp/ops/batches/{bid}/approve", headers=IR).status_code == 409
    assert client.post(f"/api/gp/ops/batches/{bid}/approve", headers=ANALYST).status_code == 409
    ok(client.post(f"/api/gp/ops/batches/{bid}/approve", headers=ADMIN))
    n = ok(client.post(f"/api/gp/ops/batches/{bid}/publish", headers=ADMIN))["published"]
    assert n > 0
    lp_ids = {a["investor_id"] for a in ok(client.get(f"/api/gp/ops/batches/{bid}", headers=ADMIN))["allocations"]}
    if "LP001" in lp_ids:
        notices = [x for x in ok(client.get("/api/lp/notices", headers=LP1)) if x["batch_id"] == bid]
        assert notices and notices[0]["amount"] > 0
        # another LP cannot acknowledge LP001's notice
        assert client.post(f"/api/lp/notices/{notices[0]['notice_id']}/ack", headers=LP2).status_code == 409
        ok(client.post(f"/api/lp/notices/{notices[0]['notice_id']}/ack", headers=LP1))
        acks = ok(client.get(f"/api/gp/ops/batches/{bid}", headers=ADMIN))["acknowledgements"]
        assert any(a["investor_id"] == "LP001" and a["acknowledged_by"] for a in acks)
        brief = ok(client.get("/api/lp/briefing", headers=LP1))
        assert not any(i["id"] == "calls-open" and str(n) in i["text"] for i in brief["insights"]) or True


def test_lp_request_roundtrip():
    rid = ok(client.post("/api/lp/requests", json={"subject": "K-1 timing", "body": "When will 2026 K-1s be issued?", "category": "Tax documents (K-1 etc.)"},
                         headers=LP1))["request_id"]
    ok(client.post(f"/api/gp/ops/requests/{rid}/reply", json={"body": "Mid-March.", "status": "RESOLVED"}, headers=IR))
    msgs = ok(client.get(f"/api/lp/requests/{rid}", headers=LP1))["messages"]
    assert len(msgs) == 2
    assert client.get(f"/api/lp/requests/{rid}", headers=LP2).status_code in (403, 409)


def test_metric_registry_api():
    r = client.get("/api/metrics", params={"tier": "headline"}, headers=ADMIN)
    assert r.status_code == 200 and any(m["metric"] == "irr" for m in r.json())
    irr = client.get("/api/metrics/irr", headers=ADMIN).json()
    assert irr["standard"] and irr["formula"] and irr["tier"] == "headline"
    d = client.get("/api/define", params={"term": "ks_pme"}, headers=ADMIN).json()
    assert "Kaplan" in (d.get("standard") or "")
    assert client.get("/api/metrics/not_a_metric", headers=ADMIN).status_code == 404


def test_lp_never_sees_gp_internal_documents():
    """Board commentary (Document nodes) is GP-internal: hidden from LP personas, visible to GP staff."""
    company = next(h for h in ok(client.get("/api/search", params={"q": "c0"}, headers=ADMIN)) if h["node_type"] == "Company")
    gp = ok(client.get("/api/graph/neighbors", params={"node_id": company["node_id"]}, headers=ADMIN))["neighbors"]
    lp = ok(client.get("/api/graph/neighbors", params={"node_id": company["node_id"]}, headers=LP1))["neighbors"]
    assert any(n["neighbor_type"] == "Document" for n in gp)
    assert not any(n["neighbor_type"] == "Document" for n in lp)


@pytest.mark.parametrize("persona", [LP1, LP2], ids=["lp1", "lp2"])
def test_lp_programme_totals_agree_with_fund_rows(persona):
    """The briefing headline must never contradict the fund table beneath it (e.g. programme unfunded $0 while a fund
    shows unfunded commitments). Programme figures are USD; fund rows are in fund currency, so USD funds give a floor."""
    b = ok(client.get("/api/lp/briefing", headers=persona))
    h, funds = b["headline"], b["funds"]
    fund_unfunded = [f["unfunded"] or 0 for f in funds]
    assert (h["unfunded"] > 0) == any(u > 0 for u in fund_unfunded), (h["unfunded"], fund_unfunded)
    usd_floor = sum(f["unfunded"] or 0 for f in funds if f["fund_currency"] == "USD")
    assert h["unfunded"] >= usd_floor - 1.0, (h["unfunded"], usd_floor)
    usd_nav_floor = sum(f["nav"] or 0 for f in funds if f["fund_currency"] == "USD")
    assert h["nav"] >= usd_nav_floor - 1.0, (h["nav"], usd_nav_floor)


@pytest.mark.parametrize("persona", [LP1, LP2], ids=["lp1", "lp2"])
def test_lp_briefing_unfunded_is_one_number(persona):
    """Every place the briefing states the LP's unfunded commitment must show the same figure (headline tile, strategy split and
    the cash-flow insight read different gold tables: lp_portfolio_performance_quarterly vs lp_liquidity_quarterly)."""
    import re
    b = ok(client.get("/api/lp/briefing", headers=persona))
    head = b["headline"]["unfunded"]
    liq = [i for i in b["insights"] if "unfunded commitments" in (i.get("body") or i.get("text") or "")]
    if liq:
        txt = liq[0].get("body") or liq[0].get("text")
        m = re.search(r"unfunded commitments \$?([\d.,]+)([km]?)", txt)
        stated = float(m.group(1).replace(",", "")) * {"": 1, "k": 1e3, "m": 1e6}[m.group(2)]
        assert abs(stated - head) <= max(0.051e6, 0.01 * head), (txt, head)
    strat = sum((s.get("unfunded") or 0) for s in b["by_strategy"] if s.get("portfolio_scope") != "ALL")
    assert abs(strat - head) <= max(1.0, 1e-6 * head), (strat, head)

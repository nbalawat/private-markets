"""GP workbench API: firm, funds, private equity, private credit, investors, operations (Lakebase workflows)."""

from __future__ import annotations

import pandas as pd
from fastapi import APIRouter, Body, Depends, HTTPException

from pmapp import ai
from pmapp import analytics as qa
from pmapp import workflows as wf
from pmapp.backends import AnalyticsBackend
from pmapp.config import Settings
from pmapp.identity import GPContext
from pmapp.ops_store import OpsStore

from . import briefing, semantics
from .deps import get_backend, get_gp, get_settings, get_store
from .serialize import first, records

router = APIRouter(prefix="/api/gp", tags=["GP workbench"])


def _safe(fn, *a):
    try:
        return fn(*a)
    except Exception:  # noqa: BLE001 - optional datasets degrade gracefully
        return pd.DataFrame()


def _funds(b: AnalyticsBackend) -> pd.DataFrame:
    f = qa.funds_latest(b.query)
    usd = _safe(qa.funds_latest_usd, b.query)
    if len(usd):
        usd = usd.rename(columns={c: f"{c}_usd" for c in ("commitment", "paid_in", "distributed", "nav", "unfunded")})[
            ["fund_id", "commitment_usd", "paid_in_usd", "distributed_usd", "nav_usd", "unfunded_usd"]]
        f = f.merge(usd, on="fund_id", how="left")
    peers = _safe(qa.peers_latest, b.query)
    if len(peers):
        keep = [c for c in peers.columns if c.endswith("_quartile") or c.endswith("_percentile")]
        f = f.merge(peers[["fund_id", *keep]], on="fund_id", how="left")
    return f


@router.get("/briefing")
def gp_briefing(gp: GPContext = Depends(get_gp), b: AnalyticsBackend = Depends(get_backend), store: OpsStore = Depends(get_store)):
    funds = _funds(b)
    credit = _safe(qa.credit_portfolio, b.query)
    watch = _safe(qa.covenant_watchlist, b.query)
    rest = _safe(qa.nav_restatements, b.query)
    batches = store.batches()
    pending = batches[batches["status"].isin(["DRAFT", "APPROVED"])] if len(batches) else batches
    reqs = store.requests()
    open_reqs = reqs[reqs["status"] != "RESOLVED"] if len(reqs) else reqs
    dq = _safe(qa.dq_scorecard_latest, b.query)
    headline, items = briefing.gp_briefing(funds, credit, watch, rest, pending, open_reqs, dq)
    aum = _safe(qa.firm_aum, b.query)
    return {"role": gp.role, "headline": headline, "insights": items, "funds": records(funds), "aum": records(aum)}


@router.get("/funds")
def funds(gp: GPContext = Depends(get_gp), b: AnalyticsBackend = Depends(get_backend)):
    return {"funds": records(_funds(b)), "gross_to_net": records(_safe(qa.gross_to_net_latest, b.query))}


@router.get("/funds/{fund_id}")
def fund(fund_id: str, gp: GPContext = Depends(get_gp), b: AnalyticsBackend = Depends(get_backend)):
    hist = qa.fund_history(b.query, fund_id)
    if hist.empty:
        raise HTTPException(404, "Unknown fund")
    latest = hist.iloc[-1]
    out = {"fund": first(hist.tail(1)), "history": records(hist), "benchmarks": records(_safe(qa.fund_benchmarks_latest, b.query, fund_id)),
           "nav_bridge": records(_safe(qa.nav_bridge, b.query, fund_id).tail(16)), "restatements": records(_safe(qa.nav_restatements, b.query, fund_id)),
           "lp_positions": records(_safe(qa.fund_lp_positions, b.query, fund_id, None) if gp.sees_all_investors else pd.DataFrame())}
    if latest["strategy"] == "PRIVATE_CREDIT":
        out["loans"] = records(_safe(qa.open_loans_latest, b.query, fund_id))
        cp = _safe(qa.credit_portfolio, b.query)
        out["credit_history"] = records(cp[cp["fund_id"] == fund_id]) if len(cp) else []
    else:
        out["deals"] = records(_safe(qa.deals, b.query, fund_id))
    return out


@router.get("/credit")
def credit(gp: GPContext = Depends(get_gp), b: AnalyticsBackend = Depends(get_backend), s: Settings = Depends(get_settings)):
    out = {"portfolio": records(_safe(qa.credit_portfolio, b.query)), "watchlist": records(_safe(qa.covenant_watchlist, b.query))}
    for name in ("sponsor_exposure", "obligor_overlap"):
        try:
            df, _ = semantics.graph_tool(b, s, name)
            out[name] = records(df.sort_values("exposure_usd", ascending=False))
        except Exception as e:  # noqa: BLE001
            out[name] = []
            out[f"{name}_error"] = str(e)[:200]
    return out


@router.get("/credit/loans/{loan_id}")
def loan(loan_id: str, gp: GPContext = Depends(get_gp), b: AnalyticsBackend = Depends(get_backend), store: OpsStore = Depends(get_store),
         s: Settings = Depends(get_settings)):
    hist = b.query("SELECT * FROM {cons}.loan_metrics WHERE loan_id = :l ORDER BY as_of_date", {"l": loan_id})
    if hist.empty:
        raise HTTPException(404, "Unknown loan")
    borrower = hist["borrower_id"].iloc[-1]
    cov = b.query("SELECT * FROM {cons}.covenant_monitoring WHERE loan_id = :l ORDER BY test_date", {"l": loan_id})
    try:
        nb, _ = semantics.graph_tool(b, s, "neighbors", node_id=f"Borrower:{borrower}")
    except Exception:  # noqa: BLE001
        nb = pd.DataFrame()
    return {"loan": first(hist.tail(1)), "history": records(hist), "covenants": records(cov), "actions": records(store.credit_actions(loan_id)),
            "graph": records(nb), "action_types": wf.CREDIT_ACTION_TYPES}


@router.post("/credit/actions")
def credit_action(payload: dict = Body(...), gp: GPContext = Depends(get_gp), store: OpsStore = Depends(get_store)):
    aid = store.add_credit_action(payload["loan_id"], payload["fund_id"], payload.get("borrower_name", ""), payload["action_type"], payload.get("body", ""),
                                  gp.user.email, payload.get("proposed_rating"))
    return {"action_id": aid}


@router.get("/deals")
def deals(gp: GPContext = Depends(get_gp), b: AnalyticsBackend = Depends(get_backend)):
    return records(qa.deals(b.query))


@router.get("/investors")
def investors(gp: GPContext = Depends(get_gp), b: AnalyticsBackend = Depends(get_backend)):
    if not gp.sees_all_investors:
        raise HTTPException(403, "Investor data is restricted to investor relations and administrators")
    return records(qa.investors_directory(b.query))


@router.get("/investors/{investor_id}")
def investor(investor_id: str, gp: GPContext = Depends(get_gp), b: AnalyticsBackend = Depends(get_backend), store: OpsStore = Depends(get_store)):
    if not gp.sees_all_investors:
        raise HTTPException(403, "Investor data is restricted to investor relations and administrators")
    return {"programme": records(b.query("SELECT * FROM {cons}.lp_portfolio_performance WHERE investor_id = :i ORDER BY as_of_date", {"i": investor_id})),
            "funds": records(qa.lp_funds_latest(b.query, investor_id)), "liquidity": records(qa.lp_liquidity(b.query, investor_id)),
            "notices": records(store.notices_for([investor_id])), "requests": records(store.requests([investor_id]))}


# ------------------------------------------------------------------------------------------- operations
@router.get("/ops")
def ops(gp: GPContext = Depends(get_gp), store: OpsStore = Depends(get_store)):
    return {"batches": records(store.batches()), "requests": records(store.requests()), "credit_actions": records(store.credit_actions().head(50)),
            "audit": records(store.audit(100)), "can_approve": gp.can_approve, "notice_types": wf.NOTICE_TYPES, "allocation_bases": wf.ALLOCATION_BASES,
            "close_steps": wf.CLOSE_STEPS, "request_statuses": wf.REQUEST_STATUSES}


def _allocation(b: AnalyticsBackend, payload: dict):
    lps = qa.fund_lp_positions(b.query, payload["fund_id"])
    return wf.allocate(float(payload["total_amount"]), lps, payload.get("allocation_basis", "COMMITMENT"), payload["notice_type"])


@router.post("/ops/batches/preview")
def batch_preview(payload: dict = Body(...), gp: GPContext = Depends(get_gp), b: AnalyticsBackend = Depends(get_backend)):
    alloc, warnings = _allocation(b, payload)
    return {"allocations": records(alloc), "warnings": warnings, "total": float(alloc["amount"].sum())}


@router.post("/ops/batches")
def batch_create(payload: dict = Body(...), gp: GPContext = Depends(get_gp), b: AnalyticsBackend = Depends(get_backend), store: OpsStore = Depends(get_store)):
    alloc, warnings = _allocation(b, payload)
    meta = qa.funds_latest(b.query)
    f = meta[meta["fund_id"] == payload["fund_id"]].iloc[0]
    bid = store.create_batch({**payload, "fund_name": f["fund_name"], "currency": f["fund_currency"]}, alloc, gp.user.email)
    return {"batch_id": bid, "warnings": warnings}


@router.get("/ops/batches/{batch_id}")
def batch_detail(batch_id: str, gp: GPContext = Depends(get_gp), store: OpsStore = Depends(get_store)):
    return {"batch": {k: v for k, v in (records(pd.DataFrame([store.batch(batch_id)]))[0]).items()},
            "allocations": records(store.batch_allocations(batch_id)), "acknowledgements": records(store.batch_acknowledgements(batch_id))}


@router.post("/ops/batches/{batch_id}/{action}")
def batch_action(batch_id: str, action: str, gp: GPContext = Depends(get_gp), store: OpsStore = Depends(get_store)):
    if action == "approve":
        store.approve_batch(batch_id, gp.user.email, gp.can_approve)
    elif action == "cancel":
        store.cancel_batch(batch_id, gp.user.email)
    elif action == "publish":
        return {"published": store.publish_batch(batch_id, gp.user.email, gp.can_approve)}
    else:
        raise HTTPException(400, f"Unknown action {action}")
    return {"ok": True}


@router.get("/ops/close/{fund_id}/{as_of}")
def close(fund_id: str, as_of: str, gp: GPContext = Depends(get_gp), store: OpsStore = Depends(get_store), b: AnalyticsBackend = Depends(get_backend)):
    return {"signoffs": records(store.signoffs(fund_id, as_of)), "commentary": records(store.commentary_versions(fund_id, as_of)),
            "steps": wf.CLOSE_STEPS, "restatements": records(_safe(qa.nav_restatements, b.query, fund_id))}


@router.post("/ops/close/{fund_id}/{as_of}/sign")
def sign(fund_id: str, as_of: str, payload: dict = Body(...), gp: GPContext = Depends(get_gp), store: OpsStore = Depends(get_store)):
    store.sign(fund_id, as_of, payload["step"], gp.user.email, payload.get("note", ""))
    return {"ok": True}


@router.post("/ops/commentary/{fund_id}/{as_of}/draft")
def draft(fund_id: str, as_of: str, gp: GPContext = Depends(get_gp), b: AnalyticsBackend = Depends(get_backend), s: Settings = Depends(get_settings)):
    hist = qa.fund_history(b.query, fund_id)
    row = hist[hist["as_of_date"].astype(str).str[:10] == as_of[:10]]
    m = (row if len(row) else hist.tail(1)).iloc[0].to_dict()
    text, source = ai.draft_commentary(b, s, m)
    return {"text": text, "source": source}


@router.post("/ops/commentary/{fund_id}/{as_of}")
def save_commentary(fund_id: str, as_of: str, payload: dict = Body(...), gp: GPContext = Depends(get_gp), store: OpsStore = Depends(get_store)):
    return {"commentary_id": store.save_commentary(fund_id, as_of, payload["text"], payload.get("source", "MANUAL"), gp.user.email)}


@router.post("/ops/commentary/{commentary_id}/approve")
def approve_commentary(commentary_id: str, gp: GPContext = Depends(get_gp), store: OpsStore = Depends(get_store)):
    store.approve_commentary(commentary_id, gp.user.email, gp.can_approve)
    return {"ok": True}


@router.post("/ops/requests/{request_id}/reply")
def gp_reply(request_id: str, payload: dict = Body(...), gp: GPContext = Depends(get_gp), store: OpsStore = Depends(get_store)):
    store.reply(request_id, payload["body"], gp.user.email, "GP", None, payload.get("status"))
    return {"ok": True}


@router.get("/ops/requests/{request_id}")
def gp_request(request_id: str, gp: GPContext = Depends(get_gp), store: OpsStore = Depends(get_store)):
    return {"messages": records(store.messages(request_id))}


@router.get("/data-quality")
def data_quality(gp: GPContext = Depends(get_gp), b: AnalyticsBackend = Depends(get_backend)):
    out = {"scorecard": records(_safe(qa.dq_scorecard_latest, b.query))}
    try:
        out["graph_quality"] = records(b.query("SELECT * FROM {kg}.graph_quality ORDER BY edges DESC"))
    except Exception:  # noqa: BLE001
        out["graph_quality"] = []
    return out


@router.post("/ask")
def ask(payload: dict = Body(...), gp: GPContext = Depends(get_gp), b: AnalyticsBackend = Depends(get_backend), s: Settings = Depends(get_settings)):
    res = semantics.ask(b, s, payload.get("question", ""), side="gp", funds_latest=_funds(b))
    if res.get("fallback") == "genie":
        g = ai.ask_genie(s, gp.user.token, payload["question"], payload.get("conversation_id"))
        res = {"answer": g.text, "tools": [{"name": "genie", "sql": g.sql}], "table": {"columns": list(g.table.columns), "rows": records(g.table)} if g.table is not None else None,
               "path": [], "definitions": [], "chart": None, "conversation_id": g.conversation_id}
    return res

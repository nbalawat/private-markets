"""LP portal API. Every query is scoped to an investor the caller is entitled to (on top of UC row filters)."""

from __future__ import annotations

import pandas as pd
from fastapi import APIRouter, Body, Depends, Header

from pmapp import ai
from pmapp import analytics as qa
from pmapp import workflows as wf
from pmapp.backends import AnalyticsBackend
from pmapp.config import Settings
from pmapp.identity import LPContext
from pmapp.ops_store import OpsStore

from . import briefing, semantics
from .deps import get_backend, get_lp, get_settings, get_store, selected_investor
from .serialize import records

router = APIRouter(prefix="/api/lp", tags=["LP portal"])


def _ctx(lp: LPContext = Depends(get_lp), x_pm_investor: str | None = Header(default=None)):
    return lp, selected_investor(lp, x_pm_investor)


def _safe(fn, *a):
    try:
        return fn(*a)
    except Exception:  # noqa: BLE001 - optional datasets (e.g. ML forecast not yet trained) degrade gracefully
        return pd.DataFrame()


@router.get("/briefing")
def lp_briefing(ctx=Depends(_ctx), b: AnalyticsBackend = Depends(get_backend), store: OpsStore = Depends(get_store)):
    lp, inv = ctx
    hist = b.query("SELECT * FROM {cons}.lp_portfolio_performance WHERE investor_id = :inv ORDER BY as_of_date", {"inv": inv})
    funds = qa.lp_funds_latest(b.query, inv)
    liq = qa.lp_liquidity(b.query, inv)
    notices = store.notices_for([inv])
    rs = _safe(qa.nav_restatements, b.query)
    restated = set(rs.loc[rs["was_restated"].astype(bool), "fund_id"]) if len(rs) else set()
    headline, items = briefing.lp_briefing(hist, funds, liq, notices, restated)
    by_strategy = records(hist[hist["as_of_date"] == hist["as_of_date"].max()][["portfolio_scope", "nav", "tvpi", "irr", "dpi", "unfunded"]]) if len(hist) else []
    return {"investor_id": inv, "investor_name": lp.investors[inv], "headline": headline, "insights": items, "by_strategy": by_strategy,
            "funds": records(funds)}


@router.get("/portfolio")
def portfolio(ctx=Depends(_ctx), b: AnalyticsBackend = Depends(get_backend)):
    _, inv = ctx
    hist = b.query("""SELECT as_of_date, portfolio_scope, commitment, paid_in, distributed, nav, unfunded, irr, tvpi, dpi, rvpi, ks_pme, direct_alpha
                      FROM {cons}.lp_portfolio_performance WHERE investor_id = :inv ORDER BY as_of_date""", {"inv": inv})
    return {"funds": records(qa.lp_funds_latest(b.query, inv)), "history": records(hist)}


@router.get("/funds/{fund_id}")
def fund(fund_id: str, ctx=Depends(_ctx), b: AnalyticsBackend = Depends(get_backend)):
    _, inv = ctx
    hist = qa.lp_fund_history(b.query, inv, fund_id)
    if hist.empty:
        return {"error": "You have no position in this fund"}
    meta = b.query("""SELECT fund_id, fund_name, strategy, sub_strategy, vintage_year, fund_currency, primary_benchmark, fund_size
                      FROM {cons}.fund_performance WHERE fund_id = :f AND currency_basis = 'LOCAL'
                      QUALIFY row_number() OVER (ORDER BY as_of_date DESC) = 1""", {"f": fund_id})
    return {"fund": records(meta)[0] if len(meta) else {"fund_id": fund_id}, "history": records(hist),
            "nav_bridge": records(qa.nav_bridge(b.query, fund_id).tail(12)),
            "capital_accounts": records(qa.lp_capital_accounts(b.query, inv, fund_id)),
            "cash_flows": records(qa.lp_cash_flows(b.query, inv, fund_id).head(200)),
            "restatements": records(_safe(qa.nav_restatements, b.query, fund_id))}


@router.get("/cash")
def cash(ctx=Depends(_ctx), b: AnalyticsBackend = Depends(get_backend), store: OpsStore = Depends(get_store)):
    _, inv = ctx
    return {"liquidity": records(qa.lp_liquidity(b.query, inv)), "forecast": records(_safe(qa.lp_forecast, b.query, inv)),
            "recent_flows": records(qa.lp_cash_flows(b.query, inv).head(50)), "notices": records(store.notices_for([inv]))}


@router.get("/exposure")
def exposure(ctx=Depends(_ctx), b: AnalyticsBackend = Depends(get_backend), s: Settings = Depends(get_settings)):
    _, inv = ctx
    out = {d.lower(): records(qa.lp_exposure(b.query, inv, d)) for d in ("SECTOR", "REGION", "COUNTRY", "INSTRUMENT_OR_METHOD")}
    try:
        df, sql = semantics.graph_tool(b, s, "lp_look_through", investor_id=inv)
        out["look_through"] = records(df.sort_values("look_through_usd", ascending=False).head(300))
        out["graph_sql"] = sql
    except Exception as e:  # noqa: BLE001
        out["look_through"], out["graph_error"] = [], str(e)[:200]
    return out


@router.get("/notices")
def notices(ctx=Depends(_ctx), store: OpsStore = Depends(get_store)):
    _, inv = ctx
    return records(store.notices_for([inv]))


@router.post("/notices/{notice_id}/ack")
def acknowledge(notice_id: str, lp: LPContext = Depends(get_lp), store: OpsStore = Depends(get_store)):
    store.acknowledge(notice_id, lp.investor_ids, lp.user.email)
    return {"ok": True}


@router.get("/requests")
def requests_(ctx=Depends(_ctx), store: OpsStore = Depends(get_store)):
    _, inv = ctx
    return {"requests": records(store.requests([inv])), "categories": wf.REQUEST_CATEGORIES}


@router.post("/requests")
def create_request(payload: dict = Body(...), ctx=Depends(_ctx), store: OpsStore = Depends(get_store)):
    lp, inv = ctx
    rid = store.create_request(inv, lp.investor_ids, payload.get("category") or wf.REQUEST_CATEGORIES[0], payload.get("subject", ""),
                               payload.get("body", ""), lp.user.email, fund_id=payload.get("fund_id"), priority=payload.get("priority", "NORMAL"))
    return {"request_id": rid}


@router.get("/requests/{request_id}")
def request_detail(request_id: str, lp: LPContext = Depends(get_lp), store: OpsStore = Depends(get_store)):
    return {"messages": records(store.messages(request_id, lp.investor_ids))}


@router.post("/requests/{request_id}/reply")
def reply(request_id: str, payload: dict = Body(...), lp: LPContext = Depends(get_lp), store: OpsStore = Depends(get_store)):
    store.reply(request_id, payload["body"], lp.user.email, "LP", lp.investor_ids)
    return {"ok": True}


@router.post("/ask")
def ask(payload: dict = Body(...), ctx=Depends(_ctx), b: AnalyticsBackend = Depends(get_backend), s: Settings = Depends(get_settings)):
    lp, inv = ctx
    funds = qa.lp_funds_latest(b.query, inv)
    res = semantics.ask(b, s, payload.get("question", ""), side="lp", investor_ids=lp.investor_ids, investor_id=inv, funds_latest=funds)
    if res.get("fallback") == "genie":  # Genie runs on behalf of the LP user, so UC row filters apply
        g = ai.ask_genie(s, lp.user.token, payload["question"], payload.get("conversation_id"))
        res = {"answer": g.text, "tools": [{"name": "genie", "sql": g.sql}], "path": [], "definitions": [], "chart": None,
               "table": {"columns": list(g.table.columns), "rows": records(g.table)} if g.table is not None else None, "conversation_id": g.conversation_id}
    return res

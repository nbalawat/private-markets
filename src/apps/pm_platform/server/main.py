"""FastAPI entry point for the Private Markets platform (LP portal + GP workbench), served as Databricks Apps.

    uvicorn server.main:app --reload --port 8000      (local: PM_APP_MODE=local, data from .local_warehouse)

* /api/lp/*   LP portal (on behalf of the LP user; UC row filters + app-level investor scoping)
* /api/gp/*   GP workbench (role from governance.gp_role(); workflows in Lakebase)
* /api/*      session, search (knowledge graph), definitions (glossary / UC), capabilities
* /*          the React single-page app (frontend/dist)
"""

from __future__ import annotations

import os

from fastapi import HTTPException, Depends, FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from pmapp import ai
from pmapp.backends import AnalyticsBackend
from pmapp.config import Settings
from pmapp.identity import DEMO_GP_USERS, DEMO_LP_USERS, User
from pmapp.workflows import WorkflowError

from . import api_gp, api_lp, explain as explain_api, semantics
from .deps import get_backend, get_settings, get_user
from .serialize import records

try:  # repo checkout (local / docker); the deployed app bundle has no pm_canonical and relies on kg.*_secured views
    from pm_canonical.graph_queries import GP_INTERNAL_NODE_TYPES  # noqa: E402
except ImportError:  # pragma: no cover
    GP_INTERNAL_NODE_TYPES = ("Document",)

app = FastAPI(title="Private Markets Platform", version="1.0.0", docs_url="/api/docs", openapi_url="/api/openapi.json")
app.include_router(api_lp.router)
app.include_router(api_gp.router)


@app.exception_handler(WorkflowError)
async def workflow_error(_: Request, exc: WorkflowError):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(PermissionError)
async def permission_error(_: Request, exc: PermissionError):
    return JSONResponse(status_code=403, content={"detail": str(exc)})


@app.get("/api/health")
def health(s: Settings = Depends(get_settings)):
    return {"ok": True, "mode": s.mode, "experience": s.experience}


@app.get("/api/session")
def session(user: User = Depends(get_user), s: Settings = Depends(get_settings), b: AnalyticsBackend = Depends(get_backend)):
    genie_ok, genie_reason = (False, "local mode") if s.is_local else ai.genie_available(s, user.token)
    try:
        freshness = b.query("SELECT max(as_of_date) AS d FROM {cons}.fund_performance")["d"].iloc[0]
    except Exception:  # noqa: BLE001
        freshness = None
    return {
        "mode": s.mode,
        "experience": s.experience,
        "user": {"email": user.email, "name": user.display_name},
        "personas": {"lp": [{"email": k, "name": v["name"]} for k, v in DEMO_LP_USERS.items()],
                     "gp": [{"email": k, "name": v["name"]} for k, v in DEMO_GP_USERS.items()]} if s.is_local else None,
        "data_as_of": str(freshness)[:10] if freshness is not None else None,
        "capabilities": {
            "unity_catalog": not s.is_local, "genie": genie_ok, "genie_reason": genie_reason, "lakebase": not s.is_local,
            "ai_functions": not s.is_local, "knowledge_graph": True, "metric_views": not s.is_local,
            "backend": "Databricks SQL warehouse (on behalf of user)" if not s.is_local else "Local DuckDB over the locally built lakehouse",
            "ops_store": "Lakebase Postgres" if not s.is_local else "Local SQLite / Postgres",
        },
    }


@app.get("/api/search")
def search(q: str = Query(..., min_length=1), b: AnalyticsBackend = Depends(get_backend), user: User = Depends(get_user)):
    """Entity search over the knowledge graph (secured nodes); LP personas only see their own investor nodes."""
    df = b.query("""SELECT node_id, node_type, node_key, label FROM {kg}.nodes_secured
                    WHERE layer = 'business' AND node_type IN ('Fund', 'Company', 'Borrower', 'Sponsor', 'Investor', 'Sector', 'Loan', 'Country')
                      AND (lower(label) LIKE :q OR lower(node_key) LIKE :q)
                    ORDER BY CASE WHEN lower(label) LIKE :p THEN 0 ELSE 1 END, length(label) LIMIT 30""",
                 {"q": f"%{q.lower()}%", "p": f"{q.lower()}%"})
    if user.is_demo and user.email in DEMO_LP_USERS:
        allowed = DEMO_LP_USERS[user.email]["investors"]
        if allowed != "*":
            df = df[(df["node_type"] != "Investor") | df["node_key"].isin(allowed)]
    return records(df)


@app.get("/api/define")
def define(term: str, b: AnalyticsBackend = Depends(get_backend), s: Settings = Depends(get_settings)):
    return semantics.define(b, s, term) or {"term": term, "definition": None}


@app.get("/api/metrics")
def metrics(tier: str | None = None, q: str = "", b: AnalyticsBackend = Depends(get_backend), s: Settings = Depends(get_settings)):
    """The metric registry: what the platform calculates, to which standard, and how it is verified."""
    return semantics.metric_catalog(b, s, tier, q)


@app.get("/api/metrics/{metric}")
def metric(metric: str, b: AnalyticsBackend = Depends(get_backend), s: Settings = Depends(get_settings)):
    r = semantics.metric_info(b, s, metric)
    if r is None:
        raise HTTPException(404, f"unknown metric {metric}")
    return r


@app.get("/api/explain")
def explain(metric: str, table: str, key: str = Query(..., description="JSON object of the row's grain keys"), b: AnalyticsBackend = Depends(get_backend),
            s: Settings = Depends(get_settings), user: User = Depends(get_user)):
    """Explain this number: data used, formula, calculation with the real numbers, worked example and lineage
    (response schema in server/explain.py)."""
    return explain_api.explain(b, s, user, metric, table, key)


@app.get("/api/glossary")
def glossary(q: str = "", b: AnalyticsBackend = Depends(get_backend), s: Settings = Depends(get_settings)):
    return semantics.glossary_search(b, s, q)


@app.get("/api/graph/neighbors")
def neighbors(node_id: str, b: AnalyticsBackend = Depends(get_backend), s: Settings = Depends(get_settings), user: User = Depends(get_user)):
    df, sql = semantics.graph_tool(b, s, "neighbors", node_id=node_id)
    if user.is_demo and user.email in DEMO_LP_USERS:
        # local emulation of kg.*_secured (on Databricks the views enforce this for the signed-in user)
        df = df[~df["neighbor_type"].isin(GP_INTERNAL_NODE_TYPES)]
        if DEMO_LP_USERS[user.email]["investors"] != "*":
            allowed = {f"Investor:{i}" for i in DEMO_LP_USERS[user.email]["investors"]}
            df = df[(df["neighbor_type"] != "Investor") | df["neighbor_id"].isin(allowed)]
    return {"neighbors": records(df), "sql": sql}


@app.get("/api/ontology")
def ontology(b: AnalyticsBackend = Depends(get_backend)):
    return {"classes": records(b.query("SELECT * FROM {kg}.ontology_classes")), "relations": records(b.query("SELECT * FROM {kg}.ontology_relations"))}


# ---------------------------------------------------------------------------------------------- SPA
DIST = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "frontend", "dist"))
if os.path.isdir(os.path.join(DIST, "assets")):
    app.mount("/assets", StaticFiles(directory=os.path.join(DIST, "assets")), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    index = os.path.join(DIST, "index.html")
    if path.startswith("api/"):
        return JSONResponse(status_code=404, content={"detail": "Not found"})
    candidate = os.path.join(DIST, path)
    if path and os.path.isfile(candidate) and os.path.commonpath([candidate, DIST]) == DIST:
        return FileResponse(candidate)
    if os.path.exists(index):
        return FileResponse(index)
    return JSONResponse({"detail": "Frontend not built. Run: cd frontend && npm install && npm run build"}, status_code=503)

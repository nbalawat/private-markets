"""Definitions, knowledge-graph tools and the Ask router.

Definitions: locally from the model files (pm_canonical); on Databricks from the semantic.* dictionary
tables written by notebooks/15 (the app bundle does not need the repo).

Graph tools: locally the SQL from pm_canonical.graph_queries runs on DuckDB; on Databricks the same
functions are called as Unity Catalog table functions (kg.<name>), which read row-secured views.

Ask: a deterministic tool router (intent -> governed tool) with Genie as the fallback on Databricks.
Every answer carries the tools used, the SQL, the path followed and the definitions - never free text alone.
"""

from __future__ import annotations

import os
import re
import sys
from functools import lru_cache

import pandas as pd

from pmapp.config import Settings

from .serialize import records

_SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
if os.path.isdir(os.path.join(_SRC, "pm_canonical")) and _SRC not in sys.path:
    sys.path.insert(0, _SRC)

GRAPH_PARAMS = {
    "neighbors": ["node_id", "as_of"],
    "lp_look_through": ["investor_id", "as_of"],
    "sponsor_exposure": ["as_of"],
    "obligor_overlap": ["as_of"],
    "sector_exposure_by_lp": ["sector", "as_of"],
    "explain_column": ["column_name"],
}
AS_OF_EDGE = {"lp_look_through": "HAS_STAKE_IN", "sector_exposure_by_lp": "HAS_STAKE_IN", "sponsor_exposure": "LENDS_TO",
              "obligor_overlap": "LENDS_TO", "neighbors": "HAS_STAKE_IN"}


@lru_cache(maxsize=1)
def _model():
    try:
        from pm_canonical import load_model

        return load_model()
    except Exception:  # noqa: BLE001
        return None


def define(backend, s: Settings, term: str) -> dict | None:
    term = (term or "").strip().lower()
    if not term:
        return None
    if s.is_local and _model() is not None:
        d = _model().define(term)
        if d is None:
            return None
        out = {"term": term, **{k: d.get(k) for k in ("definition", "unit", "formula", "vocabulary")}}
        r = _registry_local().get(term)
        if r:
            out |= {"standard": r.get("standard"), "tier": r.get("tier"), "family": r.get("family"), "verification_count": len(r.get("verified_by") or [])}
        return out
    df = backend.query("""SELECT column_name AS term, definition, unit, formula, vocabulary FROM {sem}.column_dictionary
                          WHERE column_name = :t AND defined LIMIT 1""", {"t": term})
    rows = records(df)
    return rows[0] if rows else None


@lru_cache(maxsize=1)
def _registry_local() -> dict[str, dict]:
    import yaml

    path = os.path.join(_SRC, "..", "model", "metrics.yaml")
    if not os.path.exists(path):
        return {}
    return {m["metric"]: m for m in yaml.safe_load(open(path))["metrics"]}


def metric_info(backend, s: Settings, metric: str) -> dict | None:
    """Registry entry: how a number is calculated, which standard it follows and how it is verified."""
    metric = (metric or "").strip().lower()
    if s.is_local:
        r = _registry_local().get(metric)
        if not r:
            return None
        return {k: r.get(k) for k in ("metric", "family", "kind", "tier", "definition", "unit", "formula", "standard", "gold_tables")} | {
            "verification_count": len(r.get("verified_by") or []), "verified_by": r.get("verified_by") or []}
    rows = records(backend.query("SELECT * FROM {sem}.metric_registry WHERE metric = :m LIMIT 1", {"m": metric}))
    if not rows:
        return None
    r = rows[0]
    r["verified_by"] = [x for x in (r.get("verified_by") or "").split(",") if x]
    return r


def metric_catalog(backend, s: Settings, tier: str | None = None, q: str = "") -> list[dict]:
    q = (q or "").strip().lower()
    if s.is_local:
        rows = [{k: m.get(k) for k in ("metric", "family", "kind", "tier", "unit", "standard")} | {"verification_count": len(m.get("verified_by") or [])}
                for m in _registry_local().values()]
    else:
        rows = records(backend.query("SELECT metric, family, kind, tier, unit, standard, verification_count FROM {sem}.metric_registry"))
    return [r for r in rows if (not tier or r["tier"] == tier) and (not q or q in r["metric"] or q in str(r.get("family", "")).lower())]


def glossary_search(backend, s: Settings, q: str, limit: int = 25) -> list[dict]:
    q = (q or "").strip().lower()
    if s.is_local and _model() is not None:
        terms = _model().glossary.get("terms", {})
        hits = [(k, v) for k, v in terms.items() if q in k or q in str(v.get("definition", "")).lower()]
        hits.sort(key=lambda kv: (not kv[0].startswith(q), kv[0]))
        return [{"term": k, "definition": v.get("definition"), "unit": v.get("unit"), "formula": v.get("formula")} for k, v in hits[:limit]]
    return records(backend.query("""SELECT term, definition, unit, formula FROM {sem}.glossary
                                    WHERE kind = 'term' AND (lower(term) LIKE :q OR lower(definition) LIKE :q) ORDER BY term LIMIT 25""", {"q": f"%{q}%"}))


# ------------------------------------------------------------------------------------- graph tools
def latest_as_of(backend, edge_type: str) -> str | None:
    df = backend.query("SELECT max(as_of_date) AS d FROM {kg}.edges_secured WHERE edge_type = :e", {"e": edge_type})
    v = df["d"].iloc[0] if len(df) else None
    return None if v is None or pd.isna(v) else str(v)[:10]


def graph_tool(backend, s: Settings, name: str, **params) -> tuple[pd.DataFrame, str]:
    if "as_of" in GRAPH_PARAMS[name] and not params.get("as_of"):
        params["as_of"] = latest_as_of(backend, AS_OF_EDGE.get(name, "HAS_STAKE_IN"))
    if s.is_local:
        from pm_canonical.graph_queries import function

        sql = function(name).bind("kg", **params)
        return backend.query(sql), sql
    args = ", ".join(f"CAST(:{p} AS DATE)" if p == "as_of" else f":{p}" for p in GRAPH_PARAMS[name])
    sql = f"SELECT * FROM {{kg}}.{name}({args})"
    return backend.query(sql, {p: params[p] for p in GRAPH_PARAMS[name]}), sql


# ------------------------------------------------------------------------------------------- Ask
SUGGESTIONS_LP = ["What is my look-through exposure by sector?", "Which borrowers am I exposed to through my credit funds?",
                  "What does DPI mean?", "Which of my funds trail public markets?"]
SUGGESTIONS_GP = ["Which sponsors are we most exposed to?", "Which obligors are financed by more than one fund?",
                  "Which LPs are most exposed to Technology?", "What does ytw mean?", "What is the TVPI of each buyout fund?"]


def _answer(text, tool=None, sql=None, df=None, path=None, definitions=None, chart=None):
    table = None
    if df is not None:
        table = {"columns": list(df.columns), "rows": records(df.head(200))}
    return {"answer": text, "tools": [{"name": tool, "sql": sql}] if tool else [], "table": table, "path": path or [],
            "definitions": definitions or [], "chart": chart}


def ask(backend, s: Settings, question: str, *, side: str, investor_ids: list[str] | None = None, investor_id: str | None = None,
        funds_latest: pd.DataFrame | None = None) -> dict:
    q = question.strip()
    ql = q.lower()
    sectors = [r for r in records(backend.query("SELECT DISTINCT label FROM {kg}.nodes_secured WHERE node_type = 'Sector'"))]
    sector = next((r["label"] for r in sectors if r["label"] and r["label"].lower() in ql), None)

    m = re.search(r"(?:what (?:is|does|are)|define|meaning of|explain)\s+(?:an?\s+|the\s+)?['\"]?([a-z0-9_ \-]+?)['\"]?(?:\s+mean)?\??$", ql)
    if m and not any(w in ql for w in ("exposure", "exposed", "sponsor", "overlap")):
        term = m.group(1).strip().replace(" ", "_").replace("-", "_")
        d = define(backend, s, term)
        if d:
            text = f"**{term}** — {d['definition']}" + (f" Formula: `{d['formula']}`." if d.get("formula") else "") + (f" Unit: {d['unit']}." if d.get("unit") else "")
            return _answer(text, "glossary.define", None, definitions=[d])

    if side == "lp" and ("exposure" in ql or "exposed" in ql or "look-through" in ql or "borrower" in ql):
        df, sql = graph_tool(backend, s, "lp_look_through", investor_id=investor_id)
        if df.empty:
            return _answer("No look-through exposure found for this investor at the latest quarter.", "kg.lp_look_through", sql)
        if sector:
            df = df[df["sector"] == sector]
        by = "asset_name" if "borrower" in ql else "sector"
        agg = df.groupby(by, dropna=False)["look_through_usd"].sum().sort_values(ascending=False).reset_index()
        total = df["look_through_usd"].sum()
        top = agg.iloc[0] if len(agg) else None
        text = (f"Your look-through exposure{' to ' + sector if sector else ''} is **${total / 1e6:,.1f}m** across {df['fund_id'].nunique()} fund(s)"
                + (f"; largest {by.replace('_', ' ')}: **{top[by]}** (${top['look_through_usd'] / 1e6:,.1f}m)." if top is not None else "."))
        return _answer(text, "kg.lp_look_through", sql, agg, ["Investor", "HAS_STAKE_IN → Fund", "INVESTED_IN / LENDS_TO → Company / Borrower", "IN_SECTOR → Sector"],
                       chart={"type": "bar", "x": by, "y": "look_through_usd"})

    if side == "gp" and "sponsor" in ql:
        df, sql = graph_tool(backend, s, "sponsor_exposure")
        df = df.sort_values("exposure_usd", ascending=False)
        top = df.iloc[0]
        return _answer(f"Largest sponsor exposure: **{top['sponsor']}** — ${top['exposure_usd'] / 1e6:,.1f}m across {int(top['borrowers'])} borrower(s) in "
                       f"{int(top['funds'])} fund(s); {len(df)} sponsors in total.", "kg.sponsor_exposure", sql, df,
                       ["Fund", "LENDS_TO → Borrower", "SPONSORED_BY → Sponsor", "SAME_FIRM_AS → our GP?"], chart={"type": "bar", "x": "sponsor", "y": "exposure_usd"})

    if side == "gp" and any(w in ql for w in ("overlap", "more than one fund", "multiple funds", "equity and debt", "same company")):
        df, sql = graph_tool(backend, s, "obligor_overlap")
        n_multi = int((df["overlap_type"] == "MULTI_FUND_OBLIGOR").sum()) if len(df) else 0
        n_both = int((df["overlap_type"] == "EQUITY_AND_DEBT").sum()) if len(df) else 0
        return _answer(f"**{n_multi}** obligor(s) are financed by more than one fund and **{n_both}** compan(ies) appear in both the equity and the credit book.",
                       "kg.obligor_overlap", sql, df.sort_values("exposure_usd", ascending=False) if len(df) else df,
                       ["Fund", "LENDS_TO → Borrower ← LENDS_TO", "Company SAME_ENTITY_AS Borrower"])

    if side == "gp" and sector and ("lp" in ql or "investor" in ql):
        df, sql = graph_tool(backend, s, "sector_exposure_by_lp", sector=sector)
        df = df.sort_values("total_usd", ascending=False)
        top = df.iloc[0]
        return _answer(f"Most exposed to {sector}: **{top['investor_name']}** with ${top['total_usd'] / 1e6:,.1f}m look-through "
                       f"(equity ${top['equity_usd'] / 1e6:,.1f}m, credit ${top['credit_usd'] / 1e6:,.1f}m).", "kg.sector_exposure_by_lp", sql, df,
                       ["Investor", "HAS_STAKE_IN → Fund", "INVESTED_IN / LENDS_TO → asset", f"IN_SECTOR → {sector}"],
                       chart={"type": "bar", "x": "investor_name", "y": "total_usd"})

    metric = next((k for k in ("tvpi", "irr", "dpi", "rvpi", "ks_pme", "nav") if re.search(rf"\b{k.replace('_', '[ -_]?')}\b", ql)), None)
    if metric and funds_latest is not None and not funds_latest.empty:
        df = funds_latest
        for sub in ("buyout", "growth", "venture", "secondaries", "direct lending", "mezzanine", "opportunistic"):
            if sub in ql:
                df = df[df["sub_strategy"].str.lower().str.replace("_", " ") == sub]
        if "credit" in ql:
            df = df[df["strategy"] == "PRIVATE_CREDIT"]
        elif "equity" in ql:
            df = df[df["strategy"] == "PRIVATE_EQUITY"]
        if "trail" in ql or "below" in ql or "underperform" in ql:
            df = df[pd.to_numeric(df["ks_pme"], errors="coerce") < 1.0]
        cols = [c for c in ("fund_id", "fund_name", "sub_strategy", "vintage_year", metric, "irr", "tvpi", "dpi", "ks_pme") if c in df.columns]
        out = df[list(dict.fromkeys(cols))].sort_values(metric, ascending=False)
        d = define(backend, s, metric)
        return _answer(f"{len(out)} fund(s) — {metric.upper()} at the latest quarter.", "metric.funds_latest", "consumption.fund_performance (latest per fund)",
                       out, definitions=[d] if d else [], chart={"type": "bar", "x": "fund_name", "y": metric})

    if not s.is_local and s.genie_space_id:
        return {"answer": None, "fallback": "genie", "tools": [], "table": None, "path": [], "definitions": [], "chart": None}
    return _answer("I can answer exposure, sponsor, overlap, definition and fund-metric questions with governed tools. Try one of the suggestions.",
                   None, definitions=[]) | {"suggestions": SUGGESTIONS_LP if side == "lp" else SUGGESTIONS_GP}

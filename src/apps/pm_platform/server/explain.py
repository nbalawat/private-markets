"""Explain this number: what data, which formula, how it was computed, with the real numbers.

``GET /api/explain?metric=<column>&table=<gold table>&key=<JSON of the row's grain keys>``

e.g. ``/api/explain?metric=irr&table=fund_performance_quarterly&key={"fund_id":"F001","as_of_date":"2026-09-30","currency_basis":"USD","benchmark_code":"US_LARGE_CAP_TR"}``

Every explanation is generated from the data behind the specific value: the stored gold value, the
silver rows it was computed from (each carrying its canonical lineage: client feed, landed file,
mapping version) and a recomputation with the same formulas the pipeline runs (``explain_math``,
verified against ``pm_analytics``). Prose is limited to labels; every number comes from the data.

Response schema (JSON)
----------------------
::

    {
      "metric":      str,                      # gold column, e.g. "irr"
      "table":       str,                      # gold table, e.g. "fund_performance_quarterly"
      "key":         {col: value},             # the grain keys the row was looked up by (normalised)
      "row_label":   str,                      # human label of the row, e.g. "Halcyon Crest Buyout III (F001) at 2026-09-30, USD, US_LARGE_CAP_TR"
      "value":       number|str|bool|null,     # the value stored in gold (what the UI shows)
      "unit":        str|null,                 # registry unit (multiple, rate, currency_amount, ratio, bps, years, count, ...)
      "definition":  str|null,                 # registry / glossary definition
      "formula":     str|null,                 # registry formula
      "standard":    str|null,                 # standard followed (ILPA, GIPS, Kaplan-Schoar, ...)
      "family":      str|list|null, "kind": str|null, "tier": str|null,   # registry classification
      "explainer":   "specialised"|"generic",  # specialised = recomputed from the raw inputs behind the row
      "method":      str,                      # one line: how this explanation was produced
      "inputs": [                              # the input values the number was computed from
        {"label": str, "column": str|null, "value": any, "unit": str|null, "definition": str|null,
         "source": {"table": str,              # e.g. "silver.fact_fund_cash_flow" / "gold.loan_metrics_quarterly"
                    "feed": str|null,          # client bronze feed(s) the canonical rows were mapped from ("a; b" when several)
                    "file": str|null,          # landed source file ("<n> files: f1; f2; ..." when several)
                    "mapping_version": str|null,
                    "canonical": str|null,     # canonical entity, e.g. "canonical.fund_transaction"
                    "rows": int,               # number of source rows behind the value
                    "key": {col: value}|null,  # the source row's key when a single row
                    "derived": bool}}          # true when the input is itself computed in gold (see steps)
      ],
      "input_rows": {                          # contributing rows, e.g. "cash_flows", "loans", "peer_cohort", "projected_cash_flows"
        name: {"columns": [str], "rows": [{col: value}], "row_count": int, "truncated": bool,   # rows capped at 200
               "note": str|null, "source": {"table": str, "feed": str|null, "file": str|null, "rows": int}}
      },
      "steps": [{"label": str, "expression_with_numbers": str, "result": any}],   # the calculation with real numbers
      "recomputed":  any|null,                 # value recomputed in this request (null when not recomputable)
      "matches":     bool|null,                # recomputed equals the stored value within tolerance (null: not recomputed)
      "tolerance":   {"absolute": 1e-6, "relative": 1e-6, "rule": str},
      "example":     {"id": str, "title": str, "description": str, "inputs": {...}, "steps": [...], "result": {...},
                      "generated_by": str},   # round-number worked example of the metric family (model/metric_examples.yaml)
      "lineage": [                             # canonical entity -> silver -> gold paths behind the row
        {"path": [str], "canonical": str|null, "silver": str|null, "gold": str, "feeds": [str], "files": [str],
         "mapping_versions": [str], "rows": int}
      ],
      "notes": [str]
    }

Errors: 400 bad key / table not registered for the metric, 403 not entitled, 404 unknown metric / no row.

Entitlements (same rules as the portal endpoints): GP staff may explain any row, except investor-level
rows (lp_* marts) which need an approver role (ADMIN / INVESTOR_RELATIONS), as on /api/gp/investors.
LP users may explain rows of investors they are entitled to, and fund / deal / loan rows of funds those
investors are committed to; firm-wide and cross-fund marts are GP-only. GP-internal documents (board
commentary) and raw source records never appear in an LP's explanation.

Databricks: the explain queries read ``{gold}`` / ``{silver}`` (``<catalog>.gold`` / ``<catalog>.silver``) on
behalf of the user, so the user (or the app principal, for an LP portal deployment) needs SELECT on them;
the app-level entitlement checks above apply in addition. The recomputation kernel ``explain_math`` is
part of the app bundle (it does not need ``src/pm_analytics``); worked examples are read from
``model/metric_examples.yaml`` or its bundled copy ``server/metric_examples.json``.
"""

from __future__ import annotations

import ast
import json
import math
import os
import re
from dataclasses import dataclass
from functools import lru_cache

import pandas as pd
from fastapi import HTTPException

from pmapp.config import Settings
from pmapp.identity import DEMO_GP_USERS, DEMO_LP_USERS, User, resolve_gp_context, resolve_lp_context

from . import explain_math as M
from . import semantics
from .explain_tables import RECOMPUTERS, nz
from .serialize import records, value

TOL_ABS = 1e-6
TOL_REL = 1e-6
ROW_CAP = 200
LINEAGE_COLS = ("_source_feed", "_source_file", "_mapping_version")

# grain keys of every gold mart (the explain key must name all of them)
GRAIN = {
    "fund_performance_quarterly": ["fund_id", "as_of_date", "currency_basis", "benchmark_code"],
    "fund_gross_performance_quarterly": ["fund_id", "as_of_date"],
    "fund_gross_to_net": ["fund_id", "as_of_date"],
    "fund_peer_ranking": ["fund_id", "as_of_date"],
    "fund_nav_bridge_quarterly": ["fund_id", "as_of_date"],
    "fund_cash_flow_jcurve": ["fund_id", "quarter_end"],
    "firm_aum_quarterly": ["as_of_date", "strategy", "sub_strategy"],
    "nav_restatement_analysis": ["fund_id", "period_end_date"],
    "investment_performance_quarterly": ["investment_id", "as_of_date"],
    "investment_performance_current": ["investment_id"],
    "portfolio_company_kpis_quarterly": ["company_id", "period_end_date", "investment_id"],
    "fund_portfolio_risk": ["fund_id"],
    "fund_exposure_quarterly": ["fund_id", "as_of_date", "dimension", "dimension_value"],
    "loan_metrics_quarterly": ["loan_id", "as_of_date"],
    "loan_performance_quarterly": ["loan_id", "as_of_date"],
    "credit_default_events": ["loan_id"],
    "credit_portfolio_quarterly": ["fund_id", "as_of_date"],
    "credit_return_attribution_quarterly": ["fund_id", "as_of_date"],
    "credit_vintage_loss_curve": ["sub_strategy", "origination_vintage", "quarters_since_origination"],
    "credit_rating_migration": ["from_year", "from_rating", "to_state"],
    "covenant_monitoring": ["loan_id", "covenant_type"],
    "lp_fund_performance_quarterly": ["investor_id", "fund_id", "as_of_date"],
    "lp_portfolio_performance_quarterly": ["investor_id", "portfolio_scope", "as_of_date"],
    "lp_look_through_exposure": ["investor_id", "as_of_date", "dimension", "dimension_value"],
    "lp_liquidity_quarterly": ["investor_id", "as_of_date"],
    "fund_cash_flow_forecast": ["fund_id", "forecast_quarter_end"],
    "lp_cash_flow_forecast": ["investor_id", "fund_id", "forecast_quarter_end"],
    "loan_pd_predictions": ["loan_id", "as_of_date"],
    "dq_scorecard": ["control"],
}
LATEST_BY = {"dq_scorecard": "run_at"}  # several runs: explain the latest
OPTIONAL_KEYS = {"portfolio_company_kpis_quarterly": {"investment_id"}}  # NULL when the company has no deal row
LABEL_COLS = ("fund_name", "investor_name", "company_name", "borrower_name")

# silver table -> canonical entity it is conformed from
SILVER_CANONICAL = {
    "dim_fund": "fund", "dim_investor": "investor", "fact_commitment": "commitment", "fact_fund_cash_flow": "fund_transaction",
    "fact_investor_cash_flow": "investor_transaction", "fund_nav_report_history": "fund_nav_report", "fact_fund_nav": "fund_nav_report",
    "fact_capital_account": "capital_account_statement", "fact_carried_interest_payment": "carried_interest_payment", "dim_borrower": "borrower",
    "dim_loan_facility": "loan_facility", "dim_loan_facility_history": "loan_facility", "fact_loan_position": "loan_position", "fact_loan_transaction": "loan_transaction",
    "fact_borrower_financials": "borrower_financials", "fact_covenant_test": "covenant_test", "ref_sector": "sector", "ref_country": "country",
    "ref_index": "market_index", "market_index_level_daily": "index_level", "market_reference_rate_monthly": "reference_rate",
    "market_fx_rate_monthly": "fx_rate", "market_peer_benchmark": "peer_benchmark", "dim_company": "portfolio_company", "fact_investment": "investment",
    "fact_investment_transaction": "investment_transaction", "fact_company_financials": "company_financials", "fact_valuation": "valuation",
    "fact_board_commentary": "board_document",
}
# gold mart -> the silver tables it is built from (static lineage for marts built on marts)
GOLD_UPSTREAM = {
    "fund_performance_quarterly": ["fact_fund_cash_flow", "fact_fund_nav", "dim_fund", "market_index_level_daily", "market_fx_rate_monthly"],
    "fund_exposure_quarterly": ["fact_valuation", "dim_company", "fact_loan_position", "dim_loan_facility", "dim_borrower"],
    "loan_metrics_quarterly": ["fact_loan_position", "dim_loan_facility", "dim_borrower", "market_reference_rate_monthly", "fact_borrower_financials", "fact_covenant_test"],
    "investment_performance_current": ["fact_investment_transaction", "fact_valuation", "fact_investment", "fact_company_financials", "dim_company"],
    "credit_portfolio_quarterly": ["fact_loan_position", "fact_loan_transaction"],
    "credit_return_attribution_quarterly": ["fact_loan_position", "fact_loan_transaction"],
    "credit_default_events": ["fact_loan_position", "fact_loan_transaction"],
    "fund_cash_flow_forecast": ["fact_fund_cash_flow", "fact_fund_nav", "dim_fund"],
}
GP_ONLY_TABLES = {"firm_aum_quarterly", "credit_vintage_loss_curve", "credit_rating_migration", "dq_scorecard"}
INVESTOR_TABLES = {t for t, g in GRAIN.items() if "investor_id" in g}
GP_INTERNAL_SOURCES = {"silver.fact_board_commentary"}
LP_HIDDEN_COLUMNS = {"source_record"}

_SRC = semantics._SRC
_REPO = os.path.abspath(os.path.join(_SRC, ".."))


# ------------------------------------------------------------------------------------ registry
def registry(b, s: Settings) -> dict[str, dict]:
    if s.is_local:
        return semantics._registry_local()
    return _registry_remote(b)


_REMOTE: dict = {}


def _registry_remote(b) -> dict[str, dict]:
    if "r" not in _REMOTE:
        rows = records(b.query("SELECT * FROM {sem}.metric_registry"))
        for r in rows:
            gt = r.get("gold_tables")
            r["gold_tables"] = gt if isinstance(gt, list) else [x.strip() for x in str(gt or "").split(",") if x.strip()]
        _REMOTE["r"] = {r["metric"]: r for r in rows}
    return _REMOTE["r"]


@lru_cache(maxsize=1)
def examples() -> dict:
    """Worked examples (generated by tools/build_metric_examples.py)."""
    for p in (os.path.join(_REPO, "model", "metric_examples.yaml"), os.path.join(os.path.dirname(__file__), "metric_examples.json")):
        if os.path.exists(p):
            if p.endswith(".json"):
                return json.load(open(p))
            import yaml

            return yaml.safe_load(open(p))
    return {"examples": {}, "metric_example": {}}


def example_for(metric: str) -> dict | None:
    ex = examples()
    eid = (ex.get("metric_example") or {}).get(metric)
    if not eid:
        return None
    return {"id": eid, **ex["examples"][eid]}


_DEFS: dict = {}


def define(b, s: Settings, term: str | None) -> dict:
    if not term:
        return {}
    k = (s.mode, term)
    if k not in _DEFS:
        try:
            _DEFS[k] = semantics.define(b, s, term) or {}
        except Exception:  # noqa: BLE001 - a missing definition never breaks an explanation
            _DEFS[k] = {}
    return _DEFS[k]


# --------------------------------------------------------------------------------- entitlements
@dataclass
class Access:
    kind: str  # gp | lp
    investors: set | None = None  # None = every investor
    funds: set | None = None  # None = every fund
    sees_investors: bool = True


def resolve_access(user: User, b, s: Settings) -> Access:
    if s.experience != "lp" and (not user.is_demo or user.email in DEMO_GP_USERS):
        gp = resolve_gp_context(user, b)
        if gp.allowed:
            return Access("gp", sees_investors=gp.sees_all_investors)
    if s.experience != "gp" and (not user.is_demo or user.email in DEMO_LP_USERS):
        lp = resolve_lp_context(user, b)
        if lp.investors:
            if lp.is_gp_preview:
                return Access("lp", None, None, True)
            from pmapp.backends import in_clause

            clause, params = in_clause("i", lp.investor_ids)
            funds = set(b.query(f"SELECT DISTINCT fund_id FROM {{cons}}.lp_commitments WHERE investor_id IN {clause}", params)["fund_id"])
            return Access("lp", set(lp.investor_ids), funds, False)
    raise HTTPException(403, "Not entitled to explain platform data")


def _check_key(acc: Access, table: str, key: dict) -> None:
    if acc.kind == "gp":
        if table in INVESTOR_TABLES and not acc.sees_investors:
            raise HTTPException(403, "Investor-level data requires an ADMIN or INVESTOR_RELATIONS role")
        return
    if table in GP_ONLY_TABLES:
        raise HTTPException(403, "Firm-wide and cross-fund analytics are available to GP staff only")
    if acc.investors is not None and key.get("investor_id") is not None and key["investor_id"] not in acc.investors:
        raise HTTPException(403, "Not entitled to this investor")
    if acc.funds is not None and key.get("fund_id") is not None and "investor_id" not in key and key["fund_id"] not in acc.funds:
        raise HTTPException(403, "Not entitled to this fund")


def _check_row(acc: Access, table: str, row: dict) -> None:
    if acc.kind == "gp" or acc.investors is None:
        return
    if row.get("investor_id") is not None:
        if row["investor_id"] not in acc.investors:
            raise HTTPException(403, "Not entitled to this investor")
        return
    if row.get("fund_id") is None or row["fund_id"] not in acc.funds:
        raise HTTPException(403, "Not entitled to this fund")


# ------------------------------------------------------------------------------- explain context
def _joined(values, cap: int = 3) -> str | None:
    v = sorted({str(x) for x in values if nz(x) is not None})
    if not v:
        return None
    return "; ".join(v) if len(v) <= cap else "; ".join(v[:cap]) + f"; ... ({len(v)} in total)"


class ExplainContext:
    """What a recomputer reads and writes (see explain_tables)."""

    def __init__(self, b, s: Settings, table: str, row: dict, lp_view: bool):
        self.b, self.s, self.table, self.row, self.lp_view = b, s, table, row, lp_view
        self.calc: dict = {}
        self.steps: dict = {}
        self.inputs: dict = {}
        self.notes: list[str] = []
        self.input_rows: dict = {}
        self.col_source: dict = {}
        self._dfs: dict = {}
        self._lineage: dict = {}

    # -------------------------------------------------------------- data access
    def rows(self, name, layer, table, where, params, order=None, limit=None, cols="*", keep=True) -> pd.DataFrame:
        sql = f"SELECT {cols} FROM {{{layer}}}.{table} WHERE {where}" + (f" ORDER BY {order}" if order else "") + (f" LIMIT {int(limit)}" if limit else "")
        df = self.b.query(sql, params)
        self._dfs[name] = df
        self.track_lineage(layer, table, df)
        if keep:
            self.add_rows(name, df, layer, table)
        return df

    def rows_df(self, name) -> pd.DataFrame:
        return self._dfs.get(name, pd.DataFrame())

    @staticmethod
    def one(df) -> dict:
        if df is None or len(df) == 0:
            return {}
        return {k: nz(v) for k, v in df.iloc[0].items()}

    def track_lineage(self, layer, table, df) -> None:
        e = self._lineage.setdefault((layer, table), {"feeds": set(), "files": set(), "versions": set(), "rows": 0})
        if df is None:
            return
        e["rows"] += int(len(df))
        if layer == "silver" and len(df):
            for col, k in (("_source_feed", "feeds"), ("_source_file", "files"), ("_mapping_version", "versions")):
                if col in df.columns:
                    e[k].update(str(x) for x in df[col].dropna().unique())

    def add_rows(self, name, df, layer, table, note=None, lineage_df=None) -> None:
        if df is None:
            df = pd.DataFrame()
        if lineage_df is not None:
            self.track_lineage(layer, table, lineage_df.iloc[0:0])  # registers the table; counts come from rows()
        src = self.agg_source(layer, table, df)
        cols = [c for c in df.columns if not (self.lp_view and c in LP_HIDDEN_COLUMNS) and c != "_ingested_at" and not c.startswith("_obs")]
        self.input_rows[name] = {"columns": cols, "rows": records(df[cols].head(ROW_CAP)) if len(df) else [], "row_count": int(len(df)),
                                 "truncated": len(df) > ROW_CAP, "note": note, "source": {k: src[k] for k in ("table", "feed", "file", "rows")}}

    def add_table(self, name, df, note) -> None:
        self.input_rows[name] = {"columns": list(df.columns), "rows": records(df.head(ROW_CAP)), "row_count": int(len(df)), "truncated": len(df) > ROW_CAP,
                                 "note": note, "source": {"table": f"computed from {self.table} inputs", "feed": None, "file": None, "rows": int(len(df))}}

    # -------------------------------------------------------------- sources & inputs
    def single_source(self, layer, table, df) -> dict:
        if df is None or len(df) == 0:
            return self.derived(f"no {layer}.{table} row")
        r = df.iloc[0]
        key_cols = [c for c in df.columns if c.endswith("_id") or c in ("as_of_date", "period_end_date", "valuation_date", "month_end", "calendar_date", "test_date",
                                                                         "covenant_type", "rate_code", "currency", "index_code")][:4]
        src = {"table": f"{layer}.{table}", "canonical": f"canonical.{SILVER_CANONICAL[table]}" if layer == "silver" and table in SILVER_CANONICAL else None,
               "feed": nz(r.get("_source_feed")), "file": nz(r.get("_source_file")), "mapping_version": nz(r.get("_mapping_version")), "rows": 1,
               "key": {c: value(r[c]) for c in key_cols}, "derived": layer == "gold"}
        for c in df.columns:
            self.col_source.setdefault(c, src)
        return src

    def agg_source(self, layer, table, df) -> dict:
        n = 0 if df is None else int(len(df))
        files = df["_source_file"].dropna().unique() if n and "_source_file" in df.columns else []
        return {"table": f"{layer}.{table}", "canonical": f"canonical.{SILVER_CANONICAL[table]}" if layer == "silver" and table in SILVER_CANONICAL else None,
                "feed": _joined(df["_source_feed"]) if n and "_source_feed" in df.columns else None,
                "file": (files[0] if len(files) == 1 else f"{len(files)} files: {_joined(files)}") if len(files) else None,
                "mapping_version": _joined(df["_mapping_version"]) if n and "_mapping_version" in df.columns else None, "rows": n, "key": None,
                "derived": layer == "gold"}

    def derived(self, description) -> dict:
        return {"table": f"gold.{self.table}", "canonical": None, "feed": None, "file": None, "mapping_version": None, "rows": 0, "key": None, "derived": True,
                "description": description}

    def inp(self, label, val, source, column=None) -> dict:
        d = define(self.b, self.s, column) if column else {}
        return {"label": label, "column": column, "value": value(val), "unit": d.get("unit"), "definition": d.get("definition"), "source": source}

    # -------------------------------------------------------------- lineage
    def lineage(self) -> list[dict]:
        out = []
        target = f"gold.{self.table}"
        for (layer, table), e in self._lineage.items():
            if layer == "silver":
                can = f"canonical.{SILVER_CANONICAL[table]}" if table in SILVER_CANONICAL else None
                path = [p for p in (can, f"silver.{table}", target) if p]
                out.append({"path": path, "canonical": can, "silver": f"silver.{table}", "gold": target, "feeds": sorted(e["feeds"]), "files": sorted(e["files"])[:50],
                            "mapping_versions": sorted(e["versions"]), "rows": e["rows"]})
            elif table != self.table:
                ups = GOLD_UPSTREAM.get(table, [])
                first = ups[0] if ups else None
                can = f"canonical.{SILVER_CANONICAL[first]}" if first in SILVER_CANONICAL else None
                path = [p for p in (can, f"silver.{first}" if first else None, f"gold.{table}", target) if p]
                out.append({"path": path, "canonical": can, "silver": f"silver.{first}" if first else None, "gold": target, "via": f"gold.{table}",
                            "also_from": [f"silver.{u}" for u in ups[1:]], "feeds": [], "files": [], "mapping_versions": [], "rows": e["rows"]})
        return out


# --------------------------------------------------------------------------- generic explainer
_IDENT = re.compile(r"\b[a-z_][a-z0-9_]*\b")
_AGG = ("sum(", "avg(", "count(", "xirr", " over ", "running", " where ", "p(", "max(", "min(", "percentile", "stddev", "{", "per ", " on ", "_t", "i_t")


def formula_identifiers(formula: str | None, row: dict, metric: str) -> list[str]:
    if not formula:
        return []
    seen = []
    for t in _IDENT.findall(formula):
        if t in row and t != metric and t not in seen:
            seen.append(t)
    return seen


class _Unknown(Exception):
    pass


def _coalesce(*a):
    return next((x for x in a if x is not None), None)


_FN = {
    "coalesce": _coalesce,
    "greatest": lambda *a: max([x for x in a if x is not None], default=None),
    "least": lambda *a: min([x for x in a if x is not None], default=None),
    "abs": lambda x: None if x is None else abs(x),
    "ln": lambda x: math.log(x) if x is not None and x > 0 else None,
    "exp": lambda x: None if x is None else math.exp(x),
    "floor": lambda x: None if x is None else math.floor(x),
    "months_between": M.months_between,
}


def _ev(node, env):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id not in env:
            raise _Unknown(node.id)
        return env[node.id]
    if isinstance(node, ast.UnaryOp):
        v = _ev(node.operand, env)
        if v is None:
            return None
        if isinstance(node.op, ast.Not):
            return not v
        if isinstance(node.op, ast.USub):
            return -v
        if isinstance(node.op, ast.UAdd):
            return +v
        raise _Unknown("unary")
    if isinstance(node, ast.BinOp):
        a, c = _ev(node.left, env), _ev(node.right, env)
        if a is None or c is None:
            return None
        if isinstance(a, bool) or isinstance(c, bool):
            a, c = float(a), float(c)
        op = node.op
        if isinstance(op, ast.Add):
            return a + c
        if isinstance(op, ast.Sub):
            return a - c
        if isinstance(op, ast.Mult):
            return a * c
        if isinstance(op, ast.Div):
            return None if c == 0 else a / c
        if isinstance(op, ast.Pow):
            try:
                return a ** c
            except (OverflowError, ZeroDivisionError, ValueError):
                return None
        raise _Unknown("binop")
    if isinstance(node, ast.BoolOp):
        vals = [_ev(v, env) for v in node.values]
        if any(v is None for v in vals):
            return None
        return all(vals) if isinstance(node.op, ast.And) else any(vals)
    if isinstance(node, ast.Compare):
        a = _ev(node.left, env)
        if len(node.ops) != 1:
            raise _Unknown("chain")
        c = _ev(node.comparators[0], env)
        if a is None or c is None:
            return None
        op = node.ops[0]
        return {ast.Lt: a < c, ast.LtE: a <= c, ast.Gt: a > c, ast.GtE: a >= c, ast.Eq: a == c, ast.NotEq: a != c}[type(op)] if type(op) in (
            ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Eq, ast.NotEq) else (_ for _ in ()).throw(_Unknown("cmp"))
    if isinstance(node, ast.IfExp):
        t = _ev(node.test, env)
        return _ev(node.body, env) if t else _ev(node.orelse, env)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FN and not node.keywords:
        return _FN[node.func.id](*[_ev(a, env) for a in node.args])
    raise _Unknown(type(node).__name__)


def evaluate_formula(formula: str | None, env: dict):
    """Evaluate a registry formula on the row's own values when it is a plain expression of sibling columns.
    Returns (evaluated, result); aggregates / XIRR / descriptive formulas are not evaluated."""
    if not formula:
        return False, None
    fl = f" {formula.lower()} "
    if any(m in fl for m in _AGG):
        return False, None
    expr = formula
    m = re.fullmatch(r"\s*([^?]+?)\s*\?\s*([^:]+?)\s*:\s*(.+?)\s*", expr)
    if m:
        expr = f"({m.group(2)}) if ({m.group(1)}) else ({m.group(3)})"
    expr = re.sub(r"\bAND\b", " and ", expr)
    expr = re.sub(r"\bOR\b", " or ", expr)
    expr = re.sub(r"\bNOT\b", " not ", expr)
    expr = expr.replace("<>", "!=").replace("^", "**")
    expr = re.sub(r"(?<![<>!=])=(?!=)", "==", expr)
    try:
        tree = ast.parse(expr.strip(), mode="eval")
        return True, _ev(tree.body, env)
    except (_Unknown, SyntaxError, TypeError, ValueError, ZeroDivisionError, OverflowError, KeyError):
        return False, None


def substitute(formula: str, env: dict) -> str:
    def rep(m):
        t = m.group(0)
        if t in env:
            v = env[t]
            return _fmt(v)
        return t

    return _IDENT.sub(rep, formula)


def _fmt(v) -> str:
    from .explain_tables import f

    return f(v)


# ------------------------------------------------------------------------------------- compare
def close(a, b) -> bool:
    a, b = value(a), value(b)
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, bool) or isinstance(b, bool):
        try:
            return bool(a) == bool(b)
        except (TypeError, ValueError):
            return False
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) <= TOL_ABS + TOL_REL * abs(float(b))
    return str(a)[:10] == str(b)[:10] if re.match(r"\d{4}-\d{2}-\d{2}", str(a)) and re.match(r"\d{4}-\d{2}-\d{2}", str(b)) else str(a) == str(b)


# ------------------------------------------------------------------------------------- lookup
def _norm_key_value(v):
    if isinstance(v, bool):
        return str(v).lower()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    s = str(v)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}.*", s):
        return s[:10]
    return s


def fetch_row(b, table: str, key: dict) -> dict:
    grain = GRAIN[table]
    where, params = [], {}
    for i, k in enumerate(grain):
        if k not in key:
            continue
        if key[k] is None:
            where.append(f"{k} IS NULL")
        elif re.fullmatch(r"\d{4}-\d{2}-\d{2}", _norm_key_value(key[k])):
            where.append(f"CAST({k} AS DATE) = CAST(:k{i} AS DATE)")
            params[f"k{i}"] = _norm_key_value(key[k])
        else:
            where.append(f"CAST({k} AS STRING) = :k{i}")
            params[f"k{i}"] = _norm_key_value(key[k])
    order = f" ORDER BY {LATEST_BY[table]} DESC" if table in LATEST_BY else ""
    df = b.query(f"SELECT * FROM {{gold}}.{table} WHERE {' AND '.join(where)}{order} LIMIT 3", params)
    if df.empty:
        raise HTTPException(404, f"No {table} row for key {key}")
    if len(df) > 1 and table not in LATEST_BY:
        raise HTTPException(400, f"Key {key} matches several {table} rows; give all of {grain}")
    return {k: nz(v) for k, v in df.iloc[0].items()}


def _row_label(table: str, row: dict) -> str:
    who = next((f"{row[c]} ({row.get(c.replace('_name', '_id'))})" for c in LABEL_COLS if row.get(c)), None)
    keys = [str(value(row.get(k))) for k in GRAIN[table] if row.get(k) is not None and not (who and k.replace("_id", "_name") in row and k.endswith("_id"))]
    return ", ".join([who] + keys if who else keys)


# --------------------------------------------------------------------------------------- main
def explain(b, s: Settings, user: User, metric: str, table: str, key_json: str) -> dict:
    metric = (metric or "").strip().lower()
    reg = registry(b, s)
    entry = reg.get(metric)
    if entry is None:
        raise HTTPException(404, f"Unknown metric {metric}")
    if table not in (entry.get("gold_tables") or []):
        raise HTTPException(400, f"{metric} is not published in {table}; registered tables: {entry.get('gold_tables')}")
    if table not in GRAIN:
        raise HTTPException(400, f"No grain registered for {table}")
    try:
        key = json.loads(key_json) if isinstance(key_json, str) else dict(key_json)
        assert isinstance(key, dict)
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "key must be a JSON object of the row's grain keys") from None
    unknown = set(key) - set(GRAIN[table])
    missing = [k for k in GRAIN[table] if k not in key and k not in OPTIONAL_KEYS.get(table, set())]
    if unknown or missing:
        raise HTTPException(400, f"key for {table} must give {GRAIN[table]}" + (f"; missing {missing}" if missing else "") + (f"; unknown {sorted(unknown)}" if unknown else ""))
    acc = resolve_access(user, b, s)
    _check_key(acc, table, key)
    row = fetch_row(b, table, key)
    _check_row(acc, table, row)
    lp_view = acc.kind == "lp"

    ctx = ExplainContext(b, s, table, row, lp_view)
    rc = RECOMPUTERS.get(table)
    if rc is not None:
        try:
            rc(ctx)
        except HTTPException:
            raise
        except Exception as e:  # noqa: BLE001 - degrade to the generic explanation, never hide the failure
            ctx.notes.append(f"Recomputation from raw inputs failed ({type(e).__name__}: {str(e)[:200]}); generic explanation shown.")
            ctx.calc.clear()
    stored = row.get(metric)
    formula = entry.get("formula")
    env = {k: v for k, v in row.items()}
    idents = formula_identifiers(formula, row, metric)

    if metric in ctx.calc:
        explainer = "specialised"
        recomputed = ctx.calc[metric]
        steps = ctx.steps.get(metric) or []
        inputs = ctx.inputs.get(metric) or []
        method = "Recomputed from the raw inputs behind this row (silver rows with canonical lineage, or the contributing gold rows) with the pipeline's formulas."
    else:
        explainer = "generic"
        ok, res = evaluate_formula(formula, env)
        recomputed = res if ok else None
        steps, inputs = [], []
        method = ("Formula evaluated on the sibling values of the same gold row." if ok else
                  "Shown with its registry definition, the input values of the same gold row and its lineage (not independently recomputable here).")
    if not inputs:
        for c in idents:
            src = ctx.col_source.get(c) or ctx.derived(f"{c} (column of the same gold row)")
            inputs.append(ctx.inp(c, row.get(c), src, column=c))
    if not inputs:
        src = ctx.col_source.get(metric)
        if src is None:
            lin = ctx.lineage()
            first = next((e for e in lin if e.get("feeds")), lin[0] if lin else None)
            src = ({"table": first["silver"] or first["gold"], "canonical": first.get("canonical"), "feed": _joined(first["feeds"]), "file": _joined(first["files"]),
                    "mapping_version": _joined(first["mapping_versions"]), "rows": first["rows"], "key": None, "derived": first.get("silver") is None}
                   if first else ctx.derived(metric))
        inputs = [ctx.inp(f"{metric} (as computed for this row)", stored, src, column=metric)]
    if not steps:
        if formula:
            evaluated = recomputed is not None and explainer == "generic"
            steps = [step_ for step_ in [
                {"label": "Formula (registry)", "expression_with_numbers": f"{metric} = {formula}", "result": None},
                {"label": "With this row's values" + ("" if evaluated else " (input values substituted)"), "expression_with_numbers": f"{metric} = {substitute(formula, env)}",
                 "result": value(recomputed if recomputed is not None else stored)},
            ]]
        else:
            steps = [{"label": "Value stored for this row", "expression_with_numbers": f"{metric} = {_fmt(stored)}", "result": value(stored)}]
    matches = None if recomputed is None and explainer == "generic" else close(recomputed, stored)
    if explainer == "generic" and recomputed is None:
        matches = None

    out = {
        "metric": metric, "table": table, "key": {k: value(row.get(k)) for k in GRAIN[table]}, "row_label": _row_label(table, row),
        "value": value(stored), "unit": entry.get("unit"), "definition": entry.get("definition"), "formula": formula, "standard": entry.get("standard"),
        "family": entry.get("family"), "kind": entry.get("kind"), "tier": entry.get("tier"), "explainer": explainer, "method": method,
        "inputs": inputs, "input_rows": ctx.input_rows, "steps": [{k: value(v) if k == "result" else v for k, v in st.items()} for st in steps],
        "recomputed": value(recomputed), "matches": matches,
        "tolerance": {"absolute": TOL_ABS, "relative": TOL_REL, "rule": "|recomputed - value| <= absolute + relative x |value| (numbers); equality for flags, codes and dates"},
        "example": example_for(metric), "lineage": ctx.lineage(), "notes": ctx.notes,
    }
    if lp_view:
        out = _lp_filter(out)
    return out


def _lp_filter(out: dict) -> dict:
    """GP-internal sources and raw client source records never reach an LP."""
    out["inputs"] = [i for i in out["inputs"] if (i.get("source") or {}).get("table") not in GP_INTERNAL_SOURCES]
    out["input_rows"] = {k: v for k, v in out["input_rows"].items() if (v.get("source") or {}).get("table") not in GP_INTERNAL_SOURCES}
    for v in out["input_rows"].values():
        v["columns"] = [c for c in v["columns"] if c not in LP_HIDDEN_COLUMNS]
        v["rows"] = [{k: x for k, x in r.items() if k not in LP_HIDDEN_COLUMNS} for r in v["rows"]]
    out["lineage"] = [e for e in out["lineage"] if e.get("silver") not in GP_INTERNAL_SOURCES]
    return out


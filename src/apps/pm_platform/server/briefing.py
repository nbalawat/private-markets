"""Briefing engine: deterministic insight rules -> ranked sentences with bound numbers and evidence links.

Each rule returns Insight(severity, materiality, text, values, link, metric). Sentences are rendered from
values by the server; nothing is generated free-form, so every number on the briefing is traceable to a query.
(docs/ux/experience_design.md section 6)
"""

from __future__ import annotations

import datetime as dt
from dataclasses import asdict, dataclass, field

import pandas as pd

SEVERITY_RANK = {"action": 0, "warning": 1, "positive": 2, "info": 3}


@dataclass
class Insight:
    id: str
    severity: str  # action | warning | positive | info
    materiality: float  # 0..1, higher first within severity
    title: str
    text: str
    link: str
    metric: str | None = None
    values: dict = field(default_factory=dict)


def _f(x):
    try:
        v = float(x)
        return None if pd.isna(v) else v
    except (TypeError, ValueError):
        return None


def money(x, ccy="USD") -> str:
    x = _f(x)
    if x is None:
        return "n/a"
    sym = {"USD": "$", "EUR": "€", "GBP": "£"}.get(ccy, ccy + " ")
    a = abs(x)
    s = f"{a / 1e9:.2f}bn" if a >= 1e9 else f"{a / 1e6:.1f}m" if a >= 1e6 else f"{a / 1e3:.0f}k" if a >= 1e3 else f"{a:.0f}"
    return ("-" if x < 0 else "") + sym + s


def mult(x) -> str:
    x = _f(x)
    return "n/a" if x is None else f"{x:.2f}x"


def pct(x, d=1) -> str:
    x = _f(x)
    return "n/a" if x is None else f"{x * 100:.{d}f}%"


def bps(x) -> str:
    x = _f(x)
    return "n/a" if x is None else f"{x * 1e4:+.0f} bps"


def rank(insights: list[Insight], top: int = 6) -> list[dict]:
    ordered = sorted(insights, key=lambda i: (SEVERITY_RANK.get(i.severity, 9), -i.materiality))
    return [asdict(i) for i in ordered[:top]]


# ----------------------------------------------------------------------------------------------- LP
def lp_briefing(history: pd.DataFrame, funds: pd.DataFrame, liquidity: pd.DataFrame, notices: pd.DataFrame,
                restated_funds: set[str], today: dt.date | None = None) -> tuple[dict, list[dict]]:
    """history: lp_portfolio_performance rows (all scopes); funds: lp_fund_performance latest per fund."""
    today = today or dt.date.today()
    out: list[Insight] = []
    tot = history[history["portfolio_scope"] == "ALL"].sort_values("as_of_date")
    headline: dict = {}
    if len(tot):
        cur = tot.iloc[-1]
        prev = tot.iloc[-2] if len(tot) > 1 else None
        headline = {"as_of_date": str(cur["as_of_date"])[:10], "tvpi": _f(cur["tvpi"]), "irr": _f(cur["irr"]), "dpi": _f(cur["dpi"]),
                    "ks_pme": _f(cur["ks_pme"]), "nav": _f(cur["nav"]), "unfunded": _f(cur["unfunded"]), "commitment": _f(cur["commitment"]),
                    "paid_in": _f(cur["paid_in"]), "distributed": _f(cur["distributed"]), "benchmark": cur.get("benchmark_code"),
                    "tvpi_prev": _f(prev["tvpi"]) if prev is not None else None, "irr_prev": _f(prev["irr"]) if prev is not None else None,
                    "dpi_prev": _f(prev["dpi"]) if prev is not None else None, "history": [
                        {"as_of_date": str(r.as_of_date)[:10], "tvpi": _f(r.tvpi), "dpi": _f(r.dpi), "irr": _f(r.irr)} for r in tot.tail(12).itertuples()]}
        d_tvpi = (_f(cur["tvpi"]) or 0) - (_f(prev["tvpi"]) or 0) if prev is not None else 0
        pme = _f(cur["ks_pme"])
        beat = "outperforming" if (pme or 0) >= 1 else "trailing"
        out.append(Insight("programme", "info", 1.0, "Programme performance",
                           f"Programme TVPI {mult(cur['tvpi'])} ({'+' if d_tvpi >= 0 else ''}{d_tvpi:.2f}x QoQ), net IRR {pct(cur['irr'])}, DPI {mult(cur['dpi'])}; "
                           f"{beat} public markets (KS-PME {mult(pme)} vs {cur.get('benchmark_code') or 'benchmark'}).",
                           "/lp/portfolio", "tvpi", {"tvpi": _f(cur["tvpi"]), "d_tvpi": d_tvpi, "irr": _f(cur["irr"]), "ks_pme": pme}))
    # DPI milestones per fund
    for r in funds.itertuples():
        if _f(r.dpi) is not None and _f(r.dpi) >= 1.0 and (_f(r.paid_in) or 0) > 0:
            out.append(Insight(f"dpi1-{r.fund_id}", "positive", 0.3 + min(_f(r.dpi) - 1, 1) * 0.2, "Capital returned",
                               f"{r.fund_name} has returned all paid-in capital (DPI {mult(r.dpi)}).", f"/lp/funds/{r.fund_id}", "dpi"))
    # under-performers vs PME
    weak = funds[(pd.to_numeric(funds["ks_pme"], errors="coerce") < 0.9) & (pd.to_numeric(funds["paid_in"], errors="coerce") > 0)]
    for r in weak.itertuples():
        out.append(Insight(f"pme-{r.fund_id}", "warning", 0.5 + (0.9 - _f(r.ks_pme)) / 2, "Below public markets",
                           f"{r.fund_name} trails its benchmark: KS-PME {mult(r.ks_pme)}, net IRR {pct(r.irr)}.", f"/lp/funds/{r.fund_id}", "ks_pme"))
    # notices to act on
    if notices is not None and not notices.empty:
        open_n = notices[notices["acknowledged_at"].isna()] if "acknowledged_at" in notices else notices
        calls = open_n[open_n["notice_type"] == "CAPITAL_CALL"]
        if len(calls):
            amt = pd.to_numeric(calls["amount"], errors="coerce").sum()
            due = pd.to_datetime(calls["due_date"], errors="coerce").min()
            due_txt = f", earliest due {due.date().isoformat()}" if pd.notna(due) else ""
            out.append(Insight("calls-open", "action", 1.0, "Capital calls to acknowledge",
                               f"{len(calls)} capital call notice(s) totalling {money(amt, calls['currency'].iloc[0])} await acknowledgement{due_txt}.",
                               "/lp/cash", "contribution", {"count": len(calls), "amount": amt}))
        others = open_n[open_n["notice_type"] != "CAPITAL_CALL"]
        if len(others):
            out.append(Insight("notices-open", "action", 0.6, "Notices", f"{len(others)} new notice(s) (distributions, quarterly reports) to review.", "/lp/documents"))
    # liquidity
    if liquidity is not None and not liquidity.empty:
        l = liquidity.sort_values("as_of_date").iloc[-1]
        ratio = _f(l.get("distribution_to_call_ratio_ltm"))
        if ratio is not None:
            sev = "positive" if ratio >= 1 else "info"
            out.append(Insight("liquidity", sev, 0.6, "Cash flow",
                               f"Last 12 months: {money(l['distributions_ltm_usd'])} distributed vs {money(l['calls_ltm_usd'])} called "
                               f"(net {money(l['net_cash_flow_ltm_usd'])}); unfunded commitments {money(l['unfunded_usd'])}.", "/lp/cash", "net_cash_flow_ltm_usd"))
    for f_id in sorted(restated_funds & set(funds["fund_id"])):
        name = funds.loc[funds["fund_id"] == f_id, "fund_name"].iloc[0]
        out.append(Insight(f"restated-{f_id}", "warning", 0.4, "NAV restated", f"{name} restated a previously reported NAV; figures reflect the restatement.",
                           f"/lp/funds/{f_id}", "was_restated"))
    return headline, rank(out)


# ----------------------------------------------------------------------------------------------- GP
def gp_briefing(funds: pd.DataFrame, credit: pd.DataFrame, watch: pd.DataFrame, restatements: pd.DataFrame,
                pending_batches: pd.DataFrame, open_requests: pd.DataFrame, dq: pd.DataFrame) -> tuple[dict, list[dict]]:
    out: list[Insight] = []
    usd = funds
    headline = {
        "nav_usd": _f(pd.to_numeric(usd.get("nav_usd"), errors="coerce").sum()) if "nav_usd" in usd else None,
        "unfunded_usd": _f(pd.to_numeric(usd.get("unfunded_usd"), errors="coerce").sum()) if "unfunded_usd" in usd else None,
        "funds": int(len(usd)),
        "as_of_date": str(pd.to_datetime(usd["as_of_date"]).max())[:10] if len(usd) else None,
    }
    if not pending_batches.empty:
        out.append(Insight("approvals", "action", 1.0, "Approvals waiting",
                           f"{len(pending_batches)} notice batch(es) awaiting four-eyes approval or publication.", "/gp/operations", None,
                           {"count": len(pending_batches)}))
    if not open_requests.empty:
        out.append(Insight("requests", "action", 0.8, "LP requests", f"{len(open_requests)} open LP request(s); oldest opened {str(open_requests['created_at'].min())[:10]}.",
                           "/gp/operations?tab=requests"))
    if watch is not None and not watch.empty:
        breaches = watch[watch["is_breach"].astype(bool)]
        early = watch[watch["early_warning"].astype(bool) & ~watch["is_breach"].astype(bool)]
        if len(breaches):
            out.append(Insight("breaches", "action", 0.95, "Covenant breaches",
                               f"{breaches['loan_id'].nunique()} loan(s) in covenant breach, e.g. {breaches.iloc[0]['borrower_name']} "
                               f"({breaches.iloc[0]['covenant_type']}, headroom {pct(breaches.iloc[0]['headroom_pct'])}).", "/gp/credit?tab=watchlist", "is_breach"))
        if len(early):
            out.append(Insight("early-warning", "warning", 0.7, "Covenant early warnings",
                               f"{early['loan_id'].nunique()} loan(s) within 10% of a covenant threshold.", "/gp/credit?tab=watchlist", "early_warning"))
    if credit is not None and not credit.empty:
        c = credit.sort_values("as_of_date")
        last = c[c["as_of_date"] == c["as_of_date"].max()]
        na = pd.to_numeric(last["non_accrual_rate_cost"], errors="coerce")
        if len(last) and na.max() > 0:
            worst = last.loc[na.idxmax()]
            out.append(Insight("non-accrual", "warning", 0.6 + float(na.max()), "Non-accruals",
                               f"Highest non-accrual rate: {worst['fund_name']} at {pct(worst['non_accrual_rate_cost'])} of cost; "
                               f"{pct(worst['pct_downgraded_qoq'])} of par downgraded this quarter.", f"/gp/funds/{worst['fund_id']}", "non_accrual_rate_cost"))
    if not funds.empty and "dpi" in funds:
        f = funds.copy()
        f["tvpi"] = pd.to_numeric(f["tvpi"], errors="coerce")
        top = f.sort_values("tvpi", ascending=False).iloc[0]
        out.append(Insight("top-fund", "positive", 0.5, "Top performer", f"{top['fund_name']} leads on TVPI at {mult(top['tvpi'])} (net IRR {pct(top['irr'])}).",
                           f"/gp/funds/{top['fund_id']}", "tvpi"))
        drought = f[(pd.to_numeric(f["dpi"], errors="coerce") < 0.3) & (pd.to_numeric(f.get("fund_age_years"), errors="coerce") > 6)]
        if len(drought):
            out.append(Insight("dpi-drought", "warning", 0.55, "Distributions lagging",
                               f"{len(drought)} fund(s) older than 6 years have returned less than 0.3x DPI - exits needed for LP liquidity.", "/gp/funds", "dpi"))
    if restatements is not None and not restatements.empty:
        r = restatements[restatements["was_restated"].astype(bool)].sort_values("period_end_date")
        if len(r):
            last = r.iloc[-1]
            out.append(Insight("restatement", "info", 0.3, "NAV restatement",
                               f"Latest restatement: {last['fund_name']} {str(last['period_end_date'])[:10]} ({pct(last['restatement_pct'], 2)} vs final).",
                               f"/gp/funds/{last['fund_id']}", "restatement_pct"))
    if dq is not None and not dq.empty and "status" in dq:
        bad = dq[dq["status"].astype(str).str.upper().isin(["FAIL", "WARN"])]
        if len(bad):
            out.append(Insight("dq", "warning", 0.5, "Data quality", f"{len(bad)} data-quality control(s) need attention.", "/gp/data-quality"))
    return headline, rank(out, top=7)

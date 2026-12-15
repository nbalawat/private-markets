"""Build the platform's search corpus: gold.search_documents.

One row per thing a person may look for:

* business entities from the knowledge graph (funds, loans, borrowers, portfolio companies, investors, sponsors,
  sectors, countries, indices), each described in plain English with its latest governed numbers, so a search
  for "second lien insurance broker in breach" finds Apexpath;
* board commentary (narrative text from portfolio companies);
* the knowledge the platform runs on: 388 metrics, the glossary, calculation conventions, academy sections and
  the decisions register;
* the app's screens, so "where do I approve a capital call" opens Operations.

Every row carries **who may see it** (``audience`` plus ``investor_ids``), resolved before ranking, never after:
an LP finds only its own investor record and the funds, companies, borrowers and loans it is exposed to through
its commitments (the knowledge graph's COMMITTED_TO → INVESTED_IN / HOLDS_LOAN / LENDS_TO paths).

The builder is pure pandas over a ``read(table)`` callable, so the same code runs locally (DuckDB/parquet) and on
Databricks (``spark.table(...).toPandas()``, notebook 17).
"""

from __future__ import annotations

import glob
import os
import re
from collections.abc import Callable

import pandas as pd
import yaml

COLUMNS = ["doc_id", "doc_type", "title", "subtitle", "body", "keywords", "node_id", "route_gp", "route_lp",
           "audience", "investor_ids", "as_of_date", "source"]

# audience: who may see a row (the investor_ids list further narrows LP visibility for lp_scoped rows)
#   public       anyone signed in (knowledge: metrics, glossary, conventions, academy; reference data: sectors, countries)
#   gp           GP staff (ADMIN, INVESTOR_RELATIONS, ANALYST)
#   gp_investors GP staff allowed investor data (ADMIN, INVESTOR_RELATIONS), as the Investors pages enforce
#   lp_scoped    GP staff, plus the LPs listed in investor_ids
#   gp_screen / lp_screen   an app screen of that side


def _f(x, kind: str, ccy: str = "") -> str:
    """Human formatting for descriptions (never used for calculations)."""
    if x is None or (isinstance(x, float) and x != x):
        return "n/a"
    x = float(x)
    if kind == "money":
        sym = {"USD": "$", "EUR": "€", "GBP": "£"}.get(ccy, "")
        a = abs(x)
        s = f"{a / 1e9:.2f}bn" if a >= 1e9 else f"{a / 1e6:.1f}m" if a >= 1e6 else f"{a / 1e3:.0f}k"
        return f"{'-' if x < 0 else ''}{sym}{s}{'' if sym else ' ' + ccy}".strip()
    if kind == "pct":
        return f"{x * 100:.1f}%"
    if kind == "x":
        return f"{x:.2f}x"
    if kind == "int":
        return f"{x:.0f}"
    return f"{x:g}"


def _s(x) -> str:
    """A display string: '' for None / NaN."""
    return "" if x is None or (isinstance(x, float) and x != x) or str(x).lower() in ("nan", "none") else str(x)


def _humanise(code: str | None) -> str:
    return _s(code).replace("_", " ").lower()


def _instrument(seniority, facility_type) -> str:
    """'second lien term loan' rather than 'second lien second lien term loan'."""
    sen, fac = _humanise(seniority), _humanise(facility_type)
    return fac if sen and sen in fac else f"{sen} {fac}".strip()


def _latest(df: pd.DataFrame, key: str | list[str], date_col: str = "as_of_date") -> pd.DataFrame:
    if df.empty:
        return df
    return df.sort_values(date_col).groupby(key, as_index=False).tail(1)


def _count(ids, noun: str) -> str:
    return f"{len(ids)} {noun}{'' if len(ids) == 1 else 's'}"


def _row(**kw) -> dict:
    r = {c: None for c in COLUMNS}
    r.update(kw)
    r["investor_ids"] = sorted(set(r["investor_ids"] or []))
    r["keywords"] = " ".join(dict.fromkeys(str(k) for k in (r["keywords"] or []) if k))
    return r


def _exposure(edges: pd.DataFrame) -> dict[str, set[str]]:
    """node_id -> investor ids exposed to it through their commitments (knowledge-graph paths)."""
    e = edges[edges["layer"] == "business"]
    commit = e[e["edge_type"] == "COMMITTED_TO"][["src_id", "dst_id"]].rename(columns={"src_id": "inv", "dst_id": "fund"})
    vis: dict[str, set[str]] = {}
    for inv, fund in commit.itertuples(index=False):
        vis.setdefault(fund, set()).add(inv.split(":", 1)[1])
    held = e[e["edge_type"].isin(["INVESTED_IN", "HOLDS_LOAN", "LENDS_TO"])][["src_id", "dst_id"]].drop_duplicates()
    for fund, node in held.itertuples(index=False):
        vis.setdefault(node, set()).update(vis.get(fund, set()))
    # board documents describe companies; sponsors back borrowers
    for et in ("SPONSORED_BY",):
        for b, s in e[e["edge_type"] == et][["src_id", "dst_id"]].drop_duplicates().itertuples(index=False):
            vis.setdefault(s, set()).update(vis.get(b, set()))
    for loan, b in e[e["edge_type"] == "BORROWED_BY"][["src_id", "dst_id"]].drop_duplicates().itertuples(index=False):
        vis.setdefault(b, set()).update(vis.get(loan, set()))
    return vis


def entity_documents(read: Callable[[str], pd.DataFrame]) -> list[dict]:
    nodes = read("kg.nodes")
    nodes = nodes[nodes["layer"] == "business"]
    edges = read("kg.edges")
    vis = _exposure(edges)
    props = {r.node_id: (dict(r.properties) if r.properties is not None else {}) for r in nodes.itertuples()}
    label = dict(zip(nodes["node_id"], nodes["label"]))
    e = edges[edges["layer"] == "business"]
    cur = e[(e["as_of_date"].isna()) | (e["as_of_date"] == e["as_of_date"].max())]

    def nb(node_id: str, et: str, outgoing: bool = True, current: bool = False) -> list[str]:
        src = cur if current else e
        if outgoing:
            return sorted(set(src.loc[(src["src_id"] == node_id) & (src["edge_type"] == et), "dst_id"]))
        return sorted(set(src.loc[(src["dst_id"] == node_id) & (src["edge_type"] == et), "src_id"]))

    # adjacency once (faster than per-node filtering)
    adj_out: dict[tuple[str, str], set[str]] = {}
    adj_in: dict[tuple[str, str], set[str]] = {}
    for s, t, d in e[["src_id", "edge_type", "dst_id"]].drop_duplicates().itertuples(index=False):
        adj_out.setdefault((s, t), set()).add(d)
        adj_in.setdefault((d, t), set()).add(s)
    out = lambda n, t: sorted(adj_out.get((n, t), ()))  # noqa: E731
    inn = lambda n, t: sorted(adj_in.get((n, t), ()))  # noqa: E731
    names = lambda ids: ", ".join(label.get(i, i) for i in ids[:6]) + (f" and {len(ids) - 6} more" if len(ids) > 6 else "")  # noqa: E731

    fp = read("gold.fund_performance_quarterly")
    fp = fp[(fp["currency_basis"].fillna("LOCAL") == "LOCAL")]
    fp = _latest(fp.sort_values("benchmark_code"), "fund_id").set_index("fund_id")
    lm = _latest(read("gold.loan_metrics_quarterly"), "loan_id").set_index("loan_id")
    cov = read("gold.covenant_monitoring")
    cov_last = cov.sort_values("test_date").groupby("loan_id").tail(4) if not cov.empty else cov
    lpp = read("gold.lp_portfolio_performance_quarterly")
    lpp = _latest(lpp[lpp["portfolio_scope"] == "ALL"], "investor_id").set_index("investor_id")
    as_of = str(fp["as_of_date"].max())[:10] if len(fp) else None

    docs: list[dict] = []
    loan_state: dict[str, list[str]] = {}
    # loans first, so borrowers can quote their loans' status
    nodes = pd.concat([nodes[nodes["node_type"] == "Loan"], nodes[nodes["node_type"] != "Loan"]])
    for n in nodes.itertuples():
        nid, ntype, key, lab = n.node_id, n.node_type, n.node_key, n.label
        p = props.get(nid, {})
        inv_ids = sorted(vis.get(nid, set()))
        if ntype == "Fund":
            r = fp.loc[key] if key in fp.index else None
            ccy = p.get("fund_currency", "")
            perf = (f" NAV {_f(r['nav'], 'money', ccy)}, TVPI {_f(r['tvpi'], 'x')}, net IRR {_f(r['irr'], 'pct')}, DPI {_f(r['dpi'], 'x')}"
                    f" as of {str(r['as_of_date'])[:10]}.") if r is not None else ""
            companies, loans = out(nid, "INVESTED_IN"), out(nid, "HOLDS_LOAN")
            body = (f"{lab}: {_humanise(p.get('strategy'))} fund, {_humanise(p.get('sub_strategy'))}, vintage {p.get('vintage_year')}, "
                    f"{ccy}, status {_humanise(p.get('fund_status'))}.{perf} "
                    + (f"Portfolio companies: {names(companies)}. " if companies else "")
                    + (f"{len(loans)} loans to borrowers including {names(out(nid, 'LENDS_TO'))}. " if loans else "")
                    + f"Benchmarked against {names(out(nid, 'BENCHMARKED_AGAINST'))}. {len(inn(nid, 'COMMITTED_TO'))} LPs committed.")
            docs.append(_row(doc_id=nid, doc_type="Fund", title=lab, subtitle=f"{_humanise(p.get('sub_strategy'))} · vintage {p.get('vintage_year')} · {ccy}",
                             body=body, keywords=[key, p.get("strategy"), p.get("sub_strategy"), p.get("fund_status")], node_id=nid,
                             route_gp=f"/gp/funds/{key}", route_lp=f"/lp/funds/{key}", audience="lp_scoped", investor_ids=inv_ids,
                             as_of_date=as_of, source="kg.nodes + gold.fund_performance_quarterly"))
        elif ntype == "Loan":
            r = lm.loc[key] if key in lm.index else None
            flags, cv_txt = [], ""
            if r is not None:
                if str(r.get("loan_status", "")).upper() not in ("", "PERFORMING", "NONE"):
                    flags.append(_humanise(r.get("loan_status")))
                if bool(r.get("non_accrual_flag")) and "non accrual" not in flags:
                    flags.append("non accrual")
            c = cov_last[cov_last["loan_id"] == key] if len(cov_last) else cov_last
            if len(c):
                last = c[c["test_date"] == c["test_date"].max()]
                br = last[last["is_breach"].fillna(False).astype(bool)]
                ew = last[last["early_warning"].fillna(False).astype(bool)]
                if len(br):
                    flags.append("covenant breach")
                    cv_txt = " Covenant breach: " + "; ".join(f"{_humanise(x.covenant_type)} {x.actual_value:.2f} vs {x.threshold:.2f}" for x in br.itertuples()) + "."
                elif len(ew):
                    flags.append("covenant early warning")
                    cv_txt = " Close to a covenant: " + "; ".join(f"{_humanise(x.covenant_type)} headroom {_f(x.headroom_pct, 'pct')}" for x in ew.itertuples()) + "."
            borrower = out(nid, "BORROWED_BY")
            fund = inn(nid, "HOLDS_LOAN")
            if r is not None:
                ccy = r.get("currency", "")
                sponsor = _s(r.get("sponsor_name"))
                desc = (f"{_instrument(r.get('seniority'), r.get('facility_type'))} to {_s(r.get('borrower_name'))} ({_s(r.get('sector'))}, "
                        f"{'sponsor ' + sponsor if sponsor else 'non-sponsored'}), held by {names(fund)}. "
                        + (f"Principal {_f(r.get('principal_outstanding'), 'money', ccy)}, price {_f(r.get('fair_value_price'), 'n')}, "
                           if (r.get('principal_outstanding') or 0) > 0 else "Repaid or no principal outstanding; ")
                        + f"spread {_f(r.get('spread_bps'), 'int')} bps, net leverage {_f(r.get('net_leverage'), 'x')}, interest cover {_f(r.get('interest_coverage'), 'x')}, "
                        f"risk rating {_s(r.get('internal_risk_rating'))}, matures {_s(r.get('maturity_date'))[:10]}.")
            else:
                desc = f"{_instrument(p.get('seniority'), p.get('facility_type'))} to {names(borrower)}, held by {names(fund)}, matured or repaid."
            loan_state[key] = flags
            title = f"{label.get(borrower[0], key) if borrower else key} · {key}"
            docs.append(_row(doc_id=nid, doc_type="Loan", title=title, subtitle=(", ".join(flags) or "performing") + f" · {_humanise(p.get('seniority'))}",
                             body=f"Loan {key}: {desc}{cv_txt} Status: {', '.join(flags) or 'performing'}.",
                             keywords=[key, *flags, p.get("facility_type"), p.get("seniority")], node_id=nid,
                             route_gp=f"/gp/credit/loans/{key}", route_lp=f"/lp/graph/{nid}", audience="lp_scoped", investor_ids=inv_ids,
                             as_of_date=as_of, source="kg.nodes + gold.loan_metrics_quarterly + gold.covenant_monitoring"))
        elif ntype == "Borrower":
            loans = inn(nid, "BORROWED_BY")
            states = sorted({st for l in loans for st in loan_state.get(l.split(":", 1)[1], ())})
            body = (f"{lab}: borrower in {p.get('sector')}, {p.get('country_code')}, {'sponsor-backed by ' + names(out(nid, 'SPONSORED_BY')) if out(nid, 'SPONSORED_BY') else 'non-sponsored'}. "
                    + (f"Loan status: {', '.join(states)}. " if states else "Loans performing. ")
                    + f"{len(loans)} loans ({', '.join(l.split(':')[1] for l in loans[:5])}) from {_count(inn(nid, 'LENDS_TO'), 'fund')}.")
            docs.append(_row(doc_id=nid, doc_type="Borrower", title=lab, subtitle=f"borrower · {p.get('sector')} · {len(loans)} loans" + (f" · {', '.join(states)}" if states else ""), body=body,
                             keywords=[key, p.get("sector"), *states], node_id=nid, route_gp=f"/gp/graph/{nid}", route_lp=f"/lp/graph/{nid}",
                             audience="lp_scoped", investor_ids=inv_ids, as_of_date=as_of, source="kg.nodes"))
        elif ntype == "Company":
            funds = inn(nid, "INVESTED_IN")
            docs_ = inn(nid, "DESCRIBES")
            body = (f"{lab}: portfolio company in {p.get('sector')}, {p.get('country_code')}, founded {p.get('founded_year')}. "
                    f"Owned by {names(funds) if len(funds) == 1 else _count(funds, 'fund')}. {len(docs_)} board updates.")
            docs.append(_row(doc_id=nid, doc_type="Company", title=lab, subtitle=f"portfolio company · {p.get('sector')}", body=body,
                             keywords=[key, p.get("sector")], node_id=nid, route_gp=f"/gp/graph/{nid}", route_lp=f"/lp/graph/{nid}",
                             audience="lp_scoped", investor_ids=inv_ids, as_of_date=as_of, source="kg.nodes"))
        elif ntype == "Investor":
            r = lpp.loc[key] if key in lpp.index else None
            funds = out(nid, "COMMITTED_TO")
            perf = f" Programme NAV {_f(r['nav'], 'money', 'USD')}, TVPI {_f(r['tvpi'], 'x')}, net IRR {_f(r['irr'], 'pct')}." if r is not None else ""
            body = f"{lab}: {_humanise(p.get('investor_type'))} investor, {p.get('region') or ''}. Committed to {names(funds)}.{perf}"
            docs.append(_row(doc_id=nid, doc_type="Investor", title=lab, subtitle=f"LP · {_humanise(p.get('investor_type'))}", body=body,
                             keywords=[key, p.get("investor_type")], node_id=nid, route_gp=f"/gp/investors/{key}", route_lp="/lp/briefing",
                             audience="gp_investors", investor_ids=[key], as_of_date=as_of, source="kg.nodes + gold.lp_portfolio_performance_quarterly"))
        elif ntype == "Sponsor":
            bs = inn(nid, "SPONSORED_BY")
            docs.append(_row(doc_id=nid, doc_type="Sponsor", title=lab, subtitle=f"sponsor · {len(bs)} borrowers",
                             body=f"{lab}: private equity sponsor backing {_count(bs, 'borrower')} in the credit funds.", keywords=[key], node_id=nid,
                             route_gp=f"/gp/graph/{nid}", route_lp=f"/lp/graph/{nid}", audience="lp_scoped", investor_ids=inv_ids,
                             as_of_date=as_of, source="kg.nodes"))
        elif ntype in ("Sector", "Country", "Region", "Index"):
            members = inn(nid, "IN_SECTOR") + inn(nid, "LOCATED_IN") + inn(nid, "IN_REGION") + inn(nid, "BENCHMARKED_AGAINST")
            what = {"Sector": "sector", "Country": "country", "Region": "region", "Index": "public market benchmark index"}[ntype]
            docs.append(_row(doc_id=nid, doc_type=ntype, title=lab, subtitle=what, body=f"{lab}: {what}. Linked to {len(members)} entities.",
                             keywords=[key], node_id=nid, route_gp=f"/gp/graph/{nid}", route_lp=f"/lp/graph/{nid}", audience="public",
                             as_of_date=as_of, source="kg.nodes"))
    # board commentary: narrative, GP-internal
    try:
        bc = read("silver.fact_board_commentary")
    except Exception:  # noqa: BLE001
        bc = pd.DataFrame()
    for r in bc.itertuples():
        nid = f"Document:{r.document_id}"
        comp = f"Company:{r.company_id}"
        docs.append(_row(doc_id=nid, doc_type="Document", title=r.title, subtitle=f"board update · {str(r.period_end_date)[:10]}",
                         body=str(r.body), keywords=[r.document_id, r.company_id, label.get(comp)], node_id=nid,
                         route_gp=f"/gp/graph/{comp}", route_lp=None, audience="gp", as_of_date=str(r.period_end_date)[:10],
                         source="silver.fact_board_commentary"))
    return docs


def knowledge_documents(root: str) -> list[dict]:
    docs: list[dict] = []
    reg = yaml.safe_load(open(os.path.join(root, "model", "metrics.yaml")))["metrics"]
    metric_ids = set()
    for m in reg:
        mid = m["metric"]
        metric_ids.add(mid)
        fam = m.get("family")
        fam = ", ".join(fam) if isinstance(fam, list) else (fam or "")
        body = (f"{_humanise(mid)} ({mid}): {m.get('definition') or ''} "
                + (f"Formula: {m['formula']}. " if m.get("formula") else "")
                + (f"Standard: {m['standard']}. " if m.get("standard") else "")
                + f"Family: {fam}. Unit: {_humanise(m.get('unit'))}. Verified by {len(m.get('verified_by') or [])} automated tests.")
        docs.append(_row(doc_id=f"metric:{mid}", doc_type="Metric", title=_humanise(mid), subtitle=f"metric · {fam}", body=body,
                         keywords=[mid, *(fam.split(", ") if fam else [])], route_gp=f"/gp/metrics?m={mid}", route_lp=f"/lp/metrics?m={mid}",
                         audience="public", source="model/metrics.yaml"))
    g = yaml.safe_load(open(os.path.join(root, "model", "glossary.yaml")))
    for term, t in (g.get("terms") or {}).items():
        if term in metric_ids or term.startswith("_") or not isinstance(t, dict) or not t.get("definition"):
            continue
        docs.append(_row(doc_id=f"term:{term}", doc_type="Term", title=_humanise(term), subtitle="glossary term",
                         body=f"{_humanise(term)} ({term}): {t['definition']}" + (f" Formula: {t['formula']}." if t.get("formula") else ""),
                         keywords=[term], route_gp=None, route_lp=None, audience="public",
                         source="model/glossary.yaml"))
    for i, c in enumerate(g.get("conventions") or []):
        first = re.sub(r"[\'\"_]", " ", re.split(r"[:.(]", c, maxsplit=1)[0]).strip()
        first = first[0].upper() + first[1:] if first else first
        docs.append(_row(doc_id=f"convention:{i}", doc_type="Convention", title=first[:90], subtitle="calculation convention", body=c,
                         keywords=["convention", "rule"], audience="public", source="model/glossary.yaml#conventions"))
    for path in sorted(p for p in glob.glob(os.path.join(root, "docs", "academy", "[0-9][0-9]_*.md")) if not os.path.basename(p).startswith(("00_", "11_exercises"))):
        module = os.path.basename(path)[:-3]
        mtitle = None
        for sec in re.split(r"\n(?=## )", open(path).read()):
            head = sec.splitlines()[0].lstrip("# ").strip() if sec.strip() else ""
            if sec.startswith("# "):
                mtitle = head
                continue
            text = re.sub(r"```.*?```", " ", sec, flags=re.S)
            text = re.sub(r"[#*`|>_-]{1,}", " ", text)
            text = re.sub(r"\s+", " ", text).strip()
            if len(text) < 80 or re.match(r"(self.check|exercise|answers?\b|learning objectives)", head, re.I):
                continue
            docs.append(_row(doc_id=f"academy:{module}:{head[:60]}", doc_type="Academy", title=head, subtitle=f"academy · {mtitle or module}",
                             body=text[:2400], keywords=[module], audience="public", source=f"docs/academy/{os.path.basename(path)}"))
    dec = yaml.safe_load(open(os.path.join(root, "docs", "knowledge", "decisions.yaml")))
    for d in dec if isinstance(dec, list) else dec.get("entries", []):
        body = " ".join(str(d.get(k, "")) for k in ("title", "context", "decision", "summary", "finding", "detail", "rationale", "update") if d.get(k))
        docs.append(_row(doc_id=f"decision:{d.get('id')}", doc_type="Decision", title=f"{d.get('id')}: {d.get('title')}",
                         subtitle=f"decision register · {d.get('status', '')}", body=re.sub(r"\s+", " ", body)[:2400],
                         keywords=[d.get("id"), d.get("status")], audience="gp", source="docs/knowledge/decisions.yaml"))
    return docs


# The app's screens: what each shows and the questions people ask that it answers (curated with the screens;
# a small embedding model matches a vague question far better to these than to a feature description).
SCREENS = [
    ("gp", "/gp/briefing", "Firm briefing", "Firm NAV, dry powder, AUM, top-quartile funds, funds trailing public markets and what needs attention today, ranked by materiality. How is the firm doing? What needs my attention today? How much dry powder do we have?"),
    ("gp", "/gp/funds", "Funds", "Every fund with TVPI, DPI, net IRR, public market equivalent and peer quartile; compare funds and vintages. Which funds are top quartile? How did each vintage perform?"),
    ("gp", "/gp/credit", "Private credit", "Loan book across the credit funds: exposure, yields, non-accruals, defaults, ratings and sponsors. How is the credit book performing? What is our exposure by sponsor?"),
    ("gp", "/gp/credit?tab=watchlist", "Covenant watchlist", "Loans in covenant breach or within 10% of a covenant threshold, with headroom and trend: early warning of credit problems. Which borrowers are in trouble? Who is about to breach?"),
    ("gp", "/gp/investors", "Investors", "Every LP with commitments, NAV, unfunded and cash-flow activity; the LP 360. Who are our investors? How much has each LP committed?"),
    ("gp", "/gp/operations?tab=notices", "Capital calls and distributions", "Prepare, approve (four-eyes), publish and track capital call and distribution notices to LPs. How do I issue a capital call? Where do I approve a notice?"),
    ("gp", "/gp/operations?tab=requests", "LP requests", "Questions and requests from LPs, with status and replies. What are investors asking us? Which requests are open?"),
    ("gp", "/gp/operations?tab=close", "Quarter close cockpit", "Quarter-end sign-off: NAV, data quality controls, commentary approval and close steps per fund. Is the quarter closed? Who signed off the quarter?"),
    ("gp", "/gp/operations?tab=audit", "Audit log", "Insert-only audit trail of every workflow action: who prepared, approved, published or signed off, and when. History of who approved what. Who changed this? Evidence for auditors and compliance."),
    ("gp", "/gp/data-quality", "Data quality", "Quality controls with thresholds, quarantined rows, corrections and knowledge-graph integrity. Can I trust the data? What failed a control?"),
    ("gp", "/gp/platform", "Platform", "How the platform runs on Databricks: Unity Catalog, pipelines, Lakebase, Genie and the knowledge graph."),
    ("gp", "/gp/metrics", "Metric library", "Every governed metric: definition, formula, industry standard and the automated tests that verify it."),
    ("lp", "/lp/briefing", "Briefing", "Your programme at a glance: NAV, TVPI, net IRR, DPI, public market comparison, unfunded and what matters this quarter. How is my portfolio doing?"),
    ("lp", "/lp/portfolio", "Portfolio", "Every fund you are invested in with performance, J-curve and history. Which of my funds performs best?"),
    ("lp", "/lp/cash", "Cash and liquidity", "Capital calls and distributions, the next 90 days of expected cash and notices to acknowledge. How much cash will I need? When is the next capital call? What distributions are coming?"),
    ("lp", "/lp/exposure", "Look-through exposure", "Your share of every company and borrower, by sector, country, sponsor and instrument, through the knowledge graph. What do I actually own underneath my funds? Which companies am I exposed to? Am I concentrated in one sector?"),
    ("lp", "/lp/documents", "Documents and notices", "Capital call and distribution notices, statements and reports. Where is my capital call notice? Download my statement."),
    ("lp", "/lp/requests", "Requests", "Ask investor relations a question and track the answer. How do I contact the GP?"),
    ("lp", "/lp/metrics", "Metric library", "How every number is calculated: definitions, formulas, standards and verification."),
]


def screen_documents() -> list[dict]:
    return [_row(doc_id=f"screen:{side}:{route}", doc_type="Screen", title=title, subtitle=f"{'GP workbench' if side == 'gp' else 'LP portal'} screen",
                 body=f"{title}: {desc}", keywords=[route.split('/')[2].split('?')[0]],
                 route_gp=route if side == "gp" else None, route_lp=route if side == "lp" else None,
                 audience=f"{side}_screen", source="app navigation")
            for side, route, title, desc in SCREENS]


def build_documents(read: Callable[[str], pd.DataFrame], root: str) -> pd.DataFrame:
    docs = entity_documents(read) + knowledge_documents(root) + screen_documents()
    df = pd.DataFrame(docs, columns=COLUMNS)
    df = df.drop_duplicates("doc_id", keep="first").reset_index(drop=True)
    df["text"] = (df["title"].fillna("") + ". " + df["subtitle"].fillna("") + ". " + df["body"].fillna("")).str.slice(0, 2000)
    return df


def build_vocabulary(root: str) -> pd.DataFrame:
    """gold.search_vocabulary: synonym groups and type words from model/search_vocabulary.yaml (governed with the
    glossary; the app reads it from the warehouse, so a change ships with the data, not with the app)."""
    v = yaml.safe_load(open(os.path.join(root, "model", "search_vocabulary.yaml")))
    rows = []
    for gi, group in enumerate(v.get("synonyms") or []):
        for ph in group:
            rows.append({"group_id": f"syn{gi:03d}", "kind": "synonym", "canonical": str(group[0]).lower(), "phrase": str(ph).lower()})
    for typ, words in (v.get("type_words") or {}).items():
        for w in words:
            rows.append({"group_id": f"type:{typ}", "kind": "type", "canonical": typ, "phrase": str(w).lower()})
    return pd.DataFrame(rows, columns=["group_id", "kind", "canonical", "phrase"])

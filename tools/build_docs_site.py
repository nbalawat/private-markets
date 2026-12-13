"""Build the team knowledge site (HTML) from the repository's sources of truth.

Everything on the site is generated - nothing is hand-maintained in HTML:
  model/canonical/*.yaml, model/vocabularies.yaml, model/glossary.yaml, model/ontology.yaml   -> data model, dictionary, ontology
  clients/*/                                                                                -> multi-client onboarding
  docs/knowledge/decisions.yaml                                                             -> decisions & findings register
  docs/*.md, docs/ux/*.md, docs/research/*.md, docs/academy/*.md                            -> long-form documents
  src/pm_canonical/graph_queries.py                                                         -> agent / graph tools
  tests/*.py (+ optional JUnit XML)                                                         -> verification status

    python tools/build_docs_site.py [--junit results.xml] [--out docs/site]

Output: docs/site/index.html (overview, architecture, model, dictionary, ontology, decisions inline) and
docs/site/content/*.html (long-form documents, fetched per section). Re-run after every iteration.
"""

from __future__ import annotations

import argparse
import datetime as dt
import glob
import html
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

import markdown
import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from pm_canonical import load_model  # noqa: E402
from pm_canonical.graph import load_ontology  # noqa: E402
from pm_canonical.graph_queries import FUNCTIONS  # noqa: E402

E = html.escape


# ------------------------------------------------------------------------------------------ markdown
def md_to_html(text: str) -> str:
    # mermaid fences -> <pre class="mermaid"> rendered client-side by a pinned mermaid build
    blocks = []

    def keep(m):
        blocks.append(m.group(1))
        return f"\n\nMERMAIDBLOCK{len(blocks) - 1}\n\n"

    text = re.sub(r"```mermaid\n(.*?)```", keep, text, flags=re.S)
    out = markdown.markdown(text, extensions=["tables", "fenced_code", "toc", "sane_lists", "attr_list", "md_in_html"])
    for i, b in enumerate(blocks):
        out = out.replace(f"<p>MERMAIDBLOCK{i}</p>", f'<div class="scroll"><pre class="mermaid">{E(b)}</pre></div>')
    out = re.sub(r"<table>", '<div class="scroll"><table>', out).replace("</table>", "</table></div>")
    # repo-relative links to other docs -> site anchors where we publish them; others shown as code paths
    out = re.sub(r'href="(?!https?://|#)([^"]+)"', lambda m: f'href="#{doc_anchor(m.group(1))}"' if doc_anchor(m.group(1)) else 'href="#" data-path="' + E(m.group(1)) + '"', out)
    return out


DOCS: dict[str, tuple[str, str, str]] = {}  # anchor -> (group, title, path)


def doc_anchor(link: str) -> str | None:
    base = os.path.basename(link.split("#")[0])
    for a, (_, _, p) in DOCS.items():
        if os.path.basename(p) == base:
            return a
    return None


def md_title(path: str) -> str:
    for line in open(path):
        if line.startswith("# "):
            return re.sub(r"[*`]", "", line[2:].strip())
    return os.path.basename(path)


def register_docs():
    groups = [
        ("academy", sorted(glob.glob(os.path.join(ROOT, "docs/academy/*.md")))),
        ("research", sorted(glob.glob(os.path.join(ROOT, "docs/research/*.md")))),
        ("design", [os.path.join(ROOT, p) for p in ("docs/knowledge_graph.md", "docs/ux/experience_design.md", "docs/metrics_catalog.md", "docs/data_story.md")]),
    ]
    for g, paths in groups:
        for p in paths:
            if os.path.exists(p):
                slug = re.sub(r"[^a-z0-9]+", "-", os.path.splitext(os.path.basename(p))[0].lower()).strip("-")
                DOCS[f"doc-{slug}"] = (g, md_title(p), os.path.relpath(p, ROOT))


# ------------------------------------------------------------------------------------------ data
def model_payload(model, ont, decisions, clients, tests):
    ents = []
    for e in model.entities.values():
        ents.append({"name": e.name, "domain": e.domain, "description": e.description, "grain": e.grain, "pk": list(e.primary_key), "status": e.status,
                     "conformed": e.conformed_as, "tracking": e.change_tracking,
                     "columns": [{"n": c.name, "t": c.type, "r": c.required, "v": c.vocabulary, "ref": c.references, "pii": c.pii,
                                  "d": (model.define(c.name) or {}).get("definition", "")} for c in e.columns]})
    terms = [{"term": k, **{x: v.get(x) for x in ("definition", "unit", "formula", "vocabulary")}} for k, v in model.glossary["terms"].items()]
    pats = [{"term": p["match"], "definition": p.get("definition"), "unit": p.get("unit"), "formula": p.get("formula"), "pattern": True} for p in model.glossary["patterns"]]
    vocab = [{"name": k, "description": v.get("description"), "closed": bool(v.get("closed")),
              "values": [{"code": str(c), "description": d if isinstance(d, str) else ""} for c, d in (v["values"].items() if isinstance(v["values"], dict) else ((x, "") for x in v["values"]))]}
             for k, v in model.vocabularies.items()]
    classes = [{"name": k, "description": v.get("description"), "layer": v.get("layer", "business"), "fibo": v.get("fibo_ref"), "match": v.get("fibo_match")} for k, v in ont["classes"].items()]
    rels = [{"name": k, "description": v.get("description"), "domain": v["domain"] if isinstance(v["domain"], list) else [v["domain"]], "range": v["range"],
             "measured": v.get("measured", "static")} for k, v in ont["relations"].items()]
    funcs = [{"name": f.name, "description": f.description, "params": [{"n": n, "t": t, "d": d} for n, t, d in f.params], "returns": f.returns,
              "questions": list(f.competency_questions)} for f in FUNCTIONS]
    return {"entities": ents, "domains": model.domains, "terms": sorted(terms + pats, key=lambda x: x["term"]), "vocab": vocab, "classes": classes,
            "relations": rels, "functions": funcs, "decisions": decisions, "clients": clients, "tests": tests, "version": model.version}


def clients_payload():
    out = []
    for p in sorted(glob.glob(os.path.join(ROOT, "clients", "*", "client.yaml"))):
        c = yaml.safe_load(open(p))
        maps = []
        for mf in sorted(glob.glob(os.path.join(os.path.dirname(p), "mappings", "*.yaml"))):
            for m in yaml.safe_load(open(mf))["mappings"]:
                maps.append({"entity": m["entity"], "source": m["source"], "mode": m.get("mode", "identity"), "rules": len(m.get("columns") or {})})
        out.append({"id": c["client_id"], "name": c["name"], "feeds": len(c["feeds"]), "modules": c.get("modules", []), "mappings": maps})
    return out


def tests_payload(junit: str | None):
    files = []
    for p in sorted(glob.glob(os.path.join(ROOT, "tests", "test_*.py"))):
        src = open(p).read()
        doc = re.match(r'\s*"""(.*?)"""', src, re.S)
        files.append({"file": os.path.basename(p), "functions": len(re.findall(r"^def test_", src, re.M)),
                      "about": re.sub(r"\s+", " ", doc.group(1)).strip()[:260] if doc else ""})
    res = None
    if junit and os.path.exists(junit):
        r = ET.parse(junit).getroot()
        ts = r if r.tag == "testsuite" else r.find("testsuite")
        res = {k: int(ts.get(k, 0)) for k in ("tests", "failures", "errors", "skipped")}
        res["passed"] = res["tests"] - res["failures"] - res["errors"] - res["skipped"]
        res["at"] = (ts.get("timestamp") or "")[:16].replace("T", " ")
    return {"files": files, "run": res}


# ------------------------------------------------------------------------------------------ SVG figures
def svg_architecture() -> str:
    W, H = 1160, 430
    boxes = [  # x, y, w, h, title, sub, accent
        (10, 165, 140, 90, "Client feeds", "any admin, loan agent, PM tool, format", False),
        (190, 165, 130, 90, "Bronze", "as delivered · Auto Loader", False),
        (370, 150, 160, 120, "Canonical", "PM-CDM · 30 entities · contracts", True),
        (580, 165, 130, 90, "Silver", "conformed · SCD2 · quarantine", False),
        (760, 165, 130, 90, "Gold", "PE + credit metric marts", False),
        (940, 30, 210, 70, "Semantic layer", "metric views · UC comments & tags", False),
        (940, 125, 210, 70, "Knowledge graph", "kg.nodes / kg.edges · UC functions", False),
        (940, 220, 210, 70, "Secured consumption", "row filters · masks", False),
        (940, 330, 210, 80, "Experiences", "LP portal · GP workbench · Genie & agents · Delta Sharing", False),
    ]
    arrows = [((150, 210), (190, 210), "lands"), ((320, 210), (370, 210), "maps"), ((530, 210), (580, 210), "conforms"),
              ((710, 210), (760, 210), "computes"), ((890, 195), (940, 70), ""), ((890, 205), (940, 160), ""), ((890, 220), (940, 255), ""),
              ((1045, 290), (1045, 330), "serves")]
    s = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Layered architecture: client feeds land in bronze, are mapped to the canonical model, conformed in silver, computed in gold and served through the semantic layer, knowledge graph and secured views to apps, agents and data sharing.">',
         '<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0L10,5L0,10z" fill="currentColor"/></marker></defs>']
    s.append('<line x1="345" y1="12" x2="345" y2="418" stroke="currentColor" stroke-dasharray="5 5" opacity=".55"/>')
    s.append('<text x="335" y="26" text-anchor="end" font-size="13" fill="currentColor" opacity=".8">client-specific</text>')
    s.append('<text x="355" y="26" font-size="13" fill="currentColor" opacity=".8">the product: identical for every client</text>')
    for x, y, w, h, t, sub, acc in boxes:
        fill = 'fill="var(--hi)" stroke="var(--ink)"' if acc else 'fill="var(--card)" stroke="currentColor"'
        s.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" {fill} stroke-width="{2 if acc else 1.2}"/>')
        s.append(f'<text x="{x + w / 2}" y="{y + h / 2 - 4}" text-anchor="middle" font-size="15" font-weight="700" fill="{"var(--onhi)" if acc else "currentColor"}">{E(t)}</text>')
        words, line, lines = sub.split(" "), "", []
        for wd in words:
            if len(line + " " + wd) > (w / 7.2):
                lines.append(line)
                line = wd
            else:
                line = (line + " " + wd).strip()
        lines.append(line)
        for i, ln in enumerate(lines[:3]):
            s.append(f'<text x="{x + w / 2}" y="{y + h / 2 + 16 + i * 15}" text-anchor="middle" font-size="12" fill="{"var(--onhi)" if acc else "currentColor"}" opacity=".85">{E(ln)}</text>')
    for (x1, y1), (x2, y2), lab in arrows:
        s.append(f'<line x1="{x1}" y1="{y1}" x2="{x2 - 2}" y2="{y2}" stroke="currentColor" stroke-width="1.4" marker-end="url(#ah)"/>')
        if lab:
            s.append(f'<text x="{(x1 + x2) / 2}" y="{min(y1, y2) - 8}" text-anchor="middle" font-size="12" fill="currentColor" opacity=".8">{lab}</text>')
    s.append('<text x="450" y="300" text-anchor="middle" font-size="12" fill="currentColor" opacity=".8">client mappings = configuration</text>')
    s.append("</svg>")
    return "".join(s)


def svg_ontology(rels) -> str:
    pos = {"Investor": (70, 200), "Fund": (300, 200), "GeneralPartner": (300, 50), "Index": (300, 350), "Company": (560, 110), "Loan": (560, 290),
           "Borrower": (800, 290), "Sponsor": (800, 400), "Document": (800, 40), "Sector": (1060, 170), "Country": (1060, 300), "Region": (1060, 410)}
    show = {"COMMITTED_TO": ("Investor", "Fund"), "MANAGED_BY": ("Fund", "GeneralPartner"), "BENCHMARKED_AGAINST": ("Fund", "Index"),
            "INVESTED_IN": ("Fund", "Company"), "HOLDS_LOAN": ("Fund", "Loan"), "BORROWED_BY": ("Loan", "Borrower"), "SPONSORED_BY": ("Borrower", "Sponsor"),
            "DESCRIBES": ("Document", "Company"), "IN_SECTOR": ("Company", "Sector"), "LOCATED_IN": ("Borrower", "Country"), "IN_REGION": ("Country", "Region"),
            "SAME_ENTITY_AS": ("Company", "Borrower")}
    s = ['<svg viewBox="0 0 1160 450" role="img" aria-label="Ontology: investors commit to funds; funds are managed by GPs, invest in companies and hold loans to borrowers backed by sponsors; companies and borrowers sit in sectors and countries.">',
         '<defs><marker id="oh" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0L10,5L0,10z" fill="currentColor"/></marker></defs>']
    bw, bh = 150, 42
    for r, (a, b) in show.items():
        (x1, y1), (x2, y2) = pos[a], pos[b]
        dx, dy = x2 - x1, y2 - y1
        # clip line to box edges
        def clip(cx, cy, ux, uy):
            tx = (bw / 2) / abs(ux) if ux else 1e9
            ty = (bh / 2) / abs(uy) if uy else 1e9
            t = min(tx, ty)
            return cx + ux * t, cy + uy * t
        L = (dx ** 2 + dy ** 2) ** 0.5
        ux, uy = dx / L, dy / L
        sx, sy = clip(x1, y1, ux, uy)
        ex, ey = clip(x2, y2, -ux, -uy)
        dash = ' stroke-dasharray="5 4"' if r.startswith("SAME_") else ""
        s.append(f'<line x1="{sx:.0f}" y1="{sy:.0f}" x2="{ex:.0f}" y2="{ey:.0f}" stroke="currentColor" stroke-width="1.3"{dash} marker-end="url(#oh)"/>')
        mx, my = (sx + ex) / 2, (sy + ey) / 2
        s.append(f'<text x="{mx:.0f}" y="{my - 6:.0f}" text-anchor="middle" font-size="11.5" fill="currentColor" paint-order="stroke" stroke="var(--bg)" stroke-width="4">{r}</text>')
    for c, (x, y) in pos.items():
        acc = c in ("Fund", "Borrower")
        s.append(f'<rect x="{x - bw / 2}" y="{y - bh / 2}" width="{bw}" height="{bh}" rx="21" fill="{"var(--hi)" if acc else "var(--card)"}" stroke="currentColor" stroke-width="1.2"/>')
        s.append(f'<text x="{x}" y="{y + 5}" text-anchor="middle" font-size="14" font-weight="700" fill="{"var(--onhi)" if acc else "currentColor"}">{c}</text>')
    s.append("</svg>")
    return "".join(s)


# ------------------------------------------------------------------------------------------ page
CSS = """
:root{color-scheme:light dark;--bg:light-dark(#ffffff,#101418);--ink:light-dark(#101418,#e8ecef);--muted:light-dark(#4a5560,#a7b1ba);--line:light-dark(#dfe4e8,#2a3138);
--card:light-dark(#f6f8f9,#161c21);--hi:#ffd84a;--onhi:#101418;--slate:light-dark(#3b4954,#8fa0ad);--ok:light-dark(#0a7a4b,#4cc38a);--bad:light-dark(#b42318,#ff8a80)}
:root[data-theme=light]{color-scheme:light}:root[data-theme=dark]{color-scheme:dark}
*{box-sizing:border-box;min-width:0}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 Manrope,system-ui,-apple-system,Segoe UI,sans-serif;overflow-x:clip}
a{color:inherit;text-underline-offset:3px}
h1{font-size:clamp(32px,4.4vw,52px);line-height:1.05;margin:.2em 0 .35em;font-weight:700;letter-spacing:-.01em}
h2{font-size:clamp(24px,2.6vw,34px);line-height:1.1;margin:0 0 .5em}
h3{font-size:19px;margin:1.4em 0 .4em}
.band{padding-block:clamp(28px,4vw,56px);padding-left:max(5vw,16px);padding-right:max(5vw,16px)}
.wrap{max-width:1240px;margin:0 auto}
header.top{position:sticky;top:0;z-index:5;background:var(--bg);border-bottom:1px solid var(--line)}
header.top .wrap{display:flex;gap:16px;align-items:center;padding:10px max(5vw,16px)}
header.top b{font-size:15px;white-space:nowrap}
nav.scroll{display:flex;gap:4px;overflow-x:auto;scrollbar-width:thin}
nav.scroll a{flex:none;padding:10px 12px;border-radius:8px;text-decoration:none;font-size:14px;color:var(--muted)}
nav.scroll a[aria-current=true]{background:var(--ink);color:var(--bg)}
.lead{font-size:clamp(17px,1.6vw,20px);color:var(--muted);max-width:62ch}
.figs{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:0;border-top:1px solid var(--line);border-bottom:1px solid var(--line);margin:24px 0}
.fig{padding:16px 18px;border-right:1px solid var(--line)}.fig:last-child{border-right:0}
.fig .v{font-size:clamp(28px,3vw,40px);font-weight:700;line-height:1.1}.fig .l{font-size:14px;color:var(--muted)}
.fig.key .v{background:var(--hi);color:var(--onhi);padding:0 8px;border-radius:4px;display:inline-block}
figure{margin:18px 0}figure svg{width:100%;height:auto;color:var(--ink);font-family:Manrope,system-ui,sans-serif}
figcaption{font-size:14px;color:var(--muted);margin-top:6px}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:28px}
.card{background:var(--card);border-radius:12px;padding:18px 20px}
.pill{display:inline-block;font-size:13px;border:1px solid var(--line);border-radius:999px;padding:2px 10px;margin:2px 4px 2px 0;color:var(--muted)}
.pill.on{background:var(--ink);color:var(--bg);border-color:var(--ink)}
table{border-collapse:collapse;width:100%;font-size:14.5px}th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-weight:700;color:var(--muted);font-size:13.5px}
pre,.scroll{overflow-x:auto}pre{background:var(--card);padding:14px;border-radius:10px;font-size:13.5px}code{overflow-wrap:anywhere;font-size:.92em}
input[type=search]{font:inherit;font-size:16px;width:100%;max-width:520px;padding:11px 14px;border-radius:10px;border:1px solid var(--line);background:var(--bg);color:var(--ink)}
input:focus-visible,a:focus-visible,button:focus-visible,summary:focus-visible{outline:3px solid var(--hi);outline-offset:2px}
button{font:inherit;font-size:14px;min-height:40px;padding:8px 14px;border-radius:10px;border:1px solid var(--line);background:var(--bg);color:var(--ink);cursor:pointer}
details{border-bottom:1px solid var(--line);padding:10px 0}summary{cursor:pointer;font-weight:700;min-height:32px}
.muted{color:var(--muted)}.ok{color:var(--ok)}.bad{color:var(--bad)}
.doc{max-width:78ch}.doc img{max-width:100%}.doc h1{font-size:clamp(28px,3.4vw,42px)}
.steps{display:grid;gap:10px;counter-reset:s}.steps div{display:grid;grid-template-columns:34px 1fr;gap:12px;align-items:start}
.steps b.n{width:30px;height:30px;border-radius:50%;background:var(--ink);color:var(--bg);display:grid;place-items:center;font-size:14px}
.bar{height:10px;border-radius:5px;background:var(--line);overflow:hidden}.bar i{display:block;height:100%;background:var(--ink)}
.view{display:none}.view.on{display:block}
footer{border-top:1px solid var(--line);color:var(--muted);font-size:14px}
@media(max-width:600px){table{font-size:13px}.stack thead{display:none}.stack tr{display:grid;padding-block:10px}.stack td{display:flow-root;border:0;padding:3px 0;padding-inline-start:8em;text-align:start}.stack td::before{content:attr(data-l);float:inline-start;width:7.5em;margin-inline-start:-8em;white-space:normal;color:var(--muted)}.stack td:empty{display:none}.fig{border-right:0;border-bottom:1px solid var(--line)}}
@media(prefers-reduced-motion:reduce){*{transition:none!important}}
"""


def page(payload: dict, built: str) -> str:
    m = payload
    n_cols = sum(len(e["columns"]) for e in m["entities"])
    run = m["tests"]["run"]
    test_fig = f'{run["passed"]} passed' if run else f'{sum(f["functions"] for f in m["tests"]["files"])} test functions'
    nav = [("overview", "Overview"), ("architecture", "Architecture"), ("model", "Canonical model"), ("clients", "Multi-client"),
           ("metrics", "Metric library"), ("dictionary", "Dictionary"), ("graph", "Knowledge graph"), ("apps", "Apps & UX"), ("governance", "Governance"),
           ("delivery", "Build & test"), ("decisions", "Decisions"), ("academy", "Academy"), ("research", "Research")]
    docs_by_group: dict[str, list] = {}
    for a, (g, t, p) in DOCS.items():
        docs_by_group.setdefault(g, []).append((a, t, p))
    def doc_list(g):
        return "".join(f'<li><a href="#{a}">{E(t)}</a> <span class="muted">· {E(p)}</span></li>' for a, t, p in docs_by_group.get(g, []))
    layers = [
        ("Landing & bronze", "Client-specific", "Auto Loader streaming tables per client feed, every column kept as delivered, file lineage, rescued data", "Lakeflow Declarative Pipelines · Auto Loader · UC Volumes"),
        ("Canonical (PM-CDM)", "Contract boundary", f"{len(m['entities'])} standard entities generated from the model; declarative client mappings; contract expectations; typed empty tables for optional entities; source record lineage", "Lakeflow · expectations · UC table properties"),
        ("Conformed silver", "Product", "Typed, de-duplicated, SCD2 dimensions (AUTO CDC), latest-version NAV, FX, quarantine twins with failing reasons", "AUTO CDC · expectations · Change Data Feed"),
        ("Gold", "Product", "PE + private credit + LP metric marts: IRR, TVPI/DPI, PME family, waterfall, gross-to-net, credit yields, EL, covenants, look-through", "Materialized views · Python metric engine (applyInPandas)"),
        ("Semantic & consumption", "Product", "Metric views; secured views with row filters and masks; glossary written to every UC column; dictionary tables", "UC metric views · row filters · column masks · tags · comments"),
        ("Knowledge graph", "Product", "Ontology-driven Delta property graph with provenance; row-secured views; traversal functions used as agent tools", "Lakeflow · UC SQL table functions · curation tables"),
        ("Experiences", "Product", "LP portal, GP workbench (React + FastAPI, on behalf of the user), Genie, agents, AI/BI dashboard, Delta Sharing to LPs", "Databricks Apps · Lakebase · Genie · AI Functions · MLflow · Delta Sharing"),
    ]
    emul = [("Lakeflow pipeline", "tools/run_pipeline_locally.py emulates pyspark.pipelines; Auto Loader becomes a batch read", "Same pipeline modules"),
            ("SQL warehouse", "DuckDB over the local warehouse (parquet), Spark SQL shims", "Same SQL text"),
            ("Lakebase Postgres", "postgres:16 in docker compose (SQLite without Docker)", "Same psycopg code and DDL"),
            ("Apps identity (OBO)", "Demo personas through a request header", "Same entitlement checks"),
            ("UC functions (graph tools)", "Same function bodies bound with literals", "Same SQL definitions"),
            ("Genie, AI Functions, serving, UC permissions", "Not emulated: deterministic fallbacks locally", "Validated on Databricks (last mile)")]
    body = f"""
<header class="top"><div class="wrap"><b>Private markets platform</b><nav class="scroll" id="nav">{"".join(f'<a href="#{k}" data-v="{k}">{v}</a>' for k, v in nav)}</nav></div></header>
<main>
<section class="view band" id="v-overview"><div class="wrap">
<h1>One canonical model turns any client's private-markets data into the same governed gold, graph and apps</h1>
<p class="lead">A packaged Databricks platform for private equity and private credit: clients differ only by configuration below the canonical layer; metrics, knowledge graph, semantic layer and LP / GP experiences are identical for every client and fully documented in Unity Catalog.</p>
<figure>{svg_architecture()}<figcaption>Everything right of the dashed line is the product. Onboarding a client means writing feed and mapping configuration on the left.</figcaption></figure>
<div class="figs">
<div class="fig key"><div class="v">{len(m['entities'])}</div><div class="l">canonical entities in {len(m['domains'])} domains</div></div>
<div class="fig"><div class="v">{len(m['terms'])}</div><div class="l">glossary terms & patterns; every column in every layer defined</div></div>
<div class="fig"><div class="v">{len(m['clients'])}</div><div class="l">client adapters producing identical canonical, silver and gold</div></div>
<div class="fig"><div class="v">{len(m['classes'])}</div><div class="l">ontology classes, {len(m['relations'])} relations</div></div>
<div class="fig"><div class="v">{test_fig}</div><div class="l">automated tests{(' · ' + run['at']) if run else ''}</div></div>
</div>
<div class="grid2">
<div><h3>What stakeholders get</h3><ul>
<li><b>LPs</b>: a briefing that answers "how is my programme doing" in seconds, look-through exposure, cash forecasts, notices and requests.</li>
<li><b>GP leadership & finance</b>: firm and fund performance vs peers and public markets, quarter close with four-eyes controls.</li>
<li><b>Credit teams</b>: watchlist, covenants, ratings migration, sponsor and obligor exposure across funds through the knowledge graph.</li>
<li><b>Data & IT</b>: a governed, tested, documented lakehouse that onboards a new client through configuration.</li></ul></div>
<div><h3>Read next</h3><ul>
<li><a href="#architecture">Architecture and the Databricks capability behind each layer</a></li>
<li><a href="#model">The canonical data model</a> and <a href="#dictionary">data dictionary</a></li>
<li><a href="#graph">Knowledge graph and agent tools</a></li>
<li><a href="#decisions">Decisions and findings register</a></li>
<li><a href="#academy">Private Markets Academy</a> for the team</li></ul></div></div>
</div></section>

<section class="view band" id="v-architecture"><div class="wrap">
<h2>Seven layers, one contract boundary</h2>
<p class="lead">Each layer has a single job and a Databricks capability that does it natively.</p>
<div class="scroll"><table class="stack"><thead><tr><th>Layer</th><th>Scope</th><th>What it does</th><th>Databricks capability</th></tr></thead><tbody>
{"".join(f"<tr><td><b>{E(a)}</b></td><td>{E(b)}</td><td>{E(c)}</td><td>{E(d)}</td></tr>" for a, b, c, d in layers)}
</tbody></table></div>
<h3>Develop locally, promote without rework</h3>
<p>The same modules, SQL and DDL run on a laptop or in <code>docker compose</code> and on Databricks; only the platform boundary is swapped by configuration.</p>
<div class="scroll"><table class="stack"><thead><tr><th>Databricks component</th><th>Local stand-in</th><th>What stays identical</th></tr></thead><tbody>
{"".join(f"<tr><td><b>{E(a)}</b></td><td>{E(b)}</td><td>{E(c)}</td></tr>" for a, b, c in emul)}
</tbody></table></div>
<h3>Design documents</h3><ul>{doc_list("design")}</ul>
</div></section>

<section class="view band" id="v-model"><div class="wrap">
<h2>The canonical data model (PM-CDM {E(str(m['version']))})</h2>
<p class="lead">Standard entities every client maps onto. Each entity declares its grain, keys, change tracking, the conformed table it lands in, and typed columns with vocabularies, references, PII flags and rules.</p>
<div id="domains"></div>
<input type="search" id="eq" placeholder="Filter entities or columns, e.g. covenant, commitment, seniority" aria-label="Filter entities">
<div id="ents"></div>
</div></section>

<section class="view band" id="v-clients"><div class="wrap">
<h2>Onboarding a client is configuration, not code</h2>
<p class="lead">A client supplies <code>client.yaml</code> (feeds, modules, parameters) and declarative mappings. Two fictional clients with completely different source formats produce identical canonical, silver and gold tables; a test proves it on every run.</p>
<div class="steps">
<div><b class="n">1</b><span><b>Declare feeds</b>: folders, formats and source systems in <code>clients/&lt;client&gt;/client.yaml</code>; bronze ingestion is generated.</span></div>
<div><b class="n">2</b><span><b>Map to the model</b>: per entity, column rules (<code>from</code>, <code>expr</code>, <code>value_map</code>, <code>date_formats</code>, <code>scale</code>). The engine casts to canonical types and keeps the original row.</span></div>
<div><b class="n">3</b><span><b>Run contracts</b>: expectations generated from the model report key, required, vocabulary and rule violations per entity.</span></div>
<div><b class="n">4</b><span><b>Enable modules & parameters</b>: e.g. benchmark, PD by rating, LGD by seniority, early-warning headroom.</span></div>
<div><b class="n">5</b><span><b>Everything downstream is the product</b>: silver, gold, semantic layer, graph and apps need no change.</span></div></div>
<div id="clientlist"></div>
</div></section>

<section class="view band" id="v-metrics"><div class="wrap">
<h2>Metric library</h2>
<p class="lead">Every metric the platform computes from the canonical model, generated from <code>model/metrics.yaml</code>. A metric counts as verified only when a test that checks it passed in the recorded run (reference implementations, invariants over gold, and the golden dataset end to end). In the apps, every value can be opened with <em>Explain this number</em>: inputs, formula, steps, recomputation and lineage.</p>
<div class="figs" id="mfigs"></div>
<div id="mfam"></div>
<input type="search" id="mq" placeholder="Search metrics, formulas or standards, e.g. pme, ytw, ilpa, headroom" aria-label="Search metrics">
<div id="mlist"></div>
</div></section>

<section class="view band" id="v-dictionary"><div class="wrap">
<h2>Data dictionary</h2>
<p class="lead">The glossary resolves every column name in every layer (exact terms, then naming patterns such as <code>*_usd</code>, <code>wa_*</code>, <code>*_ltm</code>). The same text is written to Unity Catalog column comments and tags, and to <code>semantic.column_dictionary</code>.</p>
<input type="search" id="tq" placeholder="Search terms and definitions, e.g. dpi, headroom, pik" aria-label="Search glossary">
<div id="terms"></div>
<h3>Controlled vocabularies</h3><div id="vocab"></div>
</div></section>

<section class="view band" id="v-graph"><div class="wrap">
<h2>The knowledge graph answers the relationship questions metrics cannot</h2>
<p class="lead">An ontology-driven property graph in Delta, hydrated from conformed data for every client, secured with the same LP entitlements, and exposed to agents as governed SQL functions.</p>
<figure>{svg_ontology(m['relations'])}<figcaption>Core business ontology (dashed: entity-resolution links). Measured relations such as HAS_STAKE_IN, INVESTED_IN, HOLDS_LOAN and LENDS_TO carry quarterly amounts and shares.</figcaption></figure>
<div class="grid2"><div><h3>Classes</h3><div id="classes"></div></div><div><h3>Relations</h3><div id="rels"></div></div></div>
<h3>Agent tools (Unity Catalog table functions)</h3><div id="funcs"></div>
<p>Design and research basis: <a href="#doc-knowledge-graph">Knowledge graph design</a> · <a href="#research">three research reports</a>.</p>
</div></section>

<section class="view band" id="v-apps"><div class="wrap">
<h2>Answer first: experiences built for people with two minutes</h2>
<p class="lead">LP portal and GP workbench share one React + FastAPI codebase deployed as two Databricks Apps; queries run on behalf of the signed-in user so Unity Catalog security applies.</p>
<div id="shots"></div>
<ul>{"".join(f'<li><a href="#{a}">{E(t)}</a></li>' for a, t, p in docs_by_group.get("design", []) if "experience" in p)}</ul>
</div></section>

<section class="view band" id="v-governance"><div class="wrap">
<h2>Security travels with the data</h2>
<div class="grid2">
<div class="card"><h3>Row-level security</h3><p>LP users see only their investors: <code>governance.investor_row_visible</code> on every LP view and on the knowledge graph's secured views. Apps query on behalf of the user.</p></div>
<div class="card"><h3>Column masking & PII tags</h3><p>Tax ids and emails masked unless admin or investor relations; PII flagged in the model and tagged in Unity Catalog.</p></div>
<div class="card"><h3>Four-eyes workflows</h3><p>Capital calls, distributions and commentary need an approver different from the creator; every action audited in Lakebase.</p></div>
<div class="card"><h3>Documented & certified</h3><p>Comments, tags, informational keys and dictionary tables applied after every refresh with a coverage report.</p></div>
</div></div></section>

<section class="view band" id="v-delivery"><div class="wrap">
<h2>Tested along the way, validated on Databricks last</h2>
<div id="tests"></div>
<h3>Run it</h3>
<pre><code>docker compose run --rm pipeline    # bronze → canonical → silver → gold → knowledge graph
docker compose run --rm tests       # full suite, app API against Postgres
docker compose up app               # http://localhost:8000
databricks bundle deploy -t dev     # last mile: pipelines, jobs, apps, Lakebase</code></pre>
</div></section>

<section class="view band" id="v-decisions"><div class="wrap">
<h2>Decisions and findings</h2>
<p class="lead">The team's institutional memory: every decision, defect, finding and research outcome, append-only, from <code>docs/knowledge/decisions.yaml</code>.</p>
<div id="dfilter"></div><div id="dlist"></div>
</div></section>

<section class="view band" id="v-academy"><div class="wrap">
<h2>Private Markets Academy</h2>
<p class="lead">Researched, sourced curriculum on private markets and private credit, mapped to the platform's tables and columns.</p>
<ul>{doc_list("academy")}</ul></div></section>

<section class="view band" id="v-research"><div class="wrap">
<h2>Research</h2><ul>{doc_list("research")}</ul></div></section>

<section class="view band" id="v-doc"><div class="wrap"><article class="doc" id="docbody">Loading…</article></div></section>
</main>
<footer class="band"><div class="wrap">Generated by <code>tools/build_docs_site.py</code> from the repository on {built}. Model version {E(str(m['version']))}. Edit the sources, not this page.</div></footer>
"""
    data = json.dumps(m, default=str).replace("</", "<\\/")
    docs = json.dumps({a: {"title": t, "path": p, "group": g} for a, (g, t, p) in DOCS.items()})
    script = r"""
{
const M = JSON.parse(document.getElementById('data').textContent), DOCS = JSON.parse(document.getElementById('docs').textContent);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const $ = id => document.getElementById(id);
const views = [...document.querySelectorAll('.view')].map(v => v.id.slice(2));
let mermaidLoaded = null;
function loadMermaid(){ if(mermaidLoaded) return mermaidLoaded;
  mermaidLoaded = new Promise(r => { const s = document.createElement('script'); s.src = 'https://cdn.jsdelivr.net/npm/mermaid@10.9.1/dist/mermaid.min.js'; s.onload = () => { mermaid.initialize({startOnLoad:false, theme: matchMedia('(prefers-color-scheme: dark)').matches || document.documentElement.dataset.theme==='dark' ? 'dark':'neutral'}); r(); }; s.onerror = r; document.head.appendChild(s); });
  return mermaidLoaded; }
async function showDoc(a){
  const d = DOCS[a]; const el = $('docbody'); el.innerHTML = '<p class="muted">Loading ' + esc(d.title) + '…</p>';
  try { const r = await fetch('content/' + a + '.html'); el.innerHTML = '<p class="muted"><a href="#' + (d.group==='design'?'architecture':d.group) + '">← back</a> · ' + esc(d.path) + '</p>' + await r.text();
    if (el.querySelector('.mermaid')) { await loadMermaid(); try { await mermaid.run({nodes: el.querySelectorAll('.mermaid')}); } catch(e){} }
  } catch(e) { el.innerHTML = '<p class="bad">Could not load this document.</p>'; }
}
function route(){
  let h = location.hash.slice(1) || 'overview';
  const isDoc = h.startsWith('doc-') && DOCS[h];
  const v = isDoc ? 'doc' : (views.includes(h) ? h : 'overview');
  document.querySelectorAll('.view').forEach(x => x.classList.toggle('on', x.id === 'v-' + v));
  const navKey = isDoc ? (DOCS[h].group === 'design' ? 'architecture' : DOCS[h].group) : v;
  document.querySelectorAll('#nav a').forEach(a => a.setAttribute('aria-current', a.dataset.v === navKey));
  if (isDoc) showDoc(h);
  window.scrollTo(0, 0);
}
// canonical model
const doms = {}; M.entities.forEach(e => (doms[e.domain] ||= []).push(e));
$('domains').innerHTML = '<div class="figs">' + Object.entries(doms).map(([d, es]) => '<div class="fig"><div class="v">' + es.length + '</div><div class="l">' + esc(M.domains[d] || d) + '</div></div>').join('') + '</div>';
function renderEnts(q){
  q = (q || '').toLowerCase();
  $('ents').innerHTML = M.entities.filter(e => !q || e.name.includes(q) || e.description.toLowerCase().includes(q) || e.columns.some(c => c.n.includes(q))).map(e =>
    '<details' + (q ? ' open' : '') + '><summary>' + esc(e.name) + ' <span class="pill">' + esc(e.domain) + '</span><span class="pill' + (e.status==='core'?' on':'') + '">' + esc(e.status) + '</span></summary>' +
    '<p>' + esc(e.description) + '</p><p class="muted">Grain: ' + esc(e.grain) + ' · Key: <code>' + esc(e.pk.join(', ')) + '</code> · Change tracking: ' + esc(e.tracking) + ' · Conformed as <code>' + esc(e.conformed) + '</code></p>' +
    '<div class="scroll"><table class="stack"><thead><tr><th>Column</th><th>Type</th><th>Rules</th><th>Definition</th></tr></thead><tbody>' +
    e.columns.map(c => '<tr><td><code>' + esc(c.n) + '</code></td><td>' + esc(c.t) + '</td><td>' + [c.r?'required':'', c.v?'codes: '+esc(c.v):'', c.ref?'→ '+esc(c.ref):'', c.pii?'PII':''].filter(Boolean).join(' · ') + '</td><td>' + esc(c.d) + '</td></tr>').join('') +
    '</tbody></table></div></details>').join('') || '<p class="muted">No entity matches.</p>';
}
$('eq').addEventListener('input', e => renderEnts(e.target.value)); renderEnts('');
// clients
$('clientlist').innerHTML = '<div class="grid2">' + M.clients.map(c => '<div class="card"><h3>' + esc(c.name) + '</h3><p class="muted">' + c.feeds + ' feeds · modules: ' + esc(c.modules.join(', ')) + '</p>' +
  '<div class="scroll"><table class="stack"><thead><tr><th>Entity</th><th>Source feed</th><th>Mode</th><th>Column rules</th></tr></thead><tbody>' +
  c.mappings.map(m => '<tr><td>' + esc(m.entity) + '</td><td><code>' + esc(m.source) + '</code></td><td>' + esc(m.mode) + '</td><td>' + m.rules + '</td></tr>').join('') + '</tbody></table></div></div>').join('') + '</div>';
// metric library
(function(){
  const ML = M.metrics || [], S = M.metric_summary || {};
  const ver = ML.filter(x => x.tests.length).length;
  const fig = (v, l) => '<div class="fig"><div class="v">' + v + '</div><div class="l">' + l + '</div></div>';
  $('mfigs').innerHTML = fig(ML.length, 'metrics across ' + (S.gold_tables || '') + ' gold tables') + fig(ver + '/' + ML.length, 'verified by passing tests') +
    fig(S.headline_verified + '/' + S.headline, 'headline metrics verified') + fig(ML.filter(x => x.ts).length, 'time-series metrics') + fig(ML.filter(x => x.cmp).length, 'comparison metrics');
  const fams = [...new Set(ML.flatMap(x => x.fam))].sort(); let fam = 'All';
  function render(){
    const q = ($('mq').value || '').toLowerCase();
    $('mfam').innerHTML = ['All', ...fams].map(f => '<button class="pill' + (f===fam?' on':'') + '" data-f="' + esc(f) + '">' + esc(f) + '</button>').join(' ');
    const tierRank = {headline: 0, supporting: 1, context: 2};
    const hits = ML.filter(x => (fam === 'All' || x.fam.includes(fam)) && (!q || [x.m, x.def, x.f, x.std].join(' ').toLowerCase().includes(q)))
      .sort((a, b) => (tierRank[a.tier] ?? 3) - (tierRank[b.tier] ?? 3) || a.m.localeCompare(b.m));
    $('mlist').innerHTML = '<p class="muted">' + hits.length + ' metric(s)</p>' + hits.map(x =>
      '<details><summary><code>' + esc(x.m) + '</code> ' + (x.tier === 'headline' ? '<span class="pill on">headline</span>' : '') +
      '<span class="pill">' + esc(x.kind) + '</span>' + (x.ts ? '<span class="pill">time series</span>' : '') + (x.cmp ? '<span class="pill">vs ' + esc(String(x.cmp).replace(/^vs /,'')) + '</span>' : '') +
      ' <span class="muted">' + esc(x.fam.join(' · ')) + ' · ' + (x.tests.length ? '✓ ' + x.tests.length + ' passing tests' : 'not verified') + '</span></summary>' +
      '<p>' + esc(x.def) + '</p>' + (x.f ? '<p><b>Formula</b> <code>' + esc(x.f) + '</code></p>' : '') + (x.std ? '<p><b>Standard</b> ' + esc(x.std) + '</p>' : '') +
      '<p><b>Unit</b> ' + esc(x.unit) + ' · <b>Gold tables</b> ' + x.tables.map(t => '<code>' + esc(t) + '</code>').join(', ') + '</p>' +
      '<p><b>Verified by</b></p><ul>' + x.tests.map(t => '<li><code>' + esc(t) + '</code></li>').join('') + '</ul></details>').join('');
  }
  $('mfam').addEventListener('click', e => { const f = e.target.dataset.f; if (f) { fam = f; render(); } });
  $('mq').addEventListener('input', render); render();
})();
// dictionary
function renderTerms(q){
  q = (q || '').toLowerCase();
  const hits = M.terms.filter(t => !q || t.term.toLowerCase().includes(q) || (t.definition||'').toLowerCase().includes(q)).slice(0, q ? 200 : 60);
  $('terms').innerHTML = '<p class="muted">' + (q ? hits.length + ' match(es)' : 'Showing 60 of ' + M.terms.length + ' — search to find any term') + '</p><div class="scroll"><table class="stack"><thead><tr><th>Term</th><th>Definition</th><th>Unit</th><th>Formula</th></tr></thead><tbody>' +
    hits.map(t => '<tr><td><code>' + esc(t.term) + '</code>' + (t.pattern ? ' <span class="pill">pattern</span>' : '') + '</td><td>' + esc(t.definition) + '</td><td>' + esc(t.unit) + '</td><td>' + (t.formula ? '<code>' + esc(t.formula) + '</code>' : '') + '</td></tr>').join('') + '</tbody></table></div>';
}
$('tq').addEventListener('input', e => renderTerms(e.target.value)); renderTerms('');
$('vocab').innerHTML = M.vocab.map(v => '<details><summary>' + esc(v.name) + ' <span class="pill">' + v.values.length + ' codes</span>' + (v.closed ? '<span class="pill on">closed</span>' : '') + '</summary><p>' + esc(v.description) + '</p><div class="scroll"><table class="stack"><thead><tr><th>Code</th><th>Meaning</th></tr></thead><tbody>' + v.values.map(x => '<tr><td><code>' + esc(x.code) + '</code></td><td>' + esc(x.description) + '</td></tr>').join('') + '</tbody></table></div></details>').join('');
// graph
$('classes').innerHTML = '<div class="scroll"><table class="stack"><thead><tr><th>Class</th><th>Meaning</th><th>FIBO</th></tr></thead><tbody>' + M.classes.map(c => '<tr><td><b>' + esc(c.name) + '</b><br><span class="muted">' + esc(c.layer) + '</span></td><td>' + esc(c.description) + '</td><td>' + (c.fibo ? '<code>' + esc(c.fibo) + '</code> ' + esc(c.match||'') : '') + '</td></tr>').join('') + '</tbody></table></div>';
$('rels').innerHTML = '<div class="scroll"><table class="stack"><thead><tr><th>Relation</th><th>From → to</th><th>Meaning</th></tr></thead><tbody>' + M.relations.map(r => '<tr><td><code>' + esc(r.name) + '</code>' + (r.measured !== 'static' ? ' <span class="pill">' + esc(r.measured) + '</span>' : '') + '</td><td>' + esc(r.domain.join(' / ')) + ' → ' + esc(r.range) + '</td><td>' + esc(r.description) + '</td></tr>').join('') + '</tbody></table></div>';
$('funcs').innerHTML = '<div class="grid2">' + M.functions.map(f => '<div class="card"><h3><code>kg.' + esc(f.name) + '(' + f.params.map(p => esc(p.n)).join(', ') + ')</code></h3><p>' + esc(f.description) + '</p><p class="muted">Answers: ' + f.questions.map(esc).join(' · ') + '</p></div>').join('') + '</div>';
// tests
const T = M.tests; const run = T.run;
$('tests').innerHTML = (run ? '<div class="figs"><div class="fig key"><div class="v">' + run.passed + '</div><div class="l">passed</div></div><div class="fig"><div class="v">' + (run.failures + run.errors) + '</div><div class="l">failed</div></div><div class="fig"><div class="v">' + run.skipped + '</div><div class="l">skipped (need a second warehouse or Databricks)</div></div><div class="fig"><div class="v">' + esc(run.at) + '</div><div class="l">last recorded run</div></div></div>' : '') +
  '<div class="scroll"><table class="stack"><thead><tr><th>Suite</th><th>Test functions</th><th>What it proves</th></tr></thead><tbody>' + T.files.map(f => '<tr><td><code>' + esc(f.file) + '</code></td><td>' + f.functions + '</td><td>' + esc(f.about) + '</td></tr>').join('') + '</tbody></table></div>';
// decisions
let kind = 'all';
function renderDec(){
  const ks = ['all', ...new Set(M.decisions.map(d => d.kind))];
  $('dfilter').innerHTML = ks.map(k => '<button class="pill' + (k===kind?' on':'') + '" data-k="' + esc(k) + '">' + esc(k) + '</button>').join(' ');
  $('dlist').innerHTML = M.decisions.filter(d => kind==='all' || d.kind===kind).map(d => '<details><summary>' + esc(d.id) + ' · ' + esc(d.title) + ' <span class="pill">' + esc(d.kind) + '</span><span class="pill' + (['accepted','fixed','answered'].includes(d.status)?' on':'') + '">' + esc(d.status) + '</span></summary>' +
    ['context','decision','detail','consequences','found_by','superseded_by'].filter(k => d[k]).map(k => '<p><b>' + k.replace('_',' ') + ':</b> ' + esc(d[k]) + '</p>').join('') + '<p class="muted">' + esc(d.date) + '</p></details>').join('');
}
$('dfilter').addEventListener('click', e => { const k = e.target.dataset.k; if (k) { kind = k; renderDec(); } }); renderDec();
// screenshots
const shots = M.screenshots || [];
$('shots').innerHTML = shots.length ? '<div class="grid2">' + shots.map(s => '<figure><img src="' + esc(s.src) + '" alt="' + esc(s.caption) + '" loading="lazy"><figcaption>' + esc(s.caption) + '</figcaption></figure>').join('') + '</div>' : '';
addEventListener('hashchange', route); route();
}
"""
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Private markets platform</title>
<meta name="claude:search" content="Knowledge site for a Databricks private equity and private credit platform: architecture, canonical data model, data dictionary, knowledge graph ontology, apps, governance, decisions register, academy and research. Readers browse sections, search the dictionary and entities, and open long-form documents. Clean white report style with yellow highlights and hand-drawn architecture diagrams; like an engineering handbook or design-doc portal.">
<link rel="preconnect" href="https://fonts.googleapis.com"><link href="https://fonts.googleapis.com/css2?family=Manrope:wght@400;600;700&display=swap" rel="stylesheet">
<style>{CSS}</style>
<script>new MutationObserver(()=>{{for(const c of document.querySelectorAll('.stack td:not([data-l])')){{let i=0,p=c;while(p=p.previousElementSibling)i+=p.colSpan;c.dataset.l=c.closest('table').rows[0].cells[i]?.textContent||''}}}}).observe(document,{{childList:true,subtree:true}})</script>
</head><body>{body}
<script type="application/json" id="data">{data}</script>
<script type="application/json" id="docs">{docs}</script>
<script>{script}</script>
</body></html>"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "docs", "site"))
    ap.add_argument("--junit", default=None, help="pytest --junitxml output to show the latest test run")
    a = ap.parse_args()
    register_docs()
    model, ont = load_model(), load_ontology()
    decisions = yaml.safe_load(open(os.path.join(ROOT, "docs", "knowledge", "decisions.yaml")))["entries"]
    payload = model_payload(model, ont, decisions, clients_payload(), tests_payload(a.junit))
    os.makedirs(os.path.join(a.out, "content"), exist_ok=True)
    shots = []
    for p in sorted(glob.glob(os.path.join(ROOT, "docs", "screenshots", "*.png"))):
        dst = os.path.join(a.out, "content", "img", os.path.basename(p))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(p, "rb") as fi, open(dst, "wb") as fo:
            fo.write(fi.read())
        shots.append({"src": f"content/img/{os.path.basename(p)}", "caption": os.path.splitext(os.path.basename(p))[0].replace("_", " ").replace("-", " ")})
    payload["screenshots"] = shots
    reg = yaml.safe_load(open(os.path.join(ROOT, "model", "metrics.yaml")))
    payload["metrics"] = [{"m": x["metric"], "fam": ([x["family"]] if isinstance(x.get("family"), str) else (x.get("family") or [])), "kind": x.get("kind"), "tier": x.get("tier"), "def": x.get("definition"),
                           "unit": x.get("unit"), "f": x.get("formula"), "std": x.get("standard"), "tables": x.get("gold_tables") or [],
                           "ts": x.get("temporal") == "time_series", "cmp": x.get("comparison"),
                           "tests": sorted({t.split("[")[0] for t in (x.get("verified_by") or [])})} for x in reg["metrics"]]
    payload["metric_summary"] = reg.get("summary", {})
    for anchor, (_, _, path) in DOCS.items():
        with open(os.path.join(a.out, "content", f"{anchor}.html"), "w") as f:
            f.write(md_to_html(open(os.path.join(ROOT, path)).read()))
    built = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    with open(os.path.join(a.out, "index.html"), "w") as f:
        f.write(page(payload, built))
    print(f"wrote {a.out}/index.html and {len(DOCS)} documents, {len(shots)} screenshots")


if __name__ == "__main__":
    main()

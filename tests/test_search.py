"""Semantic search (pmapp/search.py over gold.search_documents): relevance, security, integrity, behaviour.

* relevance  - the golden queries in tests/search_golden.yaml (names, practitioner language, meaning, graph
               relationships, combinations) plus aggregate recall / MRR floors;
* security   - for every LP persona and a battery of queries, every result is inside an *independent* oracle of
               that LP's exposure built from silver commitments / investments / loan facilities (not from the
               knowledge graph the index uses); no other LP's name, no board documents, no traversal through a
               node the LP cannot see; analysts never see investor records; outsiders are refused;
* integrity  - every business entity, metric, glossary term and screen has a document; numbers in documents equal
               the gold marts; vectors are unit length from the recorded model; screen routes exist in the app;
* behaviour  - degraded modes are reported, not silent; filters, limits, odd input; latency.
"""

from __future__ import annotations

import glob
import os
import re
import sys
import tempfile
import time

import numpy as np
import pandas as pd
import pytest
import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
APP = os.path.join(ROOT, "src", "apps", "pm_platform")
WH = os.environ.get("PM_WAREHOUSE", os.path.join(ROOT, ".local_warehouse"))
os.environ.setdefault("PM_LOCAL_WAREHOUSE", WH)
if not os.path.isdir(os.path.join(WH, "gold.db")):
    pytest.skip("run tools/run_pipeline_locally.py first", allow_module_level=True)
if not os.path.isdir(os.path.join(WH, "gold.db", "search_documents")):
    if os.environ.get("CI"):
        raise RuntimeError("gold.search_documents missing: the CI warehouse step must run tools/build_search_index.py")
    pytest.skip("run tools/build_search_index.py first", allow_module_level=True)
duckdb = pytest.importorskip("duckdb")
pytest.importorskip("fastapi")

os.environ["PM_APP_MODE"] = "local"
os.environ.setdefault("PM_LOCAL_OPS_DB", os.path.join(tempfile.mkdtemp(), "ops.sqlite"))
sys.path.insert(0, APP)
sys.path.insert(0, os.path.join(ROOT, "src"))

from pmapp.backends import make_backend  # noqa: E402
from pmapp.config import settings  # noqa: E402
from pmapp.embeddings import get_encoder  # noqa: E402
from pmapp.identity import DEMO_LP_USERS  # noqa: E402
from pmapp.search import SearchIndex, Viewer  # noqa: E402

GOLDEN = yaml.safe_load(open(os.path.join(ROOT, "tests", "search_golden.yaml")))["queries"]
VIEWERS = {
    "admin": Viewer("gp", role="ADMIN"),
    "ir": Viewer("gp", role="INVESTOR_RELATIONS"),
    "analyst": Viewer("gp", role="ANALYST"),
    "lp1": Viewer("lp", investor_ids=frozenset({"LP001"})),
    "lp2": Viewer("lp", investor_ids=frozenset({"LP002"})),
    "consultant": Viewer("lp", investor_ids=frozenset({"LP003", "LP004", "LP005"})),
}


@pytest.fixture(scope="module")
def ix() -> SearchIndex:
    return SearchIndex.load(make_backend(settings()))


@pytest.fixture(scope="module")
def enc():
    e = get_encoder()
    if e is None:
        if os.environ.get("CI"):
            raise RuntimeError("no embedding runtime in CI (fastembed + model must be in the image)")
        pytest.skip("fastembed not installed")
    return e


def _read(schema: str, table: str) -> pd.DataFrame:
    files = glob.glob(os.path.join(WH, f"{schema}.db", table, "**", "*.parquet"), recursive=True)
    return duckdb.connect().sql(f"SELECT * FROM read_parquet({files!r}, union_by_name=true)").df()


def _line(ix: SearchIndex, r: dict, full: bool = False) -> str:
    d = ix.docs.iloc[ix.idx[r["doc_id"]]]
    s = f"{r['doc_id']} | {r['title']} | {r['subtitle']}"
    return s + (f" | {d['body']}" if full else "")


# ---- relevance ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("g", GOLDEN, ids=[f"{g['as']}:{g['q']}" for g in GOLDEN])
def test_golden_query(ix, enc, g):
    res = ix.search(g["q"], VIEWERS[g["as"]], enc, limit=20)["results"]
    shown = "\n".join(_line(ix, r) for r in res[:8])
    k = g.get("k", 1)
    if "first" in g:
        assert res and re.search(g["first"], _line(ix, res[0]), re.I), f"first result should match {g['first']}:\n{shown}"
    if "top" in g:
        assert any(re.search(g["top"], _line(ix, r, True), re.I) for r in res[:k]), f"none of the top {k} match {g['top']}:\n{shown}"
    if "all" in g:
        of = [r for r in res if r["doc_type"] == g["of"]] if "of" in g else res
        assert of, f"no {g.get('of', '')} results:\n{shown}"
        bad = [r for r in of[:k] if not re.search(g["all"], _line(ix, r, True), re.I)]
        assert not bad, f"results not matching {g['all']}: {[r['title'] for r in bad]}\n{shown}"
    if "none" in g:
        bad = [r for r in res if re.search(g["none"], _line(ix, r), re.I)]
        assert not bad, f"must not be visible to {g['as']}: {[r['doc_id'] for r in bad]}"


def test_relevance_floors(ix, enc):
    """Aggregate quality over the positive golden queries: recall@5 and mean reciprocal rank."""
    rr, hit5 = [], 0
    pos = [g for g in GOLDEN if "first" in g or "top" in g]
    for g in pos:
        pat = g.get("first") or g.get("top")
        res = ix.search(g["q"], VIEWERS[g["as"]], enc, limit=20)["results"]
        rank = next((n + 1 for n, r in enumerate(res) if re.search(pat, _line(ix, r, True), re.I)), None)
        rr.append(1 / rank if rank else 0)
        hit5 += bool(rank and rank <= 5)
    mrr, recall5 = float(np.mean(rr)), hit5 / len(pos)
    print(f"golden: {len(pos)} queries, recall@5 {recall5:.2f}, MRR {mrr:.2f}")
    assert recall5 >= 0.95 and mrr >= 0.85, (recall5, mrr)


HELDOUT = yaml.safe_load(open(os.path.join(ROOT, "tests", "search_golden.yaml")))["heldout"]


def _hit3(ix, enc, g) -> bool:
    res = ix.search(g["q"], VIEWERS["admin"], enc, limit=5)["results"]
    return any(re.search(g["top"], _line(ix, r, True), re.I) for r in res[:3])


def test_heldout_paraphrases(ix, enc):
    """Plain-English phrasings written after tuning and never tuned on (13/16 when written)."""
    hits = [g["q"] for g in HELDOUT if _hit3(ix, enc, g)]
    print(f"held-out paraphrases: {len(hits)}/{len(HELDOUT)} in the top 3")
    assert len(hits) / len(HELDOUT) >= 0.75, sorted({g["q"] for g in HELDOUT} - set(hits))


def _passes(ix, enc, g, use) -> bool:
    res = ix.search(g["q"], VIEWERS[g.get("as", "admin")], enc, limit=20, use=use)["results"]
    if "first" in g:
        return bool(res) and bool(re.search(g["first"], _line(ix, res[0]), re.I))
    if "top" in g:
        return any(re.search(g["top"], _line(ix, r, True), re.I) for r in res[: g.get("k", 3)])
    of = [r for r in res if r["doc_type"] == g.get("of", r["doc_type"])][: g.get("k", 5)]
    return bool(of) and all(re.search(g["all"], _line(ix, r, True), re.I) for r in of)


def test_ablation_every_component_earns_its_place(ix, enc):
    """Switch retrieval components off one at a time. The full hybrid is never worse than any subset on the golden
    set, keywords alone are clearly worse, and the knowledge graph is what makes relational answers exact
    (test_graph_answers_match_independent_oracles fails with it off, see below)."""
    pos = [g for g in GOLDEN if "none" not in g]
    score = {name: sum(_passes(ix, enc, g, use) for g in pos) for name, use in {
        "keywords": (), "+vocabulary": ("vocabulary",), "+graph": ("vocabulary", "graph"),
        "full": ("vocabulary", "graph", "meaning"), "no vocabulary": ("graph", "meaning")}.items()}
    print("ablation (golden passes of", len(pos), "):", score)
    assert score["full"] == len(pos)
    assert all(score["full"] >= v for v in score.values())
    assert score["keywords"] <= score["full"] - 3 and score["no vocabulary"] < score["full"]


RELATIONAL = [  # (query, result type, oracle SQL over silver / gold, not the knowledge graph)
    ("investors in halcyon crest capital solutions fund i", "Investor",
     "SELECT DISTINCT 'Investor:' || investor_id FROM {silver.fact_commitment} WHERE fund_id = 'F026'"),
    ("loans of halcyon crest capital solutions fund i", "Loan",
     "SELECT DISTINCT 'Loan:' || loan_id FROM {gold.loan_metrics_quarterly} WHERE fund_id = 'F026' AND is_open "
     "AND as_of_date = (SELECT max(as_of_date) FROM {gold.loan_metrics_quarterly})"),
    ("loans to borrowers backed by Brackenhurst Partners", "Loan",
     "SELECT 'Loan:' || l.loan_id FROM {silver.dim_loan_facility} l JOIN {silver.dim_borrower} b USING (borrower_id) "
     "WHERE b.sponsor_name = 'Brackenhurst Partners'"),
]


def _oracle_sql(sql: str) -> set[str]:
    def src(m):
        schema, table = m.group(1).split(".")
        files = glob.glob(os.path.join(WH, f"{schema}.db", table, "**", "*.parquet"), recursive=True)
        return f"read_parquet({files!r}, union_by_name=true)"
    return {r[0] for r in duckdb.connect().sql(re.sub(r"\{([a-z_.]+)\}", src, sql)).fetchall()}


@pytest.mark.parametrize("q,typ,sql", RELATIONAL, ids=[r[0] for r in RELATIONAL])
def test_graph_answers_match_independent_oracles(ix, enc, q, typ, sql):
    """A relationship question is answered by traversal: exactly the related entities (current holdings for
    positions), no more, no fewer, each with its path. Without the graph, keyword ranking is not exact."""
    want = _oracle_sql(sql)
    out = ix.search(q, VIEWERS["admin"], enc, limit=50)
    got = [r for r in out["results"] if r["doc_type"] == typ]
    assert "graph" in out["modes"] and {r["doc_id"] for r in got} == want
    assert all(any(x["kind"] == "graph" for x in r["reasons"]) for r in got)
    flat = ix.search(q, VIEWERS["admin"], enc, limit=50, use=("vocabulary", "meaning"))
    top = [r["doc_id"] for r in flat["results"] if r["doc_type"] == typ][: len(want)]
    assert set(top) != want, "keyword ranking alone happened to be exact: the oracle is too easy"


# ---- security ----------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def oracle():
    """LP exposure from silver, independent of the knowledge graph: investor -> visible node ids."""
    com = _read("silver", "fact_commitment")[["investor_id", "fund_id"]].drop_duplicates()
    inv = _read("silver", "fact_investment")[["fund_id", "company_id"]].drop_duplicates()
    lf = _read("silver", "dim_loan_facility")[["fund_id", "loan_id", "borrower_id"]].drop_duplicates()
    bor = _read("silver", "dim_borrower")[["borrower_id", "sponsor_name"]].drop_duplicates()
    out: dict[str, set[str]] = {}
    for investor, funds in com.groupby("investor_id")["fund_id"]:
        f = set(funds)
        loans = lf[lf["fund_id"].isin(f)]
        sponsors = set(bor[bor["borrower_id"].isin(loans["borrower_id"])]["sponsor_name"].dropna())
        out[investor] = ({f"Fund:{x}" for x in f} | {f"Company:{x}" for x in inv[inv["fund_id"].isin(f)]["company_id"]}
                         | {f"Loan:{x}" for x in loans["loan_id"]} | {f"Borrower:{x}" for x in loans["borrower_id"]}
                         | {f"Investor:{investor}"} | {f"sponsor-name:{s}" for s in sponsors})
    return out


BATTERY = ["loans", "borrowers", "companies", "investors", "funds", "board update", "covenant breach", "non accrual",
           "healthcare companies", "technology borrowers", "pension", "family office", "insurance", "sponsor", "fund iii",
           "capital solutions", "loans of halcyon crest capital solutions fund i", "who are the lps", "apexpath", "LN-F026-006",
           "revised operating plan", "decision", "restatement", "commitment", "europe", "software"]


@pytest.mark.parametrize("persona", sorted(k for k, v in DEMO_LP_USERS.items() if v["investors"] != "*"))
def test_lp_results_stay_inside_their_exposure(ix, enc, oracle, persona):
    inv = set(DEMO_LP_USERS[persona]["investors"])
    allowed = set().union(*(oracle.get(i, set()) for i in inv))
    names = _read("silver", "dim_investor")[["investor_id", "investor_name"]]
    others = [n for i, n in zip(names["investor_id"], names["investor_name"]) if i not in inv and isinstance(n, str) and len(n) > 6]
    v = Viewer("lp", investor_ids=frozenset(inv))
    titles = dict(zip(ix.docs["doc_id"], ix.docs["title"]))
    queries = BATTERY + [str(n) for n in others[:25]]
    for q in queries:
        out = ix.search(q, v, enc, limit=50)
        for r in out["results"]:
            did, t = r["doc_id"], r["doc_type"]
            assert t not in ("Document", "Decision") and not did.startswith("screen:gp:"), f"{persona} / {q!r}: GP-only {did}"
            if t in ("Fund", "Company", "Loan", "Borrower", "Investor"):
                assert did in allowed, f"{persona} / {q!r}: {did} is outside the LP's exposure"
            if t == "Sponsor":
                assert f"sponsor-name:{titles[did]}" in allowed, f"{persona} / {q!r}: sponsor {did} not behind any exposed loan"
            text = f"{r['title']} {r['subtitle']} {ix.docs.at[ix.idx[did], 'body']}"
            leaked = [n for n in others if n in text]
            assert not leaked, f"{persona} / {q!r}: {did} mentions other LPs {leaked[:3]}"
            for step in next((x["path"] for x in r["reasons"] if x["kind"] == "graph"), []):
                for ent in (step[0], step[2]):
                    hit = ix.docs[ix.docs["title"] == ent]
                    assert len(hit) and ix.visible(v)[hit.index[0]], f"{persona} / {q!r}: path through invisible {ent}"
        for e in out["interpretation"]["entities"]:
            assert ix.visible(v)[ix.idx[e["doc_id"]]], f"{persona} / {q!r}: linked an invisible entity {e}"


def test_visibility_matrix(ix):
    vis = {k: ix.visible(v) for k, v in VIEWERS.items()}
    t = ix.types
    assert vis["admin"][t == "Investor"].all() and vis["ir"][t == "Investor"].all()
    assert not vis["analyst"][t == "Investor"].any()
    assert vis["analyst"][t == "Document"].all() and not vis["lp1"][t == "Document"].any()
    assert not ix.visible(Viewer("gp", role=None)).any()
    lp1 = vis["lp1"]
    assert lp1[t == "Investor"].sum() == 1 and ix.docs[lp1 & (t == "Investor")]["doc_id"].iloc[0] == "Investor:LP001"
    for k in ("lp1", "lp2", "consultant"):
        assert not vis[k][np.char.startswith(ix.docs["doc_id"].to_numpy().astype(str), "screen:gp:")].any()
    preview = ix.visible(Viewer("lp", all_investors=True))
    assert preview[t == "Investor"].all() and not preview[t == "Document"].any()


def test_api_entitlements():
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from server.main import app

    c = TestClient(app)
    h = lambda e: {"X-PM-Demo-User": e}  # noqa: E731
    r = c.get("/api/search/semantic", params={"q": "apexpath"}, headers=h("maria.chen@halcyon-crest.example"))
    assert r.status_code == 200 and r.json()["results"][0]["doc_id"] == "Borrower:B0046"
    assert r.json()["results"][0]["route"] == "/gp/graph/Borrower:B0046"
    r = c.get("/api/search/semantic", params={"q": "apexpath"}, headers=h("cio@northbridge-pension.example"))
    assert r.status_code == 200 and not [x for x in r.json()["results"] if "Apexpath" in x["title"]]
    assert c.get("/api/search/semantic", params={"q": "tvpi"}, headers=h("outsider@example.com")).status_code == 403
    r = c.get("/api/search/semantic", params={"q": "tvpi", "investor": "LP002"}, headers=h("cio@northbridge-pension.example"))
    assert r.status_code == 403
    r = c.get("/api/search/semantic", params={"q": "tvpi", "investor": "LP004"}, headers=h("advisor@meridian-consulting.example"))
    assert r.status_code == 200 and r.json()["results"][0]["route"].startswith("/lp/metrics")
    assert c.get("/api/search/semantic", params={"q": ""}, headers=h("maria.chen@halcyon-crest.example")).status_code == 422
    assert c.get("/api/search/semantic", params={"q": "x" * 301}, headers=h("maria.chen@halcyon-crest.example")).status_code == 422


# ---- integrity ---------------------------------------------------------------------------------------------

def test_every_entity_metric_term_and_screen_is_searchable(ix):
    ids = set(ix.docs["doc_id"])
    nodes = _read("kg", "nodes")
    biz = nodes[(nodes["layer"] == "business") & (nodes["node_type"] != "GeneralPartner")]
    missing = set(biz["node_id"]) - ids
    assert not missing, sorted(missing)[:10]
    reg = yaml.safe_load(open(os.path.join(ROOT, "model", "metrics.yaml")))["metrics"]
    assert {f"metric:{m['metric']}" for m in reg} <= ids
    assert len(reg) == (ix.types == "Metric").sum()
    routes = open(os.path.join(APP, "frontend", "src", "main.tsx")).read()
    for r in ix.docs.itertuples():
        for route in (r.route_gp, r.route_lp):
            if isinstance(route, str):  # every route a result can open exists in the app's router
                path = route.split("?")[0].lstrip("/")
                if not re.search(f'path="{re.escape(path)}"', routes):
                    parent = path.rsplit("/", 1)[0]
                    assert re.search(f'path="{re.escape(parent)}/:[a-zA-Z]+"', routes), route
    assert ix.docs["doc_id"].is_unique


def test_document_numbers_equal_gold(ix):
    """Descriptions quote governed values: fund TVPI / IRR and loan interest cover match the gold marts."""
    fp = _read("gold", "fund_performance_quarterly")
    fp = fp[(fp["currency_basis"] == "LOCAL")].sort_values("as_of_date").groupby("fund_id").tail(1).set_index("fund_id")
    checked = 0
    for r in ix.docs[ix.types == "Fund"].itertuples():
        key = r.doc_id.split(":")[1]
        if key not in fp.index:
            continue
        m = re.search(r"TVPI ([\d.]+)x, net IRR (-?[\d.]+)%", r.body)
        assert m, r.body[:200]
        assert float(m.group(1)) == pytest.approx(round(fp.at[key, "tvpi"], 2), abs=0.005)
        if fp.at[key, "irr"] == fp.at[key, "irr"]:
            assert float(m.group(2)) == pytest.approx(round(fp.at[key, "irr"] * 100, 1), abs=0.05)
        checked += 1
    lm = _read("gold", "loan_metrics_quarterly").sort_values("as_of_date").groupby("loan_id").tail(1).set_index("loan_id")
    for r in ix.docs[ix.types == "Loan"].itertuples():
        m = re.search(r"interest cover ([\d.]+)x", r.body)
        key = r.doc_id.split(":")[1]
        if m and key in lm.index:
            assert float(m.group(1)) == pytest.approx(round(lm.at[key, "interest_coverage"], 2), abs=0.005)
            checked += 1
    assert checked > 200


def test_vectors_match_the_recorded_model(ix, enc):
    assert ix.has_vectors and ix.model == enc.name
    norms = np.linalg.norm(ix.emb, axis=1)
    assert np.allclose(norms, 1, atol=1e-3) and ix.emb.shape == (ix.n, 384)
    i = ix.idx["metric:tvpi"]
    again = enc.passages([ix.docs.at[i, "text"]])[0]
    assert float(again @ ix.emb[i]) > 0.999  # the index is reproducible from its text


def test_vocabulary_is_well_formed():
    v = yaml.safe_load(open(os.path.join(ROOT, "model", "search_vocabulary.yaml")))
    seen: dict[str, int] = {}
    for n, group in enumerate(v["synonyms"]):
        assert len(group) >= 2, group
        for p in group:
            assert p == p.lower().strip(), p
            assert p not in seen, f"'{p}' is in two synonym groups ({seen.get(p)} and {n})"
            seen[p] = n
    assert set(v["type_words"]) >= {"Fund", "Loan", "Borrower", "Company", "Investor"}


# ---- behaviour ---------------------------------------------------------------------------------------------

def test_degrades_visibly_without_the_model(ix, enc):
    out = ix.search("dry powder", VIEWERS["admin"], None)
    assert "meaning" not in out["modes"] and out["note"] and out["results"]

    class Other:
        name = "some-other-model"

        def query(self, text):
            raise AssertionError("must not embed with a different model")

    out = ix.search("dry powder", VIEWERS["admin"], Other())
    assert "meaning" not in out["modes"] and "different" in out["note"]


def test_interpretation_and_reasons(ix, enc):
    out = ix.search("loans of halcyon crest capital solutions fund i in breach", VIEWERS["admin"], enc)
    it = out["interpretation"]
    assert it["types"] == ["Loan"] and it["entities"][0]["doc_id"] == "Fund:F026" and "graph" in out["modes"]
    loans = [r for r in out["results"] if r["doc_type"] == "Loan"]
    assert loans[0]["doc_id"] == "Loan:LN-F026-006"  # the one in breach, ranked first within the traversal
    assert any(x["kind"] == "graph" and "holds" in x["text"] for x in loans[0]["reasons"])
    out = ix.search("dry powder", VIEWERS["admin"], enc)
    assert out["interpretation"]["synonyms"][0]["means"] == "unfunded commitment"


def test_odd_input_and_filters(ix, enc):
    for q in ["", "   ", "%%%", "'; drop table x; --", "a", "ü日本", "x" * 1000]:
        out = ix.search(q, VIEWERS["admin"], enc)
        assert isinstance(out["results"], list)
    out = ix.search("covenant", VIEWERS["admin"], enc, types=["Metric"])
    assert out["results"] and {r["doc_type"] for r in out["results"]} == {"Metric"}
    assert len(ix.search("loan", VIEWERS["admin"], enc, limit=3)["results"]) <= 3


def test_latency(ix, enc):
    qs = [g["q"] for g in GOLDEN]
    ix.search("warm up", VIEWERS["admin"], enc)
    t = []
    for q in qs:
        s = time.perf_counter()
        ix.search(q, VIEWERS["admin"], enc)
        t.append(time.perf_counter() - s)
    p95 = float(np.percentile(t, 95))
    print(f"search latency p50 {np.median(t) * 1000:.0f} ms, p95 {p95 * 1000:.0f} ms")
    assert p95 < 0.5

"""Semantic search: hybrid retrieval over gold.search_documents, guided by the knowledge graph, secured per user.

A query runs through five steps:

1. **Understand.** Tokens are normalised and matched against the governed vocabulary
   (gold.search_vocabulary): synonym phrases ("dry powder" → unfunded commitment), type words ("loans",
   "borrowers") and entity mentions (names and ids of funds, borrowers, companies, sponsors, sectors ...
   linked to knowledge-graph nodes).
2. **Retrieve, three ways.**
   * keywords: BM25 over title / keywords / subtitle / body (field-weighted), with synonym expansion at a lower
     weight, so ids and exact names always win;
   * meaning: cosine similarity between the query embedding and each document's embedding (same model as the
     index, checked), so "who is close to breaching" finds the covenant watchlist;
   * the knowledge graph: when the query names an entity *and* asks for another type ("loans of Fund III",
     "healthcare companies", "borrowers backed by <sponsor>"), the answer is a traversal (one or two hops over
     current edges), ranked by the rest of the query. A named entity is also returned itself.
3. **Secure.** Each user sees only documents their entitlements allow, applied *before* ranking, to the
   traversal too (it never walks through a node the user cannot see).
4. **Fuse.** Reciprocal-rank fusion of the lists (exact > graph > keywords ≈ meaning), boosted for the type asked for.
5. **Explain.** Every hit says why it matched (name, terms, synonym, meaning score, graph path), and the
   response says how the query was interpreted and which retrieval modes ran.

Numbers in the documents are governed gold values as of the index build; search never computes or invents them.
"""

from __future__ import annotations

import math
import re
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

STOP = set("a an and are as at be by did do does for from has have how i in is it its me my of on or our show the their them there these this to us was we what when where which who why will with you your all any list find give tell get about than over into".split())
# words too generic to identify an entity on their own
GENERIC = set("fund funds capital partners partner holdings holding group inc ltd llc lp plc co company companies limited corp corporation intermediate halcyon crest the of and i ii iii iv v vi vii".split())
LINKABLE = ("Fund", "Borrower", "Company", "Investor", "Sponsor", "Sector", "Country", "Region", "Index")
ENTITY_TYPES = LINKABLE + ("Loan", "Document")
FIELD_W = {"title": 3.0, "keywords": 2.0, "subtitle": 1.5, "body": 1.0}
K1, B = 1.2, 0.75
RRF_K = 60
LIST_W = {"exact": 3.0, "graph": 2.0, "keyword": 1.0, "meaning": 1.0}
EDGE_WORDS = {"HOLDS_LOAN": "holds", "INVESTED_IN": "invested in", "LENDS_TO": "lends to", "BORROWED_BY": "borrowed by",
              "IN_SECTOR": "in sector", "LOCATED_IN": "located in", "SPONSORED_BY": "sponsored by", "DESCRIBES": "describes",
              "COMMITTED_TO": "committed to", "BENCHMARKED_AGAINST": "benchmarked against", "IN_REGION": "in region",
              "MANAGED_BY": "managed by"}
# never traversed for search (the GP's own node; investor stakes are reached through COMMITTED_TO)
SKIP_EDGES = {"HAS_STAKE_IN", "MANAGED_BY"}
# knowledge without a page of its own: the full text travels with the hit and is shown inline
INLINE = ("Metric", "Term", "Convention", "Academy", "Decision")


def _stem(t: str) -> str:
    if len(t) > 4 and t.endswith("ies"):
        return t[:-3] + "y"
    if len(t) > 3 and t.endswith("s") and not t.endswith(("ss", "us", "is")):
        return t[:-1]
    return t


def tokens(text: str) -> list[str]:
    """Lowercase word tokens (stemmed) plus compound ids kept whole (ln-f026-006, ks_pme)."""
    s = (text or "").lower()
    out = [_stem(w) for w in re.findall(r"[a-z0-9]+", s)]
    out += re.findall(r"[a-z0-9]+(?:[-_][a-z0-9]+)+", s)
    return out


def content_tokens(text: str) -> list[str]:
    return [t for t in tokens(text) if t not in STOP]


@dataclass
class Viewer:
    """Who is searching. ``side`` is the experience (gp workbench or lp portal)."""

    side: str  # "gp" | "lp"
    role: str | None = None  # GP role
    investor_ids: frozenset[str] = frozenset()  # LP entitlement (all investors for IR preview)
    all_investors: bool = False

    def key(self) -> tuple:
        return (self.side, self.role, self.all_investors, tuple(sorted(self.investor_ids)))


@dataclass
class SearchIndex:
    docs: pd.DataFrame
    emb: np.ndarray | None
    model: str | None
    vocab: pd.DataFrame
    adj: dict[str, list[tuple[str, str, bool]]]  # node -> [(edge_type, other, outgoing)]
    built_at: float = field(default_factory=time.time)

    # ---- construction --------------------------------------------------------------------------------
    def __post_init__(self) -> None:
        d = self.docs
        self.n = len(d)
        self.idx = {k: i for i, k in enumerate(d["doc_id"])}
        self.node_idx = {k: i for i, k in enumerate(d["node_id"]) if isinstance(k, str)}
        self.types = d["doc_type"].to_numpy()
        self.audience = d["audience"].to_numpy()
        self.inv_ids = [set(x) if x is not None else set() for x in d["investor_ids"]]
        # field-weighted BM25 postings
        post: dict[str, dict[int, float]] = defaultdict(dict)
        dl = np.zeros(self.n, dtype=np.float32)
        for f, w in FIELD_W.items():
            for i, text in enumerate(d[f].fillna("").astype(str)):
                for t in tokens(text):
                    post[t][i] = post[t].get(i, 0.0) + w
                    dl[i] += w
        self.avgdl = float(dl.mean()) if self.n else 1.0
        self.dl = dl
        self.post = {t: (np.fromiter(p.keys(), dtype=np.int32), np.fromiter(p.values(), dtype=np.float32)) for t, p in post.items()}
        self.idf = {t: math.log(1 + (self.n - len(p[0]) + 0.5) / (len(p[0]) + 0.5)) for t, p in self.post.items()}
        # vocabulary: phrase token tuples
        self.syn: dict[tuple[str, ...], str] = {}
        self.syn_groups: dict[str, list[tuple[str, ...]]] = defaultdict(list)
        self.syn_canon: dict[str, str] = {}
        self.type_words: dict[tuple[str, ...], str] = {}
        for r in self.vocab.itertuples():
            tk = tuple(tokens(r.phrase))
            if not tk:
                continue
            if r.kind == "synonym":
                self.syn[tk] = r.group_id
                self.syn_groups[r.group_id].append(tk)
                self.syn_canon[r.group_id] = r.canonical
            else:
                self.type_words[tk] = r.canonical
        # entity n-grams for linking (names) and ids
        grams: dict[tuple[str, ...], set[int]] = defaultdict(set)
        self.ids: dict[str, int] = {}
        for i in np.flatnonzero(np.isin(self.types, LINKABLE)):
            title = str(d.at[i, "title"])
            tk = [_stem(w) for w in re.findall(r"[a-z0-9]+", title.lower())]
            for n in range(1, min(6, len(tk)) + 1):
                for j in range(len(tk) - n + 1):
                    g = tuple(tk[j:j + n])
                    if all(w in GENERIC or w in STOP or w.isdigit() for w in g):
                        continue
                    grams[g].add(int(i))
            node = d.at[i, "node_id"]
            if isinstance(node, str):
                self.ids[node.split(":", 1)[1].lower()] = int(i)
        for i in np.flatnonzero(self.types == "Loan"):
            self.ids[str(d.at[i, "node_id"]).split(":", 1)[1].lower()] = int(i)
        # a partial name links only when it is not ordinary platform language ("public", "private markets"):
        # the phrase must not occur in the knowledge documents; a whole name always links
        know = " " + " ".join(" ".join(_stem(w) for w in re.findall(r"[a-z0-9]+", str(t).lower()))
                              for t in d.loc[~np.isin(self.types, ENTITY_TYPES), ["title", "body"]].fillna("").agg(" ".join, axis=1)) + " "
        whole = {tuple(w for w in (_stem(x) for x in re.findall(r"[a-z0-9]+", str(d.at[i, "title"]).lower()))) for i in np.flatnonzero(np.isin(self.types, LINKABLE))}
        self.grams = {g: s for g, s in grams.items()
                      if len(s) <= 3 and len(" ".join(g)) >= 4 and (g in whole or f" {' '.join(g)} " not in know)}
        # a whole name links to the entity of that exact name, however many other names contain it
        self.exact_names: dict[tuple[str, ...], list[int]] = defaultdict(list)
        for i in np.flatnonzero(np.isin(self.types, LINKABLE)):
            self.exact_names[tuple(_stem(x) for x in re.findall(r"[a-z0-9]+", str(d.at[i, "title"]).lower()))].append(int(i))
        self.has_vectors = self.emb is not None and len(self.emb) == self.n
        # metric / glossary titles as token tuples (for synonym -> concept)
        self.concepts: dict[tuple[str, ...], list[int]] = defaultdict(list)
        for i in np.flatnonzero(np.isin(self.types, ["Metric", "Term"])):
            self.concepts[tuple(tokens(str(d.at[i, "title"])))].append(int(i))

    @classmethod
    def load(cls, backend) -> SearchIndex:
        docs = backend.query("SELECT * FROM {gold}.search_documents")
        vocab = backend.query("SELECT group_id, kind, canonical, phrase FROM {gold}.search_vocabulary")
        edges = backend.query("""SELECT DISTINCT src_id, edge_type, dst_id FROM {kg}.edges
                                 WHERE layer = 'business' AND (as_of_date IS NULL OR as_of_date = (SELECT max(as_of_date) FROM {kg}.edges))""")
        emb, model = None, None
        if "embedding" in docs.columns and len(docs):
            emb = np.vstack([np.asarray(v, dtype=np.float32) for v in docs["embedding"]])
            model = str(docs["embedding_model"].iloc[0])
            docs = docs.drop(columns=["embedding"])
        docs["investor_ids"] = [list(x) if x is not None else [] for x in docs["investor_ids"]]
        adj: dict[str, list[tuple[str, str, bool]]] = defaultdict(list)
        for s, et, t in edges.itertuples(index=False):
            if et in SKIP_EDGES:
                continue
            adj[s].append((et, t, True))
            adj[t].append((et, s, False))
        return cls(docs.reset_index(drop=True), emb, model, vocab, dict(adj))

    # ---- security ------------------------------------------------------------------------------------
    def visible(self, v: Viewer) -> np.ndarray:
        a = self.audience
        if v.side == "gp":
            if v.role not in ("ADMIN", "INVESTOR_RELATIONS", "ANALYST"):
                return np.zeros(self.n, dtype=bool)
            ok = np.isin(a, ["public", "gp", "gp_screen", "lp_scoped"])
            if v.role in ("ADMIN", "INVESTOR_RELATIONS"):
                ok |= a == "gp_investors"
            return ok
        ok = np.isin(a, ["public", "lp_screen"])
        scoped = np.isin(a, ["lp_scoped", "gp_investors"])
        if v.all_investors:
            return ok | scoped
        inv = v.investor_ids
        ok |= scoped & np.array([bool(s & inv) for s in self.inv_ids])
        return ok

    # ---- query understanding -------------------------------------------------------------------------
    def understand(self, q: str, vis: np.ndarray) -> dict:
        tk = tokens(q)
        words = [w for w in re.findall(r"[a-z0-9]+", q.lower())]
        stems = [_stem(w) for w in words]
        used = [False] * len(stems)
        syn_hits, types, mentions = [], [], []

        def scan(table, maxn=6, minn=1):
            found = []
            for n in range(min(maxn, len(stems)), minn - 1, -1):
                for j in range(len(stems) - n + 1):
                    if any(used[j:j + n]):
                        continue
                    g = tuple(stems[j:j + n])
                    if g in table:
                        found.append((j, n, g))
                        for k in range(j, j + n):
                            used[k] = True
            return found

        # ids first (ln-f026-006, f017, lp001); the parts of a compound id are not ids themselves
        compounds = re.findall(r"[a-z0-9]+(?:[-_][a-z0-9]+)+", q.lower())
        parts = {p for c in compounds for p in re.split(r"[-_]", c)}
        for t in compounds + [w for w in words if w not in parts]:
            i = self.ids.get(t)
            if i is not None and vis[i] and i not in [m["i"] for m in mentions]:
                mentions.append({"i": i, "how": "id"})
                for k, w in enumerate(words):
                    if w == t or (t in compounds and w in re.split(r"[-_]", t)):
                        used[k] = True
        for j, n, g in scan(self.exact_names, 8):
            for i in self.exact_names[g]:
                if vis[i] and i not in [m["i"] for m in mentions]:
                    mentions.append({"i": i, "how": "name"})
        before = list(used)
        for j, n, g in scan(self.grams):
            cands = [i for i in self.grams[g] if vis[i]]
            if not cands:
                for k in range(j, j + n):
                    used[k] = before[k]
                continue
            for i in cands:
                if i not in [m["i"] for m in mentions]:
                    mentions.append({"i": i, "how": "name", "ambiguous": len(cands) > 1})
        # a governed phrase of 3+ words beats a type word inside it ("chance a borrower defaults" is PD, not borrowers)
        for j, n, g in scan(self.syn, minn=3):
            syn_hits.append((" ".join(words[j:j + n]), self.syn[g]))
        for j, n, g in scan(self.type_words, 3):
            types.append(self.type_words[g])
        for j, n, g in scan(self.syn):
            syn_hits.append((" ".join(words[j:j + n]), self.syn[g]))
        residual = [w for w, u in zip(words, used) if not u and w not in STOP]
        return {"tokens": tk, "synonyms": syn_hits, "types": list(dict.fromkeys(types)), "mentions": mentions, "residual": residual}

    # ---- retrieval -----------------------------------------------------------------------------------
    def bm25(self, weighted_terms: dict[str, float]) -> np.ndarray:
        s = np.zeros(self.n, dtype=np.float32)
        for t, wq in weighted_terms.items():
            p = self.post.get(t)
            if p is None:
                continue
            ids, tf = p
            norm = tf + K1 * (1 - B + B * self.dl[ids] / self.avgdl)
            s[ids] += wq * self.idf[t] * tf * (K1 + 1) / norm
        return s

    def expand(self, u: dict, q: str) -> tuple[dict[str, float], list[dict]]:
        terms: dict[str, float] = {}
        for t in content_tokens(q):
            terms[t] = max(terms.get(t, 0), 1.0)
        used = []
        for phrase, gid in u["synonyms"]:
            alts = [g for g in self.syn_groups[gid] if " ".join(g) != " ".join(tokens(phrase))]
            canon = self.syn_groups[gid][0]
            for g in alts:  # the concept's own name counts like the user's words; other aliases less
                for t in g:
                    if t not in STOP:
                        terms[t] = max(terms.get(t, 0), 1.0 if g == canon else 0.4)
            used.append({"phrase": phrase, "means": self.syn_canon[gid], "group": [" ".join(g) for g in self.syn_groups[gid]][:6]})
        return terms, used

    def graph_expand(self, starts: list[int], want: set[str], vis: np.ndarray, max_hops: int = 2) -> dict[int, list[tuple[str, str, str]]]:
        """Nodes of the wanted types reachable from the mentioned entities through visible nodes only.
        Returns doc index -> path [(from title, edge words, to title)]."""
        found: dict[int, list] = {}
        for s in starts:
            node = self.docs.at[s, "node_id"]
            frontier = [(node, [])]
            seen = {node}
            for _hop in range(max_hops):
                nxt = []
                for cur, path in frontier:
                    for et, other, outgoing in self.adj.get(cur, ()):
                        if other in seen:
                            continue
                        i = self.node_idx.get(other)
                        if i is None or not vis[i]:
                            continue
                        seen.add(other)
                        a = self.docs.at[self.node_idx[cur], "title"] if cur in self.node_idx else cur
                        b = self.docs.at[i, "title"]
                        verb = EDGE_WORDS.get(et, et.lower())
                        step = (a, verb, b) if outgoing else (b, verb, a)
                        p2 = path + [step]
                        if self.types[i] in want:
                            found.setdefault(i, p2)
                        else:
                            nxt.append((other, p2))
                if any(self.types[i] in want for i in found):
                    break
                frontier = nxt
        return found

    # ---- search --------------------------------------------------------------------------------------
    def search(self, q: str, viewer: Viewer, encoder=None, limit: int = 20, types: list[str] | None = None,
               use: tuple[str, ...] = ("vocabulary", "graph", "meaning")) -> dict:
        """``use`` switches retrieval components off for evaluation (tests/test_search.py ablation)."""
        t0 = time.time()
        q = (q or "").strip()[:300]
        vis = self.visible(viewer)
        if types:
            vis = vis & np.isin(self.types, types)
        u = self.understand(q, vis)
        if "vocabulary" not in use:
            u["synonyms"], u["types"] = [], []
        terms, syn_used = self.expand(u, q)
        modes = ["keyword"] + (["vocabulary"] if "vocabulary" in use else [])
        if "meaning" not in use:
            encoder = None
        lists: dict[str, list[int]] = {}

        # keywords
        kw = self.bm25(terms)
        kw[~vis] = 0
        order = np.argsort(-kw)
        lists["keyword"] = [int(i) for i in order[:100] if kw[i] > 0]

        # meaning
        cos = None
        mode_note = None
        if self.has_vectors and encoder is not None and getattr(encoder, "name", None) == self.model:
            qv = encoder.query(q)
            cos = self.emb @ qv
            cos[~vis] = -1
            top = float(cos.max()) if self.n else 0
            floor = max(0.62, top - 0.10)
            order = np.argsort(-cos)
            lists["meaning"] = [int(i) for i in order[:60] if cos[i] >= floor]
            modes.append("meaning")
        elif self.has_vectors and "meaning" in use:
            mode_note = "semantic model unavailable or different from the index; keyword, vocabulary and graph search only"

        # exact: ids and full names
        exact = [m["i"] for m in u["mentions"] if m["how"] == "id" or not m.get("ambiguous")]
        concept_of: dict[int, str] = {}
        ql = q.lower()
        for i in np.flatnonzero(vis):
            if str(self.docs.at[i, "title"]).lower() == ql and i not in exact:
                exact.append(int(i))
        # a synonym names a governed concept ("money multiple" -> the tvpi metric): that definition ranks first
        for _phrase, gid in u["synonyms"]:
            for g in self.syn_groups[gid]:
                for i in self.concepts.get(g, ()):
                    if vis[i] and i not in exact:
                        exact.append(i)
                        concept_of[i] = self.syn_canon[gid]
        lists["exact"] = exact

        # graph
        # the first type named is what is asked for ("companies owned by funds X committed to"); later ones are the route
        want = {next(t for t in u["types"] if t in ENTITY_TYPES)} if any(t in ENTITY_TYPES for t in u["types"]) else set()
        paths: dict[int, list] = {}
        if u["mentions"] and want and "graph" in use:
            starts = [m["i"] for m in u["mentions"] if self.types[m["i"]] not in want] or [m["i"] for m in u["mentions"]]
            paths = self.graph_expand(starts, want, vis)
            if paths:
                modes.append("graph")
                # rank traversal results by the rest of the query (keywords + meaning), else by name
                res = " ".join(u["residual"])
                rk = self.bm25({t: 1.0 for t in content_tokens(res)}) if res else np.zeros(self.n, dtype=np.float32)
                rc = (self.emb @ encoder.query(res)) if (res and "meaning" in modes) else np.zeros(self.n, dtype=np.float32)
                lists["graph"] = sorted(paths, key=lambda i: (-(rk[i] / (rk.max() or 1) + rc[i]), str(self.docs.at[i, "title"])))
                if res:  # residual words narrow a traversal ("loans of X in breach"): unrelated graph nodes drop
                    hit = [i for i in lists["graph"] if rk[i] > 0]
                    if hit:
                        lists["graph"] = hit + [i for i in lists["graph"] if rk[i] <= 0]

        # fuse
        score: dict[int, float] = defaultdict(float)
        for name, lst in lists.items():
            for r, i in enumerate(lst):
                score[i] += LIST_W[name] / (RRF_K + r + 1)
        if want:
            for i in list(score):
                if self.types[i] in want:
                    score[i] *= 1.5
        ranked = sorted(score, key=lambda i: -score[i])
        if want and paths:  # a relational question: the traversal is the answer, in traversal order, after named entities
            head = [i for i in lists["exact"] if i in score]
            # unconnected entities of the asked-for type are wrong answers to a relational question: dropped
            ranked = head + [i for i in lists["graph"] if i not in head] + [i for i in ranked if i not in head and i not in paths and self.types[i] not in want]

        q_terms = set(terms)
        results = []
        for i in ranked[:limit]:
            reasons = []
            if i in concept_of:
                reasons.append({"kind": "concept", "text": f"what “{concept_of[i]}” means"})
            elif i in lists["exact"]:
                reasons.append({"kind": "name", "text": "named in your search"})
            if i in paths:
                reasons.append({"kind": "graph", "text": " · ".join(f"{a} {e} {b}" for a, e, b in paths[i]),
                                "path": [list(p) for p in paths[i]]})
            matched = sorted(t for t in q_terms if t in self.post and i in set(self.post[t][0].tolist()) and len(t) > 2)
            if matched and kw[i] > 0:
                direct = [t for t in matched if terms.get(t, 0) >= 1]
                via = [t for t in matched if terms.get(t, 0) < 1]
                if direct:
                    reasons.append({"kind": "keyword", "text": "matches " + ", ".join(direct[:6])})
                if via:
                    reasons.append({"kind": "synonym", "text": "related terms " + ", ".join(via[:6])})
            if cos is not None and i in set(lists.get("meaning", [])):
                reasons.append({"kind": "meaning", "text": f"similar in meaning ({cos[i]:.2f})", "similarity": round(float(cos[i]), 3)})
            d = self.docs.iloc[i]
            results.append({
                "doc_id": d["doc_id"], "doc_type": d["doc_type"], "title": d["title"], "subtitle": d["subtitle"],
                "snippet": snippet(str(d["body"] or ""), q_terms), "node_id": d["node_id"] if isinstance(d["node_id"], str) else None,
                "route": d["route_gp"] if viewer.side == "gp" else d["route_lp"], "as_of_date": d["as_of_date"],
                "source": d["source"], "score": round(float(score[i]), 5), "reasons": reasons,
                "detail": str(d["body"])[:1500] if d["doc_type"] in INLINE else None,
            })
        results = [r for r in results if r["route"] or r["doc_type"] in INLINE]
        counts = pd.Series([self.types[i] for i in ranked]).value_counts().to_dict() if ranked else {}
        return {
            "query": q,
            "interpretation": {
                "synonyms": syn_used,
                "types": u["types"],
                "entities": [{"doc_id": self.docs.at[m["i"], "doc_id"], "title": self.docs.at[m["i"], "title"], "type": self.types[m["i"]]} for m in u["mentions"]],
                "residual": u["residual"],
            },
            "modes": modes, "note": mode_note, "model": self.model if "meaning" in modes else None,
            "counts": {k: int(v) for k, v in counts.items()}, "total": len(ranked),
            "results": results, "took_ms": round((time.time() - t0) * 1000, 1),
        }


def snippet(body: str, terms: set[str], width: int = 240) -> str:
    sents = [s for s in re.split(r"(?<=[.;])\s+", body) if s.strip()]
    best, bs, at = (sents[0] if sents else body), -1, 0
    for k, s in enumerate(sents):
        sc = len(set(tokens(s)) & terms)
        if sc > bs:
            best, bs, at = s, sc, k
    if len(best) < 60 and at + 1 < len(sents):  # a fragment ("Healthcare: sector.") reads better with what follows
        best = f"{best} {sents[at + 1]}"
    return best if len(best) <= width else best[: width - 1].rsplit(" ", 1)[0] + "…"


def jsonable(x):
    """numpy / pandas scalars and dates to JSON-safe values."""
    if isinstance(x, dict):
        return {k: jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [jsonable(v) for v in x]
    if isinstance(x, np.generic):
        return x.item()
    if x is None or isinstance(x, (str, int, float, bool)):
        return None if isinstance(x, float) and x != x else x
    return str(x)


_lock = threading.Lock()
_cache: dict[str, SearchIndex] = {}


def index_for(backend, key: str) -> SearchIndex:
    """One index per deployment (catalog), loaded once and reused (the table is small)."""
    with _lock:
        if key not in _cache:
            _cache[key] = SearchIndex.load(backend)
        return _cache[key]

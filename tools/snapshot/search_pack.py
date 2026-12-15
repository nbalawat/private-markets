"""Add semantic search to a packed snapshot (run after pack.py).

    python tools/snapshot/search_pack.py <dist-snapshot dir>      (env PM_LOCAL_WAREHOUSE: the warehouse captured)

The snapshot has no server, so search works in two tiers, both computed with the platform's own code:

* ``data/search-q-<n>.json``: for each captured persona, the real engine's full results (keywords + meaning +
  knowledge graph, secured for that persona) for the example and golden queries, so these show exactly what the
  platform returns;
* ``data/search.json``: the documents (title, subtitle, a short body, routes), the governed vocabulary and, per
  persona, the indices of the documents that persona may see (the engine's own visibility rule). Any other query is
  ranked in the browser by keywords + vocabulary over that persona's documents (frontend/src/lib/snapshotSearch.ts),
  and says so.
"""

from __future__ import annotations

import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "src", "apps", "pm_platform"))
os.environ.setdefault("PM_APP_MODE", "local")
os.environ.setdefault("PM_LOCAL_WAREHOUSE", os.path.join(ROOT, ".local_warehouse"))

import yaml  # noqa: E402

from pmapp.backends import make_backend  # noqa: E402
from pmapp.config import settings  # noqa: E402
from pmapp.embeddings import get_encoder  # noqa: E402
from pmapp.identity import DEMO_GP_USERS, DEMO_LP_USERS  # noqa: E402
from pmapp.search import INLINE, SearchIndex, Viewer, jsonable  # noqa: E402

EXAMPLES = {  # keep in step with frontend/src/pages/Search.tsx EXAMPLES
    "gp": ["loans close to breaching covenants", "loans of halcyon crest capital solutions fund i", "money multiple",
           "board asked for a revised operating plan", "investors in halcyon crest capital solutions fund i",
           "where do I approve a capital call", "loans of halcyon crest capital solutions fund i in breach",
           "who is about to breach", "healthcare companies", "loans to borrowers backed by Brackenhurst Partners",
           "companies owned by funds Delacroix committed to", "second lien insurance broker in breach", "dry powder",
           "how do we compare to public markets", "customer concentration risk in board updates", "apexpath"],
    "lp": ["what do I actually own underneath my funds", "healthcare companies", "dry powder", "how do we compare to public markets",
           "how much cash will I need next quarter", "money multiple", "what is dpi", "european buyout fund iii", "apexpath",
           "how is irr calculated when there are multiple roots", "j curve", "what happens with equalisation interest"],
}


def norm(q: str) -> str:
    return " ".join(q.lower().split())


def main(dist: str) -> None:
    data = os.path.join(dist, "data")
    index = json.load(open(os.path.join(data, "index.json")))
    ix = SearchIndex.load(make_backend(settings()))
    enc = get_encoder()
    golden = yaml.safe_load(open(os.path.join(ROOT, "tests", "search_golden.yaml")))
    viewers: dict[str, Viewer] = {}
    for email in index["personas"]:
        if email in DEMO_GP_USERS:
            viewers[email] = Viewer("gp", role=DEMO_GP_USERS[email]["role"])
        elif email in DEMO_LP_USERS:
            inv = DEMO_LP_USERS[email]["investors"]
            viewers[email] = Viewer("lp", investor_ids=frozenset() if inv == "*" else frozenset(inv), all_investors=inv == "*")

    d = ix.docs
    docs = []
    for r in d.itertuples():
        body = str(r.body or "")
        docs.append([r.doc_id, r.doc_type, r.title, r.subtitle or "", body[:1500] if r.doc_type in INLINE else body[:400],
                     r.route_gp if isinstance(r.route_gp, str) else None, r.route_lp if isinstance(r.route_lp, str) else None,
                     r.keywords or ""])
    vocab = {"synonyms": {}, "types": {}}
    for v in ix.vocab.itertuples():
        if v.kind == "synonym":
            vocab["synonyms"].setdefault(v.group_id, []).append(v.phrase)
        else:
            vocab["types"][v.phrase] = v.canonical
    visible = {email: [int(i) for i in ix.visible(v).nonzero()[0]] for email, v in viewers.items()}

    curated: dict[str, dict] = {}
    files: dict[str, str] = {}
    for n, (email, v) in enumerate(viewers.items()):
        if not ix.visible(v).any():
            continue
        qs = list(EXAMPLES[v.side])
        qs += [g["q"] for g in golden["queries"] if (v.side == "gp") == (g["as"] in ("admin", "ir", "analyst"))]
        qs += [g["q"] for g in golden.get("heldout", [])] if v.side == "gp" else []
        curated[email] = {norm(q): jsonable(ix.search(q, v, enc, limit=30)) for q in dict.fromkeys(qs)}
        files[email] = f"search-q-{n}.json"  # one file per persona: a search loads only its own
        json.dump(curated[email], open(os.path.join(data, files[email]), "w"), separators=(",", ":"))
    json.dump({"docs": docs, "vocab": vocab, "visible": visible, "curated": files}, open(os.path.join(data, "search.json"), "w"), separators=(",", ":"))
    sizes = {f: os.path.getsize(os.path.join(data, f)) // 1024 for f in ["search.json", *files.values()]}
    print(f"search: {len(docs)} documents, {len(viewers)} personas, {sum(len(c) for c in curated.values())} curated results; KB {sizes}")


if __name__ == "__main__":
    main(sys.argv[1])

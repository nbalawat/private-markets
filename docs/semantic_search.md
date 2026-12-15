# Semantic search

One search box, in both apps (⌘K and `/gp/search`, `/lp/search`), that finds anything a person is entitled to see:
by **name or id**, by **meaning** (plain English and practitioner language) and by **relationship** ("loans of
Fund I", "companies owned by the funds an LP committed to"). Every result says why it matched.

| Piece | Where |
|---|---|
| Corpus builder | `src/pm_search/documents.py` → `gold.search_documents`, `gold.search_vocabulary` |
| Build | `tools/build_search_index.py` (local, Docker, CI) · `notebooks/17_search_index.py` (Databricks job task `search_index`) |
| Vocabulary (governed) | `model/search_vocabulary.yaml` |
| Engine | `src/apps/pm_platform/pmapp/search.py` · encoder `pmapp/embeddings.py` |
| API | `GET /api/search/semantic?q&side&types&investor&limit` (`server/main.py`) |
| UI | `frontend/src/pages/Search.tsx`, `components/SemanticSearch.tsx`, command palette |
| Proof | `tests/test_search.py`, `tests/search_golden.yaml`, `frontend/e2e/search.spec.ts` |

## What is searchable

About 2,800 documents, rebuilt with the data:

- **Entities from the knowledge graph:** 28 funds, 508 loans, 298 borrowers, 218 portfolio companies, 80 investors,
  24 sponsors, sectors, countries and benchmarks. Each is described in plain English with its governed gold numbers:
  fund NAV, TVPI and net IRR; a loan's instrument, price, spread, leverage, interest cover, rating and covenant state;
  a borrower's loan status. Numbers are copied from gold, never computed here. A test checks them against the marts.
- **Board commentary:** 779 updates. This is narrative text, which is where meaning search pays off most
  ("board asked for a revised operating plan").
- **The platform's knowledge:**
  - 388 metrics, with definition, formula, standard and number of verifying tests;
  - 229 glossary terms;
  - 17 calculation conventions;
  - academy sections;
  - the decisions register.
- **App screens:** each screen lists what it shows and the questions it answers ("where do I approve a capital call").

## How a query runs

1. **Understand.**
   - Ids (`LN-F026-006`, `F017`) and exact entity names are linked to graph nodes.
   - Partial names link only if they are not ordinary platform language. "public" must not link to a pension fund's
     name.
   - Type words ("loans", "investors") say what is asked for. The first one named is the answer; later ones are the
     route.
   - Synonym phrases map practitioner language to the platform's concepts ("dry powder" → unfunded commitment).
2. **Retrieve three ways.**
   - *Keywords:* field-weighted BM25 over title, keywords, subtitle and body. Synonyms are expanded: the concept's own
     name counts in full and other aliases count less.
   - *Meaning:* cosine similarity between the query and document embeddings, using BAAI/bge-small-en-v1.5 (384
     dimensions) with the same weights everywhere. The engine checks that the model matches the index's before it uses
     the vectors.
   - *Knowledge graph:* when the query names an entity and asks for another type, the answer is a traversal of up to two
     hops over current relationships, ranked by the rest of the query. For example, "loans of Fund I in breach" puts
     the loan in breach first.
3. **Secure.** Visibility is applied before ranking, and to the traversal, which never walks through a node the user
   can't see.
   - GP staff see by role; analysts don't see investor records.
   - An LP sees:
     - public knowledge and LP screens;
     - its own investor record;
     - the funds it committed to and everything those funds hold. This is the graph's commitment → holding path.
   - Board updates and the decisions register are GP-only.
4. **Fuse.** Reciprocal-rank fusion of the lists, weighted exact > graph > keywords = meaning, with a boost for the
   type asked for. For a relationship question, entities of that type that aren't connected are dropped: they would be
   wrong answers.
5. **Explain.** Each hit carries its reasons: named in the search, what a concept means, the graph path, matched terms,
   related terms through a synonym, and the meaning score. The response also says how the query was read and which
   retrieval modes ran.

Search finds things; it does not answer analytical questions ("total unfunded by vintage"). Those go to Ask: the
governed metric views and Genie on Databricks.

## What each technology contributes

Measured in `tests/test_search.py::test_ablation_every_component_earns_its_place` (golden checks passed, of 37):

| Configuration | Passed |
|---|---|
| Keywords only | 32 |
| + vocabulary | 35 |
| + knowledge graph | 36 |
| + meaning (full hybrid) | **37** |
| Meaning and graph, no vocabulary | 32 |

- **Keywords** carry names, ids and exact terms. They always win for a name.
- **The governed vocabulary** gives the largest gain on practitioner language. Domain experts improve search here by
  editing data, not code.
- **The embedding model** finds paraphrases that the other parts miss, and ranks concept pages. On this corpus,
  bge-small beat bge-base and snowflake-arctic-embed-m, and it is 3× faster to build.
- **The knowledge graph** does what no text index can:
  - *Exact relationship answers.* Its answers equal independent silver and gold oracles exactly: the 15 investors in a
    fund, its 8 open loans, and the 20 loans to a sponsor's borrowers. Keyword ranking alone does not
    (`test_graph_answers_match_independent_oracles`).
  - *Multi-hop questions.* For example, the companies held by the funds an LP committed to.
  - *The path as the explanation.*
  - *The LP entitlement itself.*

  On the golden set it adds only one check, because entity descriptions already mention their direct relationships.

## Quality and limits

Results:
- **Golden queries:** recall@5 1.00, MRR 0.98.
- **Held-out paraphrases**, never tuned on: 13 of 16 in the top 3. CI fails below 75%.

Known misses:
- "chance a borrower defaults" finds default counts before probability of default;
- "interest paid in kind" is pulled towards "paid in";
- "loans that missed payments" finds loans but not their days-past-due metric.

Each is fixed by adding a vocabulary phrase. The held-out set stays untouched so that it keeps measuring.

**Latency:** about 16 ms per query in-process and about 40 ms through the API, for 2,800 documents. On Databricks the
corpus stays in App memory. A Vector Search index (notebook 17, last cell) is the path for a much larger corpus, such as
data-room files. The App's visibility filter remains the authority either way.

**Not yet run in a Databricks workspace** (like the rest of the platform). Two things to do there:
- The App needs `fastembed`, already in `requirements.txt`. Alternatively set `PM_EMBEDDING_ENDPOINT` to a Model Serving
  embedding endpoint for both notebook 17 and the App.
- Grant the two search tables to the App's service principal only.

The shared read-only snapshot has no server, so search there covers what was captured. See `tools/snapshot/README.md`.

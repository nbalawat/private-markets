# Knowledge graph & semantic layer — design

Status: **implemented locally and tested**; Databricks deployment via the pipeline (`src/pipelines/kg/`) and
`notebooks/16_knowledge_graph.py`. Research basis: three independent research tracks (Dec 2026):

* [`research/kg_databricks_native.md`](research/kg_databricks_native.md) — how graphs are built on Databricks today
* [`research/kg_curation_process.md`](research/kg_curation_process.md) — KG curation lifecycle, ontology practice, FIBO
* [`research/kg_agents.md`](research/kg_agents.md) — how agents use a graph + semantic layer, evidence on accuracy

## 1. Why a graph, and what it is for

Metric questions ("what is Fund III's TVPI?") are answered by the **semantic layer** (metric views, Genie).
Relationship questions ("which LPs are exposed through any fund to borrowers whose sponsor is on watchlist?",
"do we hold equity and debt in the same company?") need **multi-hop traversal** — the graph's job. Research
consensus: accuracy comes from *constrained, governed interfaces* (fixed graph tools + metric views), not from
free-form text-to-SQL / text-to-Cypher (data.world benchmark 16% → 54% → 72.5% with ontology checks; semantic-layer
reruns 98–100% vs 84–90% text-to-SQL; see `research/kg_agents.md` §2–3).

## 2. Architecture (the standard Databricks pattern)

```mermaid
flowchart LR
  subgraph Model["model/ (source of truth)"]
    ONT[ontology.yaml<br/>classes · relations · hydration SQL · FIBO refs]
    CDM[canonical/*.yaml · glossary · vocabularies]
  end
  subgraph Lakeflow["Lakeflow pipeline (serverless)"]
    S[conformed silver] --> H[kg/build_graph.py]
    G[gold measures] --> H
    CDM --> H
    ONT --> H
    H --> N[(kg.nodes)]
    H --> E[(kg.edges<br/>time-versioned, provenance)]
    H --> Q[(kg.graph_quality)]
  end
  subgraph UC["Unity Catalog (notebook 16)"]
    N --> SN[kg.nodes_secured]
    E --> SE[kg.edges_secured<br/>LP row security]
    CA[(kg.curated_assertions)] --> EC[kg.edges_curated]
    E --> EC
    SE --> F[UC table functions<br/>neighbors · lp_look_through · sponsor_exposure<br/>obligor_overlap · sector_exposure_by_lp · explain_column]
  end
  subgraph Agents
    F --> A[Agent: graph tools + Genie Agent over metric views + AI Search over documents]
    A --> APP[LP portal / GP workbench · Ask]
  end
```

| Decision | Choice | Research evidence |
|---|---|---|
| Storage | Delta property-graph tables in UC (`kg.nodes`, `kg.edges`) | Standard native pattern; Databricks has no native graph DB / GQL; fully governed, serverless (`kg_databricks_native.md`) |
| Hydration | Declarative ontology → Lakeflow materialized views from **conformed** layers | Same graph for every client; deterministic; avoid non-deterministic functions so refresh can be incremental |
| Traversal | Fixed-depth SQL table functions (≤ 4 hops), one per competency-question family | "Tool per competency question" beats free-form Cypher/SQL; recursive CTEs (GA DBR 17+) reserved for genuinely variable-depth questions, never inside MVs |
| Security | Functions read row-secured views (`investor_row_visible`) | UC functions run with owner rights — must not read raw graph tables (`kg_agents.md` gap #1) |
| Entity resolution | Deterministic keys first; name matches are *candidates* (confidence 0.8) confirmed in `kg.curated_assertions`; Splink/Zingg + `ai_query` for scale | Over-aggressive normalisation merges distinct firms (`kg_curation_process.md`) |
| Ontology alignment | LPG as system of record, FIBO as alignment target (`fibo_ref` + `fibo_match`, FIBO 2026Q3) | No private-markets ontology exists; FIBO has PrivateEquityFund / PrivateCreditFund |
| Graph algorithms | Optional GraphFrames job on classic compute | GraphFrames not on serverless |
| Interactive deep traversal | Escape hatch: Neo4j (Spark connector / Virtual Graph) on the same tables | Databricks' own GraphRAG accelerator uses Neo4j |
| Semantic publishing | Glossary → UC comments/tags/PK-FK (notebook 15) so **Genie Ontology** (GA 2026-11-11) benefits | Genie Ontology maps UC semantics; it is not a row-level graph |

## 3. Ontology (model/ontology.yaml)

Business classes: Investor, Fund, GeneralPartner, Company, Borrower, Loan, Sponsor, Sector, Country, Region,
Index, Document. Semantic classes: Entity, Attribute, Term, Vocabulary, ConformedTable.

Relations: COMMITTED_TO, HAS_STAKE_IN (quarterly), MANAGED_BY, INVESTED_IN (quarterly), HOLDS_LOAN (quarterly),
BORROWED_BY, LENDS_TO (quarterly, derived), SPONSORED_BY, SAME_FIRM_AS / SAME_ENTITY_AS (entity resolution),
IN_SECTOR, LOCATED_IN, IN_REGION, BENCHMARKED_AGAINST, DESCRIBES, plus HAS_ATTRIBUTE, DEFINED_BY, CODED_BY,
REFERENCES, CONFORMS_TO.

Every element carries provenance: `source` (tables read), `method` (sql_mapping | model | name_match |
ai_extraction | curated), `confidence`. Static edges: `valid_from`/`valid_to`; measured edges: `as_of_date`,
`amount_usd`, `share`.

## 4. Curation process (adopted from research, 12 stages condensed)

1. Competency questions first (see `research/kg_curation_process.md` §9 — 34 questions) → each maps to a tool.
2. Ontology change = PR to `model/ontology.yaml` (reviewed by data architect + domain owner); CI validates domain/range, FIBO IRIs, SQL.
3. Hydration from conformed layers only (client-independent).
4. Integrity gates: `kg.graph_quality` (dangling edges, domain/range violations) must be 0; tests reconcile graph answers to gold.
5. Entity resolution candidates → review queue → `kg.curated_assertions` (who/when/why/evidence).
6. Document extraction (`ai_extract`) → candidate edges with evidence spans → same review queue.
7. Evaluation set (30 questions, `research/kg_agents.md` §7) run in MLflow on every release; entitlement-leak tests per persona.

## 5. Backlog from research (prioritised)

| P | Item | Source |
|---|---|---|
| P0 | ~~Row security on graph tools~~ (done: secured views) | kg_agents gap 1 |
| P0 | ~~Remove `current_timestamp()` from graph MVs~~ (done) | kg_databricks_native |
| P0 | ~~Correct FIBO IRIs; safer name normalisation; candidate confidence~~ (done) | kg_curation_process |
| P1 | `resolve_entity` tool (name → node id, fuzzy) and `metric_query` tool restricted to metric-view measures/dimensions | kg_agents §5 |
| P1 | Exit / repayment events (EXITED, REPAID) so assets don't silently disappear between quarters | kg_curation_process |
| P1 | Organisation-with-roles model (one legal entity; GP / Sponsor / Company / Borrower / Investor roles) with LEI and GLEIF level-2 parents | kg_curation_process |
| P1 | Covenant, Amendment, Valuation, FundFinancing classes | kg_curation_process |
| P1 | Metric views for LP, exposure and covenant measures | kg_agents gap 5 |
| P2 | Answer contract + `verify_answer` (every number traced to a tool result), refusal rules | kg_agents §4.3, §6 |
| P2 | Bi-temporal provenance (pipeline run id, recorded_at) for "as known on date D" | kg_curation_process |
| P2 | Document chunking + AI Search index; per-sector commentary summaries | kg_agents |
| P3 | GraphFrames analytics job (centrality, communities); Neo4j escape hatch evaluation | kg_databricks_native |
| P3 | Rename to current product names: Genie Agents, AI Search, Agent Bricks | kg_databricks_native |

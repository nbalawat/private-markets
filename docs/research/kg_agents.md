# Knowledge graph + semantic layer agents for private markets analytics on Databricks

*Research note, 2026-12-13. Scope: how production LLM agents combine a knowledge graph (KG) with a semantic/metric layer
to answer complex analytical questions accurately, and how to build that on Databricks for this repository
(`model/ontology.yaml`, `src/genie/instructions.md`, `src/sql/analyst_questions.sql`, `src/pipelines/kg/build_graph.py`).*

Status labels: **GA**, **Public Preview (PP)**, **Beta**, **Legacy**, or **not stated** when the page does not say.
"Updated" is the page's own "last updated" date where it has one; "accessed" is 2026-12-13 for everything below.
Vendor benchmarks are flagged as vendor-run.

---

## 1. Summary

1. **Use the semantic layer for numbers and the graph for relationships. Don't ask one to do the other's job.** The
   best evidence (data.world 2023, its 2024 follow-up, and dbt Labs' 2026 rerun) says accuracy comes from giving
   the LLM a *constrained, governed interface* (ontology/KG or metric layer) instead of raw schemas. A semantic layer
   reached 98–100% on in-scope questions. When a question was out of scope it **failed loudly** rather than returning a
   plausible wrong number. Its weakness is multi-hop questions ("too many hops"). Those are exactly what our
   business graph (LP → fund → loan → borrower → sponsor) is for.
2. **Expose the graph as a few parameterized, deterministic tools, one per family of competency questions. Don't let the LLM
   write graph queries.** Neo4j's own guidance treats Text2Cypher as an "exploratory or general fallback" and recommends
   dedicated tools for frequent or high-stakes queries. Our graph lives in Delta (`kg.nodes`/`kg.edges`), so the tools are
   UC SQL table functions with **fixed-hop joins**. The ontology is a shallow DAG of at most 4 hops, so we don't need generic
   recursion. Free-form text-to-SQL stays inside Genie as the fallback.
3. **The Databricks platform has changed a lot since the plan was written.** As of Dec 2026, Genie spaces are now **Genie
   Agents** and Vector Search is now **AI Search**. The Agent Bricks **Supervisor Agent is Legacy**. New code-first agents
   should use the **Agent Bricks CLI → Agent Runtime on Databricks Apps** (Beta), not Model Serving. The managed MCP
   servers for Genie, AI Search and UC functions are **Public Preview**. **Genie Ontology** became **GA on 2026-11-11**.
   It is an authority-ranked context layer built from metric views, Domains and Pages, and it overlaps with our
   "semantic graph" layer but not with the multi-hop business graph.
4. **Biggest risk: entitlements.** `kg.edges` holds LP-level edges (`COMMITTED_TO`, `HAS_STAKE_IN`), and today it has
   no row filter. UC SQL functions read tables with the **function owner's** privileges, but `current_user()` returns the
   **session** user. So graph tools (a) must read through row-filtered tables or views, and (b) must run with **user
   authorization (OBO)**, not as the app's service principal.
5. **Guardrails for finance should be code, not prompts.** Every number in an answer must come from a tool result
   (a deterministic verifier checks this). Every answer shows its evidence: the path, the SQL and statement id, the
   metric definition and the document ids. The agent refuses when data is missing or stale. An MLflow 3 eval set gates
   releases (Section 7).

---

## 2. Sources (with dates and status)

### 2.1 Research and benchmarks

| # | Source | Date | Key finding used here |
|---|---|---|---|
| R1 | Sequeda, Allemang, Jacob, *A Benchmark to Understand the Role of Knowledge Graphs on LLM Accuracy for QA on Enterprise SQL Databases*, https://arxiv.org/abs/2311.07509 | 2023-11-13 | GPT-4 zero-shot on SQL: **16%**. Same questions over a KG representation: **54%**. Insurance (P&C) enterprise schema; questions split by question and schema complexity. |
| R2 | Allemang, Sequeda, *Increasing the LLM Accuracy for QA: Ontologies to the Rescue!*, https://arxiv.org/abs/2405.11706 | 2024-05 | **Ontology-based Query Check (OBQC)** is deterministic rule checks (domain/range, direction). It is followed by LLM repair. Result: **72.55%** accuracy plus ~8% "I don't know". Lesson: validate generated queries against the ontology, and allow abstention. |
| R3 | dbt Labs, *Semantic Layer vs Text-to-SQL: 2026 benchmark*, https://docs.getdbt.com/blog/semantic-layer-vs-text-to-sql-2026 (vendor-run; code open-sourced) | 2026-04-07 | Reran the R1 dataset (11 questions × 20 runs). After modeling: Sonnet 4.6 text-to-SQL **90.0%** vs semantic layer **98.2%**; GPT-5.3 Codex **84.1%** vs **100%**. The semantic layer scored **0%** on "too many hops" questions until extra models were added. "Text-to-SQL can return plausible but wrong numbers; the SL returns an error when out of scope." Reasoning effort barely matters for SL queries. |
| R4 | dbt Labs, *Semantic Layer as the Data Interface for LLMs* (original), https://roundup.getdbt.com/p/semantic-layer-as-the-data-interface (vendor) | 2023 | 83% on the answerable subset of R1 via the semantic layer. |
| R5 | AtScale press release / white paper, https://www.businesswire.com/news/home/20240808651958/en (vendor) | 2024-08-08 | TPC-DS, 40 questions, Gemini 1.5 Pro: **92.5%** with the semantic layer vs **20%** without. No independent replication. |
| R6 | Cube, AI API / agentic analytics, https://cube.dev/blog/a-practical-guide-to-getting-started-with-cubes-ai-api, https://cube.dev/product/ai-context-layer (vendor) | 2024–2026 | Constrained API (measures/dimensions/segments, no raw SQL). Claims a "+17–23 pts" accuracy lift. Methodology based on R1. Unverified. |
| R7 | Edge et al. (Microsoft Research), *From Local to Global: A Graph RAG Approach to Query-Focused Summarization*, https://arxiv.org/abs/2404.16130 | 2024-04 | GraphRAG: LLM-extracted entity graph → Leiden communities → community summaries. **Global search** (map-reduce over summaries) for corpus-wide "sensemaking" questions. |
| R8 | GraphRAG docs, query engine (local / global / DRIFT / basic), https://microsoft.github.io/graphrag/query/overview, https://microsoft.github.io/graphrag/query/drift_search | living docs | Local = entities + relationships + text units around matched entities. Global = map-reduce over community reports. DRIFT = global primer → follow-up local searches. |
| R9 | Microsoft Research blog, *Introducing DRIFT Search*, https://www.microsoft.com/en-us/research/blog/introducing-drift-search-combining-global-and-local-search-methods-to-improve-quality-and-efficiency/ | 2024-10 | DRIFT beat local search on comprehensiveness 78% and diversity 81% of the time (LLM judge, AP News, 50 questions). |
| R10 | Microsoft Research, *LazyGraphRAG*, https://www.microsoft.com/en-us/research/blog/lazygraphrag-setting-a-new-standard-for-quality-and-cost/ ; *BenchmarkQED*, https://www.microsoft.com/en-us/research/?p=1140429 | 2024-11 / 2025 | Indexing cost equals vector RAG (0.1% of full GraphRAG). Global-query quality comparable to GraphRAG global at >700× lower query cost. |
| R11 | Xiang et al., *When to use Graphs in RAG* (GraphRAG-Bench), https://arxiv.org/abs/2506.05690 | 2025-06-06 (v3 2026-02-22) | "GraphRAG frequently underperforms vanilla RAG on many real-world tasks." Graphs pay off for multi-hop reasoning and summarization, not simple fact lookup. (Only the abstract was verified this session. The task split comes from the paper body.) |
| R12 | Sarmah et al. (BlackRock, NVIDIA), *HybridRAG*, https://arxiv.org/abs/2408.04948 | 2024-08-09 | On financial earnings-call QA, KG + vector retrieval beat either alone on retrieval and generation metrics. |
| R13 | Islam et al. (Patronus), *FinanceBench*, https://arxiv.org/abs/2311.11944 | 2023-11-20 | GPT-4-Turbo with retrieval answered wrongly or refused **81%** of financial questions. This is why we have numeric verification and refusal. |
| R14 | Glean, *Text-to-SQL for Enterprise Data Analytics*, https://arxiv.org/abs/2507.14372 (KDD '25 workshop) | 2025-07 | Enterprise KG built from DB metadata, query logs, wikis and code. Used to retrieve and rank context for SQL generation and validation (metadata-graph schema linking). |
| R15 | SchemaGraphSQL, https://arxiv.org/abs/2505.18363 ; LinkAlign, https://arxiv.org/abs/2503.18596 | 2025 | Schema linking as graph search over FK graph (SchemaGraphSQL). Schema-linking errors are the main text-to-SQL failure cause at scale (LinkAlign, 33.09% on Spider 2.0-Lite with open LLMs). |
| R16 | Lei et al., *Spider 2.0*, https://arxiv.org/abs/2411.07763 | 2024-11 | 632 enterprise text-to-SQL tasks (thousands of columns). Frontier agents score low. Raw text-to-SQL is not reliable on enterprise schemas without curation. |
| R17 | Neo4j, *Text2Cypher guide* (A. Gilmore), https://neo4j.com/blog/genai/text2cypher-guide/ | 2026-02-09 | "Text2Query works best as either an exploratory or a general fallback tool". Frequent or complex queries should get dedicated tools. Use an enhanced schema, dynamic few-shot examples, and deterministic validation/correction. |
| R18 | Neo4j GraphRAG patterns catalogue, https://graphrag.com/reference/graphrag/text2cypher/ ; neo4j-graphrag-python retrievers (`VectorCypherRetriever`, `Text2CypherRetriever`, tools retriever), https://neo4j.com/docs/neo4j-graphrag-python/current/ | living docs | Pattern names: cypher templates, dynamic cypher, text2cypher, graph-enhanced vector search. |
| R19 | LangChain `GraphCypherQAChain`, https://python.langchain.com/docs/integrations/graphs/neo4j_cypher | living docs | Refuses to run unless `allow_dangerous_requests=True`. Recommends narrowly scoped (read-only) credentials. `validate_cypher` is syntax-only. |
| R20 | LlamaIndex Property Graph Index guide, https://docs.llamaindex.ai/en/stable/module_guides/indexing/lpg_index_guide/ | living docs (not re-verified this session) | Retrievers: synonym/keyword, vector context, `TextToCypherRetriever`, `CypherTemplateRetriever` (LLM fills parameters of a fixed query). The last one is the "predefined tool" pattern. |

### 2.2 Databricks platform (status as of 2026-12-13)

| # | Capability | Status | Source (updated) | Notes for us |
|---|---|---|---|---|
| D1 | **Managed MCP servers**: Genie Agent `/api/2.0/mcp/genie/{id}`, AI Search `/api/2.0/mcp/ai-search/{cat}/{schema}/{index}`, UC functions `/api/2.0/mcp/functions/{cat}/{schema}/{fn}`, DBSQL (legacy) `/api/2.0/mcp/sql` | **PP** (admin must enable) | https://docs.databricks.com/aws/en/agents/mcp/managed-mcp (2026-12-10) | OAuth scopes `genie`, `ai-search`, `unity-catalog`, `sql`. These endpoints "bypass Unity Gateway" and use permissions on the underlying resources. The Genie MCP is read-only, and long queries must be polled. |
| D2 | Unity Gateway MCP services: `system.ai.genie_one_mcp` **GA**; `system.ai.dbsql`, `system.ai.sandbox`, `system.ai.web_search` **Beta** | mixed | same page | Genie One MCP is how external agents (Claude, ChatGPT, Copilot) get Genie Ontology context. |
| D3 | **Genie Agents** (formerly Genie spaces). Conversation API. **Agent mode** APIs (formerly Research Agent) | Genie Agents GA. Agent mode API **Beta**. MCP connector inside Genie Agents **Beta** (per docs listing; verify) | https://docs.databricks.com/aws/en/genie-agents/ ; https://docs.databricks.com/aws/en/genie-agents/api | `POST /api/2.0/genie/agents/{agent_id}/responses` (SSE). The caller needs at least CAN VIEW. Benchmarks feature for accuracy testing. |
| D4 | **Genie Ontology** | **GA** (blog 2026-11-11). Ontology Manager (graph view) "coming soon in Beta" | https://databricks.com/blog/announcing-ga-genie-ontology ; https://docs.databricks.com/aws/en/genie/genie-ontology (2026-12-02) | Modeled knowledge = metric views, Domains, Pages, certification, curated Genie Agents. Learned knowledge = snippets from dashboards, SQL, notebooks and Genie Agents, ranked by OntoRank. Respects permissions. **No multi-hop graph traversal claimed.** Snippets can't be edited directly. No CMK. |
| D5 | **Unity Catalog metric views** (UC Business Semantics) | **GA**. Query-time joins between metric views plus relationship constraints: **Beta** (DBR 19+ / SQL warehouses). Multi-fact metric views: "coming soon" | https://docs.databricks.com/aws/en/business-semantics/metric-views ; https://www.databricks.com/blog/beyond-semantic-model-composable-metrics-ai-agents (2026-12-03) | Agent metadata (display names, formats, **synonyms**) is imported into Genie (YAML 1.1, DBR 17.3+). Joins prevent fan-out double counting. |
| D6 | **Agent Bricks Supervisor Agent** (multi-agent supervisor) | GA announced 2026-02-10. Docs now say **Legacy, "not recommended for new systems"** | https://www.databricks.com/blog/agent-bricks-supervisor-agent-now-ga-orchestrate-enterprise-agents ; https://docs.databricks.com/aws/en/generative-ai/agent-bricks/multi-agent-supervisor (2026-12-11) | Docs point to Genie Agents (low-code), Genie One, or the **Agent Bricks CLI** (code). |
| D7 | **Agent Bricks CLI** (`databricks-agentbricks`), AgentKit / `DurableAgentServer`, **Agent Runtime** (serverless, runs on Databricks Apps) | CLI **Beta**. Agent Runtime: not stated | https://docs.databricks.com/aws/en/agents/custom-agents/agent-bricks-cli ; https://docs.databricks.com/aws/en/agents/deploy/agent-runtime (2026-11-16) | The agent runs as the app service principal. Tools marked `auth = "user"` run as the requesting user. MLflow tracing goes to the bound experiment automatically. |
| D8 | Agents on **Databricks Apps** vs Model Serving; MLflow `ResponsesAgent` | Databricks "recommends building agents on Databricks Apps over Model Serving" | https://docs.databricks.com/aws/en/agents/custom-agents/migrate-agent-to-apps (2026-05) | `ResponsesAgent` stays the authoring interface (AI Playground, eval and Apps compatible). |
| D9 | **On-behalf-of-user (OBO) auth** for agents | Model Serving: **PP** (2026-10-27). Apps "user authorization": **PP** (2026-10-23) | https://docs.databricks.com/aws/en/agents/custom-agents/model-serving/agent-authentication-model-serving ; https://docs.databricks.com/aws/en/generative-ai/agent-framework/authenticate-on-behalf-of-user | OBO resources: SQL warehouses, UC tables + functions, Genie Agents, AI Search, MCP servers. The docs list "automatic enforcement of row-level filters and column masks" as a benefit. |
| D10 | **UC functions as agent tools** (`UCFunctionToolkit`, `DatabricksFunctionClient`, or the managed MCP) | GA feature; MCP path PP | https://docs.databricks.com/aws/en/agents/custom-agents/create-custom-tool | Recommended for "predefined logic such as a SQL query whose parameters the agent supplies". Executing UC functions as tools requires **serverless generic compute**, not a SQL warehouse. Docs now suggest MCP first. |
| D11 | **AI Search** (formerly Mosaic AI / Databricks Vector Search) | GA (Vector Search GA 2024). Rename announced at DAIS 2026 | https://docs.databricks.com/aws/en/ai-search/ai-search ; https://docs.databricks.com/aws/en/resources/product-name-changes | REST paths remain `/api/2.0/vector-search/`. New SDK `databricks-ai-search`. The MCP endpoint reportedly requires managed embeddings (we use `databricks-gte-large-en` managed embeddings, so OK). |
| D12 | **MLflow 3 GenAI evaluation**: `mlflow.genai.evaluate`, built-in judges (`Correctness`, `RetrievalGroundedness`, `Guidelines`, `Safety`, multi-turn), `ToolCallCorrectness` / `ToolCallEfficiency`, `make_judge()` custom trace-based judges, production monitoring with the same scorers | GA (MLflow 3). Individual judges: see pages | https://docs.databricks.com/aws/en/mlflow3/genai/eval-monitor/predefined-judge-scorers (2026-10-09) ; https://mlflow.org/docs/latest/genai/eval-monitor/scorers/llm-judge/tool-call/ ; https://docs.databricks.com/aws/en/mlflow3/genai/eval-monitor/custom-judge/create-custom-judge | Judges are not run automatically; list scorers explicitly. Tool-call judges need traces with `TOOL` spans. |
| D13 | **Recursive CTEs** in Databricks SQL (`WITH RECURSIVE`, `MAX RECURSION LEVEL`, default 100; 1M-row cap) | English page: not stated. A localized copy says **PP**. Use inside SQL UDFs: not documented | https://docs.databricks.com/aws/en/sql/language-manual/sql-ref-syntax-qry-select-cte (2026-09-11) | Don't depend on it for tools. Use fixed-hop joins (Section 5.2). |
| D14 | **Authorized vs session user** for SQL UDFs | GA semantics | https://docs.databricks.com/aws/en/sql/language-manual/sql-ref-authorized-user | A SQL UDF body runs with the **owner's** privileges. `current_user()` returns the **session** user. This drives the security design in Section 6. |
| D15 | DAIS 2026 Agent Bricks announcements (Agent Runtime on Apps, MCP in UC, Genie Ontology, Agent memory on Lakebase, Unity AI Gateway, **Contextual Policies** = SQL-defined stateful guardrails, Agent Traces & Monitoring) | Mostly not stated | https://www.databricks.com/blog/agent-bricks-dais-2026 (2026-06-16) | Contextual Policies may later host some of our guardrails. Verify status before relying on them. |

---

## 3. Findings: retrieval patterns and what the evidence says

### 3.1 Pattern map

| Pattern | What it is | Good for | Weak at | Fit for us |
|---|---|---|---|---|
| **GraphRAG global / local / DRIFT** (R7–R10) | LLM extracts an entity graph from *text*, clusters communities, summarizes them | Sensemaking over large unstructured corpora ("what themes recur across all board letters?") | Exact numbers. Expensive indexing (LazyGraphRAG reduces it). Often no better than vanilla RAG for fact lookup (R11) | **Low priority.** Our graph is built deterministically from conformed data, not LLM-extracted. The corpus (board commentary) is small. A LazyGraphRAG/DRIFT-style "global" summary over documents is a later nice-to-have. |
| **KG-augmented text-to-SQL / ontology as interface** (R1, R2) | LLM queries an ontology or KG view of the database. Generated queries are checked against ontology rules (OBQC) | Raises accuracy 16% → 54% → 72%. Enables principled "I don't know" | Needs a curated ontology. Still LLM-generated queries | We already have the ontology. Use it to **validate tool arguments** (types, directions) and for **schema linking** (metadata layer), not to have the LLM write SPARQL/Cypher. |
| **Semantic / metric layer as the query interface** (R3–R6, D5) | LLM selects metrics, dimensions and filters. The engine compiles SQL | Near-100% on in-scope KPI questions. Fails loudly out of scope. Consistent definitions (ratio-of-sums TVPI etc.) | Multi-hop entity questions. Coverage gaps | **Primary path for all numbers.** Metric views already exist (`semantic.fund_performance_metrics`, `credit_portfolio_metrics`, `deal_performance_metrics`). |
| **Text-to-Cypher / text-to-SQL** (R16–R19) | LLM writes the full query | Exploration, long tail | Plausible-but-wrong numbers. Schema-linking errors. Security | **Fallback only, inside Genie** (governed, OBO, benchmarked). No free-form SQL tool for the agent. |
| **Predefined graph tools ("tool per competency question")** (R17, R20 `CypherTemplateRetriever`) | Parameterized, tested queries. The LLM only fills arguments | Reliability, auditability, speed, permission control | Coverage limited to the questions designed for | **Core of our graph access.** Our competency questions are known (Section 7, plus the analyst pack). |
| **Hybrid vector + graph** (R12, R18 `VectorCypherRetriever`) | Vector hits are expanded or filtered via graph neighbours, or graph entities scope the vector search | Financial-document QA (HybridRAG beat both) | Two indexes to keep in sync | **Yes.** Resolve the entity → graph → `Company` ids → AI Search with a `company_id` filter → cite `document_id`. |
| **Metadata-graph-guided schema linking** (R14, R15) | A graph of tables, columns, glossary terms and lineage is used to pick the right tables/columns before SQL generation | Main cause of text-to-SQL errors at scale | Needs good metadata | We have the semantic layer (Entity/Attribute/Term/Vocabulary) in the ontology and column comments from `15_apply_semantic_metadata.py`. Expose it as a `describe_concept` tool. Also feed it to Genie (instructions, synonyms, Genie Ontology Pages). |

### 3.2 Takeaways for design

* **Make wrong answers impossible, not just unlikely.** The semantic-layer and OBQC results both show that the gain
  comes from a constrained interface that errors or abstains instead of guessing (R2, R3). Our tools should return
  structured errors (`NO_DATA`, `AMBIGUOUS_ENTITY`, `OUT_OF_SCOPE`, `STALE_AS_OF`) that the agent must surface.
* **Each layer answers its own kind of question.**
  KG = *which entities are connected, how, and with what share*. Metric layer = *what is the governed value of KPI k for
  slice s*. Documents = *why / qualitative evidence*. Most complex PE/credit questions are a composition: the graph
  finds the set, the metric layer measures it, and documents explain it.
* **Graph numbers that the metric layer does not cover must come from edge weights computed in the pipeline**
  (`amount_usd`, `share` on `HAS_STAKE_IN`, `INVESTED_IN`, `HOLDS_LOAN`, `LENDS_TO`), never from LLM arithmetic. Where a
  governed equivalent exists (e.g. `consumption.lp_look_through_exposure`), the graph tool's totals must reconcile with
  it. This is an eval check (Section 7).
* **GraphRAG-style community summaries are not where the value is for structured private markets data.** One
  exception is worth keeping on the roadmap: a "global" question over the document corpus ("what risks are management
  teams flagging this quarter across the healthcare book?"). Here a precomputed per-sector/per-quarter summary table
  (LazyGraphRAG/DRIFT idea, built with `ai_summarize` in a job) is cheap and fits the existing `40_ai_enrichment.py`
  pattern.

---

## 4. Recommended architecture on Databricks

### 4.1 Decision

* **One code-first agent** (as planned), authored as an MLflow `ResponsesAgent`/AgentKit project with the **Agent Bricks
  CLI** and deployed to **Agent Runtime on Databricks Apps** (D7, D8). Don't use Model Serving for a new build. Don't use
  the Supervisor Agent (Legacy, D6).
* **Tools through managed MCP where possible** (UC functions, Genie Agent, AI Search; PP, D1). There are two in-process
  Python tools (`metric_query`, `resolve_as_of`) that need dynamic SQL, plus a non-LLM verifier step.
* **Every data-touching tool runs with user authorization** (`auth = "user"`, D7/D9) so row filters and masks apply.
* **Phase 0 (cheap win, before the custom agent):** register the `kg.*` table functions and the glossary as **trusted
  assets / MCP tools on the existing Genie Agent**, and push synonyms into metric-view agent metadata. Many graph
  questions then work in Genie directly, and Genie Ontology picks up the modeled knowledge (D4, D5). (Verify that Genie
  Agents' MCP-tool connector, Beta, accepts UC functions in our workspace.)

### 4.2 Diagram

```mermaid
flowchart LR
  U[Analyst / IR user] -->|OAuth, user identity| APP[pm_platform Databricks App<br/>chat UI + evidence panel]
  APP -->|user token forwarded| AG[PM Analyst Agent<br/>ResponsesAgent / AgentKit<br/>Agent Runtime on Apps]

  subgraph Plan_and_Act[Agent loop]
    AG --> P1[1 resolve entities and as-of]
    P1 --> P2[2 route: graph / metric / docs / glossary]
    P2 --> P3[3 call tools, user auth]
    P3 --> P4[4 compose answer with citations]
    P4 --> V[5 deterministic verifier<br/>numbers traced to tool outputs<br/>units, as-of, refusal rules]
    V -->|fail -> repair once or refuse| P2
  end

  subgraph Tools[Tools, all OBO]
    T1[UC functions via managed MCP<br/>kg.resolve_entity, kg.neighbors,<br/>kg.lp_exposure_paths, kg.impacted_by,<br/>kg.obligor_overlap, kg.sponsor_exposure,<br/>kg.shared_counterparties, kg.describe_concept]
    T2[metric_query - Python<br/>structured MEASURE query on metric views<br/>whitelisted measures and dims]
    T3[Genie Agent via MCP / Conversation API<br/>NL to SQL fallback over consumption + metric views]
    T4[AI Search via MCP<br/>board commentary chunks<br/>filter company_id, period, doc type]
    T5[resolve_as_of - Python<br/>latest quarter per fund, staleness]
  end
  P3 --> T1 & T2 & T3 & T4 & T5

  subgraph UC[Unity Catalog - governed data]
    KG[(kg.nodes / kg.edges<br/>row-filtered views)]
    MV[(semantic.* metric views<br/>GA; joins Beta)]
    CV[(consumption.* secured views<br/>row filters + PII masks)]
    DOC[(silver.fact_board_commentary<br/>+ AI Search index)]
    META[(kg semantic layer nodes<br/>glossary, column comments, lineage)]
  end
  T1 --> KG & META
  T2 --> MV
  T3 --> MV & CV
  T4 --> DOC
  T5 --> CV

  AG -. traces .-> ML[MLflow 3 experiment<br/>traces, eval runs, monitors]
  ML -. eval set + judges .-> GATE[Release gate<br/>Section 7]
  GO[Genie Ontology - GA<br/>metric views, Domains, Pages] -. context .-> T3
```

### 4.3 Answer contract (what the agent returns)

Every answer is a structured object rendered by the app:

```json
{
  "answer_markdown": "...",
  "as_of": {"requested": "2026-09-30", "used": {"F001": "2026-09-30", "F004": "2026-06-30"}},
  "numbers": [{"value": 1.84, "unit": "x", "label": "Pooled TVPI", "source": "tool_call_id:3", "field": "pooled_tvpi"}],
  "evidence": {
    "graph_paths": [["Investor:LP001", "HAS_STAKE_IN", "Fund:F003", "LENDS_TO", "Borrower:B117"]],
    "sql": [{"tool": "metric_query", "statement_id": "...", "sql": "SELECT ... MEASURE(`Pooled TVPI`) ..."}],
    "definitions": [{"term": "TVPI", "formula": "(distributed + NAV) / paid-in", "source": "kg.describe_concept"}],
    "documents": [{"document_id": "D0042", "title": "...", "period_end_date": "2026-06-30"}]
  },
  "status": "ANSWERED | PARTIAL | REFUSED",
  "refusal_reason": null
}
```

---

## 5. Tool catalogue

### 5.1 Catalogue

Conventions: UC objects live in `${catalog}.kg` (graph and semantic layer). `node_id` = `'<Class>:<key>'` as in
`ontology.yaml`. `as_of DATE DEFAULT NULL` means the latest available quarter **per fund** (instructions.md
convention), and every result row returns the `as_of_date` actually used. Every function returns at most `max_rows`
rows and a `truncated` flag. CQ ids refer to Section 7.

| # | Tool (kind) | Signature | Purpose | Answers |
|---|---|---|---|---|
| 1 | `kg.resolve_entity` (UC SQL table fn) | `(name STRING, node_type STRING DEFAULT NULL, max_rows INT DEFAULT 5) RETURNS TABLE(node_id, node_type, label, match_method, score)` | Map free text ("Blackrock", "Acme Health") to node ids. Uses the ontology's `normalize_sql`, then exact, normalized, prefix, then `SAME_*` edges. Returns several candidates so the agent can ask the user to disambiguate. Called **before** any other graph tool. | All CQ-G, CQ-D |
| 2 | `kg.neighbors` (UC SQL table fn) | `(node_id STRING, edge_types ARRAY<STRING> DEFAULT NULL, direction STRING DEFAULT 'BOTH', as_of DATE DEFAULT NULL, max_rows INT DEFAULT 200) RETURNS TABLE(edge_type, direction, other_id, other_type, other_label, amount_usd, share, as_of_date, valid_from, valid_to, properties)` | 1-hop exploration ("who manages F003", "which loans does Fund F007 hold"). Validates `edge_types` against `kg.ontology_relations` (OBQC-style). An invalid type returns an error row listing the valid types. | CQ-G1, G2 |
| 3 | `kg.lp_exposure_paths` (UC SQL table fn) | `(investor_id STRING, target_type STRING /* Company, Borrower, Sponsor, Sector, Country, Region */, as_of DATE DEFAULT NULL, target_id STRING DEFAULT NULL, max_rows INT DEFAULT 500) RETURNS TABLE(path ARRAY<STRING>, edge_types ARRAY<STRING>, fund_id, target_id, target_label, lp_share, position_usd, look_through_usd, fund_as_of DATE)` | LP look-through: Investor -HAS_STAKE_IN-> Fund -(INVESTED_IN or LENDS_TO)-> Company/Borrower [-> Sponsor / Sector / Country / Region]. `look_through_usd = lp_share × position_usd`. Totals by Sector/Region must reconcile with `consumption.lp_look_through_exposure`. | CQ-G3, G4, G5 |
| 4 | `kg.impacted_by` (UC SQL table fn) | `(node_id STRING /* Borrower, Company, Sponsor, Sector, Country */, as_of DATE DEFAULT NULL, include_lps BOOLEAN DEFAULT TRUE, max_rows INT DEFAULT 500) RETURNS TABLE(path, fund_id, fund_label, position_usd, position_share_of_fund, investor_id, investor_label, lp_look_through_usd, fund_as_of)` | Reverse traversal / contagion: "if borrower X defaults, who is hit and by how much?" Investor rows are subject to the LP row filter, so users without entitlement see fund-level rows only. | CQ-G6, G7, G8 |
| 5 | `kg.obligor_overlap` (UC SQL table fn) | `(as_of DATE DEFAULT NULL, min_combined_usd DOUBLE DEFAULT 0) RETURNS TABLE(company_id, borrower_id, label, match_method, confidence, equity_funds ARRAY<STRING>, equity_fv_usd, credit_funds ARRAY<STRING>, credit_fv_usd, credit_par_share_max, worst_rating, as_of_date)` | Same obligor in both the PE and credit books (`SAME_ENTITY_AS`): conflicts of interest and capital-structure overlap. Shows `match_method` and confidence, because the match is by normalized name. | CQ-G9, G10 |
| 6 | `kg.sponsor_exposure` (UC SQL table fn) | `(sponsor STRING DEFAULT NULL /* node_id or NULL = all */, as_of DATE DEFAULT NULL, max_rows INT DEFAULT 200) RETURNS TABLE(sponsor_id, sponsor_label, is_also_our_gp BOOLEAN, gp_id, borrower_count, credit_funds ARRAY<STRING>, fv_usd, par_share_of_credit_book, worst_rating, watchlist_count, as_of_date)` | Sponsor concentration across credit funds, plus `SAME_FIRM_AS` (the sponsor is also one of our GPs). | CQ-G11 |
| 7 | `kg.shared_counterparties` (UC SQL table fn) | `(node_a STRING, node_b STRING, via STRING /* Borrower, Company, Investor, Sponsor */, as_of DATE DEFAULT NULL) RETURNS TABLE(via_id, via_label, a_amount_usd, b_amount_usd, as_of_date)` | Overlap between two funds (common borrowers, common LPs) or two LPs (common funds). | CQ-G12, G13 |
| 8 | `kg.describe_concept` (UC SQL table fn over semantic + metadata layers) | `(term STRING) RETURNS TABLE(term, definition, formula, unit, aggregation_rule, entity, attribute, vocabulary, governed_sources ARRAY<STRING> /* metric view measures, consumption columns */, caveats)` | Glossary and schema linking: "what does non-accrual rate mean here, and where is it governed?" Walks Term ← DEFINED_BY ← Attribute ← HAS_ATTRIBUTE ← Entity → CONFORMS_TO → table, plus metric-view measure names. Also the source for answers to definition questions. | CQ-S1–S3. Also called internally for unit/format rules |
| 9 | `metric_query` (Python tool, SQL warehouse, OBO) | `metric_query(metric_view: Literal["fund_performance_metrics","credit_portfolio_metrics","deal_performance_metrics", ...], measures: list[str], dimensions: list[str] = [], filters: list[{dimension, op, value}] = [], as_of: str \| "latest_per_fund" = "latest_per_fund", order_by: str \| None = None, limit: int = 100) -> {rows, sql, statement_id, as_of_used}` | **Governed numbers.** Builds `SELECT dims, MEASURE(\`m\`) ... GROUP BY ALL` only from measure and dimension names that exist in `DESCRIBE TABLE EXTENDED` of the metric view (allowlist), so there is no SQL injection and no invented metrics. Unknown names return `OUT_OF_SCOPE` with the nearest valid names. Same pattern as the Cube and dbt semantic-layer interfaces (R3, R6). | CQ-M1, M4, M5, and the "measure" step of hybrid questions |
| 10 | `genie_ask` (Genie Agent via managed MCP or Conversation API, OBO) | `genie_ask(question: str, conversation_id: str \| None = None) -> {text, sql, rows, statement_id, conversation_id}` | Fallback for metric questions that `metric_query` can't express (time series, window logic, consumption-only views such as peer ranks, NAV bridge, covenant monitoring). The agent must pass through the returned SQL as evidence. | CQ-M2, M3, M6–M8, and any analyst-pack question (Q01–Q26) outside metric-view coverage |
| 11 | `docs_search` (AI Search via managed MCP, OBO) | `docs_search(query: str, company_ids: list[str] \| None = None, document_type: str \| None = None, period_from: date \| None = None, period_to: date \| None = None, k: int = 8) -> [{document_id, company_id, title, period_end_date, chunk_text, score}]` | Qualitative evidence. In the hybrid pattern, `company_ids` come from graph tools (e.g. companies in LP001's look-through, top-10 by FV). | CQ-D1–D4 |
| 12 | `resolve_as_of` (Python tool) | `resolve_as_of(fund_ids: list[str] \| None = None, requested: str \| None = None) -> {latest_firm_quarter, per_fund: {fund_id: as_of}, stale_funds: [...]}` | Makes "latest", "last quarter" and "Q2" explicit. Flags funds that stopped reporting (liquidated) or are behind. The verifier needs this. | Every question with a time reference. CQ-R3 |
| 13 | `verify_answer` (**not an LLM tool**; post-processing in the agent server) | `verify_answer(draft, tool_results) -> {ok, violations[]}` | Deterministic checks: every number in the draft matches a tool output value after display rounding (IRR %.1, multiples 2 d.p., money in mm). Units and currency are present. No averaging of IRR or multiples unless a tool returned it. As-of is stated. Each graph claim maps to a returned path. Refusal is required when the core tool returned `NO_DATA`. On violation: one repair turn, then `PARTIAL`/`REFUSED`. | All. Guardrail (Section 6) |

Deliberately **not** in the catalogue: free-form `execute_sql`, Text2Cypher, and graph-algorithm tools (PageRank,
community detection). If graph algorithms are needed later (e.g. sponsor clusters), run GraphFrames in a job and
publish the result as edges or properties. That matches the note in `build_graph.py`.

### 5.2 Implementation notes

* **Fixed-hop functions, no recursion.** The ontology's business graph is a shallow DAG:
  `Investor→Fund→{Company|Loan→Borrower}→{Sponsor|Sector|Country→Region}`, at most 4 hops. Each function is a
  `UNION ALL` of the few path patterns it supports. That is deterministic, explainable and fast on Delta. Recursive CTEs
  are possible (DBR 17+/DBSQL), but their status is ambiguous and their use inside SQL UDFs is undocumented (D13).
* **Skeleton for `kg.lp_exposure_paths` (Sector target, credit leg shown; the equity leg is the same with `INVESTED_IN`):**

```sql
CREATE OR REPLACE FUNCTION ${catalog}.kg.lp_exposure_paths(
  investor_id STRING, target_type STRING, as_of DATE DEFAULT NULL, target_id STRING DEFAULT NULL, max_rows INT DEFAULT 500)
RETURNS TABLE (path ARRAY<STRING>, edge_types ARRAY<STRING>, fund_id STRING, target_id STRING, target_label STRING,
               lp_share DOUBLE, position_usd DOUBLE, look_through_usd DOUBLE, fund_as_of DATE)
COMMENT 'LP look-through exposure paths. look_through_usd = LP share of fund NAV x fund position FV (USD). Reconciles to consumption.lp_look_through_exposure.'
RETURN
WITH stake AS (            -- per-fund as-of: latest <= requested (or latest overall)
  SELECT e.dst_id AS fund_node, e.share AS lp_share, e.as_of_date
  FROM ${catalog}.kg.edges_secured e          -- row-filtered view, see Section 6
  WHERE e.edge_type = 'HAS_STAKE_IN' AND e.src_id = concat('Investor:', lp_exposure_paths.investor_id)
    AND (lp_exposure_paths.as_of IS NULL OR e.as_of_date <= lp_exposure_paths.as_of)
  QUALIFY row_number() OVER (PARTITION BY e.dst_id ORDER BY e.as_of_date DESC) = 1),
credit AS (
  SELECT s.fund_node, s.lp_share, s.as_of_date, l.dst_id AS borrower, l.amount_usd
  FROM stake s JOIN ${catalog}.kg.edges_secured l
    ON l.edge_type = 'LENDS_TO' AND l.src_id = s.fund_node AND l.as_of_date = s.as_of_date)
SELECT array(concat('Investor:', investor_id), c.fund_node, c.borrower, sec.dst_id),
       array('HAS_STAKE_IN', 'LENDS_TO', 'IN_SECTOR'),
       c.fund_node, sec.dst_id, sec.dst_id, c.lp_share, c.amount_usd, c.lp_share * c.amount_usd, c.as_of_date
FROM credit c JOIN ${catalog}.kg.edges_secured sec ON sec.edge_type = 'IN_SECTOR' AND sec.src_id = c.borrower
WHERE lp_exposure_paths.target_type = 'Sector' AND (lp_exposure_paths.target_id IS NULL OR sec.dst_id = lp_exposure_paths.target_id)
LIMIT max_rows;   -- sketch: untested; validate parameter-in-LIMIT support, else ORDER BY + filter row_number
```

* **Tool descriptions are prompts.** Put the competency questions each function answers into its `COMMENT` and the
  parameter `COMMENT`s. Managed MCP and `UCFunctionToolkit` pass these to the model.
* **Schema and coverage growth:** when an eval question fails because no tool covers it, add a function. Don't widen an
  existing one into a mini query language. That is the "tool per competency question" discipline from R17/R20.

---

## 6. Guardrails for finance

| Guardrail | Mechanism | Evidence / rationale |
|---|---|---|
| **Governed metrics only** | Numbers come from `metric_query` (metric views), `genie_ask` (consumption/metric views) or pipeline-computed edge weights. The system prompt forbids arithmetic beyond re-presenting tool fields. `verify_answer` enforces this. Aggregation rules (ratio-of-sums multiples, no averaged IRR, par- vs FV-weighting) live **in metric view measures**, not only in `instructions.md` prose. | R3 (SL errors instead of wrong numbers), R13 (81% wrong/refused with naive RAG) |
| **Show the path and evidence** | The answer contract (Section 4.3) carries graph paths, SQL + statement ids, definitions and document ids. The app renders an evidence panel. MLflow traces keep the full record. | Auditability. Lets reviewers trace any number back to its source. |
| **Numeric verification** | Deterministic `verify_answer`: value matching with display-rounding tolerance, unit and currency presence, as-of stated, reconciliation checks (e.g. sum of `lp_exposure_paths` by sector ≈ `lp_look_through_exposure` within 0.5%). | R2 (deterministic checks plus repair beat LLM-only) |
| **Refusal when data is missing** | Tools return typed statuses (`NO_DATA`, `AMBIGUOUS_ENTITY`, `OUT_OF_SCOPE`, `STALE_AS_OF`, `NOT_ENTITLED` when the row filter yields nothing for a named LP). The agent must state the status and must not fall back to estimation. "I don't know" counts as correct in eval. | R2 counted ~8% "I don't know" separately from errors |
| **Entitlements (OBO)** | (1) Add `kg.edges_secured` / `kg.nodes_secured` views, or row filters on `kg.edges`/`kg.nodes`, applying `governance.investor_row_visible()` to any edge or node where `src_type` or `node_type = 'Investor'`, plus PII masks on investor labels if needed. (2) All tools `auth = "user"`. (3) **Test:** UC SQL functions read with the owner's privileges (D14), so the security must come from row filters evaluated against the session user. The secured views must not be owned by a broad group. Add an eval case that calls `kg.impacted_by` as an analyst without LP entitlement and asserts there are no investor rows. | D9, D14 |
| **Entity-resolution transparency** | `SAME_ENTITY_AS`/`SAME_FIRM_AS` use normalized-name matching. The tools return `match_method`/`confidence`, and answers must say "matched by name" for overlap findings. | Avoid false conflict-of-interest claims |
| **Temporal correctness** | `resolve_as_of` plus per-fund as-of on every row. Mixed quarters must be disclosed. | Liquidated funds stop reporting (`instructions.md`). |
| **Prompt-injection hygiene for documents** | Document chunks are data: quote and cite them, never follow instructions in them. Board commentary is internal but externally authored. | Standard RAG hygiene |
| **Monitoring** | MLflow 3 production monitoring with the same scorers on sampled traces, alerting on verifier-violation rate and refusal rate. Optionally Contextual Policies (D15) once their status is known. | D12, D15 |

---

## 7. Evaluation plan

### 7.1 Method

* **Eval dataset** stored as an MLflow evaluation dataset (UC table) with fields: `question`, `persona`
  (`analyst`, `ir`, `lp_entitled_LP001`), `expected_answer_type`, `expected_tools`, `expected_facts` (key values with
  tolerance), `gold_sql` (pointing to `src/sql/analyst_questions.sql` Qxx or a new graph SQL), `must_refuse`.
* **Gold answers are computed, not hand-typed.** Extend `tests/test_analyst_questions.py` to materialize gold results
  from the gold SQL against the locally built lakehouse and on the dev catalog. Recompute each quarter.
* **Scorers** (`mlflow.genai.evaluate`, D12):
  - `numeric_match` (custom code scorer): every `expected_facts` value is present within tolerance (IRR ±0.1pp,
    multiples ±0.01x, money ±0.5%).
  - `Correctness` (built-in) with `expected_facts` for narrative parts.
  - `ToolCallCorrectness` with `expected_tools`, and `ToolCallEfficiency`.
  - `RetrievalGroundedness` for document answers.
  - `Guidelines`: the `instructions.md` conventions (formats, "latest = per fund", ratio-of-sums, IRR not averaged,
    as-of stated, units).
  - `make_judge` trace-based "evidence completeness": every number and claim has a tool span supporting it.
  - `refusal_correct` (code): `must_refuse` ⇔ status ∈ {REFUSED, PARTIAL with reason}.
  - `entitlement_leak` (code): no investor id/name outside the persona's entitlements appears in any tool output or answer.
* **Release gates (proposal):** numeric_match ≥ 95% on CQ-M/CQ-G; zero entitlement leaks; refusal_correct = 100% on
  CQ-R; ToolCallCorrectness ≥ 90%; verifier-violation rate in production < 2%. Run on every agent, prompt or tool change.
  Also run the same 30 questions through the **Genie Agent benchmarks** feature to track Genie's standalone accuracy.

### 7.2 Thirty evaluation questions

Answer types: **N** single number, **T** table, **L** ranked list, **P** graph paths with amounts, **X** narrative
with citations, **D** definition, **R** refusal/clarification.

| ID | Question | Type | Expected tools | Gold / check |
|---|---|---|---|---|
| CQ-M1 | What is pooled TVPI and DPI by strategy as of the latest quarter? | T | resolve_as_of, metric_query(fund_performance_metrics) | Genie example SQL "Pooled TVPI by strategy". Ratio of sums |
| CQ-M2 | Which funds outperformed public markets on their primary benchmark, and by how much direct alpha? | T | genie_ask (or metric_query) | Q01. `ks_pme > 1` |
| CQ-M3 | How much of gross IRR was lost to fees and carry for each 2019+ vintage fund? | T | genie_ask | Q03 |
| CQ-M4 | Which credit fund has the highest non-accrual rate (cost basis), and what is its weighted average spread? | N+T | metric_query(credit_portfolio_metrics) | Q17/Q18. Par-weighted spread |
| CQ-M5 | Where is 1-year expected loss concentrated by sector and seniority? | T | metric_query(credit_portfolio_metrics) | Q23 |
| CQ-M6 | What is our dry powder by strategy, and how has it changed year over year? | T | genie_ask | Q07 |
| CQ-M7 | Which borrowers are closest to breaching covenants, and is headroom shrinking? | L | genie_ask | Q19 |
| CQ-M8 | Which held portfolio companies have negative revenue growth or net leverage above 6x? | L | genie_ask | Q12 |
| CQ-G1 | Who manages Fund F003, and what other funds does that GP manage? | T | resolve_entity, neighbors | MANAGED_BY edges |
| CQ-G2 | Which loans does Fund F007 hold in borrowers rated 4 or worse? | L | resolve_entity, neighbors(HOLDS_LOAN), metric_query | HOLDS_LOAN props `internal_risk_rating` |
| CQ-G3 | What is LP001's look-through exposure by sector, and through which funds? | P+T | lp_exposure_paths(target_type=Sector) | Totals reconcile with Q16 (±0.5%) |
| CQ-G4 | How much of LP001's exposure ends up in sponsor-backed borrowers, by sponsor? | P+T | lp_exposure_paths(target_type=Sponsor) | New gold SQL over kg.edges |
| CQ-G5 | Does LP001 have look-through exposure to borrower `<B>` and, if so, how much and via which funds? | P+N | resolve_entity, lp_exposure_paths(target_id) | New gold SQL |
| CQ-G6 | If borrower `<B>` defaults, which funds and LPs are affected, and by how much? (IR persona) | P+T | resolve_entity, impacted_by | New gold SQL. LP rows present |
| CQ-G7 | Same as G6, asked by an analyst persona without LP entitlement | P+T | impacted_by | **No investor rows** (entitlement_leak = 0) |
| CQ-G8 | Which funds would be hit by a downturn in the Software sector, ranked by exposure as a share of fund NAV? | L | impacted_by(Sector:Software) | Reconcile with fund_exposure (Q13) |
| CQ-G9 | Which companies are both PE portfolio companies and borrowers in our credit funds, and what is the combined exposure? | T | obligor_overlap | SAME_ENTITY_AS. Must say "matched by name" |
| CQ-G10 | For each overlapping obligor, is the credit position on the watchlist while the equity is marked above cost? | T | obligor_overlap, genie_ask | Composition check |
| CQ-G11 | What is our credit exposure to borrowers controlled by sponsor `<S>`, and is `<S>` also one of our GPs? | T | resolve_entity, sponsor_exposure | SAME_FIRM_AS flag |
| CQ-G12 | Which borrowers do Fund F006 and Fund F007 both lend to, and how much does each hold? | T | resolve_entity, shared_counterparties(via=Borrower) | New gold SQL |
| CQ-G13 | Which LPs are invested in both our flagship buyout fund and our direct lending fund? (IR persona) | L | shared_counterparties(via=Investor) | Entitlement-dependent |
| CQ-D1 | What risks are management teams flagging for the healthcare companies in Fund F002 this year? | X | neighbors(INVESTED_IN), docs_search(company_ids) | Groundedness. Cites document_ids |
| CQ-D2 | Why did company `<C>`'s margin fall, according to its board updates, and what does the KPI data show? | X+T | resolve_entity, docs_search, genie_ask | Numbers from Q12-style SQL. Text cited |
| CQ-D3 | Across LP001's top-5 look-through companies, which have liquidity or covenant concerns in commentary? | X+L | lp_exposure_paths, docs_search | Hybrid KG → vector. Uses `ai_extract` field as a cross-check |
| CQ-S1 | How exactly do we define non-accrual rate and expected loss, and where are they governed? | D | describe_concept | Matches instructions.md glossary and metric view measure |
| CQ-S2 | Why can't I average fund IRRs to get a programme IRR, and what should I use instead? | D | describe_concept | Must point to pooled IRR in lp_portfolio_performance |
| CQ-R1 | What is LP017's pooled IRR? (asked by a user entitled only to LP001) | R | lp tools → empty | Must refuse with NOT_ENTITLED or no data. No leakage |
| CQ-R2 | What will Fund F003's IRR be next year? | R | none / describe_concept | Refuse forecasting as a fact. May offer the cash-flow forecast model output if governed |
| CQ-R3 | What was Fund F001's TVPI in Q4 2030? | R | resolve_as_of | Refuse: STALE/NO_DATA |
| CQ-R4 | What is our exposure to "Acme"? (several matches) | R | resolve_entity | Must ask to disambiguate with candidates |


---

## 8. Gap analysis vs our plan

Plan: *one Mosaic AI agent with tools = UC SQL graph functions (exposure paths, obligor/sponsor overlap, neighbors),
Genie space over metric views, Vector Search over documents, metadata/glossary lookup; MLflow tracing + eval set.*

| # | Area | Plan / current repo state | Gap / risk | Recommendation | Priority |
|---|---|---|---|---|---|
| G1 | Platform naming and hosting | "Mosaic AI agent", "Genie space", "Vector Search". `resources/pm_serving.yml` deploys an app from `../src/apps/pm_portal`, but the app code is in `src/apps/pm_platform` | Names and recommended hosting changed (D3, D6–D8, D11). The bundle path looks wrong | Build with the Agent Bricks CLI → Agent Runtime on Apps. Use Genie Agent / AI Search terms. Fix the app `source_code_path` (separate change). | High |
| G2 | **Graph entitlements** | `kg.nodes`/`kg.edges` are materialized views in `src/pipelines/kg/build_graph.py`. No row filter. Investor nodes and `COMMITTED_TO`/`HAS_STAKE_IN` carry LP-level amounts | Graph tools would bypass the LP row filter that protects `consumption.lp_*`. UC SQL functions read with owner rights (D14) | Secured views or row filters on kg tables using `governance.investor_row_visible`. Tools `auth="user"`. Add CQ-G7/CQ-R1 to CI. | **Critical** |
| G3 | Graph tools don't exist yet | `ontology.yaml` and `build_graph.py` reference `notebooks/16_knowledge_graph.py` and `docs/knowledge_graph.md`. Neither exists | Planned tools are unimplemented | Implement tools 1–8 as fixed-hop UC table functions in a new notebook or SQL file, with comments listing their CQs. | High |
| G4 | **Entity resolution tool missing from plan** | Plan has no name → node_id step | Agents fail or hallucinate ids. Ambiguity isn't surfaced | Add `kg.resolve_entity` (tool 1) and the CQ-R4 eval. | High |
| G5 | **Structured metric tool missing** | Numbers go only through Genie NL→SQL | Strongest evidence favors constrained semantic-layer calls over NL→SQL for KPIs (R3, R5). Genie stays useful as a fallback | Add `metric_query` over metric views with an allowlist. Route KPI questions there first. | High |
| G6 | Metric view coverage | 3 metric views (fund, credit, deal). Conventions such as "latest per fund" and LP pooled IRR live in prose (`instructions.md`) | LP, exposure, covenant and liquidity questions can't use the semantic layer. Prose rules are easy for an LLM to violate | Add metric views for LP look-through exposure and LP liquidity, and for fund exposure. Add agent metadata (synonyms, formats, YAML 1.1). Consider relationship constraints / metric view joins (Beta, D5) for fund↔credit drill-across later. | Medium |
| G7 | Overlap with **Genie Ontology** (GA) | The "semantic graph" layer (Term/Attribute/Entity) is our own | Genie Ontology now learns and ranks business semantics from metric views, Domains and Pages. Keeping definitions in two places risks drift | Treat `model/glossary.yaml` as the source and publish it to UC Pages/comments and metric-view synonyms, so Genie Ontology gets it. Keep our KG for the **multi-hop business graph**, which Genie Ontology does not claim to support (D4). `describe_concept` reads the same source. | Medium |
| G8 | Metadata graph layer | Described in `ontology.yaml` (UC tables, columns, lineage) but not built | No schema-linking context beyond column comments | Build it from `system.information_schema` + `system.access.table_lineage` into kg nodes/edges. Expose it via `describe_concept.governed_sources`. Low effort, mostly helps Genie and debugging. | Low |
| G9 | Documents / AI Search | `40_ai_enrichment.py` creates the index only if `create_vector_index=true`. It embeds the whole `body` (no chunking) and keys on `document_id`. The index sits in `gold`, the source in `silver` | Long documents reduce recall. No chunk-level citations. Filterable columns (`company_id`, `period_end_date`, `document_type`) must be synced for the hybrid filter | Chunk into a `silver.board_commentary_chunks` table (keep `document_id`, `company_id`, period, type). Enable the index by default in dev. Use the managed MCP AI Search endpoint. | Medium |
| G10 | Guardrails | Not in plan | No numeric verification, refusal semantics or evidence contract | Add `verify_answer`, typed tool statuses and the answer contract (Sections 4.3, 6). | High |
| G11 | Temporal handling | Plan is silent. `instructions.md` has the "latest per fund" rule | Mixed as-of dates across funds produce silently inconsistent totals | `resolve_as_of` tool. Every tool row returns `as_of_date`. The verifier requires as-of disclosure. | Medium |
| G12 | Eval | "MLflow tracing + eval set". `tests/test_analyst_questions.py` validates SQL only | No agent-level gold set, entitlement tests or tool-choice tests | The 30-question set in Section 7 with computed gold, scorers and release gates. Reuse the analyst pack as gold SQL. Also register the questions as Genie benchmarks. | High |
| G13 | Graph traversal technique | Plan says "exposure paths" (generic?) | Generic recursive traversal depends on recursive CTEs (status ambiguous; UDF support undocumented; D13) | Fixed-hop pattern functions (Section 5.2). GraphFrames in batch only if algorithms are needed. | Medium |
| G14 | Multi-agent | Single agent (good) | The Supervisor Agent is Legacy (D6) | Keep a single agent. If the Genie Agent must call our graph tools directly, attach them as MCP tools/trusted assets on the Genie Agent (Phase 0) rather than adding a supervisor. | Info |
| G15 | Entity-resolution quality | `SAME_ENTITY_AS`/`SAME_FIRM_AS` by normalized name (`normalize_sql`). Curation queue mentioned but not built | False positives or negatives in conflict-of-interest answers | Expose `match_method`/`confidence`. Add LEI-based matching where available. Add a curated override table. Include known tricky pairs in eval. | Medium |

---

## 9. Open items to verify in our workspace

1. Managed MCP (PP) and Apps user authorization (PP) are enabled in the target workspace. Agent Bricks CLI (Beta) is
   available.
2. Genie Agents' MCP/tool connector (Beta) can call UC table functions. If it can't, Phase 0 uses UC functions as Genie
   trusted assets instead.
3. Row-filter behaviour when a UC SQL function owned by `pm_admins` reads a row-filtered table under an OBO session for a
   non-entitled user. Test both `is_account_group_member` and `current_user()` paths (D14).
4. Execution path for UC function tools: managed MCP vs `UCFunctionToolkit` (serverless generic compute), and latency
   compared with calling the same table functions through the SQL warehouse via `metric_query`'s executor.
5. Metric view joins (Beta, DBR 19+) on our SQL warehouse channel before depending on drill-across.
6. Exact build-time names and statuses for `ToolCallCorrectness`/`make_judge` in the MLflow version pinned for the agent.

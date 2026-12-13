# Knowledge graphs on Databricks: what's typical, what's recommended (research note)

*Researched 2026-12-13. Scope: building and hydrating a knowledge graph (KG) on data in Delta Lake and Unity Catalog (UC), as documented by Databricks and its ecosystem. Each claim cites a URL and a date: the publish date, the page's "last updated" date, or "accessed 2026-12-13" when the page shows no date. Status labels (GA, Public Preview, Beta, Labs, unsupported) are given where the source states them. Items I could not verify are marked **UNVERIFIED**.*

---

## 1. TL;DR

1. **Databricks has no first-party "graph database" or graph query language.** As of Dec 2026 there is no GQL, Cypher, SQL/PGQ, or `GRAPH_TABLE` in Databricks SQL (I searched and found nothing). The native toolkit is: Delta node/edge tables, **recursive CTEs** (GA, DBR 17.0+), SQL table functions in UC, and **GraphFrames** on classic compute only.
2. **Databricks' own KG and GraphRAG reference material uses Neo4j as the graph store.** Delta and UC act as the system of record, the Neo4j Spark Connector (or now Neo4j Virtual Graph) moves or exposes the data, and the agent is built on Mosaic AI / Agent Bricks. The relevant sources are the GraphRAG blog (2025-04-01) and the `graphrag-demo` repo. No Databricks document gives a "stay native vs. go external" rule. Their own GraphRAG post warns that graph DBs "can struggle with real-time queries on large or frequently updated datasets" and recommends hybrid dense-plus-graph retrieval.
3. **The newest Databricks "graph" is Genie Ontology (GA 2026-11-11), and it is a metadata and context graph, not an instance graph.** It learns from UC assets, queries, dashboards, metric views, Pages, and domains. You can't import OWL, define custom entity types, or load row-level instances. Databricks' guidance for existing ontologies is to map them onto UC semantics: metric views, Pages, and UC relationships.
4. **Our design (Delta `kg.nodes`/`kg.edges`, a declarative ontology, a Lakeflow hydration pipeline, UC SQL traversal functions, and an agent with Genie, graph tools, and search) matches the "native Delta + SQL" pattern well.** It is the lowest-friction, fully governed option on serverless. The main changes are to make hydration actually incremental, to fix the CDF approach, to publish our ontology into UC semantics so Genie Ontology picks it up, and to keep a documented escape hatch to Neo4j (Virtual Graph or connector) for deep-path and algorithm workloads.

---

## 2. Sourced findings

### 2.1 Native graph storage and compute on Databricks

| # | Finding | Status | Source (date) |
|---|---|---|---|
| N1 | Recursive CTEs (`WITH RECURSIVE`) were announced in **Public Preview** in DBSQL 2025.20 and DBR 17.0. The announcement covers graph and tree traversal (flight routing, bill of materials, org charts) and says the feature was contributed to OSS Apache Spark. Built-in safeguards: 100 recursion levels and 1M rows. | Preview at announcement | https://www.databricks.com/blog/introducing-recursive-common-table-expressions-databricks (2025-07-21) |
| N2 | The current CTE reference applies to DBR 17.0+ and DBSQL, with no preview label. `MAX RECURSION LEVEL` defaults to 100, and the result set is capped at 1,000,000 rows unless the driving SELECT has a `LIMIT`. `LIMIT ALL` (DBR 17.2+) removes the cap. There is **no built-in cycle detection**: the doc's example tracks the path in an array and uses `array_contains`. Recursive CTEs are **not supported in UPDATE/DELETE/MERGE**. | GA (no preview label). The release notes put GA in DBSQL 2025.25, ~Aug 2025, per the search index; I did not open the release-notes page directly. | https://docs.databricks.com/aws/en/sql/language-manual/sql-ref-syntax-qry-select-cte (last updated 2026-09-11) |
| N3 | **Materialized views that use `WITH RECURSIVE` are not eligible for incremental refresh** and fall back to full recompute. | Doc statement | https://docs.databricks.com/aws/en/optimizations/incremental-refresh (accessed 2026-12-13) |
| N4 | UC SQL table functions: `CREATE FUNCTION ... RETURNS TABLE` is supported for `LANGUAGE SQL`, and for Python polymorphic UDTFs on DBR 18.1+. A table function body "can only be a query". **UNVERIFIED:** the docs don't say explicitly whether a recursive CTE is allowed inside a SQL table-function body. Test this before relying on it. | GA | https://docs.databricks.com/aws/en/sql/language-manual/sql-ref-syntax-ddl-create-sql-function (accessed 2026-12-13) |
| N5 | The GraphFrames doc page recommends **DBR ML**, which ships an optimized GraphFrames build. Other runtimes need the JAR installed from a volume. The page says nothing about serverless. | GA library (classic) | https://docs.databricks.com/aws/en/integrations/graphframes/ (last updated 2026-11-09) |
| N6 | **DBR 18 LTS ML still ships GraphFrames `0.8.4-db1-spark3.5`** (Spark 4.1 runtime). A Databricks employee said in Nov 2025 that there was "no publicly documented timeline" to upgrade. | Fact from release notes | https://docs.databricks.com/aws/en/release-notes/runtime/18ml (accessed 2026-12-13); https://community.databricks.com/t5/data-engineering/inquiry-on-graphframe-library-upgrade-timeline-for-databricks/m-p/136704 (2025-11-02) |
| N7 | **GraphFrames is not available on serverless or Spark Connect-only compute.** Serverless supports only Spark Connect APIs (no RDD or SparkContext) and no notebook JARs. The Databricks Connect limitations page lists GraphFrames among unavailable libraries. | Doc limitation | https://docs.databricks.com/aws/en/compute/serverless/limitations ; https://docs.databricks.com/aws/en/dev-tools/databricks-connect/python/limitations (accessed 2026-12-13) |
| N8 | Upstream GraphFrames has been revived. Releases: 0.9.2 (Jul 2025, Spark Connect client), 0.9.3 (Sep 2025, PropertyGraph skeleton), 0.10.0 (Oct 2025, GraphX code vendored in, plus K-Core, cycle detection, variable-length motifs), 0.11.0 (Apr 2026, PySpark property graphs, Spark 4.1 tests, random-walk embeddings), 0.12.x (Jun–Oct 2026, all-paths, HyperANF, Spark 4.2 fixes). The Spark Connect client still needs a **server-side plugin JAR**, which serverless can't load (my inference from N7; **UNVERIFIED** on serverless itself). | OSS (not Databricks-supported) | https://github.com/graphframes/graphframes/releases (accessed 2026-12-13) |
| N9 | GraphX deprecation: a dev-list `[VOTE] Officially Deprecate GraphX in Spark 4` thread exists (Sep–Oct 2024), and GraphFrames 0.10 vendored GraphX code and dropped the `spark-graphx` dependency. **UNVERIFIED:** I couldn't confirm the vote outcome or a formal deprecation notice in the Spark 4.x docs. Treat GraphX as legacy and don't build on it. | Legacy / unconfirmed | https://mail-archive.com/dev@spark.apache.org/msg32424.html (2024); https://badges.mvnrepository.com/artifact/io.graphframes/graphframes-spark4_2.13/0.10.0/changes (accessed 2026-12-13) |
| N10 | No Databricks SQL property-graph / `GRAPH_TABLE` / Cypher feature was found. For context, SQL/PGQ was reverted from PostgreSQL 19, so it isn't in Lakebase either. | Not available | Search 2026-12-13; https://neon.com/postgresql/postgresql-19/sql-pgq-graph-queries (accessed 2026-12-13) |

### 2.2 GraphRAG, agents, Genie, search

| # | Finding | Status | Source (date) |
|---|---|---|---|
| A1 | Databricks blog "Building, Improving, and Deploying Knowledge Graph RAG Systems on Databricks" stores the graph in **Neo4j**, loads it from UC via the Neo4j Spark Connector, uses LLM text-to-Cypher plus summarization, and deploys with Agent Bricks/Mosaic AI and MLflow. It says graph and dense retrieval "are not mutually exclusive and are often combined", and that graph DBs "can struggle with real-time queries on large or frequently updated datasets". | Blog | https://databricks.com/blog/building-improving-and-deploying-knowledge-graph-rag-systems-databricks (2025-04-01) |
| A2 | `databricks-industry-solutions/graphrag-demo` is a set of numbered notebooks: (1) data into UC/Delta, (2) UC to Neo4j, (3) GraphRAG chatbot plus a text2cypher serving example, (4) register the app. It uses LangChain and `databricks-agents` under the Databricks License. | Accelerator (unsupported) | https://github.com/databricks-industry-solutions/graphrag-demo (accessed 2026-12-13) |
| A3 | **Genie Ontology is GA.** Also GA: Genie Search, Ontology Snippets, Workday directories, UC Domains/Subdomains, and UC Pages. In Beta: external knowledge sources (Power BI) and SharePoint for Genie Search. Ontology Manager (the visual curation UI) is "coming soon in Beta". Context is exposed to external agents through **Genie MCP**. | GA | https://www.databricks.com/blog/announcing-ga-genie-ontology (2026-11-11) |
| A4 | Genie Ontology docs: "modeled knowledge" comes from UC semantics (metric views, domains, Pages, certification, curated Genie Agents), and "learned knowledge" is snippets auto-extracted from queries, dashboards, metric views, and dbt. Modeled knowledge wins on conflict. Snippets are gated by UC permissions. Learned snippets can't be edited directly. Snippets don't support CMK. The docs don't mention custom entity types or OWL/RDF import. | GA | https://docs.databricks.com/aws/en/genie/genie-ontology/ (last updated 2026-12-02) |
| A5 | On using an existing ontology or KG with Genie Ontology: "Reuse its trusted business definitions by expressing them through Unity Catalog semantics", which means mapping into metric views, Pages, and **UC relationships**. Databricks calls it "a mapping exercise". Elsewhere Databricks says you don't upload a formal ontology file or connect an external graph DB. | FAQ | https://answers.databricks.com/use-existing-ontology-knowledge-graph-genie-ontology (accessed 2026-12-13, undated) |
| A6 | Genie Ontology was announced in preview at Data + AI Summit 2026 (June 15–18) and described in the keynote as a "living context graph". | Third-party plus keynote | https://datapao.com/blog/genie-ontology-ga (accessed 2026-12-13); https://answers.databricks.com/data-ai-summit-keynote-2026-day-1-Qux8E-L1mk8 (2026) |
| A7 | **Renames (2026):** Genie Spaces are now **Genie Agents**; Genie became **Genie One** (2026-06-09); Vector Search became **AI Search** (2026-06-01). REST paths still use `vector-search`. AI Search hybrid search runs ANN and full-text in parallel at about 4x the resource cost of ANN. Full-text-only indexes are available. | GA (renames) | https://docs.databricks.com/aws/en/genie-agents/ ; https://docs.databricks.com/aws/en/ai-search/ai-search ; https://docs.databricks.com/aws/en/ai-search/best-practices ; https://docs.databricks.com/gcp/en/release-notes/product/2026/june (accessed 2026-12-13) |
| A8 | UC functions as agent tools: "Use Unity Catalog functions when your agent needs to run predefined logic" (for example a parameterized SQL query). They are exposed to external clients through the workspace **managed MCP** endpoint, which requires the *Managed MCP Servers* **preview**. The page gives no guidance on table-valued functions. | Preview (MCP) | https://docs.databricks.com/aws/en/agents/agent-framework/create-custom-tool (last updated 2026-11-12) |
| A9 | Agent Bricks **Supervisor Agent is GA**. Subagents can be Genie Agents, UC functions, AI Search indexes, serving endpoints, or other supervisors (up to 50). The older **Supervisor API reached end of life on 2026-09-30**. | GA / EOL | https://www.databricks.com/blog/agent-bricks-governed-enterprise-agent-platform (accessed 2026-12-13, date **UNVERIFIED**); https://docs.databricks.com/aws/en/agents/agent-bricks/supervisor-api (accessed 2026-12-13); https://answers.databricks.com/platform-creating-agents-subagents (undated) |
| A10 | Managed MCP servers for Genie, Vector/AI Search, and UC Functions were announced in 2025. | Preview at announcement | https://www.databricks.com/blog/announcing-managed-mcp-servers-unity-catalog-and-mosaic-ai-integration (2025) |

### 2.3 Partner and external graph databases

| # | Finding | Status | Source (date) |
|---|---|---|---|
| P1 | **Neo4j Connector for Apache Spark v6 on Databricks:** classic compute, **Dedicated access mode only**. Standard/shared modes are not supported, and serverless is not supported for notebooks or jobs. UC is supported only in Dedicated mode. Relationship writes must use `coalesce(1)` to avoid deadlocks. Example artifact: `org.neo4j.connectors:spark:6.2.0-s_2.13`. | Neo4j-supported | https://neo4j.com/docs/spark/current/databricks/ (accessed 2026-12-13) |
| P2 | **Neo4j Virtual Graph** translates Cypher into SQL and runs it on a Databricks SQL warehouse ("No copy. No pipeline."). It is governed by UC under the connection's identity. Limits: single-column node IDs, unique relationship types, scoped aggregations. | Was private preview in the dev post | https://neo4j.com/blog/developer/graph-and-lakehouse-friends-at-last/ (2026-06-17, modified 2026-11-25) |
| P3 | Neo4j Virtual Graph is **GA in Aura on GCP** (AWS and Azure "soon"). Sources: Snowflake, Databricks, BigQuery, and Iceberg on S3. At GA there is one virtual graph per DBMS and **no graph algorithms**. | GA (GCP only) | https://neo4j.com/blog/news/neo4j-virtual-graph-is-now-generally-available/ (date **UNVERIFIED**, after Jun 2026) |
| P4 | Neo4j and Agent Bricks: a Neo4j MCP server is available through the Databricks Marketplace/MCP Catalog or a UC HTTP connection. Separately, Aura MCP runs over Unity AI Gateway, with UC governing the connection and keeping OAuth tokens out of agent code. | Neo4j **Labs** (not officially supported) | https://neo4j.com/labs/genai-ecosystem/genai-frameworks/databricks-agent-bricks/ ; https://neo4j.com/labs/genai-ecosystem/genai-frameworks/databricks-aura-mcp/ (accessed 2026-12-13) |
| P5 | Neo4j describes a UC connector for federated queries as "coming soon via Neo4j Labs". Aura Graph Analytics is serverless GDS. **UNVERIFIED:** I found no Databricks-specific GA announcement for Aura Graph Analytics; the GA I found was for Microsoft Fabric (Oct 2025). | Unverified | https://neo4j.com/partners/databricks/ ; https://neo4j.com/blog/news/neo4j-databricks-connector/ (accessed 2026-12-13) |
| P6 | **Stardog** has the most explicit Databricks integration of the semantic and RDF vendors: a bundled Databricks SQL driver for virtual graphs, plus virtual-graph materialization executed as a Databricks Spark job. There is also a 2022 joint blog. | Vendor-supported | https://docs.stardog.com/virtual-graphs/ ; https://www.databricks.com/blog/2022/06/17/using-a-knowledge-graph-to-power-a-semantic-data-layer-for-databricks.html (2022-06-17) |
| P7 | **TigerGraph:** a Spark connector exists (Maven `com.tigergraph:tigergraph-spark-connector`). Its native "Databricks DeltaLake" connector is marked "coming soon". **Amazon Neptune:** no Databricks-specific integration was found, only generic JDBC (openCypher/Gremlin/SPARQL) and pandas. | Vendor / unverified | https://www.tigergraph.com/connectors ; https://docs.aws.amazon.com/neptune/latest/userguide/integrations.html (accessed 2026-12-13) |
| P8 | **Kùzu (embedded graph DB) was archived on 2025-10-10** and is no longer maintained; forks exist (bighorn, RyuGraph). Don't adopt it. | Archived | https://github.com/kuzudb/kuzu ; https://www.theregister.com/2025/10/14/kuzudb_abandoned/ (2025-10-14) |
| P9 | **OntoBricks** (`databrickslabs/ontobricks`, v0.9.5) is a Databricks App. It imports UC metadata and uses an LLM to generate R2RML mappings from UC tables or metric views to an OWL/RDFS/SHACL ontology. Graph backends: **Lakebase (default)**, Delta triple tables, Neo4j, or none. It offers SPARQL (read-only) and an auto-generated GraphQL API, and exposes MCP tools. It's a Labs project: "not formally supported", no SLAs, Databricks License. | Labs / unsupported | https://github.com/databrickslabs/ontobricks (accessed 2026-12-13; roadmap Dec 2026) |

### 2.4 Incremental hydration and serving

| # | Finding | Status | Source (date) |
|---|---|---|---|
| H1 | **MV incremental refresh** runs only on serverless pipelines. Supported operators include `UNION ALL`, joins (inner, left, right, full, semi, anti), `GROUP BY`, window functions with `PARTITION BY`, and expectations. **`current_timestamp()`/`now()` in a SELECT list forces a full recompute**, as does `WITH RECURSIVE` (N3). SUM/AVG over DOUBLE can force a full refresh; cast to DECIMAL instead. Some operators need **row tracking** on the sources. | GA | https://docs.databricks.com/aws/en/optimizations/incremental-refresh (accessed 2026-12-13) |
| H2 | **Change data feed comes in two forms.** *Automatic CDF* (DBR 19+, needs row tracking on a UC managed/external Delta table, or Iceberg v3) computes changes at read time. *Legacy CDF* (`delta.enableChangeDataFeed`) is still available, but "Databricks recommends that you migrate to automatic". The two can't be combined. The MV incremental-refresh doc says you **don't** need legacy CDF on sources. Auto-CDF queries **fail on tables with row filters or column masks** (`DELTA_READ_TIME_CDC_NOT_SUPPORTED_FOR_TABLES_WITH_ACCESS_POLICIES`). | GA (DBR 19) | https://docs.databricks.com/aws/en/tables/features/change-data-feed (accessed 2026-12-13) |
| H3 | `AUTO CDC` / `AUTO CDC FROM SNAPSHOT` in Lakeflow pipelines handle SCD1, SCD2 (`__START_AT`/`__END_AT`), and bitemporal targets from a CDF or snapshots. | GA | https://docs.databricks.com/aws/en/ldp/cdc (accessed 2026-12-13) |
| H4 | **Lakeflow pipeline sinks** (to push graph deltas to an external graph DB): Python custom sinks, `foreach_batch_sink` (**Public Preview**), and the ForEach row sink (new in Oct 2026). They are streaming-only, append/update flows only, and **expectations don't apply; a full refresh doesn't clear sink data**. Writes must be idempotent (upserts). | Preview / new | https://docs.databricks.com/aws/en/ldp/sinks ; https://docs.databricks.com/aws/en/ldp/for-each-sink ; https://docs.databricks.com/aws/en/data-engineering/fan-in-fan-out ; https://docs.databricks.com/aws/en/release-notes/dlt/2026 (accessed 2026-12-13) |
| H5 | **Lakebase** is GA on AWS (2026-02-02), Azure (FabCon 2026), and GCP (2026-11-02). | GA | https://www.databricks.com/blog/databricks-lakebase-generally-available (2026-02-02); https://www.databricks.com/blog/lakebase-postgres-now-generally-available-google-cloud (2026-11-02) |
| H6 | **Lakebase extensions (PG16–19) do *not* include Apache AGE.** Graph-relevant extensions that *are* available: `vector` (pgvector 0.8.7), `lakebase_vector` (ANN; requires Lakebase Search), `ltree`, `pgrouting`, `tablefunc`, `pg_graphql`, `hstore`, `pg_trgm`, and `fuzzystrmatch`. Cypher-in-Postgres therefore isn't an option. Graph serving would have to use recursive SQL, pgRouting, or ltree. | Doc (verified list) | https://docs.databricks.com/aws/en/oltp/projects/extensions (accessed 2026-12-13) |
| H7 | **Synced tables** (UC Delta, Iceberg, views, or MVs to read-only Lakebase tables) are reverse ETL with Snapshot, Triggered, or Continuous modes. Throughput is about 150 rows/s per CU incremental and about 2,000 rows/s per CU snapshot. The guidance is ≤1 TB per refreshed table. | GA (per Databricks Answers; docs page has no label) | https://docs.databricks.com/aws/en/oltp/projects/sync-tables ; https://answers.databricks.com/use-lakebase-synced-table-instead-querying-unity-catalog-2 (accessed 2026-12-13) |
| H8 | A **native Lakebase sink for Structured Streaming** (upsert by key) is GA on DBR 18 LTS+. On serverless use `Trigger.AvailableNow`. It is **not supported inside Declarative Pipelines**. | GA | https://www.databricks.com/blog/announcing-general-availability-native-lakebase-postgres-sink-spark-structured-streaming (2026-11-23) |

### 2.5 Unity Catalog as a metadata graph and semantic layer

| # | Finding | Status | Source (date) |
|---|---|---|---|
| U1 | `system.access.table_lineage` and `system.access.column_lineage` record one row per read or write event where lineage can be inferred, with 395-day retention (AWS). `entity_metadata` replaces the deprecated `entity_type`/`entity_id`, and `genie_space_id` and `alert_id` were added in Mar 2026. External lineage is **not** in the system tables. `system.lineage` is deprecated. | GA | https://docs.databricks.com/aws/en/admin/system-tables/lineage (accessed 2026-12-13) |
| U2 | UC semantics components: metric views, domains/subdomains, Pages, **Wikis (Beta)**, and certification/deprecation. | Mixed (see A3) | https://docs.databricks.com/aws/en/uc-semantics/ (last updated 2026-11-09) |
| U3 | Metric views reached GA as part of "UC Business Semantics" (Apr 2026, per a Databricks X post and third parties). Later GAs: OpenSharing of metric views (2026-09-24), window measures (2026-10-06), Marketplace listings (2026-11-05), parameters (2026-11-13, DBR 18.2+). | GA | https://x.com/databricks/status/2046638879894020223 (2026-04-21); https://docs.databricks.com/aws/en/release-notes/product/2026/november ; https://docs.databricks.com/aws/en/release-notes/product/2026/october (accessed 2026-12-13) |
| U4 | **UNVERIFIED:** the exact status and syntax of "UC relationships", which Genie Ontology docs (A5) and third parties (multi-fact metric-view relationships reported as Public Preview) refer to. PK/FK informational constraints are a long-standing UC feature. Check the current docs before designing around them. | Unverified | https://atlan.com/know/ai-agent/databricks/unity-catalog-business-glossary-domains-which-features-are-ga-preview/ (third-party, accessed 2026-12-13) |

### 2.6 Entity resolution

| # | Finding | Status | Source (date) |
|---|---|---|---|
| E1 | The Customer Entity Resolution accelerator uses **Zingg** (ML-based, active learning) for about 5M records. | Accelerator (2022) | https://databricks.com/blog/2022/08/04/new-solution-accelerator-customer-entity-resolution.html (2022-08-04) |
| E2 | **ARC** (`auto-data-linkage`, built on Splink) has had no development "since early 2022". The maintainers recommend **using Splink directly**. It requires DBR 12.2 LTS ML. | Inactive | https://github.com/databricks-industry-solutions/auto-data-linkage (accessed 2026-12-13) |
| E3 | `ai_query` requires serverless (not supported on classic clusters). The AI-enrichment tutorial uses `ai_extract`/`ai_enrich` to resolve company names to legal entities and advises returning NULL on ambiguity and monitoring accuracy. No Databricks doc describes `ai_query` as the pairwise matcher; using an LLM for ambiguous pairs is my recommendation, not a documented pattern. | GA (functions) | https://docs.databricks.com/aws/en/large-language-models/ai-query ; https://docs.databricks.com/aws/en/large-language-models/ai-enrich-tutorial (accessed 2026-12-13) |
| E4 | Marketplace and partner ER options: Reltio (embedded ER in Databricks) and Entrada Golden Lake. | Partner | https://docs.reltio.com/en/products/reltio-entity-resolution/reltio-entity-resolution-in-databricks-at-a-glance ; https://www.databricks.com/company/partners/consulting-and-si/partner-solutions/golden-lake (accessed 2026-12-13) |

---

## 3. Comparison of patterns

| Dimension | A. Native Delta + SQL (our design) | B. GraphFrames on Delta | C. External graph DB (Neo4j etc.) | D. Lakebase (Postgres) serving |
|---|---|---|---|---|
| Storage | `kg.nodes` / `kg.edges` Delta in UC | Same Delta tables, loaded as DataFrames | Copy in Neo4j/TigerGraph (connector) **or** zero-copy Neo4j Virtual Graph over a SQL warehouse | Synced (read-only) copy of node/edge tables |
| Query | SQL joins, recursive CTEs (≤100 levels and ≤1M rows by default, no cycle detection), UC SQL table functions | Motifs, BFS, PageRank, connected components, label propagation, shortest paths, Pregel | Cypher, variable-length paths, GDS algorithms (copy mode only; Virtual Graph has no algorithms at GA) | Recursive SQL, `ltree`, `pgrouting`, pgvector. **No Apache AGE / Cypher** |
| Compute | Serverless SQL warehouse and serverless pipelines | **Classic only** (DBR ML ships 0.8.4; not on serverless) | Graph DB plus classic Dedicated cluster for the connector (no serverless), or SQL warehouse for Virtual Graph | Lakebase compute (scale-to-zero) |
| Governance | Full UC: grants, row filters, lineage, tags, auditing | UC on inputs/outputs; job runs as a user | Outside UC once copied (separate ACLs). Virtual Graph runs as one connection identity. MCP access can be gated by a UC connection | UC governs the sync; Postgres roles at serving time |
| Freshness / incremental | MV incremental refresh (if the query is eligible) or streaming tables plus AUTO CDC | Batch recompute | CDF, then sink/foreachBatch, then idempotent MERGE; Virtual Graph is always live | Continuous sync in seconds; about 150 rows/s per CU |
| Latency | Seconds (warehouse); fine for agent tools and analytics | Minutes (batch) | Milliseconds for deep traversals | Milliseconds for point and neighbor lookups |
| Agent integration | UC functions as tools; Genie Agents; MCP (preview) | Precompute features into Delta, then same as A | text2cypher; Neo4j MCP (Labs) via Marketplace or UC connection | Databricks Apps, Lakebase as app DB |
| Databricks docs stance | Default lakehouse pattern; rCTE explicitly marketed for graph traversal (N1) | Documented integration, but stale version (N5, N6) | Databricks' own GraphRAG blog and accelerator use Neo4j (A1, A2) | Positioned for apps and reverse ETL, not graph |
| Best for | ≤4–6 hop traversals, time-sliced exposure and look-through, governed Q&A | Graph algorithms over the whole graph (communities, centrality, connected-component ER clustering) | Deep or variable-length paths, interactive exploration, GDS, GraphRAG with text2cypher | Low-latency app reads of neighborhoods, vector plus metadata in one store |
| Main risk | Recursion limits and cost on dense graphs; no cycle detection | Classic-only, version lag, ops overhead | Second system of record, copy drift, governance gap, connector restrictions | Read-only copy, throughput limits, no graph language |

**When to go external.** No Databricks page gives an explicit rule. My synthesis from A1, P1–P3, and N2: go external only when you need (a) variable-length or deep path queries at interactive latency, (b) GDS-style algorithms beyond what GraphFrames offers, or (c) a Cypher UI for analysts. In those cases, prefer **Neo4j Virtual Graph** first (zero-copy, UC-governed, but GCP-only GA and no algorithms). Use connector-based copy only when you need algorithms or very low latency.

---

## 4. Gap analysis against our design

Our design: `model/ontology.yaml` (declarative classes and relations with SQL per class or relation, FIBO refs, three layers: business, semantic, metadata); `src/pipelines/kg/build_graph.py` (Lakeflow MVs `kg.ontology_classes`, `kg.ontology_relations`, `kg.nodes`, `kg.edges`, `kg.graph_quality`, with `delta.enableChangeDataFeed=true`); UC SQL table functions for traversal; and a Mosaic AI agent with Genie, graph functions, and Vector Search.

### 4.1 What matches the typical architecture

- **Graph as Delta node/edge tables in UC, hydrated by Lakeflow from conformed silver and gold.** This is the native pattern. It keeps lineage, grants, and Delta Sharing intact and runs on serverless (A, sections 2.1 and 2.4).
- **Declarative ontology to SQL to graph.** This is the same idea as OntoBricks (P9, R2RML mappings from UC tables) and the Genie Ontology advice to treat an existing ontology as "a mapping exercise" onto UC (A5). Our YAML is simpler and testable, and that's fine.
- **Ontology queryable as tables** (`kg.ontology_classes`/`relations`), **provenance columns** (`source`, `method`, `confidence`), and **integrity checks** (`graph_quality`). These are good practice and go beyond the Databricks accelerators, which have none.
- **Time-aware edges** (`valid_from`/`valid_to`, `as_of_date`, `share`) make look-through exposure "as of quarter" a plain SQL join. That's a strength of pattern A over a copied graph DB.
- **Traversal through UC SQL functions used as agent tools.** This is Databricks' documented way to give agents "predefined logic" (A8). Combined with a Genie Agent for metrics and AI Search for documents in a supervisor, it is the documented Agent Bricks pattern (A9).
- **Metadata layer from `system.access.table_lineage`.** This is the right source (U1).

### 4.2 What to change

1. **Make `kg.nodes` and `kg.edges` actually incremental.** `withColumn("hydrated_at", F.current_timestamp())` in the SELECT list **forces a full recompute on every refresh** (H1). `spark.createDataFrame(...)` from in-memory model rows is also not an incrementalizable Delta source. Fixes:
   - Drop `hydrated_at` from the MV, or move it to a view on top. Use the pipeline update id or event log for freshness.
   - Land semantic-layer rows in their own small MV or table (`kg.semantic_nodes` / `kg.semantic_edges`) and `UNION ALL` from tables.
   - Replace `dropDuplicates` on the union with deterministic `QUALIFY ROW_NUMBER() ... PARTITION BY node_id` per source, or guarantee uniqueness upstream.
   - Cast DOUBLE amounts to DECIMAL if any aggregation is added.
   - Enable row tracking on silver and gold sources.
   - Verify the result with the `planning_information` event in the pipeline event log.
2. **Replace legacy CDF (`delta.enableChangeDataFeed`) with automatic CDF** (row tracking, DBR 19+). Databricks recommends the migration, and the two can't be combined (H2). The MVs don't need legacy CDF for incremental refresh. Note that auto-CDF reads fail on tables with row filters or column masks, so keep `kg.*` free of direct row filters and secure it through views or ABAC on consumers.
3. **Don't put recursive CTEs inside MVs** (N3). Keep recursion in query-time UC functions or ad-hoc SQL. If a closure or reachability table is needed (for example ultimate-parent or look-through chains), materialize it as a **bounded, non-recursive** MV (k fixed joins) or a scheduled job that writes a Delta table.
4. **Traversal functions.** Always pass `MAX RECURSION LEVEL`, track `path` arrays for cycle detection (N2), and filter by `as_of_date` *inside* the anchor and recursive member. Test early whether a recursive CTE is accepted in a `RETURNS TABLE` SQL function body (N4, unverified). If it isn't, use bounded multi-hop SQL functions (1–3 hops cover our ontology: LP → Fund → Company/Loan → Borrower → Sponsor) or a Python UDTF.
5. **Naming and product currency.** Our docs say "Vector Search", "Genie space", and "Mosaic AI agent". Current names are **AI Search** (A7), **Genie Agent** (A7), and **Agent Bricks / Supervisor Agent** (A9). Don't target the retired Supervisor API.
6. **Entity resolution (`SAME_ENTITY_AS`, sponsor-as-GP).** Deterministic normalized-name matching is a fine baseline. For the AI-assisted path, use **Splink directly**, not ARC, which is inactive (E2), or Zingg (E1) for candidate scoring, then `ai_query` for adjudicating ambiguous pairs, which requires serverless (E3). Write results as edges with `method` and `confidence`, plus a curation table. Use **LEI** as the preferred external key, as the ontology already states.

### 4.3 What to add

1. **Publish the ontology into UC semantics so Genie Ontology learns it** (A3–A5). This is the biggest new item. Genie Ontology is GA and is where Databricks agents now get business context.
   - Put class and relation descriptions into UC table and column **comments**.
   - Declare **PK/FK informational constraints** on silver dims and facts; they mirror our relations.
   - Express KPIs as **metric views**.
   - Create **Pages** for key glossary terms (Investor, Fund, TVPI, look-through exposure).
   - Assign a private-markets **Domain** and **certify** `kg.*` and gold.
   - Add a curated **Genie Agent** whose instructions reference the graph functions.
   
   Don't try to load `kg.nodes` into Genie Ontology: it doesn't model instances.
2. **Agent wiring.** Build a Supervisor Agent (GA) with these subagents:
   - a Genie Agent (metrics)
   - UC functions (`kg_neighbors`, `kg_paths`, `kg_lookthrough_exposure`, `kg_entity_lookup`)
   - an AI Search index over `Document` text, with hybrid search on and node ids as metadata filters, so retrieval is "graph-filtered vector search"
   
   Expose the same functions through managed MCP (preview) for external clients.
3. **Algorithm layer, only if needed.** For communities, centrality, or connected components (for example ER clustering over `SAME_ENTITY_AS`), run a small **classic DBR ML job** with GraphFrames that reads `kg.edges` and writes results back to `kg.node_metrics`. Pin GraphFrames, which is 0.8.4 on DBR 18 ML (N6), and accept that it won't run on serverless (N7).
4. **External graph escape hatch (documented, not built).** If deep or variable-length traversal at interactive latency becomes a requirement, add **Neo4j Virtual Graph** on `kg.nodes`/`kg.edges` first. Our `node_id` is already a single-column key, which meets its constraint (P2). Fall back to a connector copy using streaming CDF, a `foreach_batch_sink`, and idempotent Neo4j MERGE (H4, P1), accepting classic Dedicated compute and a governance gap.
5. **Lakebase serving (optional).** If the LP portal needs millisecond neighborhood lookups, sync `kg.nodes`/`kg.edges` into Lakebase with **synced tables** (H7) and query with recursive SQL or `ltree`, plus pgvector for embeddings. Don't plan on Apache AGE: it's unavailable (H6).
6. **Missing artifacts referenced by the design.** `notebooks/16_knowledge_graph.py` (UC traversal functions and the metadata graph from lineage) and `docs/knowledge_graph.md` (curation queue) are referenced in `ontology.yaml` and `build_graph.py` but **don't exist in the repo** as of this writing.
7. **Graph quality as expectations.** Promote `graph_quality` checks (dangling endpoints, domain/range violations) to pipeline expectations or a Lakehouse Monitoring metric. Expectations are compatible with MV incremental refresh (H1).

---

## 5. Not verified / open items

- Whether a recursive CTE is allowed inside a UC SQL `RETURNS TABLE` function body (N4).
- Formal GraphX deprecation status in Apache Spark 4.x docs (N9).
- Whether any GraphFrames Spark Connect build runs on Databricks serverless (N8): very likely not.
- Exact GA date and URL date for the Agent Bricks platform blog (A9) and the Neo4j Virtual Graph GA post (P3).
- Aura Graph Analytics availability specifically for Databricks (P5).
- Status and syntax of "UC relationships" / multi-fact metric-view relationships (U4).
- Exact GA date of recursive CTEs (DBSQL 2025.25, ~Aug 2025, per search index only).
- Synced-tables GA label: asserted by Databricks Answers, not shown on the docs page (H7).

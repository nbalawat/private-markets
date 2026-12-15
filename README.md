# Private Markets Performance & Reporting on Databricks

A packaged platform for private equity **and** private credit. Any client's raw files are mapped onto one
**canonical data model (PM-CDM)**. From there, everything is identical for every client:

- the medallion silver and gold layers;
- 388 governed and tested metrics;
- a semantic layer and a knowledge graph for agents;
- two apps, the **LP portal** and the **GP workbench**, where every number can be explained.

Onboarding a client is configuration (`clients/<client>/`), not code.

Everything ships as one **Databricks Asset Bundle**. It includes a realistic synthetic dataset for a fictional
manager, *Halcyon Crest Capital*: 28 funds (19 private equity, 9 private credit) and 79 LPs, with cash flows from
2012 to September 2026. A second fictional client, *Aldermoor*, delivers the same facts in different file formats, and tests
prove the results are identical. All people, firms and numbers are fictional.

## At a glance

| | |
|---|---|
| **Canonical model** | 30 entities in 5 domains, 313 columns, 32 code lists, 594 glossary terms, 18 modelling patterns |
| **Metrics** | 388 governed metrics: 230 analytic, 90 aggregate, 55 input, 13 flags. 301 are time series and 101 are comparisons. All are in 29 gold tables |
| **Proof** | 9,111 tests passing (4 expected failures for documented conventions). Every metric is verified by at least 2 passing tests |
| **Browser journeys** | 53 Playwright journeys through both apps |
| **Second client** | A second administrator's file formats give identical results across 91 checks |
| **Explainability** | Every number in the apps can be traced to its formula, input rows, lineage and source files |
| **Search** | One box for names, plain English and relationships: keywords, meaning (embeddings) and the knowledge graph, limited to what each user may see. Golden recall@5 1.00, MRR 0.98 |
| **Status** | Fully verified locally (Docker) and on GitHub on every pull request. **Not yet deployed to a Databricks workspace** |

## Links

| What | Where |
|---|---|
| **Clickable app snapshot.** The full LP portal and GP workbench, read-only, for every persona, with an explanation behind every number. No install needed | Built by [tools/snapshot/](tools/snapshot/README.md). A published copy is shared from Claude; ask the owner for access |
| **Client brief.** A visual story of one quarter-end, for senior audiences and demos | [docs/showcase/](docs/showcase/). Open `docs/showcase/index.html`. A published copy is shared from Claude; ask the owner for access |
| **Team knowledge site.** Architecture, model, dictionary, metric library, ontology, decisions, academy | [docs/site/](docs/site/). Open `docs/site/index.html` |
| **Runbook.** Local Docker, GitHub checks, the Databricks rollout plan | [docs/RUNBOOK.md](docs/RUNBOOK.md) |
| **Metric catalogue.** Raw data, formula and business questions for every metric | [docs/metrics_catalog.md](docs/metrics_catalog.md) and [model/metrics.yaml](model/metrics.yaml) |
| **Academy.** 14 modules, from fundamentals to the calculation handbook, client conversations and how we verify | [docs/academy/](docs/academy/) |
| **Decisions and findings register.** 34 entries: decisions, research, open issues | [docs/knowledge/decisions.yaml](docs/knowledge/decisions.yaml) |
| **Checks.** Test results for every pull request | [GitHub Actions](https://github.com/nbalawat/private-markets/actions) |

## How it works

```mermaid
flowchart LR
  RAW[Client feeds<br/>admin · loan agent · PM tools · market data] -->|Auto Loader| B[(Bronze<br/>as delivered)]
  B -->|declarative mappings<br/>contract expectations| CAN[(Canonical<br/>PM-CDM, 30 entities)]
  CAN -->|AUTO CDC SCD1/2 · quarantine| S[(Silver<br/>conformed)]
  S -->|pm_analytics engine| G[(Gold<br/>PE + credit marts)]
  S --> KG[(Knowledge graph<br/>kg.nodes / kg.edges)]
  G --> KG
  G --> C[consumption views<br/>row filters · masks]
  G --> MV[metric views · UC comments & tags]
  KG --> F[UC table functions<br/>agent tools]
  C --> APPS[Databricks Apps<br/>LP portal · GP workbench]
  F --> APPS
  MV --> GE[Genie]
  C --> DS[Delta Sharing]
  APPS --- LB[(Lakebase<br/>workflow state)]
```

| Layer | What happens | Where |
|---|---|---|
| **Bronze** | Each client feed is ingested as delivered, through Auto Loader, one streaming table per feed declared in `clients/<client>/client.yaml` | `src/pipelines/bronze/` |
| **Canonical** | Declarative mappings (`clients/<client>/mappings/*.yaml`: renames, value maps, expressions, date formats, sign rules) translate every feed into PM-CDM. Contracts report mapping gaps per entity | `src/pipelines/canonical/`, `src/pm_canonical/` |
| **Silver** | Conformed dimensions and facts: SCD1/SCD2 with AUTO CDC, expectations and quarantine tables, flagged auto-corrections, reconciliation controls, point-in-time loan terms, FX, and lineage columns (`_source_feed`, `_source_file`, `_mapping_version`) | `src/pipelines/silver/` |
| **Gold** | 29 reporting tables computed by the `pm_analytics` engine through Spark pandas UDFs: fund, LP, deal, portfolio company, private credit, firm and data quality | `src/pipelines/gold/` |
| **Knowledge graph** | `kg.nodes` and `kg.edges` hydrated from the ontology (17 classes, 20 relations), exposed to agents as UC table functions | `src/pipelines/kg/`, `model/ontology.yaml` |

### Clients

| Client | Purpose |
|---|---|
| `halcyon_crest` | The reference client: the full synthetic dataset in `data/raw/` |
| `aldermoor` | The same economic facts re-delivered by `tools/make_client_variant.py`. It has different column names, `dd/MM/yyyy` dates, a signed ledger and its own short codes (`CC`, `MF`, `EXP`, `DIST`, `EQL`, `EQLR`, `EQLI`, `XFRI`, `XFRO`). Proves onboarding needs mappings only |
| `golden` | A small, deliberately awkward hand-built dataset in `tests/golden/raw` with 8,121 expected values worked out independently, including a liquidated fund (GL01) |

## What's computed

The full list, with raw data → bronze/silver → gold formula → business questions for every
metric, is in **[docs/metrics_catalog.md](docs/metrics_catalog.md)**.

| Domain | Metrics |
|---|---|
| Fund (net) | Paid-in, distributed, NAV, unfunded, exposure, PIC, TVPI, DPI, RVPI, net IRR, realized IRR, J-curve trough / break-even, capital duration — at every quarter end, local and USD |
| Public market equivalents | KS-PME, Direct Alpha (discrete and continuous), Long-Nickels PME, PME+, index-equivalent IRR, against several benchmarks |
| Gross vs net | Gross IRR / MOIC from deal and loan flows, fee & carry drag, management fees, expenses, carried interest |
| Peers | IRR / TVPI / DPI percentile and quartile against same strategy and vintage |
| NAV | Quarterly NAV bridge (contributions, distributions, gains, fees, carry), Modified Dietz return, estimate-vs-final NAV and restatements |
| Deals (PE) | Gross MOIC / IRR, holding period, realisation status, value-creation bridge (revenue, margin, multiple, deleveraging), loss ratio, batting average, home runs, dispersion, HHI / top-5 concentration, exposure |
| Portfolio companies | Revenue / EBITDA growth, margin change, leverage, rule of 40, EV multiples, CAGR since entry |
| LPs | Per-fund and pooled programme returns, look-through exposure, liquidity (calls vs distributions, unfunded/NAV), forecast cash flows |
| Credit | Coupon build-up with floors / PIK, all-in yield, YTM, YTW, yield-to-3yr, spread to maturity, duration, WAL, leverage, ICR, FCCR, LTV, covenant headroom and early warning, ratings and migration matrix, PD / LGD / EAD / expected loss, non-accrual / default / loss / recovery / prepayment rates, vintage loss curves, income vs capital attribution, concentration |
| ML / AI | Takahashi-Alexander cash-flow forecast (calibrated per strategy), gradient-boosted 4-quarter default model, AI sentiment / classification / extraction on board commentary, LLM-drafted LP commentary |

All return math lives in the tested pure-Python package `src/pm_analytics` (numpy/pandas). The
pipeline runs it at scale through Spark pandas UDFs, so notebooks, the app and the unit tests all
use exactly the same formulas.

All return maths lives in one tested pure-Python package, `src/pm_analytics` (numpy and pandas). The pipeline runs
it through Spark pandas UDFs, and the app ships a synced copy (`tools/sync_app_engine.py` → `server/engine/`). So the
pipeline, notebooks, app explanations and tests all use exactly the same formulas.

**Metric registry.** `model/metrics.yaml` holds one entry per metric: definition, unit, formula, grain, family,
time-series and comparison flags, standard, and the tests that verify it. It is generated by
`tools/build_metric_registry.py`. A metric counts as *verified* only if a test that checks it passed in the JUnit run.
Curated fields (`tier`, `notes`, `owner`, `standard_override`) survive regeneration. `standard` is derived unless
`standard_override` is set.

### Calculation conventions

These are the nuances clients ask about. Each is implemented, tested and explained in academy module 12:

- **IRR.** XIRR on dated flows (ACT/365) with a −99% floor (`IRR_FLOOR`). Cash-flow patterns with more than one IRR are flagged (`irr_has_multiple_roots`). IRR is reported as *not yet meaningful* for young funds (fewer than 8 quarters, the J-curve), not shown as a decline.
- **Unfunded commitment (ILPA).** Commitment minus contributions, plus recallable distributions. When a fund is economically liquidated (`fund_liquidated_from`), its remaining commitment is released (`commitment_released`), so wound-up funds don't inflate unfunded or dry powder.
- **LP-to-LP flows.** Equalisation and transfers between LPs (`LP_TO_LP_SUBTYPES`: `EQUALIZATION`, `EQUALIZATION_RETURN`, `EQUALIZATION_INTEREST`, `TRANSFER_IN`, `TRANSFER_OUT`) are excluded at fund level because they cancel out. Equalisation interest is excluded from LP returns.
- **Public market equivalents.**
  - Kaplan–Schoar PME.
  - Direct Alpha, discrete and continuous.
  - Long–Nickels PME (NAV floored at 0).
  - PME+ (Rouvinez): λ must fall in [0, 10]; otherwise `pme_plus_reliable` is false and the IRR is NULL with a stated reason.
  - Index-equivalent IRR, using contributions only.
- **Time-weighted returns.** GIPS-style day-weighted Modified Dietz. NULL when undefined, never forced to zero.
- **Peer ranking.** Percentile and quartile against same strategy and vintage, with mid-rank handling of ties.
- **Currency.** Metrics are produced in local currency and in USD (`currency_basis`). Commitments convert at commitment-month FX.
- **Private credit.**
  - Loan terms are point in time (`dim_loan_facility_history`; amendments tie-break on `amendment_id`).
  - Yield to worst runs over every call date. PIK interest counts as income. Current yield is the cash coupon.
  - Fixed-rate spread is measured over the same-tenor reference rate.
  - LTM figures use calendar quarters.
  - Exposure at default applies a credit conversion factor to undrawn amounts (client parameter `undrawn_ccf`, default 0.40). Expected loss follows the Basel IRB structure (PD × LGD × EAD).
- **Firm figures.** AUM and dry powder are platform NAV plus unfunded, not regulatory AUM.
- **Look-through exposure.** An LP's share of each company is their NAV share of the fund times the company's value, before fund-level fees and carry. It therefore sums to slightly more than the LP's net NAV (an open item).

### How the numbers are proven

| Layer | What it checks | Where |
|---|---|---|
| Reference implementations | Every formula is recomputed by an independent calculator and must match the engine | `tests/metric_reference.py`, `tests/test_metric_reference.py` |
| Invariants | Identities that must always hold, e.g. TVPI = DPI + RVPI, unfunded consistency, liquidated funds have no unfunded | `tests/test_metric_invariants.py` |
| Golden dataset | 8,121 independently worked expected values, end to end | `tests/golden/`, `tests/test_golden_metrics.py` |
| Population | Every registered metric is populated where it should be, and blank only for a stated reason | `tests/test_metric_population.py` |
| Two-client equivalence | Reference and Aldermoor warehouses agree (91 checks) | `tests/test_canonical_equivalence.py` |
| Explain | Every explanation recomputes its value and matches the stored figure | `tests/test_explain.py` |
| Registry | 388 of 388 metrics verified by passing tests | `tests/test_metric_registry.py` |
| Model contracts, knowledge graph, analyst questions | Schema, vocabularies, ontology integrity, real business questions answered from gold | `tests/test_model_contracts.py`, `tests/test_knowledge_graph.py`, `tests/test_analyst_questions.py` |
| App API and workflows | Row-level access, four-eyes approval, audit log, Postgres workflow state | `tests/test_app_api.py`, `tests/test_app_workflows.py` |
| Browser journeys | 49 Playwright journeys: no blank figure without a reason, no screen value the data doesn't support | `src/apps/pm_platform/frontend/e2e/` |

The 4 expected failures (`xfail`) are documented conventions, not bugs:

- chain-linking of returns;
- annualising sub-year periods;
- commitment vs capital-account basis;
- look-through summing to LP NAV.

## The apps

One FastAPI backend (`src/apps/pm_platform/server`, `pmapp/`) serves one React frontend (`frontend/`). It deploys as
two Databricks Apps (`pm_lp_portal`, `pm_gp_workbench`) and uses Lakebase (Postgres) for workflow state.

| LP portal | GP workbench |
|---|---|
| Briefing: NAV, TVPI, net IRR, DPI, KS-PME and unfunded, with ranked insights and the next 90 days of cash | Firm briefing: NAV, dry powder, AUM, peer quartiles, attention items ranked by materiality |
| Portfolio, per-fund detail, cash and liquidity, look-through exposure | Funds and fund detail: NAV bridge, gross to net, PME, J-curve |
| Documents and notices; requests to the GP | Private credit: watchlist, covenants, Borrower 360 (`Loan`) |
| | Investors; operations (capital calls and distributions with four-eyes approval, LP requests, quarter close, audit log) |
| | Data quality, platform and metric library |

- **Explain this number.** `GET /api/explain?metric&table&key` (`server/explain*.py`) returns the formula, standard, verifying tests, input rows, lineage and step-by-step working, recomputed live. Explanations are row-level secured: another LP's row returns 403.
- **Security.**
  - On Databricks, apps query on behalf of the signed-in user. LP rows are filtered by `governance.investor_row_visible`; GP roles come from `governance.gp_role()`. `tax_id` and `contact_email` are masked.
  - Locally, demo personas stand in for identity (`pmapp/identity.py`, `X-PM-Demo-User` header or the persona switcher). On the LP side: Dana Whitfield (LP001), Sam Okoro (LP002), a consultant with three LPs, and an IR preview of all LPs. On the GP side: Maria Chen (COO, admin), James Okafor (investor relations), Priya Raman (analyst), and a non-staff outsider.
- **Semantic search.** ⌘K and `/gp/search`, `/lp/search` (`GET /api/search/semantic`, `pmapp/search.py`). It finds entities, board updates, metrics, glossary terms, conventions, academy sections and screens by name, by meaning or by relationship ("loans of Fund I in breach"), and says why each result matched. It is secured before ranking: an LP finds only what its commitments expose. Details: [docs/semantic_search.md](docs/semantic_search.md).
- **Workflows.** A capital call or distribution is prepared, approved by a *different* person (four-eyes, enforced on the server), published, then acknowledged by LPs. Every step goes to an insert-only audit log.

## Knowledge graph, semantic layer and AI

- **Semantic metadata.** Notebook 15 writes the glossary into Unity Catalog column comments and tags, with informational keys and `semantic.*` dictionary tables. Notebook 20 creates metric views for Genie (notebook 70).
- **Knowledge graph.** `kg.nodes` and `kg.edges` are built from the ontology. 31,613 relationships are checked for dangling links on every run. UC table functions give agents governed graph tools.
- **Semantic search.** `gold.search_documents` (entities described with governed numbers, commentary, metrics, glossary, academy, screens, with BAAI/bge-small-en-v1.5 embeddings) and the governed vocabulary `model/search_vocabulary.yaml`. Search combines keywords, meaning and graph traversal. The graph also supplies each LP's search scope. Measured contribution of each part: [docs/semantic_search.md](docs/semantic_search.md).
- **ML.** Takahashi–Alexander cash-flow forecasts (notebook 30) and a gradient-boosted four-quarter default model (notebook 31).
- **AI.** Sentiment, classification and extraction on board commentary, plus LLM-drafted LP commentary (notebook 40).
- **Local fallbacks.** These are deterministic locally (`tools/build_local_app_data.py`) and only run for real on Databricks.

## Repository layout

```
databricks.yml                 bundle: variables (catalog, client, warehouse, groups, Genie, serving model), dev/prod targets
resources/                     pm_pipeline.yml (Lakeflow pipeline) · pm_jobs.yml (setup, quarterly refresh, distribution,
                               Lakebase setup) · pm_serving.yml (dashboard, Lakebase instance and catalog, the two apps)
model/                         PM-CDM (canonical/*.yaml), vocabularies, glossary, ontology.yaml, metrics.yaml (registry),
                               metric_examples.yaml (worked examples computed by the engine)
clients/<client>/              client.yaml (feeds, modules, parameters) + mappings/*.yaml: halcyon_crest, aldermoor, golden
data/raw/                      bundled raw source files (+ _manifest with the deliberately injected DQ defects)
src/pm_canonical/              model loader, mapping engine, contracts, UC metadata, graph hydration and agent tools
src/pm_datagen/                synthetic data generator (pm-generate-data)
src/pm_analytics/              metric engine: cash flows, IRR, PME, waterfall, NAV bridge, credit, forecasting, ML
src/pm_search/                 semantic search corpus builder (gold.search_documents, search_vocabulary)
src/pipelines/{bronze,canonical,silver,gold,kg}/   Lakeflow Declarative Pipeline source
src/apps/pm_platform/          FastAPI backend (server/, pmapp/, server/engine = synced pm_analytics) + React frontend
                               (frontend/, e2e/ = Playwright journeys)
src/sql/, src/dashboards/, src/genie/   SQL objects, the AI/BI dashboard, Genie space definition
notebooks/                     00 UC setup · 01 land · 10 governance & consumption · 15 semantic metadata ·
                               16 knowledge graph · 17 search index · 20 metric views · 30/31 ML · 40 AI · 50 DQ · 60 sharing ·
                               70 Genie · 80 Lakebase
docs/                          RUNBOOK, metrics catalogue, knowledge graph design, UX spec, academy/ (14 modules),
                               research/, knowledge/decisions.yaml, site/ (generated knowledge site),
                               showcase/ (client brief; rebuild with python3 docs/showcase/src/build.py)
docker/, docker-compose.yml    local platform emulation (docker-compose.ci.yml: CI warehouse mounts)
.github/workflows/ci.yml       GitHub checks: warehouses, full test suite, browser journeys
tests/                         metric, golden, invariant, equivalence, explain, registry, model, graph, app tests
tools/                         see below
```

| Tool | Purpose |
|---|---|
| `run_pipeline_locally.py` | Runs the real pipeline source on OSS Spark 4 by emulating the `pyspark.pipelines` API (`--client`, `--raw`, `--warehouse`) |
| `build_local_app_data.py` | Builds what notebooks 30, 31, 40 and 50 produce on Databricks (forecasts, PD, AI fallbacks, DQ scorecard) |
| `build_search_index.py` | Builds the semantic search corpus, embeddings and vocabulary (what notebook 17 builds on Databricks) |
| `make_client_variant.py` | Re-delivers the raw data in Aldermoor's formats |
| `sync_app_engine.py` | Copies the engine modules into the app bundle (a test fails if they drift) |
| `build_metric_registry.py` | Regenerates `model/metrics.yaml` from the gold tables and a JUnit run (`--junit`) |
| `build_metric_examples.py` | Computes the worked example for each metric with the real engine |
| `academy_examples.py` | Regenerates (or `--check`s) the computed blocks in academy modules 12–14 |
| `build_docs_site.py` | Generates the knowledge site into `docs/site/` (never hand-edit the HTML) |
| `build_dashboard.py` | Generates the AI/BI dashboard JSON |

## Develop and test locally (zero rework to Databricks)

**Step-by-step instructions: [docs/RUNBOOK.md](docs/RUNBOOK.md)** (Part A local Docker, Part B the Databricks rollout plan).

```bash
docker compose run --rm pipeline   # builds three warehouses: reference, aldermoor, golden (~10 min on a laptop)
docker compose run --rm tests      # full suite against all three, plus app workflows against Postgres
docker compose up app              # LP portal + GP workbench on http://localhost:8000 (persona switcher)
cd src/apps/pm_platform/frontend && npx playwright install chromium && npx playwright test   # browser journeys
```

The same modules, SQL and DDL run in both places; only the platform boundary is swapped by configuration:

| Databricks | Local stand-in |
|---|---|
| Lakeflow Declarative Pipelines | `tools/run_pipeline_locally.py` emulates `pyspark.pipelines` on OSS Spark 4 (Auto Loader becomes batch) |
| SQL warehouse | DuckDB over the local warehouse (`.local_warehouse/<schema>.db/<table>`, parquet) |
| Lakebase | `postgres:16`, same psycopg connector and `ops_schema.sql` |
| Apps on-behalf-of-user identity | demo personas (`X-PM-Demo-User`) |
| UC table functions (graph tools) | same function bodies bound with literals |
| Genie, AI Functions, model serving, UC grants | not emulated: deterministic fallbacks locally, validated on Databricks |

Without Docker: `python tools/run_pipeline_locally.py [--client aldermoor]`, then
`python tools/build_local_app_data.py`, `python tools/build_search_index.py` and `pytest -q` (JDK 17 + `pip install -e ".[dev,ml,search]" pyspark==4.0.*`).
The tests find the second-client and golden warehouses through `PM_VARIANT_WAREHOUSE` and `PM_GOLDEN_WAREHOUSE`.

**Regenerating derived artifacts, in this order:**

1. `tools/sync_app_engine.py`.
2. `pytest --junitxml=…`.
3. `tools/build_metric_registry.py --junit …` (25–45 min).
4. `tools/build_metric_examples.py`.
5. `tools/academy_examples.py`.
6. `tools/build_docs_site.py --junit …`.

## GitHub checks

Every pull request and every push to `main` runs [`.github/workflows/ci.yml`](.github/workflows/ci.yml):

1. Build the three warehouses in parallel.
2. Run the full test suite, and alongside it the Playwright browser journeys against the running app.

The warehouses are cached under a fingerprint of the data, mappings and pipeline code:

- **About 7–8 minutes** when those inputs are unchanged.
- **About 25–30 minutes** when they change and everything is rebuilt.
- **No checks** for changes that touch only `docs/**` or Markdown files.

GitHub keeps a pull request's cache private to that pull request; a run on `main` saves caches every pull request can use. Details are in [RUNBOOK A6](docs/RUNBOOK.md#a6-github-checks).

## Deploy to Databricks

Not yet validated on a workspace: follow the ordered plan with checks in [docs/RUNBOOK.md](docs/RUNBOOK.md#part-b-databricks-what-to-do-next).
Build the UI first (`npm ci && npm run build` in `src/apps/pm_platform/frontend`). The bundle ships `frontend/dist`, which is gitignored.

Requires a Unity Catalog workspace with serverless compute and a SQL warehouse, plus Databricks CLI ≥ 0.250.

```bash
databricks bundle validate -t dev
databricks bundle deploy  -t dev        # --var catalog=… --var client=… --var warehouse_id=…
databricks bundle run pm_setup -t dev               # catalog, schemas, volume, governance functions, land raw files
databricks bundle run pm_quarterly_refresh -t dev   # pipeline → governance → metadata → graph → ML → AI → DQ → views
databricks bundle run pm_lakebase_setup -t dev      # Lakebase schema + app grants (after first deploy)
databricks bundle run pm_distribution -t dev        # Delta Sharing + Genie (optional)
databricks bundle run pm_lp_portal -t dev           # start the apps
databricks bundle run pm_gp_workbench -t dev
```

* **New client:** add `clients/<id>/` (feeds + mappings) and deploy with `--var client=<id>`. Contracts report
  mapping gaps per entity in the pipeline event log.
* **Documentation in Unity Catalog:** notebook 15 writes the glossary to every column comment and tag,
  informational keys, and `semantic.*` dictionary tables, with a coverage report.

## Knowledge site

```bash
pytest -q --junitxml=/tmp/junit.xml && python tools/build_docs_site.py --junit /tmp/junit.xml
```

It is generated from the model, glossary, metric registry, academy, decisions register and screenshots. Edit those sources, never the generated HTML.

## Data quality

The raw data deliberately contains real-world defects, listed in `data/raw/_manifest/data_quality_defects.json`:

* duplicate and null-amount cash flows, and thousands separators in amounts;
* US-format dates;
* orphan fund ids (`F999`);
* revenue reported 1,000× too high, and missing EBITDA;
* sign-flipped loan balances;
* estimate → final → restated NAVs, and restated valuations;
* missing index days;
* SCD2 fund snapshots and an investor master update.

The silver layer handles them with expectations, quarantine tables, flagged auto-corrections and reconciliation
controls. Notebook 50 summarises the results in `gold.dq_scorecard` (7 controls with thresholds), shown on the
GP workbench's Data quality page alongside knowledge-graph integrity.

## Known limitations and open items

Tracked in [docs/knowledge/decisions.yaml](docs/knowledge/decisions.yaml):

- **Not yet run on Databricks.** Everything is verified locally and on GitHub. Part B of the runbook is the rollout plan, including a parity check against the local warehouse.
- **FND-017.** Explain-this-number reads gold and silver directly. On Databricks it must run under the app's service principal, so that it can't widen LP access.
- **FND-005.** Open glossary ambiguities: the meaning of write-offs, and a raw commitment object.
- **FND-010 and FND-011.** Platform gaps found while writing the academy, and Databricks product renames to track.
- **Look-through exposure** is before fees and carry, so it exceeds net NAV.
- **Search (ADR-012).**
  - 13 of 16 held-out paraphrases reach the top 3; the known misses are listed in [docs/semantic_search.md](docs/semantic_search.md).
  - The shared snapshot has no server. Its suggested queries show the platform's real results; other queries are ranked in the browser by keywords and vocabulary only.
  - On Databricks, the two search tables must be granted to the App's service principal only.
- **App gaps.** A USD toggle for tables mixing currencies, a covenant-history endpoint, and a swap-curve feed for fixed-rate spreads.

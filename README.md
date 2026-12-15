# Private Markets Performance & Reporting on Databricks

A packaged private equity **and** private credit platform: any client's raw files are mapped onto one
**canonical data model (PM-CDM)**, and from there medallion silver/gold, a governed semantic layer, a
**knowledge graph** for agents, and the **LP portal / GP workbench** apps are identical for every client.
Onboarding a client is configuration (`clients/<client>/`), not code.

Everything ships as one **Databricks Asset Bundle** with a synthetic dataset for a fictional manager,
*Halcyon Crest Capital* (all entities fictional), plus a second fictional client (*Aldermoor*) whose
differently-shaped files produce identical results. A test proves this.

**Team knowledge site** (architecture, model, dictionary, ontology, decisions, academy, research) is generated
from this repository by `tools/build_docs_site.py` → `docs/site/`.

## At a glance

| | |
|---|---|
| **Canonical model** | 30 entities in 5 domains, 313 columns, 32 code lists, 578 glossary terms |
| **Metrics** | 388 governed metrics (PE and private credit), each verified by tests that pass |
| **Tests** | 9,045 passing, plus 49 browser journeys through both apps. All run on every pull request |
| **Second client** | A second administrator's differently shaped files give identical results (91 checks) |
| **Explainability** | Every number in the apps can be traced to its formula, input rows and source files |
| **Status** | Fully verified locally and on GitHub. Not yet deployed to a Databricks workspace |

## Links

| What | Where |
|---|---|
| **Client brief.** A visual story of one quarter-end, for senior audiences and demos | [docs/showcase/](docs/showcase/). Open `docs/showcase/index.html` in a browser. A published copy is shared from Claude; ask the owner for access |
| **Team knowledge site.** Architecture, model, dictionary, metric library, academy, decisions | [docs/site/](docs/site/). Open `docs/site/index.html` in a browser |
| **Runbook.** Local Docker, GitHub checks and the Databricks rollout plan | [docs/RUNBOOK.md](docs/RUNBOOK.md) |
| **Metric catalogue.** Raw data, formula and business questions for every metric | [docs/metrics_catalog.md](docs/metrics_catalog.md) |
| **Academy.** Concepts behind every calculation, client conversations, how we verify | [docs/academy/](docs/academy/) |
| **Checks.** Test results for every pull request | [GitHub Actions](../../actions) |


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

## Repository layout

```
databricks.yml                 bundle (variables incl. client, dev/prod targets)
resources/                     pipeline, jobs, dashboard, apps + Lakebase definitions
model/                         PM-CDM (canonical/*.yaml), vocabularies, glossary, ontology.yaml
clients/<client>/              client.yaml (feeds, modules, parameters) + mappings/*.yaml
data/raw/                      bundled raw source files (+ _manifest with injected DQ defects)
src/pm_canonical/              model loader, mapping engine, contracts, UC metadata, graph hydration + agent tools
src/pm_datagen/                synthetic data generator (pm-generate-data)
src/pm_analytics/              metric engine: cash flows, PME, waterfall, credit, forecasting, ML
src/pipelines/{bronze,canonical,silver,gold,kg}/   Lakeflow Declarative Pipeline source
src/apps/pm_platform/          FastAPI backend (server/, pmapp/) + React frontend (frontend/)
notebooks/                     00 UC setup · 01 land · 10 governance & consumption · 15 semantic metadata ·
                               16 knowledge graph · 20 metric views · 30/31 ML · 40 AI · 50 DQ · 60 sharing ·
                               70 Genie · 80 Lakebase
docs/                          metrics catalog, knowledge graph design, UX spec, academy/, research/,
                               knowledge/decisions.yaml (decision & findings register), site/ (generated),
                               showcase/ (client brief; rebuild with python3 docs/showcase/src/build.py)
docker/, docker-compose.yml    local platform emulation (docker-compose.ci.yml: CI warehouse mounts)
.github/workflows/ci.yml       GitHub checks: warehouses, full test suite, browser journeys
tests/                         metrics, model contracts, canonical equivalence, knowledge graph, app API
tools/                         local pipeline runner, app data builder, client variant, docs site builder
```

## Develop and test locally (zero rework to Databricks)

**Step-by-step instructions: [docs/RUNBOOK.md](docs/RUNBOOK.md)** (Part A local Docker, Part B the Databricks rollout plan).

```bash
docker compose run --rm pipeline   # bronze → canonical → silver → gold → kg, plus forecasts / PD / DQ
docker compose run --rm tests      # full suite; app workflows run against Postgres (Lakebase stand-in)
docker compose up app              # LP portal + GP workbench on http://localhost:8000 (persona switcher)
```

The same modules, SQL and DDL run in both places; only the platform boundary is swapped by configuration:

| Databricks | Local stand-in |
|---|---|
| Lakeflow Declarative Pipelines | `tools/run_pipeline_locally.py` emulates `pyspark.pipelines` on OSS Spark 4 |
| SQL warehouse | DuckDB over the local warehouse |
| Lakebase | `postgres:16`, same psycopg connector and `ops_schema.sql` |
| Apps on-behalf-of-user identity | demo personas (`X-PM-Demo-User`) |
| UC table functions (graph tools) | same function bodies bound with literals |
| Genie, AI Functions, model serving, UC grants | not emulated: deterministic fallbacks locally, validated on Databricks |

Without Docker: `python tools/run_pipeline_locally.py [--client aldermoor]`, then
`python tools/build_local_app_data.py` and `pytest -q` (JDK 17 + `pip install -e ".[dev,ml]" pyspark==4.0.*`).

## GitHub checks

Every pull request and every push to `main` runs [`.github/workflows/ci.yml`](.github/workflows/ci.yml):

1. Build the three warehouses in parallel: the reference client, the second client and the golden test dataset.
2. Run the full test suite, and alongside it the Playwright browser journeys against the running app.

The warehouses are cached under a fingerprint of the data, mappings and pipeline code:

- **About 7–8 minutes** when those inputs are unchanged.
- **About 25–30 minutes** when they change and everything is rebuilt.
- **No checks** for changes that touch only `docs/**` or Markdown files.

Details are in [RUNBOOK A6](docs/RUNBOOK.md#a6-github-checks).

## Deploy to Databricks

Not yet validated on a workspace: follow the ordered plan with checks in [docs/RUNBOOK.md](docs/RUNBOOK.md#part-b-databricks-what-to-do-next).
Build the UI first (`npm ci && npm run build` in `src/apps/pm_platform/frontend`); the bundle ships `frontend/dist`.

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

* **New client:** add `clients/<id>/` (feeds + mappings), deploy with `--var client=<id>`. Contracts report
  mapping gaps per entity in the pipeline event log.
* **Security:** LP data is filtered by `governance.investor_row_visible` on consumption views and the graph's
  secured views; apps query on behalf of the signed-in user; `tax_id` and `contact_email` are masked.
* **Documentation in Unity Catalog:** notebook 15 writes the glossary to every column comment and tag,
  informational keys, and `semantic.*` dictionary tables, with a coverage report.

## Knowledge site

```bash
pytest -q --junitxml=/tmp/junit.xml && python tools/build_docs_site.py --junit /tmp/junit.xml
```

Edit the sources (model, docs, decisions register), never the generated HTML.

## Data quality

The raw data deliberately contains real-world defects, listed in
`data/raw/_manifest/data_quality_defects.json`:

* duplicate and null-amount cash flows
* US-format dates
* orphan fund ids
* revenue reported in the wrong units
* sign-flipped loan balances
* restated valuations and NAV restatements
* missing index days

The silver layer handles them with expectations, quarantine tables, flagged auto-corrections and
reconciliation controls. Notebook 50 summarises the results in `gold.dq_scorecard`.

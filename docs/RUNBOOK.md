# Runbook: run locally in Docker, then take it to Databricks

Two parts:
- **Part A** runs the whole platform on a laptop with Docker: pipelines, every test, and the LP and GP apps.
- **Part B** is the ordered plan for moving the same code to a Databricks workspace, including what has not been validated there yet.

The code is identical in both places; only the platform boundary changes (see the table in the README, "Develop and test locally").

---

## Part A: local Docker

### A1. Prerequisites

| Need | Detail |
|---|---|
| Docker Desktop (or Docker Engine + Compose v2) | Allocate **at least 8 GB memory** (Settings → Resources). Spark runs inside the container. |
| Disk | About 10 GB free (image, plus warehouses for three clients) |
| Free ports | `8000` (apps), `5432` (Postgres, the Lakebase stand-in) |
| Network | Only the first image build needs it (pip, npm, apt) |

Nothing else is needed on the host: no Java, Python or Node.

### A2. First run (from the repo root)

```bash
docker compose --profile batch build      # one image: React build + Python 3.12 + JDK 17 + pinned deps
docker compose run --rm pipeline          # builds three warehouses (see below)
docker compose run --rm tests             # full suite; starts Postgres automatically
docker compose up app                     # LP portal + GP workbench on http://localhost:8000
```

**`pipeline`** runs, in order:
1. The reference client (`halcyon_crest`, raw files in `data/raw`): bronze → canonical → silver → gold → knowledge graph, then the ML forecasts, PD scores and the data-quality scorecard. It writes to the `warehouse` volume, which the app uses.
2. The second client (`aldermoor`): the same data re-shaped into a different administrator's formats by `tools/make_client_variant.py`. The run proves that mapping a new client needs no code change. It writes to the `variant` volume.
3. The golden dataset (`tests/golden/raw`): small, hand-designed feeds with independently computed expected values for every metric. It writes to the `golden` volume.

**`tests`** runs everything with nothing skipped:
- the formula reference checks, gold invariants and golden-dataset expectations;
- the two-client equivalence check, the metric registry and population checks;
- the explain-this-number checks;
- the API and workflow tests against Postgres.

It writes a JUnit report to `/data/warehouse/_junit.xml` inside the `warehouse` volume.

**`app`** serves both experiences from one process. Pick a persona with the switcher in the bottom-left corner, or send the header `X-PM-Demo-User: <email>` to the API:

| Persona | Email | Sees |
|---|---|---|
| Dana Whitfield, LP CIO | `cio@northbridge-pension.example` | LP001 only |
| Sam Okoro, foundation | `investments@aster-foundation.example` | LP002 only |
| Lee Park, consultant | `advisor@meridian-consulting.example` | LP003–LP005 |
| Maria Chen, COO (ADMIN) | `maria.chen@halcyon-crest.example` | everything |
| James Okafor, IR | `james.okafor@halcyon-crest.example` | all LPs |
| Priya Raman, analyst | `priya.raman@halcyon-crest.example` | GP analytics; no investor-level rows |

Stop with `Ctrl-C`, or `docker compose down`. Data persists in named volumes between runs.

On a machine where several projects share one Postgres, add the overlay `docker-compose.shared.yml`; its header explains how.
The tests always use their own Postgres.

**Reference run** (2026-12-13; Apple silicon, 8 GB allocated to Docker; fresh volumes):

| Step | Result | Time |
|---|---|---|
| `build` | one image for pipeline, tests and app | a few minutes the first time; cached after |
| `pipeline` | 92 datasets per warehouse × 3 (reference client, aldermoor, golden), plus ML and DQ outputs | 9 min 43 s |
| `tests` | 9,114 passed, 4 expected failures (documented conventions), 0 failed, 0 skipped | 70 s |
| `up app` + Playwright | 49 / 49 browser journeys pass against the container | 2.7 min |

### A3. Everyday loops

| You changed | Run |
|---|---|
| Python in `src/pipelines`, `src/pm_analytics`, `src/pm_canonical`, `clients/`, or files in `data/raw` | `docker compose build && docker compose run --rm pipeline && docker compose run --rm tests` |
| Only tests | `docker compose build tests && docker compose run --rm tests` (no pipeline rebuild needed) |
| Only app server code (`src/apps/pm_platform/server`, `pmapp`) | `docker compose build app && docker compose up app` |
| Search vocabulary (`model/search_vocabulary.yaml`), screens or document text (`src/pm_search`) | `docker compose build && docker compose run --rm --no-deps app python /repo/tools/build_search_index.py`, then restart `app` and run `tests/test_search.py`. The default warehouse is the reference one; set `PM_LOCAL_WAREHOUSE=/data/variant/warehouse` with the `variant` volume mounted for the second client |
| One test file | `docker compose run --rm tests python -m pytest -q tests/test_explain.py` |
| Start from a clean slate | `docker compose --profile batch down -v` (deletes the warehouses and the Postgres data) |

**Front-end development with hot reload.** Run the API in Docker and Vite on the host; Vite proxies `/api` to port 8000:

```bash
docker compose up app
cd src/apps/pm_platform/frontend && npm ci && npm run dev      # http://localhost:5173
```

**Browser end-to-end tests** (53 journeys, plus screenshots written to `docs/screenshots/`), run against the Docker app:

```bash
cd src/apps/pm_platform/frontend && npx playwright install chromium && npx playwright test
```

### A4. Keeping the generated artifacts in step

Several files are generated, and tests fail if they drift. After changing a calculation, run these in order. They are slow on the host, so run them in the container:

```bash
docker compose run --rm tests bash -c "
  python tools/sync_app_engine.py &&                          # app's copy of the calculation engine (test_explain guards it)
  python -m pytest -q tests --junitxml=/data/warehouse/_junit.xml;
  python tools/build_metric_registry.py --junit /data/warehouse/_junit.xml &&   # model/metrics.yaml: 'verified' = passing tests
  python tools/build_metric_examples.py &&                    # worked examples for explain-this-number
  PYTHONPATH=src:tests python tools/academy_examples.py &&    # academy worked examples (use --check to only verify)
  python tools/build_docs_site.py --junit /data/warehouse/_junit.xml"   # knowledge site in docs/site
```

**Files are written inside the container.** The repo is copied into the image, not mounted, so copy the outputs back with `docker compose cp`. Alternatively, run the same commands on the host using the "Without Docker" setup in the README.

**Allow time for the registry step:** `build_metric_registry.py --junit` takes 25–45 minutes because of the golden suite's case count.

### A5. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Pipeline killed or `Java heap space` | Docker has too little memory: raise it to 8 GB or more. |
| `port is already allocated` | Another process holds 8000 or 5432. Stop it, or change `ports:` in `docker-compose.yml`. |
| `test_app_engine_is_a_verbatim_copy_of_pm_analytics` fails | The engine changed. Run `python tools/sync_app_engine.py`. |
| `test_every_metric_is_verified` / `test_metric_registry` fails | A new gold column, or tests that changed. Regenerate the registry from a passing JUnit run (A4). |
| Explain tests stale (`metric_examples`) | Run `python tools/build_metric_examples.py`. |
| Tests skipped with "set PM_VARIANT_WAREHOUSE" | The `pipeline` service was not run since the volumes were reset. |
| App shows old numbers | The app reads the `warehouse` volume: re-run `pipeline`, then restart `app`. |
| Search returns 503 "index is not built" | Run `tools/build_search_index.py` against the warehouse; the `pipeline` service does this after the app data. |
| Search says "semantic model unavailable" | No embedding runtime in the app (fastembed missing or the model could not load). Results still come from keywords, vocabulary and the graph. Rebuild the image: it bakes the model into `/opt/fastembed`. |
| A golden search test fails after a data change | Look at the printed top results. Fix the vocabulary or the document text, never the expectation, unless the data really changed. Leave the held-out set alone. |

---

### A6. GitHub checks

Every pull request and every push to `main` runs `.github/workflows/ci.yml` on GitHub. It is the same Docker flow as A2, arranged to finish quickly:

- **warehouse (×3, in parallel).** The reference client, the second client and the golden dataset are built at the same time. Each warehouse is cached under a fingerprint of everything it is built from: raw data, golden raw data, client mappings, the model, the pipeline packages, the three build tools and `docker/`. When none of those change, the cached warehouses are reused and the build is skipped.
- **tests** (the whole pytest suite) and **e2e** (the app plus the Playwright journeys) run side by side.
- The Docker image layers and the Playwright browser are cached between runs.
- Changes that touch only `docs/**` or Markdown files skip the checks.

`docker-compose.ci.yml` bind-mounts the warehouses into `./ci-data` so the jobs can share them. Reports are attached to each run as the `junit` and `playwright-report` artifacts. To make passing checks a requirement, turn on branch protection for `main` and require `tests` and `e2e` (GitHub, Settings, Branches).

## Part B: Databricks, what to do next

**Status: nothing has run on a Databricks workspace yet.** Everything in Part A is proven locally. These parts are written for Databricks but not validated there:
- `databricks bundle validate`, because the Databricks CLI is not installed on the build machine;
- notebooks 15, 16 and 80;
- the UC table functions and secured views, including `gp_role()` and the row filters;
- Lakebase, Genie, AI Functions, and Apps on-behalf-of-user access.

Do the steps below in order. Each step ends with a check that must pass before moving on.

### B1. Workspace prerequisites (platform admin, about 1 hour)

1. **Workspace.** A Unity Catalog workspace with serverless compute for jobs, notebooks and Lakeflow pipelines; a serverless SQL warehouse; Databricks Apps; and Lakebase (database instances) enabled.
2. **Catalog creation.** The deploying identity needs `CREATE CATALOG` on the metastore. Alternatively, an admin pre-creates `private_markets_dev` and grants `ALL PRIVILEGES`.
3. **Account groups** (names are bundle variables): `pm_admins`, `pm_analysts`, `pm_investor_relations`. Add yourself to `pm_admins`.
4. **Model serving.** Confirm the foundation model endpoint in `var.serving_model` (default `databricks-claude-sonnet-4-5`) exists in the workspace, or override it.
5. **CLI.** Install Databricks CLI ≥ 0.250 and run `databricks auth login --host https://<workspace-url>`.

*Check:* `databricks current-user me` returns you, and `databricks warehouses list` shows the warehouse.

### B2. Validate and deploy the bundle to `dev`

```bash
cd src/apps/pm_platform/frontend && npm ci && npm run build && cd -   # the app's UI ships from frontend/dist
databricks bundle validate -t dev
databricks bundle deploy   -t dev     # optional: --var warehouse_id=<id> --var client=halcyon_crest
```

*Check:*
- `validate` reports no errors. Expect to fix a few schema details on first contact; this was never run.
- The workspace shows the jobs `pm-setup-dev`, `pm-quarterly-refresh-dev`, `pm-distribution-dev` and `pm-lakebase-setup-dev`, the pipeline, and the two apps.

### B3. Set up Unity Catalog and land the raw data

```bash
databricks bundle run pm_setup -t dev
```

This creates the catalog, schemas and landing volume, and the governance functions (`investor_row_visible`, `gp_role`, masks). It then copies `data/raw` into the volume.

*Check:* `LIST '/Volumes/private_markets_dev/landing/raw'` shows the feeds, and `SELECT governance.gp_role()` runs.

### B4. Run the quarterly refresh (the whole medallion pipeline)

```bash
databricks bundle run pm_quarterly_refresh -t dev
```

It runs: pipeline → governance and consumption views → metric views → UC metadata (comments, tags, metric registry) → knowledge graph → search index (notebook 17) → ML (cash-flow forecast, PD model on MLflow) → AI enrichment (optional) → DQ monitoring → consumption view refresh.

*Check: parity with local.* This is the key acceptance test.
- Row counts per gold table must equal the local Docker build of the same `data/raw`.
- Spot values must match to the cent: fund TVPI/IRR, LP001 programme figures (NAV $18.5m, unfunded $9.9m at 2026-09-30), and a loan's YTW.
- To make it repeatable: export the local gold tables to parquet, upload them to a volume, and diff with SQL. Adding a `tools/compare_with_databricks.py` is a recommended next task.

### B5. Prove the security model before any external user (most important)

Run each check as a real user in each group, using a test LP principal mapped to one investor. These checks cover the main risks:

1. **LP isolation.** An LP principal sees only its investor rows in the `consumption.*` views and the graph's secured views. Spot-check with a query for another LP's `investor_id`: it must return 0 rows.
2. **GP-only content.** Board documents and other `Document` nodes are invisible to LPs (`gp_role()` is NULL for them).
3. **Search.** `gold.search_documents` and `gold.search_vocabulary` are granted to the apps' service principals only, never to LP users: their `investor_ids` column is an entitlement list that the app enforces, not a row filter.
   - Through the LP portal, search for another LP's name and for a borrower outside the test LP's funds: both must return nothing.
4. **PII masks.** `tax_id` and `contact_email` are masked for `pm_analysts`.
5. **Explain-this-number access (open risk FND-017).** The explain API reads silver and gold base tables. **Do not grant LP users SELECT on gold or silver.**
   - Implement the recorded decision: explain queries run as the app's service principal, after the app's entitlement check (already implemented and tested locally), with one `audit_log` row per explanation.
   - Then re-test isolation through the app.

### B6. Lakebase, then the apps

```bash
databricks bundle run pm_lakebase_setup -t dev    # applies ops_schema.sql, grants the apps' service principals, audit log is insert-only
databricks bundle run pm_lp_portal    -t dev
databricks bundle run pm_gp_workbench -t dev
```

*Check:*
- Sign in as an LP test user and as a GP admin.
- Work through the journeys covered by Playwright locally: briefing, fund drill-down, explain a number, capital-call wizard with four-eyes approval, LP acknowledgement, audit trail.
- Optionally point Playwright at the deployed URL with `PM_BASE_URL`. That needs an authenticated session; demo personas are not used on Databricks.

### B7. Distribution (optional)

```bash
databricks bundle run pm_distribution -t dev      # Delta Sharing for LP reporting + Genie space
```

After the first run, put the Genie space id into `var.genie_space_id` and redeploy, so the apps' "Ask" panel uses Genie. The apps fall back to deterministic answers until then.

### B8. Production hardening (before `-t prod`)

- **CI/CD:** on every pull request, run the Docker test suite (Part A) plus `databricks bundle validate`. On merge to `main`, deploy to a staging workspace and run B4's parity check. Deploy to `prod` only from tags.
- **Run as service principals** for jobs and pipelines, not people (`run_as` in the bundle).
- **Data onboarding:** replace the synthetic `data/raw` with the client's real feeds landing in the volume (Auto Loader picks them up). Map them with a new `clients/<id>/`, following `aldermoor` as the worked example. The contracts report mapping gaps per entity in the pipeline event log.
- **Reference data:** add a swap or treasury curve feed. Fixed-rate loan spreads currently use the 3-month rate because only that tenor exists (FND-018 residual).
- **Monitoring:** alerts on the DQ scorecard status and on job failures. Lakehouse monitoring is already defined in notebook 50.
- **Open items in `docs/knowledge/decisions.yaml`:**
  - FND-005: WRITE_OFF semantics; the raw commitment object.
  - FND-017: the explain access path.
  - The LP funds table's mixed €/$ column (add a USD view toggle).

### B9. Who does what (suggested)

| Step | Owner | Effort |
|---|---|---|
| B1 workspace | Platform admin | ~1 hour |
| B2–B4 deploy and parity | Data engineer | 1–2 days, including first-contact fixes |
| B5 security proof | Data engineer + security reviewer | 1 day |
| B6 apps and Lakebase | App engineer | 1 day |
| B7–B8 distribution and hardening | Team | 1–2 weeks |

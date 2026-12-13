# Module 09 — The Data Ecosystem and Operating Model

> **Private Markets Academy** · Level: intermediate (essential for data engineers) · Reading time: ~45 min
> Prerequisites: Modules 02–07. Next: [Module 10 — Glossary](10_glossary_quick_reference.md)

## Learning objectives

1. Map the private markets data ecosystem: fund administrators, portfolio monitoring, loan servicing/agents, market data, documents.
2. Recognise the recurring data-quality issues — restatements, units, sign conventions, late data, identifiers, currency — and how each is handled in our pipeline.
3. Explain why a canonical data model is the contract boundary of a multi-client product.
4. Know the relevant standards (ILPA templates, FIBO, LEI, ISO 4217) and where they fit.
5. Trace a number from a raw file through bronze → canonical → silver → gold → semantic/consumption → knowledge graph and agents.

---

## 1. Where the data comes from

```mermaid
flowchart LR
  subgraph Sources
    FA[Fund administrator<br/>general ledger, investor register]
    PM[Portfolio monitoring<br/>company KPIs, valuations, board packs]
    LS[Loan servicing / agent banks<br/>positions, payments, rate resets]
    CC[Borrower compliance certificates<br/>PDF/Excel]
    MD[Market data vendors<br/>indices, SOFR/EURIBOR, FX, peers]
    DOC[Documents<br/>LPAs, side letters, credit agreements, notices]
  end
  Sources --> L[Landing volume<br/>data/raw/system/feed]
  L --> B[(Bronze<br/>strings + lineage)]
  B --> C[(Canonical PM-CDM<br/>contract)]
  C --> S[(Conformed silver<br/>dims & facts, quarantine)]
  S --> G[(Gold<br/>metrics as-of every quarter)]
  G --> CV[Consumption views<br/>row filters, masks]
  CV --> SEM[Semantic metric views]
  CV --> APPS[Dashboards · Genie · App · Delta Sharing]
  C -.graph annotations.-> KG[Knowledge graph<br/>Fund, Investor, Company, Borrower, Sector...]
  KG --> AG[Agents / AI]
  SEM --> AG
```

| Source | Typical delivery | Frequency / lag | Our feeds (`data/raw/<system>/<feed>`) |
|---|---|---|---|
| Fund administrator (third-party or in-house) | CSV/Excel extracts, APIs, PDF statements | Cash flows: event-driven; NAV: quarterly, 45–90 days | `fund_admin/funds`, `investors`, `commitments`, `fund_cash_flows`, `investor_cash_flows`, `fund_nav_reports`, `capital_account_statements` (nested JSON), `carried_interest` |
| Portfolio monitoring | Templates filled by portfolio companies; valuation files | Quarterly; restatements common | `portfolio_monitoring/companies`, `investments`, `investment_transactions`, `valuations`, `company_financials`, `board_commentary` |
| Loan servicing / administrative agent | Position and transaction files, agent notices | Daily–monthly; quarter-end marks | `loan_servicing/borrowers`, `loan_facilities`, `loan_positions`, `loan_transactions`, `borrower_financials`, `covenant_tests` |
| Market data | Vendor files / APIs | Daily/monthly | `market_data/index_levels`, `index_metadata`, `reference_rates`, `fx_rates`, `peer_benchmarks` |
| Reference | Taxonomies | Rarely | `reference/sectors`, `countries` |

In total the bundled dataset has **27 feeds from 5 systems** (see `docs/metrics_catalog.md` §0.1).

> **Stakeholder lens (Operations):** the fund administrator's books are the **system of record** for LP-facing numbers. If our gold NAV differs from the administrator's, we are wrong until proven otherwise — build reconciliations, not overrides.

## 2. Common data-quality issues (and how we handle them)

| Issue | Example | Detection / handling in our pipeline |
|---|---|---|
| **Restatements & versions** | NAV estimate → final → restated; valuation v1 → v2 | `fund_nav_report.report_status` with precedence RESTATED > FINAL > ESTIMATE via AUTO CDC (`status_rank`, `reported_at`) into `silver.fact_fund_nav`; full history in `silver.fund_nav_report_history`; `valuation.version` (highest wins) with `was_restated`; analytics in `gold.nav_restatement_analysis` (Q26) |
| **Units** | Revenue in $ thousands one quarter, $ millions the next | `silver.fact_company_financials` auto-corrects values ≥ 100× a neighbouring quarter (÷ 1,000) and flags `dq_units_error_corrected` |
| **Sign conventions** | Loan balance reported negative; distributions signed vs unsigned | Canonical rule `amount > 0` with `direction`; `silver.fact_loan_position` takes `abs(principal_reported)` and flags `dq_sign_corrected` |
| **Duplicates** | Same cash flow delivered twice, or re-sent with a correction | De-duplication on `transaction_id`, latest `_ingested_at` wins |
| **Null / missing** | Null amounts, missing index days | Expectations `amount_present` (drop → `silver.fact_fund_cash_flow_quarantine`); index gap-fill (`is_filled`) |
| **Date formats** | `MM/dd/yyyy` vs ISO | `pm_analytics.lakeflow_config.parse_date` accepts both and never fails a load |
| **Identifiers** | Orphan `fund_id`, different IDs for the same borrower across systems | `known_fund` expectation; entity resolution needed for cross-source borrowers (LEI where available) |
| **Late data** | Q3 NAV arrives after Q3 dashboards are published | As-of time series recomputed each quarter; publish with `report_status`; never silently overwrite published figures |
| **Allocation breaks** | Σ LP notices ≠ fund-level call | `silver.dq_investor_allocation_reconciliation` (`is_break` if difference > 1.00) |
| **Roll-forward breaks** | Capital account doesn't roll | `balance_rolls_forward` expectation on `silver.fact_capital_account`; NAV bridge `other` residual |
| **Currency** | Mixed local currencies | `currency_basis` LOCAL vs USD; flows at monthly average, balances at month-end spot |

The injected defects are documented in `data/raw/_manifest/data_quality_defects.json`; results roll up into `gold.dq_expectation_results` and `gold.dq_scorecard` (`notebooks/50_data_quality_monitoring.py`).

> **Pitfall — "fixing" in gold:** corrections belong in silver (with a flag and the original preserved in `_source_record` / quarantine), never in a gold query. Otherwise two dashboards disagree and nobody can explain why.

## 3. Why a canonical data model

Every client (GP or LP) delivers data differently: column names, codes ("CC" vs "CAPITAL_CALL"), date formats, sign conventions, nested JSON. Without a contract, each metric would need client-specific logic.

Our **Private Markets Canonical Data Model (PM-CDM)** is the **contract boundary**:

* Below it (landing, bronze) everything is client-specific.
* From it upward (conformed silver, gold, semantic, consumption, knowledge graph, apps) everything is the standard product, identical for every client (`src/pipelines/canonical/map_to_canonical.py`).

| Element | Where | Purpose |
|---|---|---|
| Entities, columns, types, keys, grain | `model/canonical/*.yaml` (5 domains: fund administration, portfolio monitoring, loan servicing, market & reference, fund finance) | One definition of each business object |
| Controlled vocabularies | `model/vocabularies.yaml` (`closed: true` → non-conforming rows fail the contract; `closed: false` → allowed but flagged) | Shared codes (e.g. `loan_status`, `covenant_type`) |
| Client mappings | `clients/<client>/mappings/*.yaml` (`value_map` for codes) | Declarative adapter bronze → canonical |
| Contracts | `pm_canonical.contracts.expectations_for` | Data-quality expectations generated from the model (PKs, required, vocabularies, rules) |
| Lineage | `_source_feed`, `_source_file`, `_ingested_at`, `_source_record`, `_mapping_version` on every canonical row | Audit from metric back to raw row |
| Optional entities | e.g. `facility_amendment`, `fund_financing_facility` (`status: optional`) | Published as typed empty tables if a client doesn't deliver them, so downstream code never special-cases |

> **In our platform:** the canonical schema is `<catalog>.canonical.<entity>` (`lakeflow_config` `c()`), silver `<catalog>.silver.*` (`s()`), gold `<catalog>.gold.*` (`g()`).

> **Stakeholder lens (Product/BA):** a client request like "we call it 'drawdown type 7'" is a **mapping** change; "we need infrastructure funds" is a **model** change (closed `strategy` vocabulary) with versioning and downstream impact.

## 4. Standards worth knowing

| Standard | What it is | How we use / could use it |
|---|---|---|
| **ILPA Reporting Template v2.0, Performance Template, Capital Call & Distribution Template v2.0** | Industry templates for fees/expenses/carry, performance (gross/net, with/without facilities; Granular vs Gross Up methods), and notices; adoption from Q1 2026 [3, 4] | Target output formats; drive which fields we require (e.g. call purpose split) |
| **ILPA Principles 3.0** | Governance and transparency expectations [1] | Context for LP data requests |
| **GIPS 2020** | Performance presentation standards incl. money-weighted returns for private funds, sub-line disclosure [7] | Calculation conventions |
| **FIBO** (Financial Industry Business Ontology, EDM Council) | Open (MIT-licensed) OWL ontology, also an OMG standard, with domains for foundations, loans, securities, etc. [13] | Align knowledge-graph node/edge semantics (e.g. loan contracts, legal entities) to reuse a shared vocabulary |
| **LEI** (ISO 17442, GLEIF) | 20-character global legal entity identifier [14] | Entity resolution of borrowers, sponsors, funds, LPs across sources (add an `lei` attribute) |
| **ISO 4217** | Currency codes | `currency` vocabulary |
| **SOFR / €STR / EURIBOR administrators** | Official base-rate sources [16, 17] | `reference_rate` data lineage |
| **Delta Sharing** | Open data-sharing protocol [15] | LP data delivery (Module 08) |
| **IPEV Guidelines / ASC 820 / IFRS 13** | Valuation and fair value [8, 10, 11] | `valuation_method` vocabulary, NAV semantics |

## 5. From raw row to answer — a trace

**Question:** "What is Fund X's net IRR as of 30 June 2026, and did it beat its benchmark?"

1. **Raw:** `data/raw/fund_admin/fund_cash_flows/*_2026Q2.csv` rows (`transaction_id, fund_id, transaction_date, direction, transaction_type, amount, currency`); NAV in `fund_nav_reports`.
2. **Bronze:** `bronze.<feed>` via Auto Loader — all strings, `_rescued_data`, lineage columns.
3. **Canonical:** `canonical.fund_transaction`, `canonical.fund_nav_report` — mapped names/codes, contract expectations recorded as warnings.
4. **Silver:** `silver.fact_fund_cash_flow` (deduplicated, typed, signed `contribution`/`distribution`, USD, quarantine twin) and `silver.fact_fund_nav` (latest version).
5. **Gold:** `gold.fund_performance_quarterly` — `performance_summary` computes `irr`, `tvpi`, `ks_pme`, `direct_alpha` for every `as_of_date`, `currency_basis`, `benchmark_code`.
6. **Consumption / semantic:** `consumption.fund_performance` (certified view), `semantic.fund_performance_metrics` (metric view with `MEASURE()`).
7. **Experience:** dashboard, Genie space (`src/genie/instructions.md`), the app, Delta Sharing, or an AI agent using the knowledge graph to find related entities (the fund's borrowers, sectors, LPs).

```sql
-- step 6, as in Q01
SELECT fund_name, as_of_date, irr, tvpi, ks_pme, direct_alpha
FROM ${catalog}.consumption.fund_performance
WHERE currency_basis = 'LOCAL' AND benchmark_code = primary_benchmark
  AND as_of_date = DATE'2026-06-30';
```

## 6. Operating model: who owns what

| Role | Owns | Typical cadence |
|---|---|---|
| Data engineering | Ingestion, canonical mappings, pipeline SLAs, expectations | Continuous; quarter-end surge |
| Data stewards (per domain) | Quarantine triage, reference data, vocabularies | Weekly + quarter close |
| Fund accounting / administrator liaison | NAV, capital accounts, reconciliations | Quarterly close (T+45–90) |
| Credit operations / portfolio monitoring | Borrower financials, covenant tests, ratings inputs | Quarterly per compliance certificate |
| Valuation team | Marks, methods, versions | Quarterly |
| Analytics / product | Metric definitions (`docs/metrics_catalog.md`), semantic layer, dashboards | Per release |
| IR | LP outputs, ILPA templates, sharing recipients | Quarterly |
| Risk & compliance | Access policies, PII, regulatory reporting (e.g. Form PF — compliance date for the 2024 amendments extended to 1 July 2027 as of September 2026 [21]) | Ongoing |

A typical **quarter-close calendar**: T+5 estimates and cash flows; T+30–45 portfolio company financials and loan marks; T+45–60 final NAVs and capital accounts; T+60–90 audited year-end. Our as-of time series and `report_status` handling are designed around this staggered arrival.

> **Pitfall — "as-of" vs "as-at" vs "reported-at":** distinguish the economic date (`as_of_date`, `period_end_date`), the date the source produced it (`reported_at`, `reported_date`), and the date we loaded it (`_ingested_at`). Point-in-time questions ("what did we know on 15 August?") need all three.

---

## Key takeaways

* Data arrives from administrators, monitoring, servicers, market vendors and documents — late, versioned and inconsistent.
* Most quality issues are predictable (restatements, units, signs, duplicates, identifiers, FX) and are handled in silver with flags and quarantine, never in gold.
* The canonical model is the product's contract boundary: client-specific below, standard above.
* Standards (ILPA templates, GIPS, FIBO, LEI, ISO 4217, Delta Sharing) give shared semantics and output formats.
* Every gold number can be traced back to a raw row through lineage columns.

## Self-check questions

1. A client sends NAVs where some quarters have only an ESTIMATE. What will `silver.fact_fund_nav` contain, and how would you report the status?
2. Where should a units error in company revenue be fixed, and how do we preserve auditability?
3. Why are unknown `sub_strategy` values allowed but unknown `strategy` values rejected?
4. Two systems spell the same borrower differently. What would you add to the model?
5. Name three timestamps you need for point-in-time reporting.

<details><summary>Answers</summary>

1. The ESTIMATE row (until a FINAL/RESTATED arrives); show `report_status` in outputs and use `gold.nav_restatement_analysis` once finals arrive.
2. In silver (`fact_company_financials`), with `dq_units_error_corrected` and the original raw row retained via lineage.
3. `sub_strategy` is `closed: false` (extensible, flagged for review); `strategy` is `closed: true` because many downstream metrics depend on it.
4. A stable cross-system identifier (e.g. LEI) or an entity-resolution mapping table, mapped in the canonical layer.
5. Economic date (`as_of_date`/`period_end_date`), source report date (`reported_at`), load time (`_ingested_at`).
</details>

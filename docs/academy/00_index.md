# Private Markets Academy

> A curriculum on private markets with a focus on private credit, written for the data, engineering and analytics team building our private markets performance and reporting platform on Databricks. Research current to **13 December 2026**. Every module links concepts to the entities, tables and columns that hold them in this repository.

## Who this is for and what you will be able to do

You are technical but new to the asset class. After the core path you should be able to:

* **Model the data correctly**: commitments vs paid-in, LP-perspective signs, NAV versions, loan positions vs transactions, point-in-time terms.
* **Validate metrics**: re-compute IRR, TVPI, PME, waterfalls, yields, EL by hand and know which engine function produces each number.
* **Talk credibly with stakeholders**: investment teams (deals, value creation, loan terms), finance/fund accounting (NAV, capital accounts, fees, carry), investor relations (ILPA templates, LP reporting, Delta Sharing), and risk (ratings, covenants, defaults, concentration, stress).

## Modules

| # | Module | Core question | Est. time |
|---|---|---|---|
| 01 | [Private markets landscape](01_private_markets_landscape.md) | What are the asset classes, how big are they, who does what, how are funds structured? | 45 min |
| 02 | [Fund mechanics](02_fund_mechanics.md) | How does money move between LPs, funds and GPs? Fees, carry, waterfalls, NAV, capital accounts, ILPA templates | 45 min |
| 03 | [Performance measurement](03_performance_measurement.md) | IRR, multiples, gross vs net, J-curve, PME family, quartiles, TWR vs MWR, value creation | 60 min |
| 04 | [Private credit fundamentals](04_private_credit_fundamentals.md) | What private credit is, strategies, why it grew, size, vehicles, borrowers | 50 min |
| 05 | [Loan economics and terms](05_loan_economics_and_terms.md) | Coupons, floors, OID, PIK, call protection, covenants, amendments; YTM, YTW, duration, WAL | 55 min |
| 06 | [Credit risk and monitoring](06_credit_risk_and_monitoring.md) | Ratings, non-accrual, PD/LGD/EAD, vintage curves, migration, concentration, stress, the current cycle | 60 min |
| 07 | [Valuation and accounting](07_valuation_and_accounting.md) | Fair value, Level 3, IPEV, valuation methods incl. loan yield analysis, governance, NAV versions | 45 min |
| 08 | [The LP perspective](08_lp_perspective.md) | Portfolio construction, pacing (Takahashi-Alexander), liquidity, look-through, secondaries, Delta Sharing | 45 min |
| 09 | [Data and operating model](09_data_and_operating_model.md) | Data sources, data-quality issues, canonical model, standards, bronze → gold → semantic → graph | 45 min |
| 10 | [Glossary and quick reference](10_glossary_quick_reference.md) | 170+ terms, each mapped to platform columns where applicable; formula card | reference |
| 11 | [Exercises](11_exercises.md) | Hand calculations and SQL on our gold/consumption tables, with answer keys | 3–4 h |
| 12 | [Calculation handbook](12_calculation_handbook.md) | Every metric family in the registry: question, formula, code-generated worked example, conventions and decisions, gold columns, client explanation | reference (~2.5 h) |
| 13 | [Client conversations](13_client_conversations.md) | The 25 questions GPs, LPs and credit PMs ask about performance numbers, with precise answers and the platform proof; buzzwords and red flags | 60 min |
| 14 | [How we verify](14_how_we_verify.md) | Metric registry, three verification layers, population tests, explain-this-number, bugs found as teaching cases, definitions under review | 45 min |
| — | [References](references.md) | Bibliography with URLs and access dates | — |

Each module opens with **learning objectives** and ends with **key takeaways** and **self-check questions** (answers in a collapsible block). Throughout, three callouts recur:

* **In our platform:** where the concept lives — canonical entity (`model/canonical/*.yaml`), vocabulary (`model/vocabularies.yaml`), silver/gold table and column, and the `pm_analytics` function.
* **Pitfall:** common mistakes in data or interpretation.
* **Stakeholder lens:** how investment, finance, IR or risk colleagues think about the topic.

## Learning paths

```mermaid
flowchart LR
    subgraph Core[Core - everyone]
      M01[01 Landscape] --> M02[02 Fund mechanics] --> M03[03 Performance]
      M03 --> M04[04 Private credit] --> M05[05 Loan terms]
    end
    M05 --> DE{Path}
    DE -->|Data engineer| D1[09 Data & operating model] --> D2[07 Valuation: NAV versions] --> D3[06 Credit risk: sections 2-5] --> D4[11 Exercises B, C2, B5, D7]
    DE -->|Analyst| A1[06 Credit risk] --> A2[07 Valuation] --> A3[08 LP perspective] --> A4[11 Exercises all]
    DE -->|Product / BA| P1[08 LP perspective] --> P2[09 Data & operating model] --> P3[06 Credit risk: sections 1, 10] --> P4[11 Exercises A, E]
```

| Path | Sequence | Focus | Suggested time |
|---|---|---|---|
| **Data engineer** | 01 → 02 → 03 → 04 → 05 → **09** → 07 → 06 → 11 | Grain, keys, versions (estimate/final/restated, SCD2 terms), signs, units, FX, lineage, controls; reproducing metrics from silver | ~2 days |
| **Analyst** | 01 → 02 → 03 → 04 → 05 → **06** → **07** → 08 → 11 → 09 | Metric definitions and interpretation, PME and benchmarking, credit risk analytics, stakeholder narratives | ~2.5 days |
| **Product / BA** | 01 → 02 → 04 → **08** → 09 → 03 (sections 1–7) → 06 (sections 1, 10) → 11 (A, E) | Users and use cases, ILPA templates and LP reporting, scoping (closed-end vs evergreen, optional entities), stakeholder language | ~1.5 days |

Everyone should keep [Module 10](10_glossary_quick_reference.md) open while working. Anyone who presents numbers to clients should also work through Modules **12 → 13 → 14** (calculation handbook, client conversations, how we verify) after the core path.

## How to use the academy with the platform

1. **Read the module, then open the code.** Each "In our platform" callout names the file: e.g. waterfalls → `src/pm_analytics/waterfall.py`; IRR → `cashflows.py`; PME → `pme.py`; yields and EL → `credit.py`; pacing → `forecasting.py`; value creation → `value_creation.py`. The metric-by-metric lineage is in [`docs/metrics_catalog.md`](../metrics_catalog.md).
2. **Re-run the worked examples.** The result tables in Modules 12 and 14 are generated by `tools/academy_examples.py` (`PYTHONPATH=src:tests python tools/academy_examples.py --check` fails if any is stale). Elsewhere, all numeric examples were verified with the platform's own functions (or plain arithmetic). In a Python environment with the project installed (`pip install -e ".[dev]"`), for example:
   ```python
   from pm_analytics.fund_metrics import performance_summary
   s = performance_summary(["2019-12-31","2020-12-31","2021-12-31","2022-12-31","2023-12-31"],
                           [40,30,20,0,0], [0,0,0,25,40], nav=60, as_of="2024-12-31", commitment=100,
                           index_at_flow=[100,115,140,125,150], index_at_asof=175)
   round(s["irr"], 4), round(s["ks_pme"], 3)   # (0.0983, 1.007) — Module 03
   ```
3. **Query the data.** Build the lakehouse locally (`python tools/run_pipeline_locally.py`) or use the dev workspace, then run `src/sql/analyst_questions.sql` (Q01–Q26) and the [exercises](11_exercises.md). Use `consumption.*` views (governed, row-secured) rather than gold tables directly where possible.
4. **Mind the grain.** `gold.fund_performance_quarterly` is fund × `as_of_date` × `currency_basis` × `benchmark_code`; most loan tables are loan × `as_of_date`. Many "wrong numbers" are grain errors.
5. **Keep market facts out of code.** Market statistics in Modules 01, 04 and 06 are dated and sourced; they change quarterly. Refresh them from the [references](references.md) before quoting externally.

## Platform map (one page)

| Domain | Canonical entities | Key silver tables | Key gold tables (consumption view) |
|---|---|---|---|
| Fund administration | `fund`, `investor`, `commitment`, `fund_transaction`, `investor_transaction`, `fund_nav_report`, `capital_account_statement`, `carried_interest_payment` | `dim_fund` (SCD2), `dim_investor` (SCD2), `fact_commitment`, `fact_fund_cash_flow`, `fact_investor_cash_flow`, `fact_fund_nav`, `fund_nav_report_history`, `fact_capital_account` | `fund_performance_quarterly` (`fund_performance`), `fund_gross_to_net`, `fund_peer_ranking`, `fund_nav_bridge_quarterly` (`fund_nav_bridge`), `fund_cash_flow_jcurve` (`fund_jcurve`), `firm_aum_quarterly` (`firm_aum`), `nav_restatement_analysis` (`nav_restatements`) |
| Portfolio monitoring (PE) | `portfolio_company`, `investment`, `investment_transaction`, `company_financials`, `valuation`, `board_document` | `dim_company`, `fact_investment`, `fact_investment_transaction`, `fact_company_financials`, `fact_valuation` | `investment_performance_current` (`deal_performance`), `portfolio_company_kpis_quarterly`, `fund_portfolio_risk`, `fund_exposure_quarterly` |
| Loan servicing (credit) | `borrower`, `loan_facility`, `loan_position`, `loan_transaction`, `borrower_financials`, `covenant_test`, `facility_amendment` (optional) | `dim_borrower`, `dim_loan_facility`, `fact_loan_position`, `fact_loan_transaction`, `fact_borrower_financials`, `fact_covenant_test` | `loan_metrics_quarterly` (`loan_metrics`), `credit_portfolio_quarterly` (`credit_portfolio`), `covenant_monitoring`, `credit_default_events`, `credit_vintage_loss_curve`, `credit_rating_migration`, `credit_return_attribution_quarterly`, `loan_performance_quarterly` |
| Investors (LP) | (above) | `fact_capital_account`, `fact_investor_cash_flow` | `lp_fund_performance_quarterly`, `lp_portfolio_performance_quarterly`, `lp_liquidity_quarterly`, `lp_look_through_exposure`, `lp_cash_flow_forecast`; shared views `consumption.shared_lp_*` |
| Fund finance | `fund_financing_facility`, `fund_financing_balance` (optional) | passed through in `canonical.*` | — |
| Market & reference | `market_index`, `index_level`, `reference_rate`, `fx_rate`, `peer_benchmark`, `sector`, `country` | `market_index_level_daily`, `market_reference_rate_monthly`, `market_fx_rate_monthly`, `market_peer_benchmark`, `ref_sector`, `ref_country` | used by PME, pricing, FX, peers |

Semantic metric views: `semantic.fund_performance_metrics`, `semantic.credit_portfolio_metrics`, `semantic.deal_performance_metrics`.

## Disclaimer

Educational material for internal use. Company and fund names in worked examples (e.g. *Example Fund I*, *Alder Ridge Software*, *Harbor Lane Logistics*, *Bluefin Clinical Services*) and the *Halcyon Crest Capital* synthetic dataset are fictional. Market figures are quoted from published sources as of their stated dates and are not forecasts or investment advice.

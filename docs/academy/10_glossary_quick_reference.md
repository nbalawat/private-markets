# Module 10 — Glossary and Quick Reference

> **Private Markets Academy** · Reference. One line per term; `code` = where it lives in our platform (table.column, entity or vocabulary value). Module numbers in brackets point to the full explanation.

## Learning objectives

1. Look up any private markets or private credit term in seconds.
2. Jump from a business term to the exact canonical entity, gold table or column that represents it.
3. Use consistent terminology in dashboards, documentation and stakeholder conversations.

---

## A

| Term | Definition | In our platform |
|---|---|---|
| Accrued carried interest | Carry the GP would earn if the fund liquidated at NAV today; a liability in NAV [02] | `fund_nav_report.accrued_carried_interest` |
| Accrued interest | Interest earned but not yet paid on a loan [05] | `loan_position.accrued_interest` |
| Add-backs | Adjustments that raise "adjusted EBITDA" (synergies, one-offs) [05] | — |
| AIFMD II | EU Directive 2024/927 amending the AIFM Directive, incl. loan-origination rules [04] | — |
| All-in yield | Coupon + (OID + upfront fee) amortised over 3 years [05] | `gold.loan_metrics_quarterly.all_in_yield_at_par` |
| Amend-and-extend (A&E) | Amendment pushing out maturity, often with repricing [05] | `amendment_type = MATURITY_EXTENSION` |
| American waterfall | Deal-by-deal carry, with clawback [02] | `waterfall_type = AMERICAN` |
| Amortisation | Scheduled principal repayment [05] | `loan_facility.amortization_pct_annual`; `SCHEDULED_AMORTIZATION` |
| Amortised cost | Cost adjusted for OID/fee accretion and repayments [07] | `loan_position.amortized_cost` |
| Asset-based finance (ABF) | Lending secured on asset pools rather than enterprise cash flow [04] | (extend `sub_strategy`) |
| Asset coverage (BDC) | Assets / senior securities; US BDC minimum 150% if elected [04] | — |
| AUM | Assets under management; ours = NAV + unfunded [01] | `gold.firm_aum_quarterly.aum_usd` |

## B

| Term | Definition | In our platform |
|---|---|---|
| Base rate | Floating reference rate (Term SOFR, EURIBOR, SONIA) [05] | `loan_metrics_quarterly.base_rate`; `reference_rate` vocabulary |
| Batting average | Share of deals with value ≥ cost [03] | `gold.fund_portfolio_risk.batting_average` |
| BDC | Business development company — US 1940 Act vehicle lending to private firms [04] | — |
| Benchmark (PME) | Public index for PME comparisons [03] | `dim_fund.primary_benchmark`; `index_code` |
| Borrower | Company borrowing from a credit fund [04] | `borrower` → `silver.dim_borrower` |
| Borrowing base | Collateral value × advance rate that caps a facility [04] | `fund_financing_balance.borrowing_base` |
| Break-even (J-curve) | First date cumulative net cash flow ≥ 0 [03] | `breakeven_date`, `years_to_breakeven` |
| Broadly syndicated loan (BSL) | Large, rated, traded leveraged loan [04] | — |
| Buyout | Control equity investment with acquisition debt [01] | `sub_strategy = BUYOUT` |

## C

| Term | Definition | In our platform |
|---|---|---|
| Call protection | Prepayment premium schedule, e.g. 102/101 [05] | `loan_facility.call_protection`; `PREPAYMENT_PREMIUM` |
| Capital account | LP's balance roll-forward in a fund [02] | `capital_account_statement` → `silver.fact_capital_account` |
| Capital call (drawdown) | Notice requiring LPs to contribute [02] | `fund_transaction.direction = CALL` |
| Capital duration | Average time capital is outstanding [03] | `capital_duration_years` |
| Carried interest (carry) | GP's profit share [02] | `carried_interest_rate`; `silver.fact_carried_interest_payment` |
| Catch-up | Waterfall tier giving GP a high share until it reaches its carry % [02] | `dim_fund.catch_up_rate` |
| CDLI | Cliffwater Direct Lending Index [04] | — |
| CLO | Collateralised loan obligation [04] | — |
| Clawback | GP repayment of excess carry at fund end [02] | — |
| Co-investment | LP invests directly alongside a fund [01] | — |
| Commitment | LP's legal obligation to fund up to an amount [02] | `commitment.commitment_amount` |
| Commitment fee | Fee on undrawn commitments [05] | `COMMITMENT_FEE` |
| Commitment pacing | Planning annual commitments to hit target NAV [08] | `gold.lp_cash_flow_forecast` |
| Continuation vehicle (CV) | GP-led secondary vehicle holding assets from an older fund [01] | — |
| Covenant | Borrower promise; maintenance or incurrence [05] | `covenant_test` → `silver.fact_covenant_test` |
| Covenant headroom | Distance to threshold as % of threshold [05] | `headroom_pct`, `min_covenant_headroom` |
| Cov-lite | No maintenance covenants [05] | `loan_facility.covenant_lite`; `pct_covenant_lite` |
| Credit spread adjustment (CSA) | Spread added when LIBOR loans moved to SOFR (3M: 26.161 bps) [05] | — |
| Cumulative default rate | Defaults since origination / originated commitment [06] | `credit_vintage_loss_curve.cumulative_default_rate` |
| Current yield | Coupon / price [05] | `current_yield` |

## D

| Term | Definition | In our platform |
|---|---|---|
| Days past due | Days a payment is overdue [06] | `loan_position.days_past_due` |
| DDTL | Delayed-draw term loan [05] | `facility_type = DELAYED_DRAW_TERM_LOAN` |
| Default | Credit event (definition-dependent) [06] | Ours: first quarter in `NON_ACCRUAL` (`defaulted_this_quarter`) |
| Default rate (LTM) | Defaulted par over 4 quarters / average par [06] | `credit_portfolio_quarterly.default_rate_ltm` |
| Delta Sharing | Open protocol for live data sharing [08] | `consumption.shared_lp_*` |
| Denominator effect | Private allocation share rises when public assets fall [08] | — |
| Direct Alpha | Annualised excess return vs index from index-compounded flows [03] | `direct_alpha`, `direct_alpha_continuous` |
| Direct lending | Senior loans originated directly to companies [04] | `sub_strategy = DIRECT_LENDING` |
| Distressed exchange | Debt exchange at a loss to avoid default; counted as default by agencies [06] | — |
| Distribution | Cash (or in-kind) paid to LPs [02] | `direction = DISTRIBUTION` |
| DPI | Distributions / paid-in [03] | `dpi` |
| Dry powder | Uncalled committed capital [01] | `unfunded`; `dry_powder_usd` |
| Duration (Macaulay / modified) | PV-weighted time; price sensitivity to yield [05] | `macaulay_duration`, `modified_duration` |

## E

| Term | Definition | In our platform |
|---|---|---|
| EAD | Exposure at default [06] | `ead = principal + 50% undrawn` |
| Early warning | Headroom < 10% and not breached [06] | `covenant_monitoring.early_warning` |
| EBITDA | Earnings before interest, taxes, depreciation, amortisation [05] | `borrower_financials.ebitda_ltm` |
| ELTIF | European Long-Term Investment Fund (ELTIF 2.0 from Jan 2024) [01] | — |
| Equalisation | Payment by later-close LPs to match earlier LPs [02] | — |
| European waterfall | Whole-of-fund carry after all capital + pref returned [02] | `waterfall_type = EUROPEAN`; `waterfall.european_waterfall` |
| Evergreen fund | Open-ended fund with periodic subscriptions/redemptions [01] | — |
| Expected loss | PD × LGD × EAD [06] | `expected_loss_1y`, `expected_loss_rate` |
| Exposure | NAV + unfunded commitment [03] | `exposure` |

## F

| Term | Definition | In our platform |
|---|---|---|
| Fair value | Exit price between market participants (ASC 820/IFRS 13) [07] | `valuation.fair_value`; `loan_position.fair_value` |
| FCCR | Fixed-charge coverage ratio [05] | `fixed_charge_coverage` (simplified: (EBITDA−capex)/interest) |
| Fee basis | Base for management fee [02] | `fee_basis_investment_period` (`COMMITMENT`/`INVESTED_CAPITAL`) |
| Fee offset | Portfolio-company fees credited against management fees [02] | — |
| FIBO | Financial Industry Business Ontology [09] | — |
| First lien | Senior secured with first-priority security [04] | `seniority = FIRST_LIEN` |
| Floor | Minimum base rate on a floating loan [05] | `floor_bps`, `floor_in_the_money` |
| Form PF | SEC confidential private fund reporting form [09] | — |
| Fund administrator | Third party keeping fund books [01] | `fund_admin/*` feeds |
| Fund expenses | Partnership costs charged to LPs [02] | `transaction_type = FUND_EXPENSES` |
| Fund finance | Fund-level borrowing (sub lines, NAV loans) [02] | `fund_financing_facility` |

## G–H

| Term | Definition | In our platform |
|---|---|---|
| GP (general partner) | Fund manager [01] | `dim_fund.general_partner` |
| GP commitment | GP's own investment in the fund [02] | `commitment.is_gp_commitment` |
| GP-led secondary | Secondary initiated by the GP (e.g. CV) [01] | — |
| Gross IRR / MOIC | Returns on deal-level flows before fees and carry [03] | `gross_irr`, `gross_moic` |
| Gross-to-net spread | Gross − net return [03] | `irr_gross_net_spread` |
| Growth equity | Investments in fast-growing firms [01] | `sub_strategy = GROWTH` |
| HHI | Herfindahl index Σ w² [06] | `obligor_hhi`, `sector_hhi`, `nav_hhi` |
| Hurdle | See preferred return [02] | `preferred_return_rate` |

## I

| Term | Definition | In our platform |
|---|---|---|
| ICR | Interest coverage ratio EBITDA / interest [05] | `interest_coverage`, `wa_interest_coverage` |
| ILPA | Institutional Limited Partners Association [02] | — |
| ILPA Performance Template | 2025 standard for gross/net performance with/without facilities [02] | — |
| Incurrence covenant | Tested only on specified actions [05] | — |
| Interval fund | US registered fund with periodic repurchases [04] | — |
| Internal risk rating | Manager's credit grade (1–5 in our data) [06] | `internal_risk_rating`, `internal_rating_at_close` |
| Investment period | Window for new investments [02] | `investment_period_end_date` |
| IPEV Guidelines | Private capital valuation guidelines (2025 edition) [07] | `valuation_method` vocabulary |
| IRR | Discount rate setting NPV of flows (+NAV) to zero [03] | `irr`, `realized_irr` |

## J–L

| Term | Definition | In our platform |
|---|---|---|
| J-curve | Early negative then rising returns/cash flows [03] | `gold.fund_cash_flow_jcurve`; `trough_net_cash_flow` |
| KS-PME | Kaplan–Schoar public market equivalent ratio [03] | `ks_pme` |
| Level 3 | Fair value with unobservable inputs [07] | — |
| LEI | ISO 17442 legal entity identifier [09] | (candidate attribute) |
| Leverage (net) | Net debt / EBITDA [05] | `net_leverage`, `wa_net_leverage` |
| LGD | Loss given default [06] | `lgd`; `credit.SENIORITY_LGD` |
| LIBOR | Former benchmark rate; USD panel ended 30 June 2023 [05] | — |
| Liability management exercise (LME) | Out-of-court restructuring (drop-down, uptier, exchange) [06] | — |
| LN-PME | Long–Nickels index comparison method [03] | `ln_pme_irr`, `ln_pme_nav` |
| Look-through exposure | LP's share of underlying holdings [08] | `gold.lp_look_through_exposure` |
| Loss ratio | Losses on impaired deals / total cost [03] | `fund_portfolio_risk.loss_ratio` |
| LP (limited partner) | Investor in a fund [01] | `investor` → `silver.dim_investor` |
| LPA | Limited partnership agreement [02] | — |
| LTAF | UK Long-Term Asset Fund [01] | — |
| LTV | Loan (debt) to enterprise value [05] | `loan_to_value`, `wa_ltv`, `entry_ltv` |

## M

| Term | Definition | In our platform |
|---|---|---|
| Maintenance covenant | Tested every period [05] | `covenant_type` vocabulary |
| Management fee | Fee for managing the fund [02] | `transaction_type = MANAGEMENT_FEE`; `cumulative_management_fees` |
| Master-feeder | Feeders investing through a master fund [01] | — |
| Mezzanine | Subordinated debt, often PIK/warrants [04] | `sub_strategy = MEZZANINE`; `MEZZANINE_NOTE` |
| Middle market | Companies with roughly $10–100m EBITDA (definitions vary) [04] | `borrower.ebitda_at_close` |
| Migration matrix | Rating transition probabilities [06] | `gold.credit_rating_migration` |
| Modified Dietz | Cash-flow-weighted period return [03] | `quarterly_net_return_modified_dietz` |
| MOIC | Multiple on invested capital [03] | `gross_moic`, `moic` |
| mPME | Cambridge Associates modified PME [03] | — |
| MWR / TWR | Money-weighted vs time-weighted return [03] | `irr`; `cashflows.chain_link` |

## N–O

| Term | Definition | In our platform |
|---|---|---|
| NAV | Net asset value [02] | `fund_nav_report.net_asset_value`; `nav` |
| NAV bridge | Roll-forward of NAV [02] | `gold.fund_nav_bridge_quarterly` |
| NAV facility | Loan to a fund secured on NAV [04] | `facility_type = NAV_FACILITY` |
| NAV estimate / final / restated | Versions of a NAV report [07] | `report_status` |
| Net IRR | IRR on LP flows after fees and carry [03] | `irr` |
| Non-accrual | Interest income no longer recognised [06] | `loan_status = NON_ACCRUAL`; `non_accrual_rate_cost` |
| Non-sponsored | Borrower not owned by PE [04] | `sponsor_backed = false` |
| OID | Original issue discount [05] | `oid_price`; `UPFRONT_FEE_AND_OID` |

## P

| Term | Definition | In our platform |
|---|---|---|
| Paid-in capital | Cumulative contributions [02] | `paid_in` |
| PD | Probability of default [06] | `pd_1y`; `model_pd_4q` |
| Peer quartile | Rank vs same strategy and vintage [03] | `irr_quartile`, `tvpi_quartile` |
| PIC | Paid-in / committed [03] | `pic` |
| PIK | Payment-in-kind interest capitalised to principal [05] | `pik_rate`; `PIK_CAPITALIZATION`; `pik_income_share` |
| PIK toggle | Option to pay interest in kind [05] | `amendment_type = PIK_TOGGLE` |
| PME | Public market equivalent [03] | `ks_pme`, `direct_alpha`, … |
| PME+ | Rouvinez PME with scaled distributions [03] | `pme_plus_irr`, `pme_plus_lambda` |
| Placement agent | Fundraising intermediary [01] | — |
| Preferred return | Hurdle LPs receive before carry [02] | `preferred_return_rate` |
| Prepayment rate | Voluntary repayments / par [06] | `prepayment_rate_ltm` |

## R

| Term | Definition | In our platform |
|---|---|---|
| Recallable distribution | Distribution that may be called again [02] | `fund_transaction.recallable` |
| Recovery rate | Recovered / par at default [06] | `credit_default_events.recovery_rate` |
| Recycling | Reinvesting proceeds [02] | `dim_fund.recycling_allowed` |
| Repricing | Change in spread [05] | `amendment_type = REPRICING` |
| Revolver | Revolving credit facility [05] | `facility_type = REVOLVER`; `REVOLVER_DRAW` |
| Rule 2a-5 | SEC fair value rule for registered funds and BDCs [07] | — |
| RVPI | Residual value / paid-in [03] | `rvpi` |

## S

| Term | Definition | In our platform |
|---|---|---|
| Secondaries | Purchases of existing fund interests or CVs [01] | `sub_strategy = SECONDARIES`; `LP_INTEREST_PURCHASE` |
| Second lien | Second-priority secured loan [04] | `seniority = SECOND_LIEN` |
| Seniority | Rank in capital structure [06] | `loan_facility.seniority` |
| Side letter | LP-specific agreement modifying LPA terms [02] | — |
| SMA | Separately managed account [01] | — |
| SOFR / Term SOFR | USD secured overnight rate / forward-looking term rate [05] | `USD_3M_TERM_RATE` |
| Spread | Margin over base rate [05] | `spread_bps`, `wa_spread_bps` |
| Spread duration | Price sensitivity to spread [05] | `modified_duration`, `wa_spread_duration` |
| Spread to maturity | YTM − base rate [05] | `spread_to_maturity_bps` |
| Sponsor | PE owner of a borrower [04] | `borrower.sponsor_name`, `sponsor_backed` |
| Subscription line | Facility secured on uncalled commitments [02] | `facility_type = SUBSCRIPTION_LINE` |

## T–Z

| Term | Definition | In our platform |
|---|---|---|
| Takahashi-Alexander | Yale cash-flow forecasting model [08] | `pm_analytics.forecasting`; `gold.fund_cash_flow_forecast` |
| Top-10 obligor concentration | Share of par in largest 10 borrowers [06] | `top10_obligor_concentration` |
| TVPI | (Distributions + NAV) / paid-in [03] | `tvpi` |
| Unfunded commitment | Commitment not yet called [02] | `unfunded`; `capital_account.unfunded_commitment` |
| Unitranche | Single blended senior loan [04] | `facility_type = UNITRANCHE` |
| Value-creation bridge | Decomposition of equity gain into drivers [03] | `vc_revenue_growth`, `vc_margin_expansion`, `vc_multiple_expansion`, `vc_deleveraging` |
| Venture capital | Minority investments in young companies [01] | `sub_strategy = VENTURE` |
| Venture debt | Loans to VC-backed companies [04] | — |
| Vintage year | Year a fund (or loan) starts investing [03] | `vintage_year`; `origination_vintage` |
| Vintage loss curve | Cumulative defaults/losses by age per vintage [06] | `gold.credit_vintage_loss_curve` |
| WAL | Weighted-average life of principal [05] | `wal_years`, `wa_wal_years` |
| Waiver | One-off forgiveness of a covenant breach [05] | `waiver_granted`; `COVENANT_WAIVER` |
| Watchlist | Performing but closely monitored loans [06] | `loan_status = WATCHLIST`; `watchlist_rate` |
| Waterfall | Distribution order between LPs and GP [02] | `waterfall.european_waterfall` |
| Write-off | Principal recognised as lost [06] | `WRITE_OFF`; `write_off_amount` |
| YTM | Yield to maturity [05] | `ytm`, `wa_ytm` |
| YTW | Yield to worst (min over call dates and maturity) [05] | `ytw`, `wa_ytw` |
| Yield to 3 years | Yield assuming repayment at par in 3 years [05] | `yield_to_3yr` |

## Formula card

| Metric | Formula |
|---|---|
| TVPI / DPI / RVPI | (D + NAV)/PI · D/PI · NAV/PI |
| KS-PME | (Σ D_t·I_T/I_t + NAV) / Σ C_t·I_T/I_t |
| Modified Dietz | (EMV − BMV − ΣF) / (BMV + Σ w·F) |
| Cash coupon | max(base, floor) + spread |
| All-in yield (3-yr) | coupon + [(100 − OID)/100 + fee]/3 |
| Headroom | MAX: (T − A)/T · MIN: (A − T)/T |
| Expected loss | PD × LGD × EAD |
| Annualised default | 1 − (1 − cumulative)^(1/years) |
| HHI | Σ wᵢ² |
| TA model | C = RC·(Commit − PI); D = RD·NAV·(1+G); RD = max(Y, (t/L)^B) |

---

## Key takeaways

* The same concept often has several names (drawdown = capital call; hurdle = preferred return; MOIC ≈ TVPI at deal level) — use the platform's column names in technical work and the business name in stakeholder material.
* Every metric column above is documented in `docs/metrics_catalog.md` with its formula and lineage.

## Self-check questions

1. Which column distinguishes our default definition from Fitch's PCDR?
2. What is the platform name for a "drawdown"?
3. Where would you find the hurdle rate for a fund?

<details><summary>Answers</summary>

1. Our default = first quarter in `NON_ACCRUAL` (`defaulted_this_quarter` → `defaulted_par_in_quarter`); Fitch also counts PIK switches and distressed extensions.
2. A `fund_transaction` with `direction = 'CALL'` (types `CAPITAL_CALL`, `MANAGEMENT_FEE`, `FUND_EXPENSES`).
3. `silver.dim_fund.preferred_return_rate` (current row: `__END_AT IS NULL`).
</details>

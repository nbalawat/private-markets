# Module 04 — Private Credit Fundamentals

> **Private Markets Academy** · Level: foundation → intermediate · Reading time: ~50 min
> Prerequisite: [Module 01](01_private_markets_landscape.md). Next: [Module 05 — Loan economics and terms](05_loan_economics_and_terms.md)

## Learning objectives

1. Define private credit and place it relative to bank loans, broadly syndicated loans (BSL) and high-yield bonds.
2. Describe the main strategies — direct lending (senior, unitranche), mezzanine, asset-based finance, opportunistic/distressed, venture debt, specialty finance, NAV lending/fund finance — and their risk/return profiles.
3. Explain why the market grew: bank retrenchment and regulation, sponsor demand for speed and certainty, and investor demand for floating-rate income.
4. Quote sourced market-size figures with definitions and dates.
5. Compare vehicles: closed-end funds, BDCs, interval/tender-offer funds, evergreen funds, SMAs, CLOs and rated feeders.
6. Profile typical borrowers and distinguish sponsored from non-sponsored lending.
7. Locate private-credit concepts in our canonical model and gold tables.

---

## 1. What is private credit?

**Private credit** (also "private debt") is lending by **non-bank** investors — funds, BDCs, insurers — through loans that are **privately negotiated** and usually **held to maturity** rather than traded. Compared with the main alternatives:

| | Bank loan (held) | Broadly syndicated loan (BSL) | High-yield bond | **Private credit (direct loan)** |
|---|---|---|---|---|
| Lender(s) | One or a few banks | Many institutional investors (CLOs, funds) via arranger | Bondholders | One lender or a small "club" |
| Rate | Floating | Floating | Usually fixed | Usually floating |
| Covenants | Maintenance | Mostly cov-lite | Incurrence only | Often maintenance (less so in larger deals) |
| Price discovery | None | Daily quotes | Daily quotes | None — Level 3 valuation |
| Execution | Weeks | Market-dependent; ratings required | Market-dependent; ratings, disclosure | Certain, fast, confidential |
| Typical spread (illustrative) | Lower | Lower | n/a | Higher ("illiquidity and complexity premium") |

Direct lending spreads vary with the cycle: KBRA DLD reports private lenders' best spreads widening to about SOFR + 500–525 bps in Q1 2026, with a current starting point around S + 450, while single-B BSL deals priced below S + 300 [55]. Treat any spread level as **as of** its date.

> **In our platform:** strategy `PRIVATE_CREDIT`; sub-strategies `DIRECT_LENDING`, `MEZZANINE`, `OPPORTUNISTIC_CREDIT` (open vocabulary — add `ASSET_BASED_FINANCE`, `VENTURE_DEBT`, etc. as needed). The loan servicing domain (`model/canonical/loan_servicing.yaml`) holds `borrower`, `loan_facility`, `loan_position`, `loan_transaction`, `borrower_financials`, `covenant_test`, `facility_amendment`.

## 2. Strategies

```mermaid
quadrantChart
    title Private credit strategies (illustrative positioning)
    x-axis Lower risk --> Higher risk
    y-axis Lower target return --> Higher target return
    quadrant-1 Equity-like
    quadrant-2 Niche premium
    quadrant-3 Core income
    quadrant-4 Avoid
    Senior direct lending: [0.25, 0.3]
    Unitranche: [0.35, 0.4]
    Asset-based finance: [0.3, 0.35]
    NAV lending: [0.3, 0.32]
    Mezzanine: [0.6, 0.6]
    Venture debt: [0.65, 0.62]
    Specialty finance: [0.5, 0.5]
    Opportunistic and distressed: [0.85, 0.85]
```

*(Positions are qualitative, for orientation only.)*

| Strategy | What it is | Security / ranking | Return drivers | Our model |
|---|---|---|---|---|
| **Senior direct lending** | First-lien term loans (+ revolver, DDTL) to middle-market companies, mostly PE-sponsored | First lien | Spread, OID/fees; low losses | `facility_type = FIRST_LIEN_TERM_LOAN`, `seniority = FIRST_LIEN` |
| **Unitranche** | One loan replacing senior + junior debt; sometimes split behind the scenes via an "agreement among lenders" into first-out/last-out | Blended first lien | Higher spread than pure senior | `UNITRANCHE` |
| **Second lien / mezzanine** | Subordinated debt, often fixed or PIK coupons, sometimes warrants ("equity kickers") | Second lien / unsecured | High coupon, PIK, equity upside; higher LGD | `SECOND_LIEN_TERM_LOAN`, `MEZZANINE_NOTE`; `seniority = SECOND_LIEN / MEZZANINE` |
| **Asset-based finance (ABF)** | Loans secured on pools of assets (receivables, consumer loans, equipment, royalties, inventory) rather than enterprise cash flows; borrowing base and advance rates | Collateral pool | Spread, structure, collateral performance | (extend: `ASSET_BACKED_LEVERAGE` exists for fund-level ABL) |
| **Opportunistic / distressed / special situations** | Rescue financing, discounted debt purchases, capital solutions | Varies | Price discount, restructuring outcomes | `RESCUE_FINANCING`, `DISTRESSED_PURCHASE`; transaction `PURCHASE` |
| **Venture debt** | Loans to VC-backed companies, often with warrants | Senior but weak cash flow | Coupon + warrants; reliance on next equity round | (extend sub-strategy) |
| **Specialty finance** | Lending platforms (e.g. fund-owned consumer or SME lenders), litigation finance, royalties | Varies | Origination economics | (extend) |
| **NAV lending / fund finance** | Loans to funds secured on portfolio NAV (NAV facilities) or LP commitments (subscription lines) | Fund-level collateral | Spread on diversified collateral; LTV limits | `fund_finance` domain: `NAV_FACILITY`, `SUBSCRIPTION_LINE`, `HYBRID` |

Academic surveys describe the core of the market: Block, Jang, Kaplan and Schulze find private debt funds lend mainly against cash flow to smaller, riskier, often PE-sponsored borrowers, use less leverage than banks or CLOs, and target gross IRRs in roughly the low-to-mid teens [88].

## 3. Why private credit grew

1. **Bank retrenchment and regulation.** Post-2008 capital rules (Basel III), stress tests and US leveraged-lending guidance (2013) made it costlier for banks to hold highly levered middle-market loans. Chernenko, Erel and Prilmeier find about one-third of middle-market loans come from non-banks, and that bank regulation of unprofitable or highly levered borrowers (EBITDA < 0 or debt/EBITDA > 6x) explains much of this lending, with those borrowers paying higher spreads [90]. (As of December 2025 the OCC and FDIC withdrew the 2013 interagency leveraged-lending guidance, citing the migration of leveraged lending to non-banks [26]; US Basel III "endgame" rules were re-proposed in March 2026 — status: proposal, not final, as of this writing.)
2. **Sponsor demand.** PE sponsors value speed, certainty of execution, confidentiality, flexible structures (DDTLs, PIK options) and a single relationship lender who can amend quickly. In volatile markets (2022) BSL markets shut while direct lenders kept lending.
3. **Investor demand.** Floating-rate income with contractual cash flows, lower reported volatility (appraisal-based), and historically low realised losses attracted pensions, insurers and — increasingly — private wealth via BDCs and evergreen funds.
4. **Banks as partners, not only competitors.** Banks lend *to* private credit vehicles (subscription lines, back-leverage, NAV facilities) and co-originate. The Fed reports bank commitments to non-bank financial institutions exceeding $2.8tn in Q2 2026, with PE, BDCs and private credit about one-quarter of that [32]; the FSB estimates direct bank lines to private credit funds at about $220bn [35].

## 4. How big is it? (as of the stated dates)

| Figure | Definition | As of | Source |
|---|---|---|---|
| ~$2.1tn | Global assets + undeployed commitments; ~¾ US; >⅓ of borrowers had interest costs above earnings | 2023 | IMF GFSR April 2024 [27] |
| ~$1.9tn (US-domiciled) / ~$2.6tn incl. foreign funds investing in US | Vehicle assets: private debt funds $940bn, BDCs $570bn, interval/tender-offer $290bn, MM CLOs $50bn | YE2025 | Fed FEDS Note, Nov 2026 [31] |
| ~6% of US non-financial business debt (vs ~1% in 2012) | Private credit share | 2026 | Fed Financial Stability Report, Nov 2026 [32] |
| >$2.5tn AUM; >$1.2tn loans outstanding; US >87% | Global | early 2025 | BIS Quarterly Review, Mar 2025 [38] |
| $305bn (2024), $327bn (2025) | US direct lending volume | annual | KBRA DLD [55] |
| >$500bn; 19% of direct loans | Software-as-a-service (SaaS) loans by private credit (from ~$8bn in 2015) | end-2025 | BIS Quarterly Review, Mar 2026 [39] |

> **Pitfall:** these figures are not additive or interchangeable. The Fed's vehicle-asset figure includes leverage; the IMF figure includes dry powder; the BIS loans figure excludes uncalled capital. In our firm-level reporting, `gold.firm_aum_quarterly.aum_usd = nav + unfunded` — i.e. *our* AUM definition includes dry powder, like the IMF's.

## 5. Vehicles

| Vehicle | Liquidity for investors | Leverage | Who invests | Notes |
|---|---|---|---|---|
| **Closed-end drawdown fund** | None (secondaries only); 6–8 year life | Often fund-level (sub line, ABL back-leverage) | Institutions | Calls and distributions like PE; IRR/multiples apply |
| **SMA / fund-of-one** | Negotiated | Negotiated | Large institutions, insurers | Custom guidelines |
| **BDC — publicly traded** | Exchange-listed shares | US 1940 Act asset coverage limit (150% asset coverage, i.e. up to ~2:1 debt/equity, if elected) | Retail and institutions | Must distribute ≥90% of taxable income as a RIC; quarterly NAV; Rule 2a-5 valuation |
| **BDC — non-traded / private (perpetual)** | Quarterly tender offers, typically capped at 5% of NAV | As above | Private wealth (non-traded), institutions (private) | Monthly NAV; redemption queues in stress |
| **Interval / tender-offer funds** | Periodic repurchases (interval funds: 5–25% per period) | Limited | Private wealth | 1940 Act registered |
| **European semi-liquid** (ELTIF 2.0, UK LTAF, Part II UCI) | Periodic, with notice | Limited | Wealth, DC pensions | AIFMD II loan-origination rules apply to EU AIFs [23] |
| **CLO (incl. middle-market CLOs)** | Tradable notes | Securitised (tranches) | Insurers, banks, funds | Coverage tests (OC/IC); ratings |
| **Rated feeders / rated note feeders** | Notes | Structured | Insurers | Capital efficiency under insurance rules |

As of the BDC data in Houlihan Lokey's spring 2026 monitor, total BDC investments at fair value were $550.9bn at Q4 2025, with private BDCs about 71% [50].

**AIFMD II and loan origination (EU).** Directive (EU) 2024/927 (transposition deadline 16 April 2026) sets rules for AIFs that originate loans, including leverage caps of 175% of NAV for open-ended and 300% for closed-ended loan-originating funds (commitment method), 5% risk retention on loans transferred, a 20% single-borrower limit when lending to financial undertakings, a closed-ended requirement unless liquidity management is shown to be compatible with redemptions, and grandfathering until April 2029 for funds constituted before April 2024 (figures per law-firm summaries; consult the Official Journal text) [23].

> **In our platform:** today our model is built around closed-end funds (commitments, calls, distributions, NAV reports). BDCs and evergreen vehicles are represented as funds, but metrics such as redemption queues, NAV per share or asset coverage are not modelled — a known gap. Fund-level leverage lives in the optional `fund_finance` domain.

> **Stakeholder lens (Risk):** in 2026 redemption requests at several large non-traded BDCs exceeded their 5% caps, and Fitch reported average requests of 9.8% of shares at 13 of 15 perpetual non-traded BDCs in Q3 2026 [66]. Liquidity terms are part of credit risk for evergreen vehicles; see Module 06.

## 6. The borrower

A typical direct-lending borrower is a **middle-market company** — often defined by EBITDA of roughly $10m–$100m (lower middle market below ~$10–25m, upper middle market above ~$50–100m; definitions vary by provider) — owned by a **private equity sponsor**, in a defensive, recurring-revenue sector (software, healthcare services, business services, insurance brokerage). As of Q3 2026 KBRA reports a median middle-market leverage of **6.2x** and median interest coverage of **1.6x** [56]. Software is a large concentration: about one-fifth of direct-lending loans per the IMF and BIS [28, 39].

| | Sponsored | Non-sponsored |
|---|---|---|
| Owner | PE fund | Founder/family/corporate |
| Deal flow | Repeat relationships with sponsors; competitive | Proprietary origination; less competitive |
| Pricing | Tighter | Wider spreads, more fees |
| Structure | Higher leverage, more add-backs, sometimes cov-lite | Lower leverage, tighter covenants, more amortisation |
| Downside support | Sponsor may inject equity to protect its investment; also sponsor-driven aggressive amendments | No sponsor equity cushion but often stronger documentation |
| Workout | Negotiated with sponsor; lender may take the keys | Direct negotiation with owners |

> **In our platform:** `borrower` → `silver.dim_borrower`: `sector`, `sector_code`, `country_code`, `sponsor_name`, `sponsor_backed`, `ebitda_at_close`. Portfolio composition in `gold.credit_portfolio_quarterly`: `pct_sponsor_backed`, `pct_first_lien`, `pct_floating_rate`, `pct_covenant_lite`, `pct_par_with_pik`, `borrower_count`, `sector_hhi`, `largest_sector_weight`. The knowledge-graph annotations on `borrower` in `model/canonical/loan_servicing.yaml` define edges `IN_SECTOR`, `LOCATED_IN` and `SPONSORED_BY`, and `loan_facility` defines `LENDS_TO` (fund → borrower) — useful for questions like "which sponsors' companies do we lend to across funds?"

## 7. The cash-flow life of a direct loan

```mermaid
sequenceDiagram
    participant Fund
    participant Borrower
    Fund->>Borrower: FUNDING (par less OID, UPFRONT_FEE_AND_OID retained)
    loop every quarter
      Borrower-->>Fund: INTEREST (cash) [+ PIK_CAPITALIZATION non-cash]
      Borrower-->>Fund: SCHEDULED_AMORTIZATION
      Borrower-->>Fund: COMMITMENT_FEE on undrawn
      Fund->>Fund: loan_position snapshot: principal, FV, rating, status
    end
    alt healthy
      Borrower-->>Fund: PREPAYMENT (+ PREPAYMENT_PREMIUM) or REPAYMENT_AT_MATURITY
    else stressed
      Borrower-->>Fund: AMENDMENT_FEE (waiver/reset)
      Fund->>Fund: NON_ACCRUAL -> RECOVERY / WRITE_OFF
    end
```

> **In our platform:** `loan_transaction` → `silver.fact_loan_transaction` with `transaction_type` in the closed `loan_transaction_type` vocabulary (shown above, plus `PURCHASE`, `REVOLVER_DRAW`, `REVOLVER_REPAYMENT`), classified into `cash_flow_class` (FUNDING / INCOME / PRINCIPAL / NON_CASH) for loan IRR (`gold.loan_performance_quarterly`: `loan_irr`, `moic`, `funded_amount`, `cash_received`, `ks_pme`, `direct_alpha` vs the leveraged loan or HY index). Quarter-end snapshots in `silver.fact_loan_position` with `loan_status` ∈ `PERFORMING`, `WATCHLIST`, `NON_ACCRUAL`, `REPAID`, `RESOLVED_RESTRUCTURED`, `RESOLVED_LOSS` and derived `is_open`.

## 8. How private credit performs (evidence, with caveats)

* The **Cliffwater Direct Lending Index** (CDLI; inception September 2004; >23,000 loans, ~$550bn) reported a 7.5% trailing one-year total return to 30 September 2026, with realised losses below its ~1.0% per year long-term average (per a December 2026 release reported secondarily) [65, 60].
* Munday et al. found private credit funds matched or beat leveraged-loan, high-yield and BDC indices on a PME basis, with direct lending showing low beta [87]; Erel, Flanagan and Weisbach argue that once both debt and equity risk factors are used, net abnormal returns are statistically insignificant — private debt carries equity-like risk [89].

> **Stakeholder lens (Investment committee):** "income return" and "capital return" tell different stories. A fund can show steady income while marks drift down. Our `gold.credit_return_attribution_quarterly` splits `income_return` and `capital_return` (Q24).

---

## Key takeaways

* Private credit = non-bank, privately negotiated, mostly floating-rate loans held to maturity; direct lending to PE-backed middle-market companies is the core.
* Strategies range from senior/unitranche (low loss, moderate return) to mezzanine, ABF, venture debt and opportunistic (higher risk). NAV lending and sub lines lend to funds themselves.
* Growth drivers: bank regulation and retrenchment, sponsor demand for certainty and flexibility, investor demand for floating-rate income, and bank financing of the lenders.
* Size depends on definition: ~$2.1tn (IMF, 2023, incl. dry powder); ~$1.9tn US vehicle assets (Fed, YE2025); ~6% of US business debt (Fed, 2026).
* Vehicles matter: BDCs and evergreen funds add liquidity-mismatch and redemption risk; EU loan-origination funds face AIFMD II rules.
* Our platform models facilities, positions, transactions, borrower financials, covenants and amendments; extend sub-strategies for ABF and venture debt.

## Self-check questions

1. Give three reasons a PE sponsor might choose a unitranche from a direct lender over a BSL.
2. Why might a non-sponsored loan carry a wider spread but lower leverage than a sponsored loan?
3. Which loan transaction types are non-cash, and why does that matter for IRR?
4. A BDC has $1.0bn of assets and $550m of debt. Roughly what is its asset coverage ratio, and is it within the 150% limit?
5. Name two definitional reasons the IMF's $2.1tn and the Fed's $1.9tn are not comparable.
6. Which columns would show how concentrated a credit fund is by borrower and sector?

<details><summary>Answers</summary>

1. Certainty and speed of execution, no rating/marketing process, confidentiality, flexible terms (DDTL, PIK), one relationship lender for amendments.
2. Less competition and less sponsor equity support/repeat flow → higher price; lenders compensate for weaker support with lower leverage, tighter covenants and amortisation.
3. `PIK_CAPITALIZATION` and `WRITE_OFF`; IRR uses cash flows only, so they are excluded (their economics show up in principal and fair value).
4. Asset coverage ≈ (assets − non-debt liabilities) / debt ≈ 1,000/550 ≈ 182% → within the 150% minimum (debt/equity ≈ 550/450 ≈ 1.2x).
5. Different dates (2023 vs YE2025), dry powder included (IMF) vs vehicle assets including leverage (Fed), global vs US-domiciled.
6. `top10_obligor_concentration`, `obligor_hhi`, `sector_hhi`, `largest_sector_weight`, `borrower_count` in `gold.credit_portfolio_quarterly`.
</details>

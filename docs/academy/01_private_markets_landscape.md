# Module 01 — The Private Markets Landscape

> **Private Markets Academy** · Level: foundation · Reading time: ~45 min
> Next: [Module 02 — Fund mechanics](02_fund_mechanics.md)

## Learning objectives

1. Describe the main private asset classes (private equity buyout, growth, venture, secondaries; private credit; infrastructure; real estate) and how they differ in risk, return source and cash-flow profile.
2. Quote current market-size figures **with their source, definition and date**, and explain why estimates differ.
3. Name the key participants — GPs, LP types, fund administrators, placement agents, lenders, valuation agents — and what data each produces.
4. Explain the fund life cycle and the main structures: LP/GP limited partnership, master-feeder, parallel funds, separately managed accounts (SMAs), evergreen/semi-liquid funds and continuation vehicles.
5. Map these concepts onto our platform's vocabularies (`strategy`, `sub_strategy`, `investor_type`, `fund_status`).

---

## 1. What makes a market "private"

Private markets are investments in assets that are **not traded on public exchanges**: equity in private companies, loans negotiated directly between lender and borrower, and real assets such as infrastructure and property. Three features drive almost everything the data team will touch:

1. **Illiquidity.** Capital is locked up for years; there is no daily price. Value is estimated (Module 07).
2. **Pooled, manager-controlled vehicles.** Investors (limited partners, LPs) commit capital to funds run by a manager (general partner, GP), who decides when to call and return money (Module 02).
3. **Bespoke, document-driven terms.** Every fund agreement, every credit agreement is negotiated. Data arrives as notices, statements, compliance certificates and spreadsheets from many parties — the root of most data-quality challenges (Module 09).

## 2. The asset classes

| Asset class | What the fund owns | Main return source | Typical fund life | Cash-flow profile | Our `strategy` / `sub_strategy` |
|---|---|---|---|---|---|
| **Buyout** | Control stakes in mature companies, financed partly with debt | Operational improvement, deleveraging, multiple expansion | 10–12 years | Deep J-curve; lumpy exit distributions | `PRIVATE_EQUITY` / `BUYOUT` |
| **Growth equity** | Minority or control stakes in fast-growing, usually profitable firms | Revenue growth | 10 years | Moderate J-curve | `PRIVATE_EQUITY` / `GROWTH` |
| **Venture capital** | Minority stakes in young companies | A few outsized winners ("power law") | 10–12+ years | Long, deep J-curve; high dispersion | `PRIVATE_EQUITY` / `VENTURE` |
| **Secondaries** | Existing fund interests (LP-led) or GP-led continuation vehicles | Buying at a discount to NAV; shorter duration | 6–10 years | Shallow J-curve; early distributions | `PRIVATE_EQUITY` / `SECONDARIES` |
| **Private credit** | Loans to companies or asset pools | Contractual interest and fees | 5–8 years (closed-end) or evergreen | Shallow J-curve; quarterly income | `PRIVATE_CREDIT` / `DIRECT_LENDING`, `MEZZANINE`, `OPPORTUNISTIC_CREDIT` |
| Infrastructure (brief) | Toll roads, utilities, data centres, energy transition assets | Long-term contracted or regulated cash flows | 10–15 years or open-ended | Steady yield | not yet in our vocabulary |
| Real estate (brief) | Property (core to opportunistic) and real estate debt | Rents and value-add | 7–10 years or open-ended | Yield plus capital gain | not yet in our vocabulary |

> **In our platform:** `strategy` is a **closed** vocabulary (`PRIVATE_EQUITY`, `PRIVATE_CREDIT`) — adding infrastructure or real estate is a model change, not a mapping change. `sub_strategy` is **open** (unknown values are allowed but flagged) and drives peer groups (`gold.fund_peer_ranking`), Takahashi-Alexander calibration (`gold.fund_cash_flow_forecast`) and benchmarks. Both live on `silver.dim_fund`. See `model/vocabularies.yaml`.

## 3. How big is it? (sourced figures, *as of* their stated dates)

Market-size figures vary widely because providers count different things: closed-end funds only vs including evergreen and insurance vehicles; assets including or excluding uncalled "dry powder"; global vs US-domiciled; managers' AUM vs loans outstanding. **Always quote the definition and date with the number.**

### 3.1 Private markets overall

| Figure | Definition | As of | Source |
|---|---|---|---|
| **$16.7tn** | Global private capital AUM (up from $6.1tn in 2016) | Dec 2025 | PitchBook, *Q2 2026 Global Private Market Fundraising Report* (Sep 2026) [40] |
| **$20.3tn** (base-case forecast $26.7tn by 2030) | Global private market AUM **including** evergreen vehicles | end-2025 | PitchBook, *2030 Private Market Horizons* (May 2026) [41] |
| ~$15.1tn | Closed-end private markets AUM excl. fund-of-funds and secondaries | end-2024 | UBS Asset Management analysis of PitchBook/Preqin data (Jan 2026) [43] |
| $32tn by 2030 (forecast) | Global **alternatives** AUM (includes hedge funds) | forecast | Preqin, *Private Markets in 2030* (Oct 2025) [44] |
| **$3,994bn** | Global private capital dry powder | 31 Dec 2025 | PitchBook [40] |
| $1.3tn ("about even with 2024") | Private capital fundraising | FY2025 | Bain, *Global Private Equity Report 2026* (Feb 2026) [45] |
| $1,348bn (−12.7%) | Private capital fundraising, trailing 12 months | to 30 Jun 2026 | PitchBook [40] |

### 3.2 Private equity (Bain, *Global Private Equity Report 2026*) [45]

* Buyout investment value **$904bn** in 2025 (+44%), with a record average disclosed deal size of $1.2bn.
* Buyout-backed exits **$717bn** (+47%); buyout fundraising **$395bn** (−16%).
* **32,000** unsold portfolio companies worth **$3.8tn**; distributions about **14% of NAV**, below 15% for four years — the "DPI drought" that LPs talk about and a driver of secondaries and NAV lending.
* 2024 comparison (Bain 2025 report): buyout value $602bn, exits $468bn, buyout dry powder $1.2tn [46].

### 3.3 Private credit (definitions vary most here)

| Figure | Definition | As of | Source |
|---|---|---|---|
| ~**$2.1tn** | Global private credit assets **plus** undeployed commitments; ~three-quarters in the US | 2023 | IMF, *Global Financial Stability Report*, April 2024, Ch. 2 [27] |
| ~$1.7tn (direct lending ~$800bn) | Preqin AUM (invested + dry powder), excl. public BDCs | Jun 2023 | Federal Reserve FEDS Note, Feb 2024 [30] |
| **~$1.9tn** US-domiciled vehicle assets (~$2.6tn incl. foreign funds investing in the US) | Private debt funds $940bn, BDCs $570bn, interval/tender-offer funds $290bn, middle-market CLOs $50bn | YE2025 | Federal Reserve FEDS Note, 9 Nov 2026 [31] |
| $1.5–2.0tn | Private credit assets | end-2024 | Financial Stability Board, May 2026 [35] |
| close to **$2tn** | Direct lending | 2026 | IMF GFSR, October 2026 [29] |
| $4.5tn by 2030 (forecast) | Private credit AUM | forecast | Preqin (Oct 2025) [44] |
| $309bn (+14%) | Private debt fundraising, trailing 12 months | to 30 Jun 2026 | PitchBook [40] |

> **Stakeholder lens (Investor relations):** when a pitch book says "private credit is a $2 trillion market" ask *which* $2 trillion: the IMF's 2023 figure includes dry powder; the Fed's 2025 figure counts US vehicle assets including leverage. Firms selling into the asset class also cite much larger *addressable* markets (e.g. Apollo's "$40 trillion" investment-grade private credit opportunity [54]; KKR's forecast of ~$9.2tn for private asset-based finance by 2029 [53]) — those are not AUM.

### 3.4 Secondaries, evergreen funds and fund finance

* **Secondaries volume 2025:** $240bn (+48%; LP-led $125bn, GP-led $115bn) per Jefferies [47]; $226bn (LP-led $120bn, GP-led $106bn) per Evercore [49]. Advisers count different deal universes — quote one consistently. H1 2026: a record $118bn per Jefferies, with GP-led deals a 53% majority and LP portfolios pricing at 87% of NAV on average [48].
* **Evergreen / semi-liquid:** US unlisted evergreen fund net assets exceeded **$530bn** at end-2025 (BDCs the largest share) [42]; PitchBook estimates **$3.2tn** global evergreen AUM on a broad definition including institutional and insurance vehicles [41]. The IMF notes semi-liquid vehicles were more than half of 2025 US private credit fundraising [29].
* **BDCs:** total BDC investments at fair value **$550.9bn** at Q4 2025, of which private (non-traded) BDCs ~$394bn [50].
* **Fund finance:** a 2026 industry survey's majority estimate of the total fund finance market is **$1.25–1.75tn**, mostly subscription lines [51]; NAV-lending estimates range from ~$50bn [52] upward — treat as estimates.

### 3.5 Real assets (brief)

PitchBook estimates private real estate AUM at ~$1.9tn in 2025 and real assets/infrastructure growing to ~$3.7tn by 2030 (base case) [41]; Preqin forecasts infrastructure AUM approaching $3tn by 2030 [44].

> **Pitfall:** these numbers go stale fast. Every figure in this curriculum is "as of" its stated date (research access date 2026-12-13). Do not hard-code market statistics into dashboards; if needed, store them as reference data with `source` and `as_of_date` columns, like `silver.market_peer_benchmark` does.

## 4. Who's who

```mermaid
flowchart TB
    subgraph LPs[Limited partners]
      PP[Public & corporate pensions]
      SWF[Sovereign wealth funds]
      INS[Insurers]
      END[Endowments & foundations]
      FO[Family offices]
      FOF[Fund-of-funds / SMA platforms]
      WP[Private wealth platforms]
    end
    LPs -->|commitments| F[Fund vehicles]
    GP[GP / Manager] -->|manages| F
    PA[Placement agent] -.->|fundraising| GP
    ADM[Fund administrator] -->|NAV, capital accounts, notices| F
    AUD[Auditor] -.-> F
    VAL[Independent valuation agent] -.-> F
    F -->|equity| PC[Portfolio companies]
    F -->|loans| BOR[Borrowers]
    AG[Loan agent / servicer] -->|payments, positions| F
    BANK[Banks] -->|subscription lines, NAV & ABL facilities| F
    CUST[Custodian / depositary] -.-> F
```

| Participant | Role | Data they produce (examples) |
|---|---|---|
| **General partner (GP) / manager** | Raises, invests, manages and exits; earns fees and carry | Investment memos, valuations, portfolio monitoring, LP letters |
| **Limited partners (LPs)** | Provide capital; passive (limited liability) | Commitments, allocation targets, look-through requests |
| **Fund administrator** | Keeps the books: calls, distributions, NAV, capital accounts, investor services; often third-party | `fund_admin/*` feeds: cash flows, NAV reports, capital account statements, LP notices |
| **Placement agent** | Helps GPs raise capital | Fundraising pipeline (not in our model) |
| **Loan agent / servicer** | Administers loans: payments, rate resets, lender register | `loan_servicing/*` feeds: positions, transactions |
| **Banks / fund-finance lenders** | Subscription lines, NAV facilities, back-leverage | `fund_finance` entities |
| **Valuation agents & auditors** | Independent valuation support and annual audit | Valuation reports, audited financial statements |
| **Market data providers** | Indices, base rates, FX, peer benchmarks | `market_data/*` feeds |

LP types differ in liquidity needs, regulatory regime and reporting expectations: insurers care about capital treatment and ratings of feeder notes; pensions about pacing and liquidity; wealth platforms about monthly NAVs and redemption terms.

> **In our platform:** `investor_type` vocabulary — `PUBLIC_PENSION`, `CORPORATE_PENSION`, `SOVEREIGN_WEALTH`, `INSURANCE`, `ENDOWMENT`, `FOUNDATION`, `FAMILY_OFFICE`, `FUND_OF_FUNDS`, `WEALTH_PLATFORM` — on `investor` → `silver.dim_investor` (SCD2). PII (`tax_id`, `contact_email`) is masked in `consumption.investors`.

## 5. Fund life cycle

```mermaid
stateDiagram-v2
    [*] --> FUNDRAISING
    FUNDRAISING --> INVESTING: first close
    INVESTING --> HOLDING: investment period ends
    HOLDING --> HARVESTING: exits / repayments
    HARVESTING --> LIQUIDATED: final distribution
    LIQUIDATED --> [*]
    HARVESTING --> HARVESTING: term extensions / continuation vehicle
```

1. **Fundraising** — marketing, first close, subsequent closes, final close (often 12–18 months).
2. **Investing** — investment period (buyout ~5 years; direct lending often 2–4); capital called as deals close.
3. **Holding / value creation** — monitoring, follow-ons, refinancing; fees typically step down.
4. **Harvesting** — exits (sale, IPO, recapitalisation) or loan repayments; distributions.
5. **Liquidation** — final distributions; tail assets may be sold to a secondary buyer or moved into a continuation vehicle.

> **In our platform:** `fund_status` (closed vocabulary): `FUNDRAISING`, `INVESTING`, `HOLDING`, `HARVESTING`, `LIQUIDATED`, with dates `first_close_date`, `final_close_date`, `investment_period_end_date`, `term_end_date` on `silver.dim_fund`. Because `dim_fund` is SCD2, you can ask what status a fund had at any past date.

## 6. Structures

| Structure | What it is | Why it exists | Data implications |
|---|---|---|---|
| **LP/GP limited partnership** | The standard closed-end fund: GP manages with unlimited liability (usually via an SPV); LPs have limited liability | Tax transparency, alignment, legal familiarity | One `fund_id`, many `commitment`s |
| **Parallel funds** | Separate vehicles investing side by side pro rata (e.g. for EU or tax-exempt investors) | Tax, regulatory, currency needs | Several `fund_id`s that should aggregate to one "fund family" — consider a grouping attribute |
| **Master-feeder** | Feeders (onshore/offshore, or a wealth feeder) invest into one master fund | Pooling heterogeneous investors | Look-through: LP → feeder → master → assets; avoid double counting NAV |
| **Separately managed account (SMA)** / fund-of-one | A single large LP's dedicated vehicle | Custom terms, fees, control | Behaves like a fund with one LP; often custom benchmarks |
| **Co-investment** | LPs invest directly alongside a fund in one deal, usually low/no fee | Fee reduction, targeted exposure | Deal-level exposure outside the main fund |
| **Evergreen / semi-liquid funds** (non-traded BDCs, interval and tender-offer funds, ELTIFs, LTAFs) | Open-ended: continuous subscriptions, periodic (often quarterly, capped ~5% of NAV) redemptions, monthly NAV | Access for private wealth; no re-ups needed | Monthly NAVs, subscriptions/redemptions instead of calls/distributions; liquidity metrics; gating |
| **Continuation vehicle (CV)** | GP-led secondary: assets moved from an old fund into a new vehicle managed by the same GP; existing LPs choose to sell or roll | Extend holding of strong assets; give liquidity | Asset transfer at a negotiated price — a realisation for the old fund and an entry for the new; conflicts of interest need fairness opinions |
| **Rated feeders / CFOs / CLOs** | Debt-like notes issued by a vehicle that holds fund interests or loans | Insurance capital efficiency; leverage | Tranches, coverage tests; outside our current model |

Evergreen and wealth vehicles have become a major growth channel and a recent focus of stress: in 2026 several large non-traded BDCs received redemption requests above their 5% quarterly caps and pro-rated withdrawals (see Module 06 for dated details) [66]. EU and UK regimes for such vehicles include ELTIF 2.0 (Regulation (EU) 2023/606, applying from January 2024) [24] and the UK Long-Term Asset Fund [25]; AIFMD II (Directive (EU) 2024/927) adds specific rules for loan-originating funds [23].

> **Pitfall — feeders and double counting:** if both a feeder and its master report NAV to us, firm AUM (`gold.firm_aum_quarterly`) will double count unless one is excluded. Model the relationship explicitly.

> **Stakeholder lens (Product/BA):** most of our metrics assume closed-end drawdown funds (calls, distributions, IRR). Evergreen vehicles need time-weighted returns, subscription/redemption flows and liquidity metrics — a scoping decision, not a detail.

---

## Key takeaways

* Private markets = illiquid, manager-controlled, document-driven. Those three facts explain most data challenges.
* PE (buyout, growth, venture, secondaries) earns equity returns with deep J-curves; private credit earns contractual income with shallow J-curves.
* Market-size figures depend on definitions: as of end-2025, PitchBook puts private capital AUM at $16.7tn (closed-end focus) or $20.3tn (incl. evergreen); US private credit vehicles held ~$1.9tn of assets (Fed); the IMF's often-quoted $2.1tn is a 2023 figure including dry powder.
* LP types have different needs; fund administrators and loan agents are our main data sources.
* Structures (parallel, master-feeder, SMA, evergreen, CV) change how we must aggregate and avoid double counting.

## Self-check questions

1. Why do private credit market-size estimates range from about $1.5tn to $2.6tn or more? Give two definitional reasons.
2. Which sub-strategies in our vocabulary would you expect to have the shallowest J-curve, and why?
3. A wealth feeder invests in a master fund we also administer. What could go wrong in `gold.firm_aum_quarterly`?
4. What happens economically for the *old* fund when an asset is moved into a continuation vehicle?
5. Which of our vocabularies is closed, and what does that mean for onboarding a real estate fund?

<details><summary>Answers</summary>

1. Inclusion of dry powder (IMF, Preqin) vs assets only; US-domiciled vs global; inclusion of leverage/BDCs/CLOs/insurance balance sheets; AUM vs loans outstanding.
2. `SECONDARIES` and private credit (`DIRECT_LENDING`) — secondaries buy mature assets at a discount and receive early distributions; loans pay interest from the first quarter.
3. NAV double counted (feeder NAV + master NAV) unless the feeder is excluded or looked through.
4. It is a realisation: the old fund receives cash (from new CV investors) for selling LPs, or a rollover for rolling LPs; it records an exit at the CV price.
5. `strategy` is closed; a real estate fund would fail the canonical contract — the model needs a new value (versioned change) before onboarding.
</details>

# Module 03 — Performance Measurement: IRR, Multiples, PME and Benchmarking

> **Private Markets Academy** · Level: intermediate · Reading time: ~60 min
> Prerequisite: [Module 02](02_fund_mechanics.md). Next: [Module 04 — Private credit fundamentals](04_private_credit_fundamentals.md)

## Learning objectives

1. Compute and interpret IRR, TVPI, DPI, RVPI and PIC for a fund from dated cash flows and NAV, and know their sign conventions.
2. Explain the main IRR pitfalls, including the effect of subscription lines, and why multiples and IRR must be read together.
3. Distinguish gross from net returns and quantify fee and carry drag.
4. Calculate KS-PME, Direct Alpha, Long-Nickels PME and PME+ for a small example and explain what each answers.
5. Use quartile benchmarking correctly and list its caveats.
6. Explain time-weighted vs money-weighted returns and the Modified Dietz approximation.
7. Read a value-creation bridge (revenue growth, margin, multiple, deleveraging).
8. Find every metric in `gold.fund_performance_quarterly` and its siblings.

---

## 1. Why private markets measure performance differently

A mutual fund has a daily price; you can compute a time-weighted return (TWR) from it and compare with an index. A private fund has **no market price**, the **GP controls the timing** of when money goes in and comes out, and the investor's money is only partly invested at any time. So the industry relies on **money-weighted** measures (IRR) and **multiples**, and on **public market equivalent (PME)** methods to compare with indices. The GIPS standards permit money-weighted returns precisely when the manager controls external cash flows and the vehicle is closed-end, fixed-life, commitment-based or illiquid [7].

> **In our platform:** every since-inception metric is recomputed at **every** quarter end ("as-of time series") by one engine, `pm_analytics.fund_metrics.performance_summary`, executed in Spark via `pm_analytics.spark_udfs.run_performance_engine`. Grain of `gold.fund_performance_quarterly`: fund × `as_of_date` × `currency_basis` (`LOCAL`/`USD`) × `benchmark_code`. Always filter `currency_basis` and `benchmark_code` (e.g. `benchmark_code = primary_benchmark`) or you will double-count rows — see Q01 in `src/sql/analyst_questions.sql`.

## 2. The multiples

With paid-in **PI** (cumulative contributions, including fees), distributed **D** and residual value **NAV** at as-of date T:

| Metric | Formula | Reads as | Gold column |
|---|---|---|---|
| DPI (distributions to paid-in) | D / PI | Cash actually returned per $ paid in ("realised") | `dpi` |
| RVPI (residual value to paid-in) | NAV / PI | Unrealised value per $ paid in | `rvpi` |
| TVPI (total value to paid-in) | (D + NAV) / PI = DPI + RVPI | Total value created per $ paid in (net) | `tvpi` |
| PIC (paid-in to committed) | PI / Commitment | Deployment progress | `pic` |
| MOIC (multiple on invested capital) | (realised + unrealised) / invested, usually **gross** at deal level | Deal or gross fund multiple | `gross_moic` |

Multiples ignore time: 2.0x over 3 years is excellent, 2.0x over 15 years is poor. IRR ignores scale and reinvestment. Use both, plus DPI, because a high TVPI with a low DPI late in a fund's life is a warning sign that value has not been converted to cash.

> **In our platform:** `paid_in`, `distributed`, `nav`, `total_value`, `net_gain`, `unfunded`, `exposure = nav + unfunded`, `tvpi`, `dpi`, `rvpi`, `pic` in `gold.fund_performance_quarterly` (consumption view `consumption.fund_performance`). For a **portfolio**, multiples must be **ratios of sums**, not averages of ratios — the metric view `semantic.fund_performance_metrics` exposes `Pooled TVPI`, `Pooled DPI`, `Pooled RVPI` that do this correctly.

## 3. IRR

The internal rate of return is the rate *r* that sets the net present value of all dated flows to zero, with NAV treated as a terminal inflow at T:

$$\sum_i \frac{CF_i}{(1+r)^{(t_i - t_0)/365}} + \frac{NAV_T}{(1+r)^{(T-t_0)/365}} = 0$$

Our engine uses Excel XIRR semantics: ACT/365 year fractions, Newton-Raphson with a bisection fallback, and NaN when flows don't change sign (`pm_analytics.cashflows.xirr`). `realized_irr` is the same calculation without the NAV term.

### 3.1 Worked example (used throughout this module)

A fictional fund, *Example Fund I* (commitment 100), as of 31 Dec 2024:

| Date | Contribution | Distribution | Net LP flow | Index level (total return) |
|---|---:|---:|---:|---:|
| 2019-12-31 | 40 | | −40 | 100 |
| 2020-12-31 | 30 | | −30 | 115 |
| 2021-12-31 | 20 | | −20 | 140 |
| 2022-12-31 | | 25 | +25 | 125 |
| 2023-12-31 | | 40 | +40 | 150 |
| 2024-12-31 (NAV) | | | +60 (NAV) | 175 |

Results (verified by running the platform's `performance_summary` on these inputs):

| Metric | Value |
|---|---:|
| Paid-in / Distributed / NAV | 90 / 65 / 60 |
| DPI | 65/90 = **0.72x** |
| RVPI | 60/90 = **0.67x** |
| TVPI | 125/90 = **1.39x** |
| PIC | 90/100 = **0.90**; unfunded = 10; exposure = 70 |
| Net IRR (`irr`) | **9.83%** |
| Realised IRR (`realized_irr`, cash only) | −10.91% |
| Trough of cumulative net cash flow (`trough_net_cash_flow`) | −90 (at 2021-12-31) |

### 3.2 IRR pitfalls

| Pitfall | What happens | Mitigation |
|---|---|---|
| **Timing manipulation** | Early distributions (dividend recaps, quick flips) and late calls inflate IRR permanently, even if the multiple is modest | Always show multiples alongside IRR [80] |
| **Reinvestment assumption** | IRR implicitly assumes interim distributions are reinvested at the IRR; a 60% IRR on a small early exit is not repeatable | Modified IRR (MIRR) or PME |
| **Averaging IRRs** | The average of fund IRRs is not the portfolio IRR | Pool cash flows and compute one IRR (`gold.lp_portfolio_performance_quarterly`) |
| **Early-life noise** | In years 1–3 IRR is dominated by fees and cost-based marks (J-curve) and can be meaningless | Flag "not meaningful" for young funds; quartile ranks are unstable |
| **Multiple / no solutions** | Flows that change sign several times can have several IRRs or none | Engine returns NaN when no sign change; investigate outliers |
| **NAV dependence** | Unrealised NAV is an appraisal (Module 07); IRR inherits its smoothing and bias | Compare `irr` with `realized_irr`; monitor DPI |

### 3.3 Subscription lines and IRR

A subscription line lets the fund invest with borrowed money and call LP capital later. The LP's money is outstanding for a shorter time, so **IRR rises**, but the LP pays interest on the line, so the **multiple falls**. Albertus and Denes estimate an average IRR uplift of about 6.1 percentage points for US buyout funds using lines (2019 working-paper version) [82]. ILPA's 2017 guidance asks GPs to disclose returns with and without the line and to start the preferred return from the date the line is drawn [5]; the 2025 ILPA Performance Template formalises "with and without" fund-level facility reporting [3], and GIPS 2020 requires money-weighted returns with and without the line unless borrowings are repaid within 120 days [7].

**Worked example.** Re-run *Example Fund I* assuming each investment is financed by the line for one year at 6% and called a year later (calls of 42.4, 31.8, 21.2; the 2022 call is netted against the 25 distribution):

| | No line | With line |
|---|---:|---:|
| Net IRR | 9.83% | **11.40%** |
| TVPI | 1.39x | **1.31x** |

The LP is *worse off* in money terms (lower multiple) but the headline IRR is 1.6 points higher.

> **In our platform:** fund-level facilities are modelled in the optional `fund_finance` domain (`fund_financing_facility.facility_type = 'SUBSCRIPTION_LINE'`, `fund_financing_balance.drawn_amount`, `interest_paid`). Our net IRR is computed on LP flows, so it *includes* the line effect. Producing an ILPA-style "without facility" IRR requires replacing LP calls with the underlying investment dates (the gross deal flows in `gold.fund_gross_performance_quarterly` are a starting point).

> **Stakeholder lens (Investment committee / LPs):** "What is the IRR without the sub line?" is now a standard question. If we cannot answer it, say so explicitly rather than presenting the levered IRR alone.

## 4. Gross vs net

* **Gross** returns are computed on the fund's investment-level cash flows (money into and out of portfolio companies or loans) plus their fair value — before management fees, fund expenses and carry.
* **Net** returns are computed on LP-level cash flows (calls and distributions) plus NAV — after everything.

The difference is the **fee and carry drag** ("gross-to-net spread"). For buyout funds it is commonly several IRR points; our catalog notes 4–7 points as a typical buyout range. In credit funds, where gross returns are lower, the same fee load is a much larger *share* of gross return.

> **In our platform:** `gold.fund_gross_performance_quarterly` runs the same engine on deal flows (`silver.fact_investment_transaction`) and loan flows (`silver.fact_loan_transaction`, where non-cash PIK capitalisation and write-offs are excluded from IRR) plus Σ fair value → `gross_irr`, `gross_moic`, `gross_invested`, `gross_realized`, `gross_unrealized_value`. `gold.fund_gross_to_net` adds `irr_gross_net_spread = gross_irr − net_irr`, `multiple_gross_net_spread`, `cumulative_management_fees`, `cumulative_fund_expenses`, `total_carry`, `fees_pct_of_commitment`, `total_cost_pct_of_paid_in`. Query Q03.

> **Pitfall:** gross IRR is not "net IRR plus fees" — the cash-flow dates differ (deal dates vs call dates, sub lines in between), so the spread mixes fee drag and timing effects.

## 5. The J-curve

Early in a fund's life, fees and expenses are paid and investments are held at cost (or written down) before value is created, so cumulative net cash flow and early IRRs are negative; later, distributions bring the curve up — a "J". Two curves are worth distinguishing:

* **Cash-flow J-curve:** cumulative (distributions − contributions) as % of commitment. In *Example Fund I* it troughs at −90 at end-2021 and is still −25 at end-2024 (break-even not yet reached).
* **IRR J-curve:** since-inception IRR by quarter, which typically starts negative and rises.

> **In our platform:** `trough_net_cash_flow`, `trough_date`, `breakeven_date`, `years_to_breakeven`, `capital_duration_years` in `gold.fund_performance_quarterly` (code `fund_metrics.j_curve`, `capital_weighted_duration`), and cumulative curves by `fund_age_quarters` in `gold.fund_cash_flow_jcurve` (view `consumption.fund_jcurve`). Q05. For *Example Fund I*, `capital_duration_years` = 3.22.

## 6. Public Market Equivalents (PME)

PME methods answer: **"Would the LP have done better investing the same cash flows, at the same dates, in a public index?"** All use the index growth factor from each flow date *t* to the as-of date *T*: g_t = I_T / I_t.

For *Example Fund I*: g = 1.75, 1.522, 1.25, 1.40, 1.167. Future value of contributions FV(C) = 40×1.75 + 30×1.522 + 20×1.25 = **140.65**; future value of distributions FV(D) = 25×1.40 + 40×1.167 = **81.67**.

| Method | Idea | Formula | Example result | Gold column |
|---|---|---|---:|---|
| **KS-PME** (Kaplan–Schoar 2005) [70] | Ratio of index-compounded value out vs in | (FV(D) + NAV) / FV(C) | (81.67 + 60)/140.65 = **1.007** | `ks_pme` |
| **Direct Alpha** (Gredil, Griffiths, Stucke) [71] | IRR of index-compounded flows = annualised excess return | XIRR of (D_t − C_t)·g_t with NAV at T | **+0.21% p.a.** (continuous 0.21%) | `direct_alpha`, `direct_alpha_continuous` |
| **LN-PME / ICM** (Long & Nickels 1996) [72] | Invest calls in the index, withdraw distributions; compare IRRs | Terminal value = FV(C) − FV(D) = 58.99; IRR of fund flows with that terminal value | **9.59%** vs fund 9.83% → excess +0.24 pts | `ln_pme_irr`, `ln_pme_nav`, `irr_excess_vs_ln_pme` |
| **PME+** (Rouvinez 2003) [73] | Scale distributions by λ so the index portfolio ends at the fund's NAV | λ = (FV(C) − NAV)/FV(D) = 0.988; IRR of (λD − C) with NAV | **9.61%** | `pme_plus_irr`, `pme_plus_lambda` |
| Index-equivalent IRR | IRR of investing only the contributions in the index | IRR of −C with FV(C) at T | 11.05% | `index_irr_equivalent` |

Interpretation: *Example Fund I* roughly **matched** the index (KS-PME ≈ 1.01, alpha ≈ 0.2% a year) even though its 9.8% IRR "looks" decent. A KS-PME above 1 means outperformance; Direct Alpha is zero exactly when KS-PME = 1. Sorensen and Jagannathan show KS-PME is a theoretically valid measure for an investor with log utility whose wealth is the index (beta of one implied) [75].

> **Pitfall — LN-PME negative NAV:** for a fund that strongly outperforms, FV(C) − FV(D) can go negative and the LN-PME IRR is undefined; our engine returns NaN in that case (`ln_nav > 0` guard). PME+ and Cambridge Associates' mPME (which removes the same *proportion* of the index holding as each distribution is of fund NAV) were designed to avoid this [74].

> **Pitfall — benchmark choice:** a buyout fund benchmarked against large-cap equities, small caps, or technology can flip from out- to under-performing. Our gold table carries one row per benchmark (`primary_benchmark` from `dim_fund` plus the universal `GLOBAL_EQUITY_TR`); Q02 shows robustness across benchmarks. Credit funds should be compared with `LEV_LOAN_TR` or `HY_BOND_TR`, not equities.

> **Pitfall — index data:** PME needs an index level on *every* flow date. `silver.market_index_level_daily` is gap-filled onto a calendar grid (forward fill, `is_filled` flag) so weekend flows join; use **total-return** indices, never price indices.

## 7. Quartile benchmarking

Peer benchmarking compares a fund with funds of the **same strategy and vintage year** from a data provider (e.g. Burgiss/MSCI, Cambridge Associates, Preqin, PitchBook). Quartile 1 is the top 25%.

> **In our platform:** `gold.fund_peer_ranking` joins each fund (LOCAL, primary benchmark row) to `silver.market_peer_benchmark` on `sub_strategy`, `vintage_year`, `as_of_date`; computes `peer_irr_lower_quartile`, `peer_irr_median`, `peer_irr_upper_quartile` (and TVPI/DPI equivalents) via `percentile_approx`, `irr_percentile` (% of peers below the fund), `irr_quartile` (1 if percentile ≥ 75, 2 if ≥ 50, 3 if ≥ 25, else 4), `tvpi_quartile`, `dpi_quartile`, `irr_vs_median`, `peer_count`. Q04.

Caveats every analyst should state:

1. **Too many "top quartile" funds.** Different providers, metrics (IRR vs TVPI), vintage definitions (first close vs first investment) and as-of dates let far more than 25% of funds claim top quartile [78].
2. **Young funds** move between quartiles; rankings before year 4–5 are weak predictors of final outcome.
3. **Persistence has weakened** in buyout: post-2000 buyout funds show little persistence based on information available at fundraising, while venture persistence remains strong [77].
4. **Survivorship and self-reporting bias** in commercial datasets.
5. **Small peer groups** — check `peer_count`; a quartile among five peers is not meaningful.
6. **Quartiles are relative** — a top-quartile fund in a poor vintage can still lose to public markets; pair quartiles with PME.

## 8. Time-weighted vs money-weighted, and Modified Dietz

GIPS defines a **time-weighted return** as one that "negates the effects of external cash flows", and a **money-weighted return** as one that "reflects the change in value and the timing and size of external cash flows" [7].

**Example:** an investor puts 100 into a strategy that returns +20% in year 1 (value 120), then adds 200 (value 320); year 2 returns −10% (value 288).

* TWR = (1.20 × 0.90) − 1 = **+8.0%** over two years (3.9% p.a.) — the manager's skill.
* MWR (IRR of −100, −200, +288) = **−3.0% p.a.** — the investor's actual experience, hurt by adding money before the bad year.

For quarterly returns without daily valuations, **Modified Dietz** approximates a period return by weighting each external flow by the fraction of the period it was invested:

$$R_{MD} = \frac{EMV - BMV - \sum F_i}{BMV + \sum w_i F_i}$$

Example: begin 100, contribution 20 one-third through the quarter (w = 2/3), distribution 10 two-thirds through (w = 1/3), end 115 → (115 − 100 − 10)/(100 + 13.33 − 3.33) = **4.55%**. With the mid-period convention (all w = ½) → 5/105 = **4.76%**.

> **In our platform:** `gold.fund_nav_bridge_quarterly.quarterly_net_return_modified_dietz = net_value_change / (begin_nav + ½·(contributions − distributions))` (mid-period convention); the general function is `pm_analytics.cashflows.modified_dietz(begin, end, flows, weights)` and `chain_link` links periods into a TWR. Credit income/capital attribution in `gold.credit_return_attribution_quarterly` uses the same approach (Module 06). Q06.

> **Stakeholder lens (Finance / Risk):** quarterly TWRs are what asset allocators use to compare private assets with liquid portfolios (volatility, correlation). Because NAVs are appraisal-based and smoothed, private-asset TWR volatility understates true economic risk.

## 9. Value-creation attribution (private equity)

A **value-creation bridge** decomposes the change in a deal's equity value into drivers. For an EBITDA-valued company, with ownership w, revenue R, margin m, multiple x and net debt ND:

* Revenue growth = w·(R₁ − R₀)·m₀·x₀
* Margin expansion = w·R₁·(m₁ − m₀)·x₀
* Multiple expansion = w·EBITDA₁·(x₁ − x₀)
* Deleveraging = w·(ND₀ − ND₁)

**Example** (fictional *Harbor Lane Logistics*): w = 80%; entry R₀ = 200, EBITDA 40 (20% margin), 10.0x, net debt 240 → equity 160; today R₁ = 260, EBITDA 57.2 (22%), 11.0x, net debt 180 → equity 449.2. Fund's share of the gain = 0.8 × 289.2 = **231.36**:

| Driver | Value | Share |
|---|---:|---:|
| Revenue growth | 0.8 × 60 × 0.20 × 10 = 96.00 | 41% |
| Margin expansion | 0.8 × 260 × 0.02 × 10 = 41.60 | 18% |
| Multiple expansion | 0.8 × 57.2 × 1.0 = 45.76 | 20% |
| Deleveraging | 0.8 × 60 = 48.00 | 21% |
| **Total** | **231.36** | 100% |

Academic studies use similar decompositions; e.g. Achleitner et al. attribute roughly one-third of European buyout equity value creation to leverage and two-thirds to operational and market effects [86]. The order of the terms matters (a different order allocates the cross-term differently) — disclose the convention.

> **In our platform:** `pm_analytics.value_creation.value_creation_bridge` → `vc_revenue_growth`, `vc_margin_expansion`, `vc_multiple_expansion`, `vc_deleveraging`, `vc_other` (actual gain − explained: fees, dividends, dilution, FX) in `gold.investment_performance_current` (view `consumption.deal_performance`). Revenue-valued (venture) deals use EV/Revenue and no margin term. Q09.

## 10. What the evidence says (context, not a forecast)

* Kaplan and Schoar found average net buyout fund returns roughly equal to the S&P 500 and strong persistence across a GP's funds [70].
* Harris, Jenkinson and Kaplan, using Burgiss data, found US buyout funds outperformed the S&P 500 by about 20–27% over a fund's life (more than 3% a year; average PME about 1.2) [76].
* Phalippou and Gottschalg, correcting for inflated NAVs of unexited deals and sample bias, estimated net performance about 3% a year *below* the S&P 500 for their sample [79]; Phalippou (2020) argues net PE returns have roughly matched public equity since about 2006 [81].
* For private credit, Munday et al. found credit funds matched or beat leveraged loan, high-yield and BDC indices on a PME basis [87], while Erel, Flanagan and Weisbach find net abnormal returns statistically insignificant once both debt and equity risk factors are used [89].

The lesson for a data team: results depend on **dataset, period, benchmark and method**. Our job is to make every choice explicit and reproducible.

---

## Key takeaways

* Multiples (TVPI, DPI, RVPI) and IRR answer different questions; always show both, and watch DPI as funds age.
* IRR is sensitive to timing; subscription lines raise IRR while lowering multiples. Report with and without facilities where possible.
* Gross vs net = deal flows vs LP flows; the spread is fees, expenses, carry *and* timing.
* PME compares with an index using the fund's own cash-flow timing: KS-PME (ratio), Direct Alpha (annualised excess), LN-PME and PME+ (IRR-based).
* Quartile ranks are relative, provider-dependent and unstable for young funds.
* TWR measures manager skill on a value series; MWR measures investor experience; Modified Dietz approximates TWR from quarterly data.
* All of it is in `gold.fund_performance_quarterly`, `fund_gross_to_net`, `fund_peer_ranking`, `fund_nav_bridge_quarterly` and `investment_performance_current`, computed by one tested engine.

## Self-check questions

1. A fund has PI 80, D 20, NAV 100. Compute DPI, RVPI and TVPI. What story do they tell?
2. Why can't you average TVPIs across funds to get a programme TVPI? Which object in our platform does it correctly?
3. A fund's KS-PME is 0.95 but its IRR is 14%. Explain how this can happen.
4. Why does a subscription line raise IRR but lower TVPI?
5. Which `gold.fund_performance_quarterly` filters must you apply to get one row per fund per quarter?
6. In the Modified Dietz example, why does the mid-period convention give a higher return than exact weights?
7. When is LN-PME undefined, and how does PME+ avoid it?

<details><summary>Answers</summary>

1. DPI 0.25x, RVPI 1.25x, TVPI 1.50x: good paper gains, but most value is unrealised — the key question is whether NAV converts to cash.
2. Averages ignore size; a pooled TVPI is Σ(D + NAV)/ΣPI. Use `semantic.fund_performance_metrics` (`Pooled TVPI`) or compute ratios of sums.
3. Public markets returned more than 14% over the same cash-flow dates (e.g. a strong equity bull market), so the same flows in the index would have produced more value.
4. LP capital is outstanding for less time (higher IRR) but the fund pays interest on the line, reducing total value (lower multiple).
5. `currency_basis = 'LOCAL'` (or `'USD'`) and a single `benchmark_code` (e.g. `= primary_benchmark`).
6. The exact weights give the distribution (an outflow) less weight than ½, so the denominator is larger; with ½ the denominator is 105 instead of 110.
7. When FV(C) − FV(D) ≤ 0, i.e. the index portfolio would be "short" because distributions are large relative to index-grown contributions. PME+ scales distributions by λ so the index portfolio ends exactly at the fund's NAV.
</details>

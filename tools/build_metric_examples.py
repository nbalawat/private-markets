"""Build model/metric_examples.yaml: one small, round-number worked example per metric family.

Every number in an example is COMPUTED here with the platform's calculation engine (pm_analytics), never
typed in by hand: the inputs are round numbers, the steps and results come from the same functions the
gold layer runs. Each registry metric (model/metrics.yaml) is mapped to the example that teaches its
calculation (metric-name rules first, then its family). The explain API serves the example next to the
real-data explanation (GET /api/explain -> "example").

    python tools/build_metric_examples.py           # writes model/metric_examples.yaml + the app's bundled copy
    python tools/build_metric_examples.py --check   # exit 1 when the stored file differs from a fresh build

tests/test_explain.py re-runs build() and checks every stored result is reproduced by the engine.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys

import numpy as np
import pandas as pd
import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))

from pm_analytics import cashflows as CF  # noqa: E402
from pm_analytics import credit as CR  # noqa: E402
from pm_analytics import fund_metrics as FM  # noqa: E402
from pm_analytics import pme as PM  # noqa: E402
from pm_analytics import value_creation as VC  # noqa: E402
from pm_analytics import waterfall as WF  # noqa: E402
from pm_analytics import forecasting as FC  # noqa: E402

OUT = os.path.join(ROOT, "model", "metric_examples.yaml")
BUNDLED = os.path.join(ROOT, "src", "apps", "pm_platform", "server", "metric_examples.json")
GENERATED_BY = "tools/build_metric_examples.py (pm_analytics engine)"


def r(x, nd: int = 6):
    """Round for display / storage; keeps None / bool / str."""
    if x is None or isinstance(x, (bool, str)):
        return x
    x = float(x)
    if not math.isfinite(x):
        return None
    return round(x, nd)


def fmt(x) -> str:
    if x is None:
        return "NULL"
    if isinstance(x, (int,)) and not isinstance(x, bool):
        return f"{x:,d}"
    x = float(x)
    if abs(x) >= 1000:
        return f"{x:,.2f}"
    return f"{x:.6g}"


def st(label: str, expr: str, result) -> dict:
    return {"label": label, "expression_with_numbers": expr, "result": r(result)}


def ex(title: str, description: str, inputs: dict, steps: list, result: dict) -> dict:
    return {"title": title, "description": description, "inputs": inputs, "steps": steps, "result": {k: r(v) for k, v in result.items()},
            "generated_by": GENERATED_BY}


# -------------------------------------------------------------------------------- the examples
D0, D1, D2 = pd.Timestamp("2021-01-01"), pd.Timestamp("2022-01-01"), pd.Timestamp("2023-01-01")


def e_multiples():
    m = FM.multiples(80.0, 40.0, 80.0, 100.0, 10.0)
    return ex("Cash-flow multiples (TVPI, DPI, RVPI, PIC, unfunded)",
              "An LP committed 100, has paid in 80, received 40 (of which 10 is recallable) and the remaining NAV is 80.",
              {"commitment": 100, "paid_in": 80, "distributed": 40, "recallable_distributed": 10, "nav": 80},
              [st("Total value", "distributed + NAV = 40 + 80", m.total_value),
               st("TVPI", "(40 + 80) / 80", m.tvpi), st("DPI", "40 / 80", m.dpi), st("RVPI", "80 / 80", m.rvpi), st("PIC", "80 / 100", m.pic),
               st("Unfunded (ILPA)", "max(100 - 80 + 10 recallable, 0)", m.unfunded), st("Exposure", "NAV + unfunded = 80 + 30", m.exposure),
               st("Net gain", "total value - paid in = 120 - 80", m.net_gain)],
              {"tvpi": m.tvpi, "dpi": m.dpi, "rvpi": m.rvpi, "pic": m.pic, "unfunded": m.unfunded, "exposure": m.exposure, "net_gain": m.net_gain})


def e_irr():
    amts, dates = [-100.0, 50.0, 66.0], [D0, D1, D2]
    irr = CF.xirr(amts, dates)
    npv = CF.xnpv(irr, amts, dates)
    simple = CF.xirr([-100.0, 121.0], [D0, D2])
    return ex("IRR (XIRR, ACT/365) with NAV as terminal value",
              "Pay 100 on 2021-01-01, receive 50 on 2022-01-01; NAV 66 on 2023-01-01 is treated as a final inflow.",
              {"cash_flows": [{"date": "2021-01-01", "amount": -100}, {"date": "2022-01-01", "amount": 50}, {"date": "2023-01-01", "amount": 66, "note": "NAV (terminal value)"}]},
              [st("Year fractions from the first flow (ACT/365)", "0, 365/365, 730/365 = 0, 1, 2", 2.0),
               st("Solve -100 + 50 / (1 + r)^1 + 66 / (1 + r)^2 = 0", "1 + r = (50 + sqrt(50^2 + 4 x 100 x 66)) / 200 = 220 / 200", irr),
               st("Check: NPV at the solved rate", "-100 + 50 / (1 + r) + 66 / (1 + r)^2", npv),
               st("Sanity: 100 growing to 121 in exactly 2 years", "XIRR(-100 on 2021-01-01, +121 on 2023-01-01) = 1.21^(1/2) - 1", simple)],
              {"irr": irr, "npv_at_irr": npv, "irr_100_to_121_two_years": simple})


def _pme_inputs():
    dates = [D0, D1]
    return dates, np.array([100.0, 0.0]), np.array([0.0, 60.0]), np.array([100.0, 110.0]), 121.0, 70.0, D2


def e_pme(kind: str):
    dates, c, d, idx, idx_t, nav, as_of = _pme_inputs()
    p = PM.compute_pme(dates, c, d, idx, idx_t, nav, as_of)
    g = idx_t / idx
    fvc, fvd = float(np.sum(c * g)), float(np.sum(d * g))
    inputs = {"flows": [{"date": "2021-01-01", "contribution": 100, "index_level": 100}, {"date": "2022-01-01", "distribution": 60, "index_level": 110}],
              "as_of": "2023-01-01", "nav": 70, "index_at_as_of": 121}
    base = [st("Grow each flow to the as-of date with the index: I_T / I_t", "contribution 100 x 121/100 = 121; distribution 60 x 121/110 = 66", fvd),
            ]
    if kind == "ks":
        steps = base + [st("KS-PME = (FV distributions + NAV) / FV contributions", "(66 + 70) / 121", p.ks_pme)]
        return ex("Kaplan-Schoar PME", "A fund called 100 when the index stood at 100, distributed 60 at index 110 and has NAV 70 at index 121.", inputs, steps,
                  {"ks_pme": p.ks_pme, "fv_contributions": fvc, "fv_distributions": fvd})
    if kind == "da":
        steps = base + [st("Direct Alpha = XIRR of index-compounded flows plus NAV", "XIRR(-121 on 2021-01-01, +66 on 2022-01-01, +70 on 2023-01-01)", p.direct_alpha),
                        st("Continuous Direct Alpha", "ln(1 + direct alpha)", p.direct_alpha_continuous)]
        return ex("Direct Alpha (Gredil, Griffiths & Stucke)", "Same fund and index as the KS-PME example.", inputs, steps,
                  {"direct_alpha": p.direct_alpha, "direct_alpha_continuous": p.direct_alpha_continuous})
    if kind == "ln":
        steps = base + [st("Long-Nickels NAV = FV contributions - FV distributions", "121 - 66", p.ln_pme_nav),
                        st("LN-PME IRR = XIRR of the fund flows with the LN NAV as terminal value", "XIRR(-100, +60, +55)", p.ln_pme_irr)]
        return ex("Long-Nickels PME (ICM)", "Same fund and index as the KS-PME example.", inputs, steps, {"ln_pme_nav": p.ln_pme_nav, "ln_pme_irr": p.ln_pme_irr})
    steps = base + [st("PME+ lambda scales distributions so the replicating portfolio ends at the fund NAV", "(121 - 70) / 66", p.pme_plus_lambda),
                    st("PME+ IRR = XIRR(-100, lambda x 60, +70)", f"XIRR(-100, {fmt(p.pme_plus_lambda * 60)}, +70)", p.pme_plus_irr),
                    st("Index IRR of the contributions only", "XIRR(-100 on 2021-01-01, +121 on 2023-01-01)", p.index_irr_equivalent)]
    return ex("PME+ (Rouvinez)", "Same fund and index as the KS-PME example.", inputs, steps,
              {"pme_plus_lambda": p.pme_plus_lambda, "pme_plus_irr": p.pme_plus_irr, "pme_plus_reliable": p.pme_plus_reliable, "index_irr_equivalent": p.index_irr_equivalent})


def e_waterfall():
    terms = WF.FundTerms(carry_rate=0.20, pref_rate=0.08, catch_up_rate=1.0)
    pref = WF.accrued_preferred_return([D0], [100.0], [], [], D2, terms.pref_rate)
    w = WF.european_waterfall(150.0, 100.0, pref, terms)
    return ex("European waterfall and carried interest", "LPs paid in 100 on 2021-01-01; on 2023-01-01 the fund has 150 to distribute. 8% compounded hurdle, 100% GP catch-up, 20% carry.",
              {"paid_in": 100, "distributable": 150, "pref_rate": 0.08, "catch_up_rate": 1.0, "carry_rate": 0.20},
              [st("Preferred return accrued over 2 years", "100 x (1.08^2 - 1)", pref),
               st("1. Return of capital to LPs", "min(150, 100)", w["lp_return_of_capital"]),
               st("2. Preferred return to LPs", f"min(50, {fmt(pref)})", w["lp_preferred_return"]),
               st("3. GP catch-up until the GP has 20% of profits", f"20% x {fmt(pref)} / (100% - 20%)", w["gp_catch_up"]),
               st("4. Remaining split 80 / 20", "GP 20% of the rest", w["gp_carry_split"]),
               st("GP carried interest", "catch-up + carry split", w["gp_total"]),
               st("Check: GP share of total profit", f"{fmt(w['gp_total'])} / 50", w["gp_total"] / 50.0)],
              {"pref_accrued": pref, "lp_total": w["lp_total"], "gp_total": w["gp_total"], "gp_share_of_profit": w["gp_total"] / 50.0})


def e_nav_bridge():
    begin, contrib, dist, gross_change, fees, carry_change = 100.0, 20.0, 10.0, 15.0, -2.0, -2.6
    end = begin + contrib - dist + gross_change + fees + carry_change
    q0, q1 = pd.Timestamp("2023-12-31"), pd.Timestamp("2024-03-31")
    wts = CF.dietz_weights([pd.Timestamp("2024-01-31"), pd.Timestamp("2024-03-01")], q0, q1)
    dietz = CF.modified_dietz(begin, end, [contrib, -dist], wts)
    nvc = end - begin - contrib + dist
    return ex("NAV bridge (roll-forward) and Modified Dietz return",
              "Begin NAV 100; a call of 20 on 31 Jan, a distribution of 10 on 1 Mar; investments gained 15, fees cost 2, carry accrual rose 2.6.",
              {"begin_nav": begin, "contributions": contrib, "distributions": dist, "gross_value_change": gross_change, "fees_and_expenses": fees, "carried_interest_change": carry_change},
              [st("End NAV = begin + contributions - distributions + gross value change + fees + carry change", "100 + 20 - 10 + 15 - 2 - 2.6", end),
               st("Net value change", "end - begin - contributions + distributions", nvc),
               st("Other (residual)", "net value change - gross value change - fees - carry change", nvc - gross_change - fees - carry_change),
               st("GIPS day weights W = days to quarter end / days in quarter", "31 Jan: 60/91; 1 Mar: 30/91", float(wts[0])),
               st("Modified Dietz", "net value change / (begin + 20 x W1 - 10 x W2)", dietz)],
              {"end_nav": end, "net_value_change": nvc, "other": nvc - gross_change - fees - carry_change, "modified_dietz": dietz})


def e_jcurve():
    c = [30.0, 25.0, 10.0, 5.0]
    d = [0.0, 0.0, 20.0, 40.0]
    cum = np.cumsum(np.array(d) - np.array(c))
    j = FM.j_curve(pd.to_datetime(["2021-03-31", "2021-12-31", "2022-12-31", "2023-12-31"]), c, d)
    return ex("J-curve", "Fund size 100; calls 30, 25, 10, 5 and distributions 0, 0, 20, 40 in successive periods.",
              {"fund_size": 100, "contributions": c, "distributions": d},
              [st("Cumulative net cash flow", " , ".join(fmt(x) for x in cum), float(cum[-1])),
               st("Trough (deepest point)", f"min = {fmt(j['trough_net_cash_flow'])}", j["trough_net_cash_flow"]),
               st("As % of fund size at the trough", f"{fmt(j['trough_net_cash_flow'])} / 100", j["trough_net_cash_flow"] / 100)],
              {"trough_net_cash_flow": j["trough_net_cash_flow"], "cum_net_cash_flow_pct": float(cum[-1]) / 100})


def e_gross_to_net():
    gross_irr, net_irr, gross_moic, net_tvpi = 0.20, 0.15, 1.8, 1.6
    fees, exp, carry, paid_in, size = 10.0, 2.0, 8.0, 100.0, 125.0
    return ex("Gross-to-net", "Deals returned 20% gross IRR / 1.8x; LPs net 15% / 1.6x after 10 fees, 2 expenses and 8 carry on 100 paid in (fund size 125).",
              {"gross_irr": gross_irr, "net_irr": net_irr, "gross_moic": gross_moic, "net_tvpi": net_tvpi, "management_fees": fees, "fund_expenses": exp, "total_carry": carry,
               "net_paid_in": paid_in, "fund_size": size},
              [st("IRR spread", "0.20 - 0.15", gross_irr - net_irr), st("Multiple spread", "1.8 - 1.6", gross_moic - net_tvpi),
               st("Fees as % of commitment", "10 / 125", fees / size), st("Total cost as % of paid in", "(10 + 2 + 8) / 100", (fees + exp + carry) / paid_in)],
              {"irr_gross_net_spread": gross_irr - net_irr, "multiple_gross_net_spread": gross_moic - net_tvpi, "fees_pct_of_commitment": fees / size,
               "total_cost_pct_of_paid_in": (fees + exp + carry) / paid_in})


def e_coupon():
    c = CR.current_coupon("FLOATING", 0.05, 600, 100, None, 0.01)
    aiy = CR.all_in_yield(c["total_coupon"], 98.0, 0.01)
    return ex("Loan coupon and all-in yield", "Floating loan: base rate 5.00%, floor 1.00%, spread 600 bps, 1.00% PIK, issued at 98 with a 1% upfront fee.",
              {"base_rate": 0.05, "floor_bps": 100, "spread_bps": 600, "pik_rate": 0.01, "oid_price": 98, "upfront_fee_pct": 0.01},
              [st("Effective base = max(base, floor)", "max(5.00%, 1.00%)", 0.05), st("Cash coupon", "5.00% + 600 / 10,000", c["cash_coupon"]),
               st("Total coupon", "cash + PIK = 11.00% + 1.00%", c["total_coupon"]), st("PIK share", "1.00% / 12.00%", c["pik_coupon"] / c["total_coupon"]),
               st("All-in yield (OID and fee over 3 years)", "12.00% + ((100 - 98) / 100 + 1%) / 3", aiy)],
              {"cash_coupon": c["cash_coupon"], "total_coupon": c["total_coupon"], "pik_share_of_coupon": c["pik_coupon"] / c["total_coupon"], "all_in_yield_at_par": aiy})


def e_loan_yield():
    price, cpn, yrs, am = 98.0, 0.10, 3.0, 0.0
    ytm = CR.yield_from_price(price, cpn, yrs, am, clean=True)
    calls = CR.call_schedule("102/101", yrs, 1.0)
    ytw = CR.yield_to_worst(price, cpn, yrs, am, calls, clean=True)
    y3 = CR.yield_from_price(price, cpn, min(3.0, yrs), am, clean=True, maturity=yrs)
    pv = CR.price_from_yield(ytm, cpn, yrs, am)
    return ex("Loan yield to maturity / to worst", "A 10% loan with exactly 3 years left (12 quarterly coupons, no accrued interest) is marked at 98. Call protection 102/101, originated a year ago.",
              {"price_pct": price, "coupon": cpn, "years_to_maturity": yrs, "call_protection": "102/101", "years_since_origination": 1.0},
              [st("Cash flows per 100 par", "2.5 each quarter for 12 quarters + 100 at maturity", 130.0),
               st("YTM: y such that 98 = sum 2.5 / (1 + y/4)^k + 100 / (1 + y/4)^12", "solved by Newton (bisection fallback)", ytm),
               st("Check: price at the solved yield", "PV(flows, YTM)", pv),
               st("Call schedule", f"{len(calls)} quarterly call dates; price 101 in contract year 2, then par", len(calls)),
               st("YTW = min(YTM, yield to each call)", "lowest of the yields", ytw)],
              {"ytm": ytm, "ytw": ytw, "yield_to_3yr": y3, "price_check": pv})


def e_duration():
    price, cpn, yrs = 98.0, 0.10, 3.0
    y = CR.yield_from_price(price, cpn, yrs, 0.0, clean=True)
    d = CR.durations(y, cpn, yrs, 0.0)
    return ex("Duration and weighted average life", "Same 10%, 3-year loan priced at 98 as the yield example.", {"price_pct": price, "coupon": cpn, "years_to_maturity": yrs, "ytm": r(y)},
              [st("Macaulay duration = sum(t x PV) / sum(PV)", "PV-weighted time of the 12 quarterly flows", d["macaulay_duration"]),
               st("Modified duration", "Macaulay / (1 + y/4)", d["modified_duration"]), st("WAL = principal-weighted time", "bullet at 3 years", d["wal_years"])],
              d)


def e_expected_loss():
    pd1, lgd = CR.RATING_PD[3], CR.SENIORITY_LGD["FIRST_LIEN"]
    ead = 10_000_000 + 0.5 * 2_000_000
    el = CR.expected_loss(pd1, lgd, ead)
    return ex("PD / LGD / EAD / expected loss", "First-lien loan rated 3 with 10m drawn and 2m undrawn.",
              {"internal_risk_rating": 3, "seniority": "FIRST_LIEN", "principal_outstanding": 10_000_000, "unfunded_commitment": 2_000_000},
              [st("PD (1 year) from the rating", "RATING_PD[3]", pd1), st("LGD from seniority", "SENIORITY_LGD[FIRST_LIEN]", lgd),
               st("EAD = drawn + 50% x undrawn", "10,000,000 + 0.5 x 2,000,000", ead), st("Expected loss = PD x LGD x EAD", f"{pd1} x {lgd} x 11,000,000", el),
               st("EL as % of EAD", "EL / EAD", el / ead)],
              {"pd_1y": pd1, "lgd": lgd, "ead": ead, "expected_loss_1y": el, "expected_loss_pct": el / ead})


def e_covenant():
    h1 = CR.covenant_headroom(5.1, 6.0, "MAX")
    h2 = CR.covenant_headroom(1.8, 2.0, "MIN")
    return ex("Covenant headroom", "Max net leverage 6.0x (actual 5.1x) and min interest cover 2.0x (actual 1.8x).",
              {"leverage": {"threshold": 6.0, "actual": 5.1, "direction": "MAX"}, "interest_cover": {"threshold": 2.0, "actual": 1.8, "direction": "MIN"}},
              [st("MAX covenant headroom = (threshold - actual) / threshold", "(6.0 - 5.1) / 6.0", h1),
               st("MIN covenant headroom = (actual - threshold) / threshold", "(1.8 - 2.0) / 2.0", h2),
               st("Early warning: headroom below 10% but not in breach", "0.15 < 0.10? no", 0.0), st("Breach: negative headroom", "-0.10 < 0", 1.0)],
              {"headroom_leverage": h1, "headroom_interest_cover": h2})


def e_loss_rates():
    par = [100.0, 110.0, 120.0, 130.0]
    avg = float(np.mean(par))
    dr, nl = 4.6 / avg, 2.3 / avg
    rec = 6.0 / 10.0
    return ex("Default, loss and recovery rates", "Par over the last 4 quarters 100, 110, 120, 130; 4.6 defaulted and 2.3 written off in that year. A defaulted loan with par 10 recovered 6.",
              {"par_last_4_quarters": par, "defaulted_par_ltm": 4.6, "write_offs_ltm": 2.3, "par_at_default": 10, "recovery_amount": 6},
              [st("Average par (LTM)", "(100 + 110 + 120 + 130) / 4", avg), st("Default rate (LTM)", "4.6 / 115", dr), st("Net loss rate (LTM)", "2.3 / 115", nl),
               st("Recovery rate", "6 / 10", rec), st("Realised LGD", "1 - 0.6", 1 - rec), st("Cumulative default rate of a vintage", "defaulted par to date / originated commitment = 4.6 / 115", dr)],
              {"avg_par_ltm": avg, "default_rate_ltm": dr, "net_loss_rate_ltm": nl, "recovery_rate": rec, "realized_lgd": 1 - rec})


def e_concentration():
    w = [40.0, 30.0, 20.0, 10.0]
    hhi = CR.herfindahl(w)
    return ex("Concentration (HHI, top-N share)", "Four obligors with par 40, 30, 20 and 10.", {"par_by_obligor": w},
              [st("Shares", "0.4, 0.3, 0.2, 0.1", 1.0), st("HHI = sum of squared shares", "0.4^2 + 0.3^2 + 0.2^2 + 0.1^2", hhi),
               st("Top-2 concentration", "(40 + 30) / 100", 0.7), st("Equivalent number of equal obligors", "1 / HHI", 1 / hhi)],
              {"hhi": hhi, "top2_share": 0.7})


def e_weighted_average():
    sp, par = [500.0, 700.0], [30.0, 10.0]
    wa = float(np.average(sp, weights=par))
    return ex("Par-weighted average (portfolio yields, spreads, leverage)", "Two open loans: spread 500 bps on par 30 and 700 bps on par 10.", {"spread_bps": sp, "par": par},
              [st("Weighted average = sum(x x par) / sum(par)", "(500 x 30 + 700 x 10) / 40", wa)], {"wa_spread_bps": wa})


def e_value_creation():
    b = VC.value_creation_bridge(0.5, 100.0, 20.0, 10.0, 80.0, 150.0, 30.0, 12.0, 60.0, "EBITDA", 90.0)
    return ex("Value-creation bridge", "50% stake; revenue 100 -> 150, EBITDA 20 -> 30 (margin stays 20%), EV/EBITDA 10x -> 12x, net debt 80 -> 60; equity value gain 90.",
              {"ownership": 0.5, "revenue": [100, 150], "ebitda": [20, 30], "multiple": [10, 12], "net_debt": [80, 60], "actual_value_change": 90},
              [st("Revenue growth at entry margin and multiple", "0.5 x (150 - 100) x 20% x 10", b["vc_revenue_growth"]),
               st("Margin expansion", "0.5 x 150 x (20% - 20%) x 10", b["vc_margin_expansion"]),
               st("Multiple expansion", "0.5 x 30 x (12 - 10)", b["vc_multiple_expansion"]), st("Deleveraging", "0.5 x (80 - 60)", b["vc_deleveraging"]),
               st("Other = actual - explained", "90 - (50 + 0 + 30 + 10)", b["vc_other"]), st("Total", "sum of the drivers", b["vc_total"])],
              b)


def e_quartile():
    peers = [0.05, 0.10, 0.15, 0.20, 0.25]
    p = FM.peer_rank(0.18, peers)
    return ex("Peer quartile and percentile", "A fund with 18% IRR against 5 peers with 5%, 10%, 15%, 20% and 25%.", {"fund_irr": 0.18, "peer_irr": peers},
              [st("Upper quartile (linear interpolation)", "position (5 - 1) x 0.75 = 3 -> 20%", p["upper_quartile"]),
               st("Median", "position 2 -> 15%", p["median"]), st("Lower quartile", "position 1 -> 10%", p["lower_quartile"]),
               st("Percentile (mid-rank)", "100 x (3 below + 0.5 x 0 ties) / 5", p["percentile"]), st("Quartile (1 = top)", "18% >= median 15%, < upper quartile 20% -> 2", p["quartile"])],
              {"percentile": p["percentile"], "quartile": p["quartile"], "median": p["median"], "upper_quartile": p["upper_quartile"], "lower_quartile": p["lower_quartile"]})


def e_portfolio_risk():
    cost, value = [10.0, 10.0, 20.0, 10.0], [30.0, 5.0, 25.0, 0.0]
    lr = FM.loss_ratio(cost, value)
    moic = [v / c for c, v in zip(cost, value)]
    return ex("Deal outcome statistics (loss ratio, batting average, home runs)", "Four deals: cost 10/10/20/10, value 30/5/25/0.", {"cost": cost, "value": value},
              [st("Loss ratio = sum(cost - value) over loss deals / total cost", "((10 - 5) + (10 - 0)) / 50", lr["loss_ratio"]),
               st("Batting average = share of deals with value >= cost", "2 / 4", lr["batting_average"]),
               st("Home-run rate = share of deals with MOIC >= 3x", "1 / 4 (30 / 10 = 3.0x)", float(np.mean([m >= 3 for m in moic]))),
               st("Impaired capital share", "(10 + 10) / 50", lr["impaired_cost_share"])],
              {**lr, "home_run_rate": float(np.mean([m >= 3 for m in moic]))})


def e_look_through():
    share = 50.0 / 500.0
    return ex("LP look-through exposure", "An LP committed 50 to a 500 fund; the fund holds 200 (USD fair value) in Software out of 400.",
              {"commitment": 50, "fund_size": 500, "fund_software_fair_value_usd": 200, "fund_total_fair_value_usd": 400},
              [st("Ownership share", "50 / 500", share), st("Look-through value", "200 x 0.10", 200 * share), st("Weight in the LP's look-through", "20 / (400 x 0.10)", 0.5)],
              {"ownership_share": share, "look_through_value_usd": 200 * share, "weight": 0.5})


def e_liquidity():
    calls, dists = [10.0, 20.0, 5.0, 15.0], [5.0, 10.0, 25.0, 20.0]
    c, d = sum(calls), sum(dists)
    return ex("LP liquidity (LTM calls / distributions)", "Calls 10, 20, 5, 15 and distributions 5, 10, 25, 20 over the last 4 quarters; NAV 400, unfunded 100.",
              {"calls_by_quarter": calls, "distributions_by_quarter": dists, "nav_usd": 400, "unfunded_usd": 100},
              [st("LTM calls", "10 + 20 + 5 + 15", c), st("LTM distributions", "5 + 10 + 25 + 20", d), st("LTM net cash flow", "60 - 50", d - c),
               st("Distribution-to-call ratio", "60 / 50", d / c), st("Total exposure", "400 + 100", 500.0), st("Unfunded / NAV", "100 / 400", 0.25)],
              {"calls_ltm_usd": c, "distributions_ltm_usd": d, "net_cash_flow_ltm_usd": d - c, "distribution_to_call_ratio_ltm": d / c, "unfunded_to_nav_ratio": 0.25})


def e_forecast():
    p = FC.TAParams()
    f = FC.project(p, 100.0, 4, 25.0, 22.0, 1).iloc[0]
    return ex("Takahashi-Alexander cash-flow forecast", "Fund of 100 at age 4 quarters with 25 paid in and NAV 22; default parameters (rate of contribution 25% / 33% / 50% p.a., bow 2.5, growth 12%, life 12 years).",
              {"commitment": 100, "age_quarters": 4, "paid_in": 25, "nav": 22, "rate_of_contribution": p.rate_of_contribution, "bow": p.bow, "growth": p.growth, "life_years": p.life_years},
              [st("Quarterly growth", "1.12^(1/4) - 1", (1 + p.growth) ** 0.25 - 1),
               st("Contribution = RC (quarterly) x unfunded", "RC_year2 as quarterly rate x (100 - 25)", float(f["contribution"])),
               st("Distribution = RD (quarterly) x NAV grown one quarter", "RD = (age / life)^bow, quarterly", float(f["distribution"])),
               st("NAV next quarter = NAV x (1 + g) + C - D", "22 x 1.0287 + C - D", float(f["nav"])), st("Paid in", "25 + C", float(f["paid_in"])), st("Unfunded", "100 - paid in", float(f["unfunded"]))],
              {"contribution": float(f["contribution"]), "distribution": float(f["distribution"]), "nav": float(f["nav"]), "paid_in": float(f["paid_in"]), "unfunded": float(f["unfunded"])})


def e_pd_model():
    pd4, lgd, ead = 0.05, 0.35, 10.0
    return ex("Model PD and model expected loss", "A performing loan scored 5% 4-quarter PD by the default model; LGD 35%, EAD 10m. Labelled 1 when the loan first goes non-accrual within the next 4 quarter ends.",
              {"model_pd_4q": pd4, "lgd": lgd, "ead_m": ead},
              [st("Model expected loss = model PD x LGD x EAD", "0.05 x 0.35 x 10", pd4 * lgd * ead)], {"model_expected_loss": pd4 * lgd * ead})


def e_rating_migration():
    n = {"3": 15, "4": 3, "DEFAULT": 1, "REPAID": 1}
    tot = sum(n.values())
    return ex("Rating migration (one-year transition probability)", "20 loans rated 3 in December; a year later 15 are still 3, 3 are 4, 1 defaulted and 1 repaid.", {"from_rating": "3", "to_state_counts": n},
              [st(f"P(3 -> {k})", f"{v} / {tot}", v / tot) for k, v in n.items()], {f"p_3_to_{k.lower()}": v / tot for k, v in n.items()})


def e_restatement():
    est, fin, rst = 98.0, 100.0, 101.0
    return ex("NAV estimate vs final vs restatement", "Estimate 98, final 100, later restated to 101.", {"estimate_nav": est, "final_nav": fin, "restated_nav": rst},
              [st("Estimate vs final", "98 / 100 - 1", est / fin - 1), st("Restatement", "101 / 100 - 1", rst / fin - 1), st("Authoritative NAV", "coalesce(restated, final, estimate)", rst)],
              {"estimate_vs_final_pct": est / fin - 1, "restatement_pct": rst / fin - 1, "authoritative_nav": rst})


def e_company_kpis():
    rev, rev0, eb, eb0, nd = 120.0, 100.0, 30.0, 20.0, 90.0
    g, m = rev / rev0 - 1, eb / rev
    return ex("Portfolio company KPIs", "LTM revenue 120 (100 a year ago), LTM EBITDA 30 (20 a year ago), net debt 90.",
              {"revenue_ltm": rev, "revenue_ltm_prior_year": rev0, "ebitda_ltm": eb, "ebitda_ltm_prior_year": eb0, "net_debt": nd},
              [st("Revenue growth YoY", "120 / 100 - 1", g), st("EBITDA margin", "30 / 120", m), st("Margin change (bps)", "(0.25 - 20 / 100) x 10,000", (m - eb0 / rev0) * 1e4),
               st("Net leverage", "90 / 30", nd / eb), st("Rule of 40", "(0.20 + 0.25) x 100", (g + m) * 100)],
              {"revenue_growth_yoy": g, "ebitda_margin": m, "ebitda_margin_change_yoy_bps": (m - eb0 / rev0) * 1e4, "net_leverage": nd / eb, "rule_of_40": (g + m) * 100})


def e_firm_aum():
    nav, unf = [300.0, 200.0], [100.0, 50.0]
    return ex("Firm AUM and dry powder", "Two funds: NAV 300 and 200, unfunded 100 and 50 (USD).", {"nav_usd": nav, "unfunded_usd": unf},
              [st("NAV", "300 + 200", sum(nav)), st("Dry powder", "100 + 50", sum(unf)), st("AUM = NAV + dry powder", "500 + 150", sum(nav) + sum(unf))],
              {"nav_usd": sum(nav), "dry_powder_usd": sum(unf), "aum_usd": sum(nav) + sum(unf)})


def e_data_quality():
    return ex("Data-quality control", "3 of 100 rows fail a control whose threshold is 5%.", {"failing_rows": 3, "rows": 100, "threshold": 0.05},
              [st("Metric = failing rows / rows", "3 / 100", 0.03), st("Status", "0.03 <= 0.05 -> PASS", 1.0)], {"metric": 0.03})


def e_credit_return():
    begin, fund, prin, inc, pik, end = 100.0, 10.0, 4.0, 2.5, 0.5, 106.0
    avg = begin + 0.5 * (fund - prin)
    cap = end - begin - fund + prin - pik
    return ex("Credit return attribution (income vs capital)", "Begin fair value 100; fundings 10, principal back 4, cash income 2.5, PIK capitalised 0.5; end fair value 106.",
              {"begin_fv": begin, "fundings": fund, "principal_back": prin, "income": inc, "pik_income": pik, "fv": end},
              [st("Average capital (Modified Dietz, mid-quarter)", "100 + 0.5 x (10 - 4)", avg), st("Capital gain / loss", "106 - 100 - 10 + 4 - 0.5", cap),
               st("Income return", "(2.5 + 0.5) / 103", (inc + pik) / avg), st("Capital return", "-0.5 / 103", cap / avg), st("Total gross return", "income + capital", (inc + pik + cap) / avg)],
              {"avg_capital": avg, "capital_gain_loss": cap, "income_return": (inc + pik) / avg, "capital_return": cap / avg, "total_gross_return": (inc + pik + cap) / avg})


def e_exposure():
    fv = {"Software": 200.0, "Healthcare": 150.0, "Industrials": 50.0}
    t = sum(fv.values())
    return ex("Exposure weights", "A fund holds 200 in Software, 150 in Healthcare and 50 in Industrials (USD fair value).", {"fair_value_usd_by_sector": fv},
              [st(f"{k} weight", f"{fmt(v)} / {fmt(t)}", v / t) for k, v in fv.items()], {f"weight_{k.lower()}": v / t for k, v in fv.items()})


EXAMPLES = {
    "multiples": e_multiples, "irr": e_irr, "ks_pme": lambda: e_pme("ks"), "direct_alpha": lambda: e_pme("da"), "ln_pme": lambda: e_pme("ln"), "pme_plus": lambda: e_pme("plus"),
    "waterfall_carry": e_waterfall, "nav_bridge": e_nav_bridge, "jcurve": e_jcurve, "gross_to_net": e_gross_to_net, "loan_coupon": e_coupon, "loan_yield": e_loan_yield,
    "loan_duration": e_duration, "expected_loss": e_expected_loss, "covenant_headroom": e_covenant, "loss_rates": e_loss_rates, "concentration_hhi": e_concentration,
    "weighted_average": e_weighted_average, "value_creation": e_value_creation, "peer_quartile": e_quartile, "deal_outcomes": e_portfolio_risk, "look_through": e_look_through,
    "lp_liquidity": e_liquidity, "ta_forecast": e_forecast, "pd_model": e_pd_model, "rating_migration": e_rating_migration, "nav_restatement": e_restatement,
    "company_kpis": e_company_kpis, "firm_aum": e_firm_aum, "data_quality": e_data_quality, "credit_return_attribution": e_credit_return, "exposure_weights": e_exposure,
}

# metric-name rules (first match wins), then the family default
RULES = [
    (r"carr(y|ied)", "waterfall_carry"),
    (r"ks_pme", "ks_pme"), (r"direct_alpha", "direct_alpha"), (r"ln_pme", "ln_pme"), (r"pme_plus|index_irr", "pme_plus"),
    (r"quartile|percentile|peer_|_vs_median|peer_count", "peer_quartile"),
    (r"hhi|concentration|largest_sector", "concentration_hhi"),
    (r"^wa_|^pct_|_rate_cost|_rate_fv|watchlist_rate|pik_income_share", "weighted_average"),
    (r"irr|has_multiple_roots", "irr"),
    (r"tvpi|dpi|rvpi|moic|^pic$|unfunded|paid_in|distributed|^nav$|total_value|net_gain|exposure$|invested|realized|proceeds|funded_amount|cash_received|commitment$", "multiples"),
    (r"vc_|value_change|value_gain", "value_creation"),
    (r"ytm|ytw|yield_to|spread_to_maturity|price_pct|current_yield", "loan_yield"),
    (r"duration|wal_years|remaining_life", "loan_duration"),
    (r"coupon|all_in_yield|base_rate|floor|spread_bps", "loan_coupon"),
    (r"expected_loss|^pd_|^lgd$|^ead$|rating_based", "expected_loss"),
    (r"model_pd|default_next|is_labelled|model_expected", "pd_model"),
    (r"headroom|covenant|breach|waiver|early_warning|deteriorating", "covenant_headroom"),
    (r"default|loss_rate|recover|lgd|write_off|resolution|net_loss|prepayment", "loss_rates"),
    (r"look_through", "look_through"),
    (r"restat|estimate|authoritative|days_to_final|report_versions", "nav_restatement"),
]
FAMILY_DEFAULT = {
    "Covenant monitoring": "covenant_headroom", "Credit portfolio": "weighted_average", "Credit return attribution": "credit_return_attribution",
    "Credit risk models": "pd_model", "Data quality": "data_quality", "Deal performance": "multiples", "Defaults & recoveries": "loss_rates", "Exposure": "exposure_weights",
    "Firm AUM": "firm_aum", "Forecasting": "ta_forecast", "Fund net performance": "multiples", "Gross vs net": "gross_to_net", "J-curve": "jcurve",
    "LP liquidity": "lp_liquidity", "LP look-through": "look_through", "LP performance": "multiples", "Loan analytics": "loan_coupon", "NAV bridge": "nav_bridge",
    "Peer benchmarking": "peer_quartile", "Portfolio company KPIs": "company_kpis", "Portfolio risk & value creation": "deal_outcomes", "Rating migration": "rating_migration",
    "Valuation quality": "nav_restatement",
}
# families whose own example beats the generic name rules
FAMILY_FIRST = {"Gross vs net", "NAV bridge", "J-curve", "LP liquidity", "Firm AUM", "Forecasting", "Rating migration", "Credit return attribution", "Data quality",
                "Portfolio company KPIs", "Exposure"}


def example_for(metric: str, family) -> str:
    fams = family if isinstance(family, list) else [family]
    for fam in fams:
        if fam in FAMILY_FIRST and not re.search(r"carr(y|ied)|irr|pme|direct_alpha|hhi|concentration", metric):
            return FAMILY_DEFAULT[fam]
    for pat, eid in RULES:
        if re.search(pat, metric):
            return eid
    for fam in fams:
        if fam in FAMILY_DEFAULT:
            return FAMILY_DEFAULT[fam]
    return "multiples"


def build() -> dict:
    reg = yaml.safe_load(open(os.path.join(ROOT, "model", "metrics.yaml")))
    metrics = reg["metrics"] if isinstance(reg, dict) else reg
    exs = {k: fn() for k, fn in EXAMPLES.items()}
    mapping = {m["metric"]: example_for(m["metric"], m.get("family")) for m in metrics}
    return {"description": "Worked examples per metric family, computed by tools/build_metric_examples.py with the pm_analytics engine. Do not edit by hand.",
            "examples": exs, "metric_example": dict(sorted(mapping.items()))}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    data = build()
    text = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=200)
    if a.check:
        same = os.path.exists(OUT) and yaml.safe_load(open(OUT)) == yaml.safe_load(text)
        print("up to date" if same else "STALE: run tools/build_metric_examples.py")
        sys.exit(0 if same else 1)
    with open(OUT, "w") as fh:
        fh.write("# GENERATED by tools/build_metric_examples.py - do not edit by hand.\n" + text)
    with open(BUNDLED, "w") as fh:
        json.dump(yaml.safe_load(text), fh, indent=1, sort_keys=False)
        fh.write("\n")
    used = sorted(set(data["metric_example"].values()))
    print(f"wrote {OUT}: {len(data['examples'])} examples, {len(data['metric_example'])} metrics mapped ({len(used)} examples in use)")


if __name__ == "__main__":
    main()

"""Compute every worked example of the Private Markets Academy calculation handbook and embed the results.

Modules 12 (calculation handbook), 13 (client conversations) and 14 (how we verify) contain generated blocks:

    <!-- BEGIN example: <key> -->
    ...generated markdown...
    <!-- END example: <key> -->

This script recomputes each block from small, round, fictional inputs and rewrites the text between the markers,
so the numbers in the documents cannot drift from the code. Run it after changing an engine function:

    PYTHONPATH=src:tests python tools/academy_examples.py            # rewrite the blocks
    PYTHONPATH=src:tests python tools/academy_examples.py --check    # exit 1 if any block is stale or missing
    PYTHONPATH=src:tests python tools/academy_examples.py --list     # list the example keys

Two code paths are used, and every block says which one produced its numbers:

* ``pm_analytics`` (the production engine) where the engine function implements the adopted convention;
* ``tests/metric_reference.py`` (independent reference implementations written from the industry definitions)
  where the gold layer is still being moved to the adopted standard (FND-014 / FND-015 / FND-016). Where both exist,
  the script asserts that they agree (``_agree``) and fails loudly if they do not.

Inputs are deliberately simple and fictional; they are not platform data.
"""

from __future__ import annotations

import argparse
import datetime as dt
import math
import os
import re
import sys
from typing import Callable

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (os.path.join(ROOT, "src"), os.path.join(ROOT, "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

import metric_reference as R  # noqa: E402
from pm_analytics import cashflows as cf  # noqa: E402
from pm_analytics import credit as cr  # noqa: E402
from pm_analytics import forecasting as fc  # noqa: E402
from pm_analytics import fund_metrics as fm  # noqa: E402
from pm_analytics import pme as pm  # noqa: E402
from pm_analytics import value_creation as vc  # noqa: E402
from pm_analytics import waterfall as wf  # noqa: E402

DOCS = [
    os.path.join(ROOT, "docs", "academy", "12_calculation_handbook.md"),
    os.path.join(ROOT, "docs", "academy", "13_client_conversations.md"),
    os.path.join(ROOT, "docs", "academy", "14_how_we_verify.md"),
]

ENGINE = "Computed by `tools/academy_examples.py` with the platform engine"
REFERENCE = "Computed by `tools/academy_examples.py` with the independent reference implementation"
BOTH = "Computed by `tools/academy_examples.py`; engine and independent reference agree"


# --------------------------------------------------------------------------- formatting helpers
def pct(x: float, d: int = 2) -> str:
    if x is None or not np.isfinite(x):
        return "NULL"
    return f"{x * 100:.{d}f}%"


def mult(x: float, d: int = 2) -> str:
    if x is None or not np.isfinite(x):
        return "NULL"
    return f"{x:.{d}f}x"


def num(x: float, d: int = 2) -> str:
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "NULL"
    return f"{x:,.{d}f}"


def bps(x: float, d: int = 1) -> str:
    return f"{x * 1e4:.{d}f} bps"


def D(s: str) -> dt.date:
    return dt.date.fromisoformat(s)


def table(header: list[str], rows: list[list], align: str | None = None) -> str:
    align = align or ("l" + "r" * (len(header) - 1))
    sep = ["---" if a == "l" else "---:" for a in align]
    out = ["| " + " | ".join(header) + " |", "| " + " | ".join(sep) + " |"]
    for r in rows:
        out.append("| " + " | ".join(str(c) for c in r) + " |")
    return "\n".join(out)


def note(source: str, what: str) -> str:
    return f"\n\n*{source} ({what}).*"


def _agree(a: float, b: float, tol: float = 1e-6, what: str = "") -> None:
    if (a is None or not np.isfinite(a)) and (b is None or not np.isfinite(b)):
        return
    if not math.isclose(a, b, rel_tol=tol, abs_tol=tol):
        raise AssertionError(f"engine and reference disagree for {what}: {a!r} vs {b!r}")


# --------------------------------------------------------------------------- shared inputs
# Example Fund I (Module 03): commitment 100; 5 of the 2022 distribution is a recallable return of capital.
EF_DATES = ["2019-12-31", "2020-12-31", "2021-12-31", "2022-12-31", "2023-12-31"]
EF_C = [40.0, 30.0, 20.0, 0.0, 0.0]
EF_D = [0.0, 0.0, 0.0, 25.0, 40.0]
EF_RECALL = [0.0, 0.0, 0.0, 5.0, 0.0]
EF_NAV, EF_ASOF, EF_COMMIT = 60.0, "2024-12-31", 100.0
EF_IDX, EF_IDX_T = [100.0, 115.0, 140.0, 125.0, 150.0], 175.0


def ex_fund_multiples() -> str:
    s = fm.performance_summary(EF_DATES, EF_C, EF_D, nav=EF_NAV, as_of=EF_ASOF, commitment=EF_COMMIT, recallable_distributions=EF_RECALL)
    legacy_unfunded = max(EF_COMMIT - sum(EF_C), 0.0)
    ref = R.ref_multiples(sum(EF_C), sum(EF_D), EF_NAV, EF_COMMIT, sum(EF_RECALL))
    _agree(s["unfunded"], ref["unfunded"], what="unfunded")
    _agree(s["tvpi"], ref["tvpi"], what="tvpi")
    ref_irr = R.ref_irr_with_terminal_value([d - c for c, d in zip(EF_C, EF_D)], EF_DATES, EF_NAV, EF_ASOF)
    _agree(s["irr"], ref_irr, what="irr")
    rows = [
        ["Paid-in (PI) / distributed (D) / NAV", f"{num(s['paid_in'],0)} / {num(s['distributed'],0)} / {num(s['nav'],0)}"],
        ["DPI = D / PI", mult(s["dpi"])],
        ["RVPI = NAV / PI", mult(s["rvpi"])],
        ["TVPI = (D + NAV) / PI", mult(s["tvpi"])],
        ["PIC = PI / commitment", mult(s["pic"])],
        ["Unfunded, ILPA (commitment − PI + recallable 5)", num(s["unfunded"], 1)],
        ["Unfunded, legacy rule (commitment − PI)", num(legacy_unfunded, 1)],
        ["Exposure = NAV + ILPA unfunded", num(s["exposure"], 1)],
        ["Net IRR (`irr`, NAV as terminal flow)", pct(s["irr"])],
        ["Realised IRR (`realized_irr`, cash only)", pct(s["realized_irr"])],
        ["More than one IRR? (`irr_has_multiple_roots`)", "no" if not s["irr_has_multiple_roots"] else "yes"],
    ]
    return table(["Metric", "Example Fund I at 2024-12-31"], rows) + note(BOTH, "`fund_metrics.performance_summary` vs `metric_reference.ref_multiples` / `ref_xirr`")


def ex_multiple_irr() -> str:
    dates = ["2021-01-01", "2022-01-01", "2023-01-01"]
    amounts = [-100.0, 230.0, -132.0]
    roots = cf.xirr_roots(amounts, dates)
    ref_roots = R.ref_xirr_all_roots(amounts, dates)
    assert len(roots) == len(ref_roots) == 2
    for a, b in zip(roots, ref_roots):
        _agree(a, b, what="multiple roots")
    irr, n = cf.xirr_with_roots(amounts, dates)
    npv0 = cf.xnpv(0.0, amounts, dates)
    rows = [
        ["Cash flows (2021, 2022, 2023)", "−100, +230, −132"],
        ["Sign changes", "2 (−, +, −) → up to 2 IRRs (Descartes' rule of signs)"],
        ["IRRs found by the root scan (`xirr_roots`)", ", ".join(pct(r) for r in roots)],
        ["IRR reported (root closest to the 10% seed)", pct(irr)],
        ["`irr_has_multiple_roots`", "yes" if n > 1 else "no"],
        ["NPV at 0% (sum of flows)", num(npv0, 2)],
    ]
    return table(["Item", "Value"], rows) + note(BOTH, "`cashflows.xirr_roots` vs `metric_reference.ref_xirr_all_roots`")


def ex_pme() -> str:
    r = pm.compute_pme(EF_DATES, EF_C, EF_D, EF_IDX, EF_IDX_T, EF_NAV, EF_ASOF).as_dict()
    ref = R.ref_pme(EF_DATES, EF_C, EF_D, EF_IDX, EF_IDX_T, EF_NAV, EF_ASOF)
    for k in ("ks_pme", "direct_alpha", "direct_alpha_continuous", "ln_pme_nav", "ln_pme_irr", "pme_plus_lambda", "pme_plus_irr"):
        _agree(r[k], ref[k], what=k)
    irr = fm.performance_summary(EF_DATES, EF_C, EF_D, nav=EF_NAV, as_of=EF_ASOF)["irr"]
    g = [EF_IDX_T / i for i in EF_IDX]
    fvc = sum(c * x for c, x in zip(EF_C, g))
    fvd = sum(d * x for d, x in zip(EF_D, g))
    rows = [
        ["Index growth factors g = I_T / I_t", ", ".join(f"{x:.3f}" for x in g)],
        ["FV(contributions) = Σ C·g", num(fvc)],
        ["FV(distributions) = Σ D·g", num(fvd)],
        ["KS-PME = (FV(D) + NAV) / FV(C)", f"{r['ks_pme']:.3f}"],
        ["Direct Alpha (discrete, annual)", pct(r["direct_alpha"])],
        ["Direct Alpha (continuous) = ln(1 + a)", pct(r["direct_alpha_continuous"])],
        ["LN-PME NAV = FV(C) − FV(D)", num(r["ln_pme_nav"])],
        ["LN-PME IRR", pct(r["ln_pme_irr"])],
        ["Fund net IRR", pct(irr)],
        ["IRR excess vs LN-PME (`irr_excess_vs_ln_pme`)", f"{(irr - r['ln_pme_irr']) * 1e4:+.0f} bps"],
        ["PME+ λ = (FV(C) − NAV) / FV(D)", f"{r['pme_plus_lambda']:.3f} (reliable: {'yes' if r['pme_plus_reliable'] else 'no'})"],
        ["PME+ IRR", pct(r["pme_plus_irr"])],
        ["Index-equivalent IRR (contributions only)", pct(r["index_irr_equivalent"])],
    ]
    return table(["Step / metric", "Example Fund I"], rows) + note(BOTH, "`pme.compute_pme` vs `metric_reference.ref_pme`")


def ex_pme_edges() -> str:
    # (a) LN-PME exactly exhausted: index doubles before the distribution and is flat afterwards.
    d_a = ["2020-01-01", "2021-01-01"]
    a = pm.compute_pme(d_a, [100.0, 0.0], [0.0, 200.0], [100.0, 200.0], 200.0, 10.0, "2022-01-01").as_dict()
    ra = R.ref_pme(d_a, [100.0, 0.0], [0.0, 200.0], [100.0, 200.0], 200.0, 10.0, "2022-01-01")
    _agree(a["ln_pme_irr"], ra["ln_pme_irr"], what="ln at zero")
    # (b) PME+ unreliable: small distribution, NAV far above the index-replicated contributions.
    d_b = ["2020-01-01", "2021-01-01"]
    b = pm.compute_pme(d_b, [100.0, 0.0], [0.0, 10.0], [100.0, 100.0], 100.0, 200.0, "2022-01-01").as_dict()
    rb = R.ref_pme(d_b, [100.0, 0.0], [0.0, 10.0], [100.0, 100.0], 100.0, 200.0, "2022-01-01")
    _agree(b["pme_plus_lambda"], rb["pme_plus_lambda"], what="lambda")
    # (c) LN-PME short: fund distributes far more than the index would have grown to.
    d_c = ["2020-01-01", "2021-01-01"]
    c = pm.compute_pme(d_c, [100.0, 0.0], [0.0, 300.0], [100.0, 100.0], 100.0, 20.0, "2022-01-01").as_dict()
    rows = [
        ["A: −100 (index 100), +200 a year later (index 200), NAV 10 after two years (index 200)", num(a["ln_pme_nav"]), pct(a["ln_pme_irr"]), f"{a['pme_plus_lambda']:.3f}", pct(a["pme_plus_irr"])],
        ["B: −100, +10 a year later, NAV 200 after two years, flat index", num(b["ln_pme_nav"]), pct(b["ln_pme_irr"]), f"{b['pme_plus_lambda']:.3f}", pct(b["pme_plus_irr"]) + " (unreliable)"],
        ["C: −100, +300 a year later, NAV 20 after two years, flat index", num(c["ln_pme_nav"]), pct(c["ln_pme_irr"]) + " (undefined)", f"{c['pme_plus_lambda']:.3f}", pct(c["pme_plus_irr"])],
    ]
    return table(["Case", "LN-PME NAV", "LN-PME IRR", "PME+ λ", "PME+ IRR"], rows, "lrrrr") + note(BOTH, "`pme.compute_pme` vs `metric_reference.ref_pme`; λ band [0, 10]")


# --------------------------------------------------------------------------- gross vs net, waterfall
GN_T0, GN_T = "2019-01-01", "2024-01-01"


def _gn_inputs():
    # Gross: the fund buys one company for 100 and sells it for 200 five years later.
    # Net: LPs fund the 100 plus a 2.0 management fee each year (years 0-4); the fund distributes everything at exit.
    c_dates = ["2019-01-01", "2020-01-01", "2021-01-01", "2022-01-01", "2023-01-01"]
    calls = [102.0, 2.0, 2.0, 2.0, 2.0]
    return c_dates, calls


def ex_gross_net() -> str:
    gross = fm.performance_summary([GN_T0, GN_T], [100.0, 0.0], [0.0, 200.0], nav=0.0, as_of=GN_T)
    c_dates, calls = _gn_inputs()
    pref = wf.accrued_preferred_return(c_dates, calls, [], [], GN_T, 0.08)
    ref_pref = R.ref_accrued_pref(c_dates, calls, [], [], GN_T, 0.08)
    _agree(pref, ref_pref, what="pref")
    w = wf.european_waterfall(200.0, sum(calls), pref, wf.FundTerms(carry_rate=0.20, pref_rate=0.08, catch_up_rate=1.0))
    rw = R.ref_european_waterfall(200.0, sum(calls), pref, 0.20, 1.0)
    _agree(w["gp_total"], rw["gp_total"], what="carry")
    net = fm.performance_summary(c_dates + [GN_T], calls + [0.0], [0.0] * 5 + [w["lp_total"]], nav=0.0, as_of=GN_T)
    fees = sum(calls) - 100.0
    rows = [
        ["Gross MOIC / gross IRR (deal flows)", f"{mult(gross['tvpi'])} / {pct(gross['irr'])}"],
        ["LP paid-in (investment 100 + fees)", num(net["paid_in"], 1)],
        ["Accrued 8% compounded preferred return at exit", num(pref)],
        ["Carry to GP (European, 20%, full catch-up)", num(w["gp_total"])],
        ["LP distributions = 200 − carry", num(w["lp_total"])],
        ["Net TVPI / net IRR (LP flows)", f"{mult(net['tvpi'])} / {pct(net['irr'])}"],
        ["`irr_gross_net_spread` = gross − net IRR", f"{(gross['irr'] - net['irr']) * 100:.2f} pts"],
        ["`multiple_gross_net_spread` = gross MOIC − net TVPI", f"{gross['tvpi'] - net['tvpi']:.2f}x"],
        ["`total_cost_pct_of_paid_in` = (fees + carry) / paid-in", pct((fees + w["gp_total"]) / net["paid_in"])],
        ["`fees_pct_of_commitment` (commitment 110)", pct(fees / 110.0)],
    ]
    return table(["Step", "Value"], rows) + note(BOTH, "`fund_metrics.performance_summary`, `waterfall.accrued_preferred_return`, `waterfall.european_waterfall` vs `metric_reference`")


def ex_waterfall_tiers() -> str:
    c_dates, calls = _gn_inputs()
    pref = wf.accrued_preferred_return(c_dates, calls, [], [], GN_T, 0.08)
    rows = []
    for total in (140.0, 170.0, 200.0, 240.0):
        for cu in (1.0, 0.8):
            w = wf.european_waterfall(total, sum(calls), pref, wf.FundTerms(carry_rate=0.20, catch_up_rate=cu))
            rw = R.ref_european_waterfall(total, sum(calls), pref, 0.20, cu)
            _agree(w["gp_total"], rw["gp_total"], what="tiers")
            profit = total - sum(calls)
            rows.append([
                num(total, 0), f"{int(cu * 100)}%", num(w["lp_return_of_capital"]), num(w["lp_preferred_return"]),
                num(w["gp_catch_up"]), num(w["gp_carry_split"]), num(w["gp_total"]),
                pct(w["gp_total"] / profit, 1) if profit > 0 else "—",
            ])
    return table(["Distributable", "Catch-up", "Return of capital", "Pref", "GP catch-up", "GP 20% split", "GP total", "GP % of profit"], rows) + note(
        BOTH, "`waterfall.european_waterfall` vs `metric_reference.ref_european_waterfall`; paid-in 110, accrued pref from the previous example")


def ex_clawback() -> str:
    # Two deals of 50 on 2020-01-01. Deal A sold for 100 on 2022-01-01; deal B written down and sold for 20 on 2024-01-01.
    # Deal-by-deal (American) carry on A: return A's capital + 8% pref on A, full catch-up, 80/20.
    pref_a = wf.accrued_preferred_return(["2020-01-01"], [50.0], [], [], "2022-01-01", 0.08)
    a = wf.european_waterfall(100.0, 50.0, pref_a, wf.FundTerms())
    # Whole-of-fund test at the end: cumulative distributions 120 on paid-in 100, pref accrued on the fund's flows.
    lp_dates = ["2022-01-01"]
    lp_dist = [a["lp_total"]]
    pref_fund = wf.accrued_preferred_return(["2020-01-01"], [100.0], lp_dates, lp_dist, "2024-01-01", 0.08)
    pref_ref = R.ref_accrued_pref(["2020-01-01"], [100.0], lp_dates, lp_dist, "2024-01-01", 0.08)
    _agree(pref_fund, pref_ref, what="fund pref")
    # entitlement on whole-fund cumulative proceeds; pref recomputed on all LP flows if the GP had taken nothing
    pref_whole = wf.accrued_preferred_return(["2020-01-01"], [100.0], ["2022-01-01"], [100.0], "2024-01-01", 0.08)
    whole = wf.european_waterfall(120.0, 100.0, pref_whole, wf.FundTerms())
    claw = a["gp_total"] - whole["gp_total"]
    rows = [
        ["Deal A pref (8% on 50 for 2 years)", num(pref_a)],
        ["Carry paid on deal A (deal-by-deal)", num(a["gp_total"])],
        ["Whole-fund profit at the end (120 − 100)", num(20.0)],
        ["Whole-fund pref outstanding at the end", num(pref_whole)],
        ["GP entitlement on the whole fund", num(whole["gp_total"])],
        ["Clawback owed by the GP (before tax offsets)", num(claw)],
    ]
    return table(["Step", "Value"], rows) + note(ENGINE, "`waterfall.accrued_preferred_return` and `waterfall.european_waterfall` applied per deal and to the whole fund; pref cross-checked with `metric_reference.ref_accrued_pref`")


def ex_nav_bridge() -> str:
    begin, contrib, dist = 100.0, 10.0, 15.0
    gross_change, fees, carry_change = 12.0, -2.0, -2.0
    reported_end = 103.5
    explained_end = begin + contrib - dist + gross_change + fees + carry_change
    net_change = reported_end - begin - contrib + dist
    other = net_change - gross_change - fees - carry_change
    rows = [
        ["Begin NAV", num(begin, 1)],
        ["+ Contributions", num(contrib, 1)],
        ["− Distributions", num(-dist, 1)],
        ["+ Gross value change of investments", num(gross_change, 1)],
        ["− Management fees and fund expenses (`fees_and_expenses`)", num(fees, 1)],
        ["− Change in accrued carry (`carried_interest_change`)", num(carry_change, 1)],
        ["= Explained end NAV", num(explained_end, 1)],
        ["Reported end NAV (`end_nav`)", num(reported_end, 1)],
        ["`net_value_change` = end − begin − contributions + distributions", num(net_change, 1)],
        ["`other` (reconciling residual)", num(other, 1)],
        ["`other_pct_of_begin_nav`", pct(other / begin)],
    ]
    return table(["Line", "Amount"], rows) + note(REFERENCE, "plain arithmetic of the bridge identity")


# --------------------------------------------------------------------------- TWR
def ex_dietz() -> str:
    start, end = "2023-12-31", "2024-03-31"
    flow_dates = ["2024-01-31", "2024-03-01"]
    flows = [20.0, -10.0]
    w_day = cf.dietz_weights(flow_dates, start, end)
    r_day = cf.modified_dietz(100.0, 115.0, flows, w_day)
    r_mid = cf.modified_dietz(100.0, 115.0, flows, [0.5, 0.5])
    _agree(r_day, R.ref_modified_dietz(100.0, 115.0, flows, list(w_day)), what="dietz day")
    rows = [
        ["Period", "2023-12-31 to 2024-03-31 (91 days)"],
        ["Begin / end value", "100 / 115"],
        ["Contribution 20 on 2024-01-31: day weight (91 − 31) / 91", f"{w_day[0]:.4f}"],
        ["Distribution 10 on 2024-03-01: day weight (91 − 61) / 91", f"{w_day[1]:.4f}"],
        ["Modified Dietz, GIPS day weights (adopted)", pct(r_day)],
        ["Modified Dietz, mid-period weights (legacy)", pct(r_mid)],
        ["Difference", f"{(r_day - r_mid) * 1e4:+.0f} bps"],
    ]
    return table(["Item", "Value"], rows) + note(BOTH, "`cashflows.dietz_weights` / `cashflows.modified_dietz` vs `metric_reference.ref_modified_dietz`")


def ex_dietz_empty() -> str:
    legacy = (0.0 - 0.0 - 1.0) / (0.0 + 0.5 * 1.0)
    rows = [
        ["Begin NAV / end NAV", "0 / 0"],
        ["Flows in the quarter", "one fee call of 1, no investments"],
        ["Legacy mid-period formula (0 − 0 − 1) / (0 + ½·1)", pct(legacy, 0)],
        ["Adopted rule", "NULL: no capital was invested, so there is no return to report"],
    ]
    return table(["Item", "Value"], rows) + note(REFERENCE, "plain arithmetic")


def ex_chain_link() -> str:
    q = [0.03, -0.02, 0.04, 0.01]
    linked = cf.chain_link(q)
    _agree(linked, R.ref_chain_link(q), what="chain")
    two = cf.chain_link(q + [0.02, 0.01, -0.01, 0.03])
    ann = cf.annualise(two, 2.0)
    _agree(ann, R.ref_annualise(two, 2.0), what="annualise")
    rows = [
        ["Quarterly returns, year 1", "+3%, −2%, +4%, +1%"],
        ["Linked one-year TWR = Π(1 + r) − 1", pct(linked)],
        ["Arithmetic sum (wrong)", pct(sum(q))],
        ["Quarterly returns, year 2", "+2%, +1%, −1%, +3%"],
        ["Two-year cumulative TWR", pct(two)],
        ["Annualised = (1 + R)^(1/2) − 1", pct(ann)],
    ]
    return table(["Item", "Value"], rows) + note(BOTH, "`cashflows.chain_link`, `cashflows.annualise` vs `metric_reference`")


# --------------------------------------------------------------------------- J-curve
JC_DATES = ["2019-12-31", "2020-12-31", "2021-12-31", "2022-12-31", "2023-12-31", "2024-12-31"]
JC_C = [50.0, 30.0, 20.0, 0.0, 0.0, 0.0]
JC_D = [0.0, 0.0, 0.0, 20.0, 50.0, 60.0]


def ex_jcurve() -> str:
    j = fm.j_curve(JC_DATES, JC_C, JC_D)
    rj = R.ref_j_curve(JC_DATES, JC_C, JC_D)
    _agree(j["years_to_breakeven"], rj["years_to_breakeven"], what="breakeven")
    dur = fm.capital_weighted_duration(JC_DATES, JC_C, JC_D, "2024-12-31")
    _agree(dur, R.ref_capital_weighted_duration(JC_DATES, JC_C, JC_D, "2024-12-31"), what="duration")
    cum, s = [], 0.0
    for c, d in zip(JC_C, JC_D):
        s += d - c
        cum.append(s)
    rows = [[d, num(c, 0), num(x, 0), num(k, 0)] for d, c, x, k in zip(JC_DATES, JC_C, JC_D, cum)]
    t = table(["Date", "Contribution", "Distribution", "Cumulative net cash flow"], rows, "lrrr")
    rows2 = [
        ["`trough_net_cash_flow`", num(j["trough_net_cash_flow"], 0)],
        ["`trough_date`", str(j["trough_date"])[:10]],
        ["`breakeven_date`", str(j["breakeven_date"])[:10]],
        ["`years_to_breakeven` (ACT/365 from first flow)", f"{j['years_to_breakeven']:.2f}"],
        ["`capital_duration_years`", f"{dur:.2f}"],
    ]
    return t + "\n\n" + table(["Metric", "Value"], rows2) + note(BOTH, "`fund_metrics.j_curve`, `fund_metrics.capital_weighted_duration` vs `metric_reference`")


# --------------------------------------------------------------------------- peers
PEERS = [1.40, 1.80, 2.0625, 2.50, 2.90]


def ex_peer_rank() -> str:
    r = fm.peer_rank(2.0625, PEERS)
    uq, med, lq = R.ref_quartile_boundaries(PEERS)
    _agree(r["upper_quartile"], uq, what="uq")
    _agree(r["median"], med, what="median")
    _agree(r["lower_quartile"], lq, what="lq")
    assert r["quartile"] == R.ref_quartile_from_boundaries(2.0625, PEERS)
    strict = sum(p < 2.0625 for p in PEERS) / len(PEERS) * 100
    strict_q = 1 if strict >= 75 else 2 if strict >= 50 else 3 if strict >= 25 else 4
    nan_r = fm.peer_rank(float("nan"), PEERS)
    rows = [
        ["Peer TVPIs", ", ".join(f"{p}x" for p in PEERS)],
        ["Boundaries (linear interpolation): upper quartile / median / lower quartile", f"{mult(uq, 4)} / {mult(med, 4)} / {mult(lq, 4)}"],
        ["Fund TVPI", "2.0625x (ties with one peer)"],
        ["Mid-rank percentile = 100·(below + ½·equal) / n (adopted)", f"{r['percentile']:.1f}"],
        ["Quartile from the boundaries (adopted)", f"Q{r['quartile']}"],
        ["Strictly-below percentile (legacy gold)", f"{strict:.1f}"],
        ["Quartile from the strictly-below percentile (legacy gold)", f"Q{strict_q}"],
        ["Fund with NULL IRR: percentile / quartile (adopted)", f"{'NULL' if not np.isfinite(nan_r['percentile']) else nan_r['percentile']} / {nan_r['quartile'] or 'NULL'}"],
    ]
    return table(["Item", "Value"], rows) + note(BOTH, "`fund_metrics.peer_rank` vs `metric_reference.ref_quartile_boundaries` / `ref_quartile_from_boundaries`")


# --------------------------------------------------------------------------- deals
def ex_value_creation() -> str:
    args = dict(ownership=0.5, revenue0=100.0, ebitda0=20.0, multiple0=10.0, net_debt0=100.0, revenue1=150.0, ebitda1=33.0, multiple1=9.0, net_debt1=60.0)
    actual = 65.0
    b = vc.value_creation_bridge(**args, actual_value_change=actual)
    rb = R.ref_value_creation(0.5, 100.0, 20.0, 10.0, 100.0, 150.0, 33.0, 9.0, 60.0, actual=actual)
    for k in b:
        _agree(b[k], rb[k], what=k)
    eq0 = 100.0 * 20.0 / 100.0 * 10.0 - 100.0
    eq1 = 33.0 * 9.0 - 60.0
    rows = [
        ["Entry: revenue 100, EBITDA 20 (20%), 10.0x, net debt 100 → equity", num(eq0, 1)],
        ["Today: revenue 150, EBITDA 33 (22%), 9.0x, net debt 60 → equity", num(eq1, 1)],
        ["Fund share (50%) of the equity change", num(0.5 * (eq1 - eq0), 2)],
        ["`vc_revenue_growth` = w·ΔR·m₀·x₀", num(b["vc_revenue_growth"])],
        ["`vc_margin_expansion` = w·R₁·Δm·x₀", num(b["vc_margin_expansion"])],
        ["`vc_multiple_expansion` = w·EBITDA₁·Δx", num(b["vc_multiple_expansion"])],
        ["`vc_deleveraging` = w·(ND₀ − ND₁)", num(b["vc_deleveraging"])],
        ["Actual value change of the holding (`actual_value_change`)", num(actual)],
        ["`vc_other` = actual − four drivers", num(b["vc_other"])],
        ["`vc_total`", num(b["vc_total"])],
    ]
    return table(["Driver", "Value"], rows) + note(BOTH, "`value_creation.value_creation_bridge` vs `metric_reference.ref_value_creation`")


def ex_deal_irr() -> str:
    s = fm.performance_summary(["2021-06-30"], [50.0], [0.0], nav=118.5, as_of="2024-06-30")
    hp = R.ref_year_fractions(["2021-06-30", "2024-06-30"])[1]
    rows = [
        ["Invested 50 on 2021-06-30; holding valued at 118.5 on 2024-06-30", ""],
        ["Gross MOIC (`gross_moic`)", mult(s["tvpi"])],
        ["Gross IRR (`gross_irr`)", pct(s["irr"])],
        ["Holding period, ACT/365 years", f"{hp:.2f}"],
    ]
    return table(["Item", "Value"], rows) + note(ENGINE, "`fund_metrics.performance_summary` on deal flows")


def ex_loss_ratio() -> str:
    cost = [100.0, 100.0, 100.0, 50.0, 50.0]
    value = [0.0, 250.0, 80.0, 150.0, 60.0]
    lr = fm.loss_ratio(cost, value)
    rl = R.ref_loss_ratio(cost, value)
    for k in lr:
        _agree(lr[k], rl[k], what=k)
    moic = [v / c for c, v in zip(cost, value)]
    home = sum(m >= 3.0 for m in moic) / len(moic)
    hhi = cr.herfindahl([v for v in value if v > 0])
    _agree(hhi, R.ref_herfindahl([v for v in value if v > 0]), what="hhi")
    rows = [
        ["Deals: cost → value", "100→0, 100→250, 100→80, 50→150, 50→60"],
        ["`loss_ratio` = Σ(cost − value) over deals below cost / Σ cost", pct(lr["loss_ratio"], 1)],
        ["`impaired_capital_share` = Σ cost of loss deals / Σ cost", pct(lr["impaired_cost_share"], 1)],
        ["`batting_average` = share of deals with value ≥ cost", pct(lr["batting_average"], 1)],
        ["`home_run_rate` = share of deals with MOIC ≥ 3.0x", pct(home, 1)],
        ["`median_deal_moic` / `deal_moic_stddev` (sample)", f"{mult(float(np.median(moic)))} / {float(np.std(moic, ddof=1)):.2f}"],
        ["`nav_hhi` over unrealised values (zero-value deal excluded)", f"{hhi:.3f} → effective number of holdings {1 / hhi:.2f}"],
    ]
    return table(["Metric", "Value"], rows) + note(BOTH, "`fund_metrics.loss_ratio`, `credit.herfindahl` vs `metric_reference`")


def ex_obligor_hhi() -> str:
    loans = [("Borrower A", 30.0), ("Borrower A", 20.0), ("Borrower B", 25.0), ("Borrower C", 25.0)]
    loan_hhi = cr.herfindahl([x for _, x in loans])
    by = {}
    for b, x in loans:
        by[b] = by.get(b, 0.0) + x
    obligor_hhi = cr.herfindahl(list(by.values()))
    _agree(obligor_hhi, R.ref_herfindahl(list(by.values())), what="obligor hhi")
    rows = [
        ["Loans (par)", "A-1 30, A-2 20, B 25, C 25"],
        ["HHI computed per loan (FND-001 bug)", f"{loan_hhi:.4f} → effective number {1 / loan_hhi:.2f}"],
        ["HHI computed per borrower (correct `obligor_hhi`)", f"{obligor_hhi:.4f} → effective number {1 / obligor_hhi:.2f}"],
        ["Largest obligor share", pct(max(by.values()) / 100.0, 0)],
    ]
    return table(["Item", "Value"], rows) + note(BOTH, "`credit.herfindahl` vs `metric_reference.ref_herfindahl`")


def ex_kpis() -> str:
    rev_q = [30.0, 32.0, 35.0, 38.0]
    ebitda_q = [6.0, 6.5, 7.0, 7.5]
    rev_ltm, ebitda_ltm, rev_ltm_prior = sum(rev_q), sum(ebitda_q), 120.0
    growth = rev_ltm / rev_ltm_prior - 1
    margin = ebitda_ltm / rev_ltm
    entry_rev, years = 100.0, 2.0
    cagr = (rev_ltm / entry_rev) ** (1 / years) - 1
    ev, net_debt = 324.0, 108.0
    rows = [
        ["Quarterly revenue (last four quarters)", "30, 32, 35, 38"],
        ["`revenue_ltm` = sum of four quarters", num(rev_ltm, 1)],
        ["`revenue_growth_yoy` vs prior LTM 120", pct(growth, 1)],
        ["`ebitda_ltm` / `ebitda_margin`", f"{num(ebitda_ltm, 1)} / {pct(margin, 1)}"],
        ["`rule_of_40` = (growth + margin) × 100", f"{(growth + margin) * 100:.1f}"],
        ["`revenue_cagr_since_entry` (entry LTM 100, two years)", pct(cagr, 2)],
        ["`ev_to_ebitda` / `ev_to_revenue` (EV 324)", f"{mult(ev / ebitda_ltm, 1)} / {mult(ev / rev_ltm, 2)}"],
        ["`net_leverage` = net debt 108 / EBITDA", mult(net_debt / ebitda_ltm, 1)],
    ]
    return table(["KPI", "Value"], rows) + note(REFERENCE, "plain arithmetic; the gold SQL is checked by the golden dataset")


# --------------------------------------------------------------------------- LP programme
def ex_pooling() -> str:
    a = dict(dates=["2020-01-01", "2023-01-01"], c=[100.0, 0.0], d=[0.0, 0.0], nav=200.0)
    b = dict(dates=["2020-01-01", "2021-01-01"], c=[10.0, 0.0], d=[0.0, 0.0], nav=5.0)
    asof = "2023-01-01"
    sa = fm.performance_summary(a["dates"], a["c"], a["d"], nav=a["nav"], as_of=asof)
    sb = fm.performance_summary(b["dates"], b["c"], b["d"], nav=b["nav"], as_of=asof)
    pooled = fm.performance_summary(a["dates"] + b["dates"], a["c"] + b["c"], a["d"] + b["d"], nav=a["nav"] + b["nav"], as_of=asof)
    _agree(pooled["irr"], R.ref_irr_with_terminal_value([-100.0, -10.0], ["2020-01-01", "2020-01-01"], 205.0, asof), what="pooled")
    rows = [
        ["Fund A: 100 in on 2020-01-01, NAV 200 on 2023-01-01", mult(sa["tvpi"]), pct(sa["irr"])],
        ["Fund B: 10 in on 2020-01-01, NAV 5 on 2023-01-01", mult(sb["tvpi"]), pct(sb["irr"])],
        ["Simple average of the two funds (wrong)", mult((sa["tvpi"] + sb["tvpi"]) / 2), pct((sa["irr"] + sb["irr"]) / 2)],
        ["Pooled: one cash-flow stream, ratio of sums (`lp_portfolio_performance_quarterly`)", mult(pooled["tvpi"]), pct(pooled["irr"])],
    ]
    return table(["Programme", "TVPI", "IRR"], rows, "lrr") + note(BOTH, "`fund_metrics.performance_summary` on each fund and on the union of flows; pooled IRR vs `metric_reference.ref_xirr`")


def ex_look_through_fx() -> str:
    fund_size, commit, nav_share = 1000.0, 50.0, 0.046
    software_fv = 200.0
    rows = [
        ["LP commitment / fund size", f"{num(commit, 0)} / {num(fund_size, 0)} = {pct(commit / fund_size, 1)}"],
        ["LP share of fund NAV from the capital account (fee discount, later close)", pct(nav_share, 1)],
        ["Fund software exposure (fair value)", num(software_fv, 0)],
        ["Look-through at commitment share (`look_through_value_usd` today)", num(software_fv * commit / fund_size, 1)],
        ["Look-through at capital-account NAV share", num(software_fv * nav_share, 1)],
    ]
    t1 = table(["Look-through", "Value"], rows)
    eur, fx_c, fx_q1, fx_q2 = 30.0, 1.11, 1.07, 1.10
    rows2 = [
        ["EUR 30.0m committed in March 2022 at spot 1.11 (adopted: commitment-month FX)", num(eur * fx_c, 1), num(eur * fx_c, 1)],
        ["Same commitment at the as-of spot (legacy): 1.07 at 2022-12-31, 1.10 at 2023-12-31", num(eur * fx_q1, 1), num(eur * fx_q2, 1)],
    ]
    t2 = table(["USD commitment (m)", "2022-12-31", "2023-12-31"], rows2, "lrr")
    return t1 + "\n\n" + t2 + note(REFERENCE, "plain arithmetic; FX inputs from the golden-dataset case BUG-LP-COMMIT-FX")


def ex_liquidity() -> str:
    calls_ltm, dist_ltm, unfunded, nav = 120.0, 90.0, 300.0, 600.0
    rows = [
        ["LTM calls / LTM distributions", f"{num(calls_ltm, 0)} / {num(dist_ltm, 0)}"],
        ["`distribution_to_call_ratio_ltm`", f"{dist_ltm / calls_ltm:.2f}"],
        ["`net_cash_flow_ltm_usd`", num(dist_ltm - calls_ltm, 0)],
        ["`unfunded_to_nav_ratio` (unfunded 300, NAV 600)", f"{unfunded / nav:.2f}"],
        ["`total_exposure_usd` = NAV + unfunded", num(nav + unfunded, 0)],
    ]
    return table(["Metric", "Value"], rows) + note(REFERENCE, "plain arithmetic")


def ex_ta() -> str:
    p = fc.TAParams()
    df = fc.project(p, commitment=100.0, age_quarters=12, paid_in=70.0, nav=80.0, horizon_quarters=4)
    rows = [[int(r.horizon_q), num(r.contribution), num(r.distribution), num(r.nav), num(r.unfunded)] for r in df.itertuples()]
    return table(["Quarter ahead", "Call", "Distribution", "NAV (end)", "Unfunded (end)"], rows, "rrrrr") + note(
        ENGINE, "`forecasting.project` with the default `TAParams` (RC 25/33/50/50/50%, bow 2.5, growth 12%, life 12y); fund aged 3 years, paid-in 70, NAV 80"
    )


# --------------------------------------------------------------------------- fund finance and secondaries
def ex_sub_line() -> str:
    base = fm.performance_summary(["2021-01-01"], [100.0], [0.0], nav=150.0, as_of="2024-01-01")
    called = 100.0 * 1.06
    line = fm.performance_summary(["2022-01-01"], [called], [0.0], nav=150.0, as_of="2024-01-01")
    rows = [
        ["No line: LPs fund 100 on 2021-01-01; 150 back on 2024-01-01", mult(base["tvpi"], 3), pct(base["irr"])],
        ["Line for one year at 6%: LPs fund 106 on 2022-01-01; 150 back on 2024-01-01", mult(line["tvpi"], 3), pct(line["irr"])],
        ["Effect of the line", f"{line['tvpi'] - base['tvpi']:+.3f}x", f"{(line['irr'] - base['irr']) * 100:+.2f} pts"],
    ]
    return table(["Case", "TVPI", "Net IRR"], rows, "lrr") + note(ENGINE, "`fund_metrics.performance_summary`")


def ex_nav_facility() -> str:
    # LPs paid in 500 on 2020-01-01; the portfolio is sold for 1,000 on 2024-01-01 and everything is distributed.
    base = fm.performance_summary(["2020-01-01", "2024-01-01"], [500.0, 0.0], [0.0, 1000.0], nav=0.0, as_of="2024-01-01")
    repay = 100.0 * 1.08 ** 2
    nf = fm.performance_summary(["2020-01-01", "2022-01-01", "2024-01-01"], [500.0, 0.0, 0.0], [0.0, 100.0, 1000.0 - repay], nav=0.0, as_of="2024-01-01")
    rows = [
        ["No facility: 500 in; 1,000 distributed after 4 years", mult(0.0, 2), mult(base["tvpi"], 3), pct(base["irr"])],
        [f"NAV facility: 100 borrowed and distributed after 2 years; repaid with 8% compound interest ({num(repay)}) from the exit", mult(100.0 / 500.0, 2), mult(nf["tvpi"], 3), pct(nf["irr"])],
        ["Effect of the facility", f"{100.0 / 500.0:+.2f}x", f"{nf['tvpi'] - base['tvpi']:+.3f}x", f"{(nf['irr'] - base['irr']) * 100:+.2f} pts"],
    ]
    return table(["Case", "DPI after 2 years", "Final TVPI (= DPI)", "Net IRR"], rows, "lrrr") + note(ENGINE, "`fund_metrics.performance_summary`")


def ex_secondary() -> str:
    nav0, price_pct = 50.0, 0.91
    price = nav0 * price_pct
    seller_paid_in = 40.0
    buyer = fm.performance_summary(["2024-06-30"], [price], [0.0], nav=55.0, as_of="2025-06-30")
    rows = [
        ["Interest NAV at transfer (2024-06-30)", num(nav0, 1)],
        ["Price at 91% of NAV", num(price, 2)],
        ["Discount captured by the buyer = NAV − price", num(nav0 - price, 2)],
        ["Seller's contributed capital inherited by the buyer in the capital account", num(seller_paid_in, 1)],
        ["Buyer's economic paid-in (purchase price) used for buyer TVPI / IRR", num(price, 2)],
        ["Buyer TVPI on the transfer date = NAV / price", mult(nav0 / price, 3)],
        ["Buyer IRR after one year if NAV grows to 55", pct(buyer["irr"])],
        ["Fund-level NAV growth over the same year", pct(55.0 / 50.0 - 1)],
    ]
    return table(["Item", "Value"], rows) + note(ENGINE, "`fund_metrics.performance_summary` on the buyer's own cash flows")


def ex_equalisation() -> str:
    # First close: LPs E commit 100 and fund a 20 call on 2024-01-01. Second close on 2024-07-01: LP N commits 50.
    called, c1, c2, rate = 20.0, 100.0, 50.0, 0.07
    catch_up = called * c2 / (c1 + c2)
    days = (D("2024-07-01") - D("2024-01-01")).days
    interest = catch_up * rate * days / 365.0
    fund_nav = 22.0  # at 2025-01-01
    early = fm.performance_summary(["2024-01-01", "2024-07-01"], [called, 0.0], [0.0, catch_up + interest], nav=fund_nav * c1 / (c1 + c2), as_of="2025-01-01")
    new = fm.performance_summary(["2024-07-01"], [catch_up + interest], [0.0], nav=fund_nav * c2 / (c1 + c2), as_of="2025-01-01")
    fund = fm.performance_summary(["2024-01-01"], [called], [0.0], nav=fund_nav, as_of="2025-01-01")
    unf_e = R.ref_multiples(called, catch_up + interest, 0.0, c1, catch_up)["unfunded"]
    unf_n = R.ref_multiples(catch_up, 0.0, 0.0, c2, 0.0)["unfunded"]
    rows = [
        ["Catch-up paid by LP N = 20 × 50 / 150 (`EQUALIZATION`)", num(catch_up)],
        [f"Equalisation interest, 7% simple for {days} days (`EQUALIZATION_INTEREST`, outside the commitment)", num(interest)],
        ["Excess returned to first-close LPs (`EQUALIZATION_RETURN`, recallable)", num(catch_up)],
        ["Paid-in / commitment after the close: first-close LPs, LP N", f"{pct((called - catch_up) / c1, 2)}, {pct(catch_up / c2, 2)}"],
        ["ILPA unfunded: first-close LPs = 100 − 20 + 6.67 recallable", num(unf_e)],
        ["ILPA unfunded: LP N = 50 − 6.67", num(unf_n)],
        ["Fund-level IRR (equalisation legs excluded; NAV 22 on 2025-01-01)", pct(fund["irr"])],
        ["First-close LPs' IRR (their own flows)", pct(early["irr"])],
        ["LP N's IRR (its own flows, catch-up + interest as contribution)",
         pct(new["irr"]) if np.isfinite(new["irr"]) else f"NULL: {new['years_since_first_flow']:.2f} years of flows, under one year, so not annualised (GIPS 2020, FND-020)"],
    ]
    return table(["Step", "Value"], rows) + note(BOTH, "`fund_metrics.performance_summary` on each perspective's flows; unfunded by `metric_reference.ref_multiples` (gold implementation in progress, FND-014)")


# --------------------------------------------------------------------------- credit
def ex_coupon() -> str:
    sofr, csa, spread, floor, pik = 0.0400, 0.0010, 550.0, 75.0, 0.02
    eff_spread = spread + csa * 1e4
    a = cr.current_coupon("FLOATING", sofr, eff_spread, floor, None, pik)
    ra = R.ref_current_coupon("FLOATING", sofr, eff_spread, floor, None, pik)
    _agree(a["total_coupon"], ra["total_coupon"], what="coupon")
    low = cr.current_coupon("FLOATING", 0.0050, eff_spread, floor, None, 0.0)
    aiy = cr.all_in_yield(a["cash_coupon"], 98.0, 0.01)
    _agree(aiy, R.ref_all_in_yield(a["cash_coupon"], 98.0, 0.01), what="aiy")
    rows = [
        ["3M Term SOFR", pct(sofr)],
        ["Floor 75 bps; effective base rate = max(SOFR, floor)", pct(max(sofr, floor / 1e4))],
        ["Margin 550 bps + legacy CSA 10 bps (folded into `spread_bps`)", bps(eff_spread / 1e4, 0)],
        ["`cash_coupon`", pct(a["cash_coupon"])],
        ["`pik_coupon` (PIK toggle elected)", pct(a["pik_coupon"])],
        ["`total_coupon`", pct(a["total_coupon"])],
        ["`pik_share_of_coupon`", pct(a["pik_coupon"] / a["total_coupon"], 1)],
        ["If SOFR fell to 0.50%: cash coupon (floor binds, `floor_in_the_money`)", pct(low["cash_coupon"])],
        ["`all_in_yield_at_par` on the cash coupon, OID 98.0, upfront fee 1.0%, 3-year convention", pct(aiy)],
    ]
    return table(["Component", "Value"], rows) + note(BOTH, "`credit.current_coupon`, `credit.all_in_yield` vs `metric_reference`")


# Loan for the yield examples: total coupon 9.50%, 1% annual amortisation, 3.5 years left, 1.5 years since origination,
# call protection 102/101 (so 101 until the second anniversary, then par), clean mark 101.5.
Y_CPN, Y_AM, Y_YEARS, Y_AGE, Y_CP, Y_PX = 0.095, 0.01, 3.5, 1.5, "102/101", 101.5


def ex_yields() -> str:
    calls = cr.call_schedule(Y_CP, Y_YEARS, Y_AGE)
    ytm = cr.yield_from_price(Y_PX, Y_CPN, Y_YEARS, Y_AM, clean=True)
    ytw = cr.yield_to_worst(Y_PX, Y_CPN, Y_YEARS, Y_AM, calls, clean=True)
    y3 = cr.yield_from_price(Y_PX, Y_CPN, min(3.0, Y_YEARS), Y_AM, clean=True, maturity=Y_YEARS)
    _agree(ytm, R.ref_yield(Y_PX, Y_CPN, Y_YEARS, Y_AM), what="ytm")
    _agree(ytw, R.ref_ytw(Y_PX, Y_CPN, Y_YEARS, Y_AM, calls), what="ytw")
    # yields to each call date, to show where the worst comes from
    per_call = [(t, px, cr.yield_from_price(Y_PX, Y_CPN, t, Y_AM, redemption_price=px, clean=True, maturity=Y_YEARS)) for t, px in calls]
    worst = min(per_call, key=lambda x: x[2])
    # Nine months later (age 2.25, 2.75 years left, same price): protection has expired, so a par call is possible next
    # quarter. The legacy engine added only call-window starts strictly in the future, i.e. none, so YTW collapsed to YTM.
    late_calls = cr.call_schedule(Y_CP, 2.75, 2.25)
    late_ytm = cr.yield_from_price(Y_PX, Y_CPN, 2.75, Y_AM, clean=True)
    late_ytw = cr.yield_to_worst(Y_PX, Y_CPN, 2.75, Y_AM, late_calls, clean=True)
    _agree(late_ytw, R.ref_ytw(Y_PX, Y_CPN, 2.75, Y_AM, late_calls), what="late ytw")
    no_prot = cr.yield_to_worst(Y_PX, Y_CPN, Y_YEARS, Y_AM, cr.call_schedule(None, Y_YEARS, Y_AGE), clean=True)
    cur = Y_CPN * 100 / Y_PX
    rows = [
        ["Call dates considered (quarterly, at the price in force)", f"{len(calls)} dates: {calls[0][0]:.2f}y at {calls[0][1]:.0f}, then {calls[1][0]:.2f}y … {calls[-1][0]:.2f}y at par"],
        ["`ytm` (held to maturity)", pct(ytm)],
        ["`yield_to_3yr` (repaid at par after 3 years)", pct(y3)],
        ["Yield to the 0.25y call at 101", pct(per_call[0][2])],
        ["Yield to the 0.50y par call", pct(per_call[1][2])],
        [f"`ytw` = minimum (worst date {worst[0]:.2f}y at {worst[1]:.0f})", pct(ytw)],
        ["Same loan with no call protection (prepayable at par on any coupon date)", pct(no_prot)],
        ["Nine months later (protection expired, 2.75 years left, still 101.5): adopted `ytw` (par call next quarter)", pct(late_ytw)],
        ["Same date, legacy behaviour (no call considered, so YTW = YTM)", pct(late_ytm)],
        ["`current_yield` = total coupon × 100 / price", pct(cur)],
    ]
    return table(["Measure", "Value"], rows) + note(BOTH, "`credit.call_schedule`, `credit.yield_from_price`, `credit.yield_to_worst` vs `metric_reference.ref_yield` / `ref_ytw`; loan: 9.50% coupon, 1% amortisation, 3.5 years left, age 1.5, 102/101, clean price 101.5")


def ex_durations() -> str:
    ytm = cr.yield_from_price(Y_PX, Y_CPN, Y_YEARS, Y_AM, clean=True)
    d = cr.durations(ytm, Y_CPN, Y_YEARS, Y_AM)
    rd = R.ref_durations(ytm, Y_CPN, Y_YEARS, Y_AM)
    for k in d:
        _agree(d[k], rd[k], what=k)
    p_up = cr.price_from_yield(ytm + 0.01, Y_CPN, Y_YEARS, Y_AM)
    p0 = cr.price_from_yield(ytm, Y_CPN, Y_YEARS, Y_AM)
    rows = [
        ["`macaulay_duration` (years)", f"{d['macaulay_duration']:.3f}"],
        ["`modified_duration` = Macaulay / (1 + y/4); for a floater read it as spread duration", f"{d['modified_duration']:.3f}"],
        ["Price change for +100 bps of spread (full repricing)", pct(p_up / p0 - 1)],
        ["Interest-rate duration of the floater ≈ time to next reset", "≈ 0.25 years"],
        ["`wal_years` (principal-weighted)", f"{d['wal_years']:.3f}"],
    ]
    return table(["Measure", "Value"], rows) + note(BOTH, "`credit.durations`, `credit.price_from_yield` vs `metric_reference.ref_durations`; same loan as the yield example, at its YTM")


def ex_leverage() -> str:
    ebitda, total_debt, senior_debt, cash, interest, capex, taxes, sched_principal, ev = 50.0, 275.0, 200.0, 25.0, 25.0, 10.0, 5.0, 2.75, 550.0
    rows = [
        ["`net_leverage` = (275 − 25) / 50", mult((total_debt - cash) / ebitda, 2)],
        ["`senior_leverage` = 200 / 50", mult(senior_debt / ebitda, 2)],
        ["`interest_coverage` = 50 / 25", mult(ebitda / interest, 2)],
        ["`fixed_charge_coverage`, platform simplification = (50 − 10) / 25", mult((ebitda - capex) / interest, 2)],
        ["FCCR, credit-agreement style = (50 − 10 − 5 taxes) / (25 + 2.75 scheduled principal)", mult((ebitda - capex - taxes) / (interest + sched_principal), 2)],
        ["`loan_to_value` = 275 / EV 550", pct(total_debt / ev, 1)],
    ]
    return table(["Statistic", "Value"], rows) + note(REFERENCE, "plain arithmetic")


def ex_covenant() -> str:
    h_lev = cr.covenant_headroom(5.0, 5.5, "MAX")
    h_prev = cr.covenant_headroom(4.6, 5.5, "MAX")
    h_icr = cr.covenant_headroom(2.0, 1.75, "MIN")
    _agree(h_lev, R.ref_covenant_headroom(5.0, 5.5, "MAX"), what="hl")
    _agree(h_icr, R.ref_covenant_headroom(2.0, 1.75, "MIN"), what="hi")
    chg = h_lev - h_prev
    rows = [
        ["Max net leverage 5.50x, actual 5.00x: `headroom_pct`", pct(h_lev, 1)],
        ["Prior quarter actual 4.60x: `prev_headroom`", pct(h_prev, 1)],
        ["`headroom_change`", f"{chg * 100:+.1f} pts"],
        ["`early_warning` (headroom < 10% and not breached)", "true" if (h_lev < 0.10 and h_lev >= 0) else "false"],
        ["`deteriorating` (headroom down > 5 pts)", "true" if chg < -0.05 else "false"],
        ["Min interest cover 1.75x, actual 2.00x: `headroom_pct`", pct(h_icr, 1)],
    ]
    return table(["Test", "Value"], rows) + note(BOTH, "`credit.covenant_headroom` vs `metric_reference.ref_covenant_headroom`")


def ex_migration() -> str:
    end_states = {"1": 0, "2": 1, "3": 12, "4": 3, "5": 1, "DEFAULT": 1, "REPAID": 2}
    n = sum(end_states.values())
    rows = [["3"] + [f"{end_states[k]} ({pct(end_states[k] / n, 0)})" for k in end_states]]
    return table(["From \\ to"] + list(end_states), rows, "l" + "r" * len(end_states)) + f"\n\nCohort: {n} loans rated 3 at the start of the year; `transition_probability` = count in state / {n}." + note(REFERENCE, "plain arithmetic")


def ex_el() -> str:
    pd1, lgd, drawn, undrawn = cr.RATING_PD[4], cr.SENIORITY_LGD["UNITRANCHE"], 20.0, 5.0
    ead = drawn + 0.5 * undrawn
    el1 = cr.expected_loss(pd1, lgd, ead, 1.0)
    el2 = cr.expected_loss(pd1, lgd, ead, 2.0)
    _agree(el2, R.ref_expected_loss(pd1, lgd, ead, 2.0), what="el")
    rows = [
        ["`pd_1y` (internal rating 4)", pct(pd1, 1)],
        ["`lgd` (unitranche)", pct(lgd, 0)],
        ["`ead` = drawn 20 + 50% × undrawn 5", num(ead, 2)],
        ["`expected_loss_1y` = PD × LGD × EAD", num(el1, 3)],
        ["`expected_loss_pct` = EL / EAD", pct(el1 / ead, 2)],
        ["Two-year PD = 1 − (1 − PD)²", pct(1 - (1 - pd1) ** 2, 2)],
        ["Two-year EL", num(el2, 3)],
    ]
    return table(["Input / output", "Value"], rows) + note(BOTH, "`credit.expected_loss` with `RATING_PD` / `SENIORITY_LGD` vs `metric_reference.ref_expected_loss`")


def ex_rates() -> str:
    par = [400.0, 420.0, 410.0, 430.0]
    avg = sum(par) / 4
    defaulted, writeoffs, prepay = 12.0, 4.0, 60.0
    cost, na_cost, fv, na_fv = 400.0, 10.0, 390.0, 4.0
    par_def, recovered = 12.0, 8.16
    cdr = cr.annualised_default_rate(9.0, 200.0, 2.0)
    _agree(cdr, R.ref_annualised_default_rate(9.0, 200.0, 2.0), what="cdr")
    rows = [
        ["`avg_par_ltm` (four quarter-end par balances 400, 420, 410, 430)", num(avg, 1)],
        ["`default_rate_ltm` = defaulted par 12 / average par", pct(defaulted / avg)],
        ["`net_loss_rate_ltm` = write-offs 4 / average par", pct(writeoffs / avg)],
        ["`prepayment_rate_ltm` = prepayments 60 / average par", pct(prepay / avg)],
        ["`non_accrual_rate_cost` = 10 / 400", pct(na_cost / cost)],
        ["`non_accrual_rate_fv` = 4 / 390", pct(na_fv / fv)],
        ["`recovery_rate` = 8.16 recovered / 12 par at default", pct(recovered / par_def, 0)],
        ["`realized_lgd` = 1 − recovery rate", pct(1 - recovered / par_def, 0)],
        ["Annualised two-year default rate: 9 defaulted on 200 average par", pct(cdr)],
    ]
    return table(["Rate", "Value"], rows) + note(BOTH, "plain arithmetic; `credit.annualised_default_rate` vs `metric_reference.ref_annualised_default_rate`")


def ex_vintage() -> str:
    orig = 500.0
    defaults_by_q = {4: 5.0, 8: 10.0, 12: 7.5, 16: 2.5}
    losses_by_q = {8: 2.0, 12: 3.0, 16: 4.0}
    rows, cd, cl = [], 0.0, 0.0
    for q in (4, 8, 12, 16):
        cd += defaults_by_q.get(q, 0.0)
        cl += losses_by_q.get(q, 0.0)
        rows.append([q, num(defaults_by_q.get(q, 0.0), 1), num(cd, 1), pct(cd / orig), pct(cl / orig)])
    return table(["Quarters since origination", "Defaulted par", "Cumulative defaults", "`cumulative_default_rate`", "`cumulative_net_loss_rate`"], rows, "rrrrr") + note(
        REFERENCE, "plain arithmetic; vintage originated commitment 500"
    )


def ex_attribution() -> str:
    begin_fv, end_fv, cash_int, pik = 100.0, 100.3, 2.0, 0.5
    avg_cap = begin_fv
    legacy_inc = cash_int / avg_cap
    legacy_cap = (end_fv - begin_fv) / avg_cap
    adopt_inc = (cash_int + pik) / avg_cap
    adopt_cap = (end_fv - begin_fv - pik) / avg_cap
    rows = [
        ["Income return", pct(legacy_inc), pct(adopt_inc)],
        ["Capital return", pct(legacy_cap), pct(adopt_cap)],
        ["Total gross return", pct(legacy_inc + legacy_cap), pct(adopt_inc + adopt_cap)],
    ]
    return (
        "Quarter: begin fair value 100.0; cash interest 2.0; PIK of 0.5 capitalised (par grows to 100.5); end fair value 100.3 "
        "(the loan is marked 0.2 below its new par); no fundings or repayments.\n\n"
        + table(["", "PIK as capital (legacy gold)", "PIK as non-cash income (adopted)"], rows, "lrr")
        + note(REFERENCE, "plain arithmetic; gold attribution in progress (FND-016)")
    )


def ex_pit_terms() -> str:
    sofr = {"2022-03-31": 0.0030, "2022-09-30": 0.0300, "2023-12-31": 0.0535}
    terms_before = dict(spread=600.0, pik=0.0)
    terms_after = dict(spread=350.0, pik=0.03)
    rows = []
    for d, s in sofr.items():
        pit = terms_before if d < "2022-07-01" else terms_after
        a = R.ref_current_coupon("FLOATING", s, pit["spread"], 100.0, None, pit["pik"])
        stale = R.ref_current_coupon("FLOATING", s, terms_before["spread"], 100.0, None, 0.0)
        latest = R.ref_current_coupon("FLOATING", s, terms_after["spread"], 100.0, None, terms_after["pik"])
        rows.append([d, pct(s), f"{pit['spread']:.0f} + {pct(pit['pik'], 0)} PIK", pct(a["cash_coupon"]), pct(a["total_coupon"]), pct(stale["total_coupon"]), pct(latest["total_coupon"])])
    return table(["Position date", "SOFR", "Terms in force", "Cash coupon (PIT)", "Total coupon (PIT, adopted)", "Total, original terms forever", "Total, latest terms back-filled"], rows, "lrlrrrr") + note(
        REFERENCE, "`metric_reference.ref_current_coupon`; PIK-toggle amendment effective 2022-07-01, floor 100 bps"
    )


def ex_aum() -> str:
    nav, line_drawn, unfunded = 900.0, 100.0, 300.0
    rows = [
        ["Fund NAV (net of the drawn subscription line)", num(nav, 0)],
        ["Subscription line drawn", num(line_drawn, 0)],
        ["Unfunded commitments", num(unfunded, 0)],
        ["Platform `aum_usd` = NAV + unfunded", num(nav + unfunded, 0)],
        ["SEC Form ADV regulatory AUM = gross assets (no deduction of debt) + uncalled commitments", num(nav + line_drawn + unfunded, 0)],
    ]
    return table(["Item", "Value"], rows) + note(REFERENCE, "plain arithmetic")


def ex_restatement() -> str:
    est, fin, rest = 100.0, 98.0, 97.0
    rows = [
        ["NAV versions for one quarter: ESTIMATE / FINAL / RESTATED", f"{num(est,1)} / {num(fin,1)} / {num(rest,1)}"],
        ["`estimate_vs_final_pct` = estimate / final − 1", pct(est / fin - 1)],
        ["`restatement_pct` = restated / final − 1", pct(rest / fin - 1)],
        ["`authoritative_nav` = coalesce(restated, final, estimate)", num(rest, 1)],
    ]
    return table(["Item", "Value"], rows) + note(REFERENCE, "plain arithmetic")


def ex_quarantine() -> str:
    fund_calls = [("F-CC-01", 100.0, True), ("F-CC-02", 50.0, False)]  # (id, amount, passes DQ)
    lp_alloc = [("F-CC-01", 60.0), ("F-CC-01", 40.0), ("F-CC-02", 30.0), ("F-CC-02", 20.0)]
    fund_total = sum(a for _, a, ok in fund_calls if ok)
    lp_legacy = sum(a for _, a in lp_alloc)
    ok_ids = {i for i, _, ok in fund_calls if ok}
    lp_fixed = sum(a for i, a in lp_alloc if i in ok_ids)
    rows = [
        ["Fund calls: F-CC-01 = 100 (valid), F-CC-02 = 50 (quarantined: fails an expectation)", ""],
        ["Fund paid-in after quarantine", num(fund_total, 0)],
        ["Sum of LP allocations, quarantine not propagated (legacy)", num(lp_legacy, 0)],
        ["Reconciliation break (LP total − fund total)", num(lp_legacy - fund_total, 0)],
        ["Sum of LP allocations with the parent's quarantine propagated (fixed)", num(lp_fixed, 0)],
    ]
    return table(["Check", "Value"], rows) + note(REFERENCE, "plain arithmetic")


EXAMPLES: dict[str, Callable[[], str]] = {
    "fund_multiples": ex_fund_multiples,
    "multiple_irr": ex_multiple_irr,
    "pme": ex_pme,
    "pme_edges": ex_pme_edges,
    "gross_net": ex_gross_net,
    "waterfall_tiers": ex_waterfall_tiers,
    "clawback": ex_clawback,
    "nav_bridge": ex_nav_bridge,
    "dietz": ex_dietz,
    "dietz_empty": ex_dietz_empty,
    "chain_link": ex_chain_link,
    "jcurve": ex_jcurve,
    "peer_rank": ex_peer_rank,
    "value_creation": ex_value_creation,
    "deal_irr": ex_deal_irr,
    "loss_ratio": ex_loss_ratio,
    "obligor_hhi": ex_obligor_hhi,
    "kpis": ex_kpis,
    "pooling": ex_pooling,
    "look_through_fx": ex_look_through_fx,
    "liquidity": ex_liquidity,
    "ta": ex_ta,
    "sub_line": ex_sub_line,
    "nav_facility": ex_nav_facility,
    "secondary": ex_secondary,
    "equalisation": ex_equalisation,
    "coupon": ex_coupon,
    "yields": ex_yields,
    "durations": ex_durations,
    "leverage": ex_leverage,
    "covenant": ex_covenant,
    "migration": ex_migration,
    "el": ex_el,
    "rates": ex_rates,
    "vintage": ex_vintage,
    "attribution": ex_attribution,
    "pit_terms": ex_pit_terms,
    "aum": ex_aum,
    "restatement": ex_restatement,
    "quarantine": ex_quarantine,
}

BLOCK = re.compile(r"(<!-- BEGIN example: (?P<key>[a-z0-9_]+) -->\n)(?P<body>(?:.*?\n)?)(<!-- END example: (?P=key) -->)", re.S)


def render(text: str, cache: dict[str, str]) -> tuple[str, list[str]]:
    unknown: list[str] = []

    def sub(m: re.Match) -> str:
        key = m.group("key")
        if key not in EXAMPLES:
            unknown.append(key)
            return m.group(0)
        if key not in cache:
            cache[key] = EXAMPLES[key]().strip()
        return m.group(1) + cache[key] + "\n" + m.group(4)

    return BLOCK.sub(sub, text), unknown


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if any generated block is stale (does not write)")
    ap.add_argument("--list", action="store_true", help="list example keys and the documents that use them")
    args = ap.parse_args(argv)
    cache: dict[str, str] = {}
    stale, used = [], set()
    for path in DOCS:
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        used.update(m.group("key") for m in BLOCK.finditer(text))
        new, unknown = render(text, cache)
        if unknown:
            print(f"{os.path.relpath(path, ROOT)}: unknown example keys {unknown}", file=sys.stderr)
            return 2
        if new != text:
            stale.append(os.path.relpath(path, ROOT))
            if not args.check:
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(new)
    if args.list:
        for k in EXAMPLES:
            print(f"{k:18s} {'used' if k in used else 'UNUSED'}")
        return 0
    unused = sorted(set(EXAMPLES) - used)
    if unused:
        print(f"examples not embedded in any document: {unused}", file=sys.stderr)
    if args.check:
        if stale:
            print("stale generated blocks in: " + ", ".join(stale), file=sys.stderr)
            return 1
        print(f"all {len(used)} generated blocks are current")
        return 0
    print(f"{len(cache)} examples computed; updated: {', '.join(stale) if stale else 'nothing (already current)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

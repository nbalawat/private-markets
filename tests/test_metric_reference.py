"""Engine vs independent reference implementations (tests/metric_reference.py).

Every case states the hand arithmetic in a comment. Tolerances are explicit.
Tests for confirmed engine bugs are marked xfail(strict=True, reason="BUG: ...").
"""

from __future__ import annotations

import datetime as dt
import math

import numpy as np
import pandas as pd
import pytest

from pm_analytics import cashflows as cf
from pm_analytics import credit as cr
from pm_analytics import fund_metrics as fm
from pm_analytics import pme as pm
from pm_analytics import value_creation as vc
from pm_analytics import waterfall as wf

import metric_reference as R

D = dt.date
TIGHT = 1e-9
IRR_TOL = 1e-6  # absolute, on annualised rates


def nan(x) -> bool:
    return x is None or (isinstance(x, float) and math.isnan(x))


# =========================================================================== year_fractions
def test_year_fractions_act365_leap_year():
    # 2020-01-01 -> 2020-03-01 = 31 + 29 = 60 days ; -> 2021-01-01 = 366 days (leap year)
    yf = cf.year_fractions(["2020-01-01", "2020-03-01", "2021-01-01"])
    assert yf == pytest.approx([0.0, 60 / 365, 366 / 365], abs=TIGHT)


def test_year_fractions_default_base_is_earliest_not_first():
    # unsorted input: earliest is 2019-07-01 -> fractions measured from it
    ds = ["2020-07-01", "2019-07-01", "2021-07-01"]
    assert cf.year_fractions(ds) == pytest.approx(R.ref_year_fractions(ds), abs=TIGHT)
    assert cf.year_fractions(ds)[1] == 0.0


def test_year_fractions_explicit_base():
    ds = [D(2022, 1, 1), D(2023, 1, 1)]
    out = cf.year_fractions(ds, base=D(2022, 7, 1))
    # 2022-07-01 -> 2022-01-01 = -181 days ; -> 2023-01-01 = +184 days
    assert out == pytest.approx([-181 / 365, 184 / 365], abs=TIGHT)


# =========================================================================== xnpv
def test_xnpv_worked():
    # -100 + 110/1.1 = 0  (2021 is not a leap year: exactly 365 days)
    assert cf.xnpv(0.10, [-100, 110], ["2021-01-01", "2022-01-01"]) == pytest.approx(0.0, abs=1e-9)
    # -100 + 50/1.1 + 60/1.21 = -100 + 45.4545 + 49.5868 = -4.9587
    v = cf.xnpv(0.10, [-100, 50, 60], ["2021-01-01", "2022-01-01", "2023-01-01"])
    assert v == pytest.approx(-100 + 50 / 1.1 + 60 / 1.21, abs=1e-9)


def test_xnpv_matches_reference_random():
    rng = np.random.default_rng(1)
    for _ in range(25):
        n = rng.integers(2, 12)
        days = np.sort(rng.integers(0, 4000, n))
        dates = [D(2015, 1, 1) + dt.timedelta(days=int(x)) for x in days]
        amts = rng.normal(0, 100, n).tolist()
        r = float(rng.uniform(-0.5, 0.8))
        assert cf.xnpv(r, amts, dates) == pytest.approx(R.ref_xnpv(r, amts, dates), rel=1e-10, abs=1e-9)


# =========================================================================== xirr
def test_xirr_two_year_exact():
    # -100 -> 121 after 730 days (2021,2022 non-leap) : (1.21)^(1/2) - 1 = 10%
    assert cf.xirr([-100, 121], ["2021-01-01", "2023-01-01"]) == pytest.approx(0.10, abs=IRR_TOL)


def test_xirr_excel_doc_example():
    flows = [-10000, 2750, 4250, 3250, 2750]
    dates = ["2008-01-01", "2008-03-01", "2008-10-30", "2009-02-15", "2009-04-01"]
    assert cf.xirr(flows, dates) == pytest.approx(R.ref_xirr(flows, dates), abs=IRR_TOL)
    assert cf.xirr(flows, dates) == pytest.approx(0.373363, abs=1e-6)


def test_xirr_no_distributions_all_negative_all_positive_nan():
    assert nan(cf.xirr([-100, -50], ["2020-01-01", "2021-01-01"]))
    assert nan(cf.xirr([100, 50], ["2020-01-01", "2021-01-01"]))
    assert nan(cf.xirr([-100, 0.0], ["2020-01-01", "2021-01-01"]))


def test_xirr_near_total_loss():
    # -100 then +1 one year later: IRR = 1/100 - 1 = -99%
    assert cf.xirr([-100, 1], ["2021-01-01", "2022-01-01"]) == pytest.approx(-0.99, abs=IRR_TOL)


def test_xirr_high_return_short_period():
    # -100 -> +200 after 0.25y (91.25 days not integral; use 73 days = 0.2y): 2^(1/0.2)-1 = 31
    assert cf.xirr([-100, 200], [D(2021, 1, 1), D(2021, 3, 15)]) == pytest.approx(R.ref_xirr([-100, 200], [D(2021, 1, 1), D(2021, 3, 15)]), rel=1e-6)


def test_xirr_multiple_sign_changes_returns_a_root():
    # -100, +230, -132 at 0,1,2 years. With x = 1/(1+r): -132x^2 + 230x - 100 = 0
    # x = (230 +/- 10)/264 -> r = 10% or 20%. Excel (guess 10%) returns 10%.
    flows, dates = [-100, 230, -132], ["2021-01-01", "2022-01-01", "2023-01-01"]
    roots = R.ref_xirr_all_roots(flows, dates)
    assert roots == pytest.approx([0.10, 0.20], abs=1e-8)
    got = cf.xirr(flows, dates)
    assert any(abs(got - r) < IRR_TOL for r in roots)
    assert got == pytest.approx(0.10, abs=IRR_TOL)  # closest to the default guess


def test_xirr_two_roots_newton_diverges():
    # NPV changes sign twice: roots at -87.3% and -45.9% (grid+bisection reference); NPV < 0 at both -99.99% and +100%.
    flows = [31, 43, 37, -73, 17]
    dates = ["2020-01-13", "2021-06-14", "2022-01-01", "2022-10-08", "2023-05-26"]
    roots = R.ref_xirr_all_roots(flows, dates)
    assert roots == pytest.approx([-0.873256, -0.459484], abs=1e-5)
    got = cf.xirr(flows, dates)
    assert any(abs(got - r) < IRR_TOL for r in roots)


def test_xirr_unsorted_input_and_same_day_flows():
    # order must not matter; flows on the same date net
    a = cf.xirr([50, -100, 71], ["2022-01-01", "2021-01-01", "2023-01-01"])
    assert a == pytest.approx(R.ref_xirr([50, -100, 71], ["2022-01-01", "2021-01-01", "2023-01-01"]), abs=IRR_TOL)
    b = cf.xirr([-60, -40, 121], ["2021-01-01", "2021-01-01", "2023-01-01"])
    assert b == pytest.approx(0.10, abs=IRR_TOL)


def test_xirr_matches_reference_random_conventional_flows():
    # conventional pattern (all calls before all distributions) -> unique root
    rng = np.random.default_rng(7)
    for _ in range(40):
        nc, nd = int(rng.integers(1, 6)), int(rng.integers(1, 8))
        days = np.sort(rng.choice(np.arange(0, 4500), nc + nd, replace=False))
        dates = [D(2012, 3, 31) + dt.timedelta(days=int(x)) for x in days]
        amts = (-rng.uniform(1, 100, nc)).tolist() + rng.uniform(0, 80, nd).tolist()
        ref = R.ref_xirr(amts, dates)
        got = cf.xirr(amts, dates)
        if nan(ref):
            assert nan(got)
        else:
            assert got == pytest.approx(ref, abs=IRR_TOL), (amts, dates)


# =========================================================================== irr_with_terminal_value
def test_irr_with_terminal_value_worked():
    # -100 on 2021-01-01, NAV 121 on 2023-01-01 -> 10%
    v = cf.irr_with_terminal_value([-100], ["2021-01-01"], 121, "2023-01-01")
    assert v == pytest.approx(0.10, abs=IRR_TOL)


def test_irr_with_zero_terminal_value():
    # zero NAV must behave like plain XIRR: -100, +50 after one year -> -50%
    v = cf.irr_with_terminal_value([-100, 50], ["2021-01-01", "2022-01-01"], 0.0, "2022-06-30")
    assert v == pytest.approx(-0.5, abs=IRR_TOL)


def test_irr_with_terminal_value_matches_reference():
    amts, dates = [-100, -50, 30, 40], ["2016-02-29", "2017-06-30", "2019-12-31", "2020-02-29"]
    v = cf.irr_with_terminal_value(amts, dates, 150.0, "2021-12-31")
    assert v == pytest.approx(R.ref_irr_with_terminal_value(amts, dates, 150.0, "2021-12-31"), abs=IRR_TOL)


# =========================================================================== modified dietz / TWR
def test_modified_dietz_contribution_mid_period():
    # B=100, E=120, +10 at mid-period (w=0.5): (120-100-10)/(100+5) = 10/105
    assert cf.modified_dietz(100, 120, [10], [0.5]) == pytest.approx(10 / 105, abs=TIGHT)


def test_modified_dietz_distribution():
    # B=100, E=90, -20 at w=0.75 (invested 75% of the period): (90-100+20)/(100-15) = 10/85
    assert cf.modified_dietz(100, 90, [-20], [0.75]) == pytest.approx(10 / 85, abs=TIGHT)


def test_modified_dietz_no_flows_is_simple_return():
    assert cf.modified_dietz(100, 103, [], []) == pytest.approx(0.03, abs=TIGHT)


def test_modified_dietz_zero_begin_value():
    # fund's first quarter: B=0, +100 called at w=0.5, E=105 -> 5/50 = 10%
    assert cf.modified_dietz(0, 105, [100], [0.5]) == pytest.approx(R.ref_modified_dietz(0, 105, [100], [0.5]), abs=TIGHT)


def test_chain_link():
    # 1.1 * 0.9 * 1.05 = 1.0395
    assert cf.chain_link([0.10, -0.10, 0.05]) == pytest.approx(0.0395, abs=TIGHT)
    assert cf.chain_link([0.10, -0.10, 0.05]) == pytest.approx(R.ref_chain_link([0.10, -0.10, 0.05]), abs=TIGHT)
    assert cf.chain_link([-1.0, 0.5]) == pytest.approx(-1.0, abs=TIGHT)
    # CONVENTION: empty input -> NaN ("no periods") rather than the empty-product 0.0; both are defensible.
    assert nan(cf.chain_link([]))


def test_chain_link_missing_period_is_not_silently_dropped():
    # GIPS: a TWR over a span with a missing sub-period return is undefined. The engine drops NaN/None
    # periods and links the rest (1.1 * 1.1 - 1 = 21%), silently overstating coverage.
    assert nan(cf.chain_link([0.10, float("nan"), 0.10]))


test_chain_link_missing_period_is_not_silently_dropped = pytest.mark.xfail(
    strict=True, reason="CONVENTION: cashflows.py:147 filters non-finite period returns before linking; GIPS requires the gap to make the "
    "linked return undefined (or be reported). Not used by any gold table today.")(test_chain_link_missing_period_is_not_silently_dropped)


def test_annualise_multi_year():
    # (1.21)^(1/2) - 1 = 10%
    assert cf.annualise(0.21, 2.0) == pytest.approx(0.10, abs=TIGHT)
    assert cf.annualise(0.21, 2.0) == pytest.approx(R.ref_annualise(0.21, 2.0), abs=TIGHT)


def test_annualise_total_loss():
    assert cf.annualise(-1.0, 3.0) == pytest.approx(-1.0, abs=TIGHT)


@pytest.mark.xfail(strict=True, reason="CONVENTION: annualise() always annualises; GIPS 2020 forbids annualising periods < 1 year "
                   "(1.05^2-1 = 10.25% is reported instead of 5%). Pure helper, not used by gold; callers must guard.")
def test_annualise_sub_year_gips():
    # GIPS 2020: returns for periods < 1 year must not be annualised.
    # Reported value for a 0.5y period should be the cumulative 5%, not 1.05^2-1 = 10.25%.
    assert cf.annualise(0.05, 0.5) == pytest.approx(0.05, abs=TIGHT)


def test_annualise_zero_years():
    assert nan(cf.annualise(0.1, 0.0))


# =========================================================================== multiples
def test_multiples_worked():
    # PI 100, D 60, NAV 90, commitment 125 -> TVPI 1.5, DPI .6, RVPI .9, PIC .8, unfunded 25, exposure 115
    m = fm.multiples(100, 60, 90, 125)
    ref = R.ref_multiples(100, 60, 90, 125)
    for k, v in ref.items():
        assert getattr(m, k) == pytest.approx(v, abs=TIGHT), k
    assert m.tvpi == pytest.approx(m.dpi + m.rvpi, abs=TIGHT)


def test_multiples_zero_paid_in_and_zero_nav():
    m = fm.multiples(0, 0, 0, 100)
    assert nan(m.tvpi) and nan(m.dpi) and nan(m.rvpi)
    assert m.unfunded == pytest.approx(100)
    m2 = fm.multiples(100, 130, 0.0, 100)  # fully realised fund
    assert m2.tvpi == pytest.approx(1.3) and m2.rvpi == 0.0 and m2.unfunded == pytest.approx(0.0)


def test_multiples_overcalled_unfunded_not_negative():
    # paid-in 110 > commitment 100 (calls for fees outside commitment / recycling): unfunded floored at 0
    m = fm.multiples(110, 0, 100, 100)
    assert m.unfunded >= 0


# =========================================================================== j-curve / duration
def test_j_curve_worked():
    # cum net: 2020 -100 ; 2021 -100-50+10=-140 (trough) ; 2022 -60 ; 2023 +40 (break-even)
    # years 2020-01-01 -> 2023-01-01 = 366+365+365 = 1096 days
    ds = ["2020-01-01", "2021-01-01", "2022-01-01", "2023-01-01"]
    j = fm.j_curve(ds, [100, 50, 0, 0], [0, 10, 80, 100])
    assert j["trough_net_cash_flow"] == pytest.approx(-140)
    assert pd.Timestamp(j["trough_date"]) == pd.Timestamp("2021-01-01")
    assert pd.Timestamp(j["breakeven_date"]) == pd.Timestamp("2023-01-01")
    assert j["years_to_breakeven"] == pytest.approx(1096 / 365, abs=TIGHT)


def test_j_curve_never_breaks_even():
    j = fm.j_curve(["2020-01-01", "2021-01-01"], [100, 0], [0, 30])
    assert j["trough_net_cash_flow"] == pytest.approx(-100)
    assert j["breakeven_date"] is None or pd.isna(j["breakeven_date"])
    assert nan(j["years_to_breakeven"])


def test_j_curve_unsorted_and_same_day():
    ds = ["2022-01-01", "2020-01-01", "2020-01-01", "2021-06-30"]
    c, d = [0, 100, 0, 20], [150, 0, 5, 0]
    j, ref = fm.j_curve(ds, c, d), R.ref_j_curve(ds, c, d)
    assert j["trough_net_cash_flow"] == pytest.approx(ref["trough_net_cash_flow"])  # -115
    assert pd.Timestamp(j["breakeven_date"]) == pd.Timestamp(ref["breakeven_date"])


def test_capital_weighted_duration_worked():
    # C 100 @ t=0 ; D 50 @ 731/365 ; residual 50 assumed returned at as_of = 1461/365
    # dist-weighted time = (50*731 + 50*1461)/100/365 = 1096/365 ; contribution time 0
    v = fm.capital_weighted_duration(["2020-01-01", "2022-01-01"], [100, 0], [0, 50], "2024-01-01")
    assert v == pytest.approx(1096 / 365, abs=TIGHT)
    assert v == pytest.approx(R.ref_capital_weighted_duration(["2020-01-01", "2022-01-01"], [100, 0], [0, 50], "2024-01-01"), abs=TIGHT)


def test_capital_weighted_duration_fully_realised():
    # D (130) > C (100): no residual; (50*366 + 80*731)/130/365 = 1.6181
    ds = ["2020-01-01", "2021-01-01", "2022-01-01"]
    v = fm.capital_weighted_duration(ds, [100, 0, 0], [0, 50, 80], "2023-01-01")
    assert v == pytest.approx((50 * 366 + 80 * 731) / 130 / 365, abs=TIGHT)


# =========================================================================== quartile rank
def test_quartile_rank_top_and_bottom():
    assert fm.quartile_rank(0.25, [0.05, 0.1, 0.15, 0.2])[0] == 1
    assert fm.quartile_rank(0.01, [0.05, 0.1, 0.15, 0.2])[0] == 4


def test_quartile_rank_consistent_with_quartile_boundaries():
    # peers [1,2,3,4]: upper quartile (linear interp.) = 3.25, median 2.5, lower 1.75
    # value 3.1 is BELOW the published upper-quartile boundary -> 2nd quartile.
    peers = [1.0, 2.0, 3.0, 4.0]
    assert R.ref_quartile_boundaries(peers) == pytest.approx((3.25, 2.5, 1.75))
    assert R.ref_quartile_from_boundaries(3.1, peers) == 2
    assert fm.quartile_rank(3.1, peers)[0] == 2


def test_quartile_rank_lower_is_better():
    q, _ = fm.quartile_rank(0.01, [0.05, 0.1, 0.15, 0.2], higher_is_better=False)
    assert q == 1


def test_quartile_rank_empty_peers():
    q, p = fm.quartile_rank(0.1, [])
    assert q is None and nan(p)


# =========================================================================== loss ratio
def test_loss_ratio_worked():
    # costs 100 x3 ; values 0, 200, 50 -> losses 100+50 = 150 / 300 ; 1 of 3 deals >= cost
    got = fm.loss_ratio([100, 100, 100], [0, 200, 50])
    ref = R.ref_loss_ratio([100, 100, 100], [0, 200, 50])
    for k in ref:
        assert got[k] == pytest.approx(ref[k], abs=TIGHT), k


# =========================================================================== PME family
PME_CASE = dict(
    dates=[pd.Timestamp("2015-01-01"), pd.Timestamp("2018-01-01")],
    contributions=[100.0, 0.0],
    distributions=[0.0, 120.0],
    index_at_flow=[100.0, 120.0],
    index_at_asof=130.0,
    nav=80.0,
    as_of=pd.Timestamp("2020-01-01"),
)


def test_pme_worked_ks_lambda_ln_nav():
    # FV(C) = 100*130/100 = 130 ; FV(D) = 120*130/120 = 130
    # KS = (130 + 80)/130 = 1.61538 ; LN NAV = 130 - 130 = 0 ; PME+ lambda = (130-80)/130
    r = pm.compute_pme(**PME_CASE)
    assert r.ks_pme == pytest.approx(210 / 130, abs=TIGHT)
    assert r.ln_pme_nav == pytest.approx(0.0, abs=1e-9)
    assert r.pme_plus_lambda == pytest.approx(50 / 130, abs=TIGHT)


def test_pme_all_irr_variants_match_reference():
    r = pm.compute_pme(**PME_CASE)
    ref = R.ref_pme(**PME_CASE)
    for k in ("direct_alpha", "direct_alpha_continuous", "pme_plus_irr"):
        assert getattr(r, k) == pytest.approx(ref[k], abs=IRR_TOL), k
    # Here LN NAV is exactly 0 (the replicating portfolio is fully liquidated): the LN IRR is the IRR of the
    # realised flows -100 (2015-01-01), +120 (2018-01-01): 1.2^(365/1096) - 1 = 6.26%. Defined for ln_nav >= 0.
    assert ref["ln_pme_irr"] == pytest.approx(0.0626, abs=1e-4)
    assert r.ln_pme_irr == pytest.approx(ref["ln_pme_irr"], abs=IRR_TOL)


def test_pme_direct_alpha_relation_to_ks():
    # Direct alpha > 0 iff KS-PME > 1 (both measure the same index-adjusted surplus)
    r = pm.compute_pme(**PME_CASE)
    assert (r.direct_alpha > 0) == (r.ks_pme > 1)
    assert r.direct_alpha_continuous == pytest.approx(math.log1p(r.direct_alpha), abs=TIGHT)


def test_pme_fund_tracks_index():
    r = pm.compute_pme([pd.Timestamp("2015-01-01")], [100.0], [0.0], [100.0], 150.0, 150.0, pd.Timestamp("2020-01-01"))
    assert r.ks_pme == pytest.approx(1.0)
    assert r.direct_alpha == pytest.approx(0.0, abs=1e-9)
    fund_irr = cf.xirr([-100, 150], ["2015-01-01", "2020-01-01"])
    assert r.ln_pme_irr == pytest.approx(fund_irr, abs=IRR_TOL)  # LN NAV == fund NAV


def test_pme_no_distributions():
    # PME+ lambda undefined (FV(D)=0); KS and LN still defined.
    args = dict(PME_CASE, distributions=[0.0, 0.0], contributions=[100.0, 20.0])
    r = pm.compute_pme(**args)
    ref = R.ref_pme(**args)
    # FV(C) = 130 + 20*130/120 = 151.667 ; KS = 80/151.667
    assert r.ks_pme == pytest.approx(80 / (130 + 20 * 130 / 120), abs=TIGHT)
    assert r.ln_pme_nav == pytest.approx(ref["ln_pme_nav"], abs=1e-9)
    assert nan(r.pme_plus_lambda) or not math.isfinite(r.pme_plus_lambda)


def test_pme_ln_negative_nav_reported():
    # Strong outperformer: LN replicating NAV goes negative (known LN-PME flaw) - value still reported
    args = dict(dates=[pd.Timestamp("2015-01-01"), pd.Timestamp("2017-01-01")], contributions=[100.0, 0.0],
                distributions=[0.0, 300.0], index_at_flow=[100.0, 110.0], index_at_asof=120.0, nav=10.0,
                as_of=pd.Timestamp("2019-01-01"))
    r = pm.compute_pme(**args)
    # 120 - 300*120/110 = -207.27
    assert r.ln_pme_nav == pytest.approx(120 - 300 * 120 / 110, abs=1e-9)


def test_pme_random_vs_reference():
    rng = np.random.default_rng(11)
    for _ in range(20):
        n = int(rng.integers(3, 10))
        days = np.sort(rng.choice(np.arange(0, 3000), n, replace=False))
        dates = [pd.Timestamp("2014-01-01") + pd.Timedelta(days=int(x)) for x in days]
        c = [float(rng.uniform(10, 50)) if i < n // 2 else 0.0 for i in range(n)]
        d = [0.0 if i < n // 2 else float(rng.uniform(5, 40)) for i in range(n)]
        idx = (100 * np.exp(np.cumsum(rng.normal(0.02, 0.05, n)))).tolist()
        args = dict(dates=dates, contributions=c, distributions=d, index_at_flow=idx,
                    index_at_asof=idx[-1] * 1.05, nav=float(rng.uniform(0, 100)), as_of=pd.Timestamp("2023-06-30"))
        r, ref = pm.compute_pme(**args), R.ref_pme(**args)
        assert r.ks_pme == pytest.approx(ref["ks_pme"], rel=1e-10)
        assert r.ln_pme_nav == pytest.approx(ref["ln_pme_nav"], rel=1e-10, abs=1e-9)
        assert r.pme_plus_lambda == pytest.approx(ref["pme_plus_lambda"], rel=1e-10)
        assert r.direct_alpha == pytest.approx(ref["direct_alpha"], abs=IRR_TOL)
        if ref["pme_plus_irr"] == ref["pme_plus_irr"]:
            assert r.pme_plus_irr == pytest.approx(ref["pme_plus_irr"], abs=IRR_TOL)


# =========================================================================== waterfall
@pytest.mark.parametrize(
    "total,paid_in,pref,carry,cu",
    [
        (150, 100, 10, 0.2, 1.0),  # ROC 100, pref 10, CU 2.5 (=.25*10), split 37.5 -> 30/7.5
        (200, 100, 20, 0.2, 1.0),  # GP = 20% of 100 profit = 20
        (126.6667, 100, 20, 0.2, 0.8),  # partial CU: X = .2*20/.6 = 6.667, GP .8*X = 5.333
        (200, 100, 20, 0.2, 0.8),  # CU 6.667 (GP 5.333, LP 1.333), split 73.333 -> GP 14.667 ; GP 20
        (115, 100, 20, 0.2, 1.0),  # below hurdle: all LP
        (80, 100, 20, 0.2, 1.0),  # below capital: all LP
        (150, 100, 10, 0.2, 0.0),  # no catch-up: 40 above hurdle split 32/8
        (150, 100, 0, 0.2, 1.0),  # no pref: 50 split 40/10
    ],
)
def test_european_waterfall_vs_reference(total, paid_in, pref, carry, cu):
    terms = wf.FundTerms(carry_rate=carry, catch_up_rate=cu)
    got = wf.european_waterfall(total, paid_in, pref, terms)
    ref = R.ref_european_waterfall(total, paid_in, pref, carry, cu)
    for k, v in ref.items():
        assert got[k] == pytest.approx(v, abs=1e-6), k
    assert got["lp_total"] + got["gp_total"] == pytest.approx(total, abs=1e-9)


def test_accrued_pref_partial_return():
    # C 100 @2021-01-01 ; D 50 @2022-01-01 ; T 2023-01-01 ; h 8%
    # 100*(1.08^2-1) - 50*(1.08^1-1) = 16.64 - 4 = 12.64
    p = wf.accrued_preferred_return(["2021-01-01"], [100.0], ["2022-01-01"], [50.0], "2023-01-01", 0.08)
    assert p == pytest.approx(12.64, abs=1e-9)
    assert p == pytest.approx(R.ref_accrued_pref(["2021-01-01"], [100.0], ["2022-01-01"], [50.0], "2023-01-01", 0.08), abs=1e-9)


def test_accrued_pref_leap_year_and_floor():
    # leap year 2020: 366 days -> 100*(1.08^(366/365)-1)
    p = wf.accrued_preferred_return(["2020-01-01"], [100.0], [], [], "2021-01-01", 0.08)
    assert p == pytest.approx(100 * (1.08 ** (366 / 365) - 1), rel=1e-12)
    # D 300 one year in: 16.64 - 24 < 0 -> floored at 0
    p0 = wf.accrued_preferred_return(["2021-01-01"], [100.0], ["2022-01-01"], [300.0], "2023-01-01", 0.08)
    assert p0 == 0.0


@pytest.mark.parametrize(
    "period,in_ip,basis,expected",
    [
        (0.25, True, "INVESTED_CAPITAL", 0.02 * 1000 * 0.25),  # 5.0 on commitment
        (0.25, False, "INVESTED_CAPITAL", 0.015 * 600 * 0.25),  # 2.25 on invested
        (0.25, False, "NAV", 0.015 * 500 * 0.25),  # 1.875 on NAV
        (1.0, False, "COMMITMENT", 0.015 * 1000),  # 15
    ],
)
def test_management_fee(period, in_ip, basis, expected):
    terms = wf.FundTerms(mgmt_fee_rate=0.02, post_ip_fee_rate=0.015, fee_basis_post_ip=basis)
    got = wf.management_fee(period, in_ip, 1000.0, 600.0, 500.0, terms)
    assert got == pytest.approx(expected, abs=TIGHT)
    assert got == pytest.approx(R.ref_management_fee(period, in_ip, 1000.0, 600.0, 500.0, 0.02, 0.015, basis), abs=TIGHT)


def test_management_fee_negative_nav_basis_floored():
    terms = wf.FundTerms(fee_basis_post_ip="NAV")
    assert wf.management_fee(0.25, False, 1000.0, 600.0, -10.0, terms) >= 0.0


# =========================================================================== value creation
def test_value_creation_ebitda_worked():
    # w .5 ; R 100->120 ; E 20->30 (m .20->.25) ; x 10->12 ; ND 50->40
    # rev = .5*20*.2*10 = 20 ; margin = .5*120*.05*10 = 30 ; multiple = .5*30*2 = 30 ; delev = 5
    # total 85 = .5*((360-40) - (200-50)) = .5*170
    got = vc.value_creation_bridge(0.5, 100, 20, 10, 50, 120, 30, 12, 40)
    ref = R.ref_value_creation(0.5, 100, 20, 10, 50, 120, 30, 12, 40)
    for k, v in ref.items():
        assert got[k] == pytest.approx(v, abs=1e-9), k
    assert got["vc_total"] == pytest.approx(0.5 * ((30 * 12 - 40) - (20 * 10 - 50)))


def test_value_creation_revenue_basis():
    # EV/Revenue: R 100->150, x 2->3, ND 0->10 -> rev 50*2=100 ; mult 150*1=150 ; delev -10 ; total 240
    got = vc.value_creation_bridge(1.0, 100, -5, 2, 0, 150, -2, 3, 10, basis="REVENUE")
    ref = R.ref_value_creation(1.0, 100, -5, 2, 0, 150, -2, 3, 10, basis="REVENUE")
    for k, v in ref.items():
        assert got[k] == pytest.approx(v, abs=1e-9), k


def test_value_creation_other_residual():
    got = vc.value_creation_bridge(0.5, 100, 20, 10, 50, 120, 30, 12, 40, actual_value_change=80.0)
    assert got["vc_other"] == pytest.approx(-5.0)
    assert got["vc_total"] == pytest.approx(80.0)


# =========================================================================== credit: coupons & yields
@pytest.mark.parametrize(
    "args,expected_cash,expected_total",
    [
        (("FLOATING", 0.002, 550, 100, None, 0.0), 0.065, 0.065),  # floor binds: 1% + 5.5%
        (("FLOATING", 0.05, 550, 100, None, 0.0), 0.105, 0.105),  # floor not binding
        (("FLOATING", -0.005, 400, 0, None, 0.0), 0.04, 0.04),  # negative EURIBOR, 0% floor
        (("FLOATING", 0.05, 600, 75, None, 0.02), 0.11, 0.13),  # cash + 2% PIK
        (("FIXED", 0.05, 0, None, 0.09, 0.03), 0.09, 0.12),  # fixed + PIK
        (("FIXED", 0.05, 0, None, 0.09, 0.0), 0.09, 0.09),  # PIK toggled off
    ],
)
def test_current_coupon(args, expected_cash, expected_total):
    got = cr.current_coupon(*args)
    ref = R.ref_current_coupon(*args)
    assert got["cash_coupon"] == pytest.approx(expected_cash, abs=TIGHT) == ref["cash_coupon"]
    assert got["total_coupon"] == pytest.approx(expected_total, abs=TIGHT)
    assert got["pik_coupon"] == pytest.approx(got["total_coupon"] - got["cash_coupon"], abs=TIGHT)


def test_all_in_yield_worked():
    # 0.1217571 + ((100-98.22)/100 + 0.0031)/3 = 0.1217571 + 0.0209/3 = 0.12872377
    v = cr.all_in_yield(0.1217571, 98.22, 0.0031)
    assert v == pytest.approx(0.1217571 + 0.0209 / 3, abs=1e-12)
    assert cr.all_in_yield(0.08, 100.0, 0.0) == pytest.approx(0.08)
    assert cr.all_in_yield(0.08, 97.0, 0.01, 4.0) == pytest.approx(R.ref_all_in_yield(0.08, 97.0, 0.01, 4.0))


def test_price_from_yield_worked():
    # par bond prices at par; zero-coupon 5y @8% q-comp: 100/1.02^20 = 67.29713
    assert cr.price_from_yield(0.09, 0.09, 5) == pytest.approx(100.0, abs=1e-9)
    assert cr.price_from_yield(0.08, 0.0, 5) == pytest.approx(100 / 1.02**20, abs=1e-9)


@pytest.mark.parametrize("y,c,n,a", [(0.10, 0.09, 5, 0.01), (0.07, 0.11, 3, 0.0), (0.12, 0.08, 6, 0.05), (0.15, 0.15, 7, 0.01)])
def test_price_yield_vs_reference_integer_quarters(y, c, n, a):
    p = cr.price_from_yield(y, c, n, a)
    assert p == pytest.approx(R.ref_price(y, c, n, a), abs=1e-8)
    assert cr.yield_from_price(p, c, n, a) == pytest.approx(y, abs=1e-8)


@pytest.mark.parametrize("y,c,n", [(0.10, 0.09, 4.6), (0.08, 0.08, 2.1)])
def test_price_vs_reference_broken_period(y, c, n):
    # non-integer quarters: cash flows dated back from maturity, full first coupon (dirty price)
    assert cr.price_from_yield(y, c, n) == pytest.approx(R.ref_price(y, c, n), abs=1e-6)


def test_yield_to_worst_premium_callable():
    # price 103, 10% coupon, 5y, callable 102 @1y, 101 @2y -> worst is a call yield < YTM
    calls = [(1.0, 102.0), (2.0, 101.0)]
    got = cr.yield_to_worst(103.0, 0.10, 5.0, 0.0, calls)
    ref = R.ref_ytw(103.0, 0.10, 5.0, 0.0, calls)
    assert got == pytest.approx(ref, abs=1e-7)
    assert got < cr.yield_from_price(103.0, 0.10, 5.0)


def test_yield_to_worst_discount_bond_equals_ytm():
    calls = [(1.0, 102.0), (2.0, 101.0), (3.0, 100.0)]
    assert cr.yield_to_worst(97.0, 0.10, 5.0, 0.0, calls) == pytest.approx(cr.yield_from_price(97.0, 0.10, 5.0), abs=1e-9)


def test_yield_to_worst_non_call_period():
    # still in non-call period: first call in 2y at 101 -> not callable now; YTW = min(YTM, YTC@2y)
    calls = [(2.0, 101.0)]
    got = cr.yield_to_worst(104.0, 0.10, 5.0, 0.0, calls)
    assert got == pytest.approx(R.ref_ytw(104.0, 0.10, 5.0, 0.0, calls), abs=1e-7)


def test_yield_to_worst_ignores_past_and_post_maturity_calls():
    calls = [(-0.5, 103.0), (7.0, 100.0)]
    assert cr.yield_to_worst(99.0, 0.09, 5.0, 0.0, calls) == pytest.approx(cr.yield_from_price(99.0, 0.09, 5.0), abs=1e-9)


def test_durations_worked():
    # 8% par 5y quarterly: Mac (periods) = (1+i)/i * (1 - (1+i)^-n) = 51*(1-1.02^-20) -> /4
    d = cr.durations(0.08, 0.08, 5)
    mac = 51 * (1 - 1.02**-20) / 4
    assert d["macaulay_duration"] == pytest.approx(mac, abs=1e-9)
    assert d["modified_duration"] == pytest.approx(mac / 1.02, abs=1e-9)
    assert d["wal_years"] == pytest.approx(5.0)
    z = cr.durations(0.08, 0.0, 5)  # zero coupon: Mac = maturity
    assert z["macaulay_duration"] == pytest.approx(5.0, abs=1e-9)


def test_durations_amortising_wal():
    # 1% p.a. amortisation, 5y: .25 per quarter for 19 quarters + 95.25 balloon
    # WAL = (.25 * sum_{k=1..19} k/4 + 95.25*5)/100 = (11.875 + 476.25)/100 = 4.88125
    d = cr.durations(0.09, 0.09, 5, 0.01)
    assert d["wal_years"] == pytest.approx(4.88125, abs=1e-9)
    ref = R.ref_durations(0.09, 0.09, 5, 0.01)
    for k in ref:
        assert d[k] == pytest.approx(ref[k], abs=1e-9), k


@pytest.mark.parametrize(
    "actual,threshold,direction,expected",
    [(5.0, 6.0, "MAX", 1 / 6), (7.0, 6.0, "MAX", -1 / 6), (6.0, 6.0, "MAX", 0.0),
     (1.5, 2.0, "MIN", -0.25), (3.0, 2.0, "MIN", 0.5)],
)
def test_covenant_headroom(actual, threshold, direction, expected):
    assert cr.covenant_headroom(actual, threshold, direction) == pytest.approx(expected, abs=TIGHT)
    assert R.ref_covenant_headroom(actual, threshold, direction) == pytest.approx(expected, abs=TIGHT)


# =========================================================================== credit risk
def test_expected_loss_one_year():
    # Basel: 2% * 40% * 1000 = 8
    assert cr.expected_loss(0.02, 0.4, 1000.0) == pytest.approx(8.0, abs=TIGHT)
    assert cr.expected_loss(0.0, 0.4, 1000.0) == 0.0
    assert cr.expected_loss(1.0, 0.4, 1000.0) == pytest.approx(400.0)


def test_expected_loss_multi_year_bounded_by_lgd_ead():
    # 5y horizon, 30% annual PD: cumulative PD = 1 - 0.7^5 = 0.83193 -> EL = 332.77
    # A linear PD*h = 1.5 would give EL 600 > LGD*EAD = 400 (impossible).
    got = cr.expected_loss(0.30, 0.4, 1000.0, horizon_years=5.0)
    assert got <= 0.4 * 1000.0 + 1e-9
    assert got == pytest.approx(R.ref_expected_loss(0.30, 0.4, 1000.0, 5.0), rel=1e-9)


def test_annualised_default_rate():
    # one-year window: 2 / 100 = 2%
    assert cr.annualised_default_rate(2.0, 100.0, 1.0) == pytest.approx(0.02, abs=TIGHT)
    # zero average par -> undefined
    assert nan(cr.annualised_default_rate(0.0, 0.0, 1.0))


def test_annualised_default_rate_sub_year_cdr():
    # quarter with 1% defaulted: CDR = 1 - 0.99^4 = 3.9404% (simple x4 would give 4%)
    assert cr.annualised_default_rate(1.0, 100.0, 0.25) == pytest.approx(1 - 0.99**4, abs=1e-12)


def test_herfindahl():
    # shares .5,.3,.2 -> .25+.09+.04 = .38 ; given as par amounts must normalise
    assert cr.herfindahl([0.5, 0.3, 0.2]) == pytest.approx(0.38)
    assert cr.herfindahl([50e6, 30e6, 20e6]) == pytest.approx(0.38)
    assert cr.herfindahl([1, 1, 1, 1]) == pytest.approx(0.25)
    assert cr.herfindahl([7.0]) == pytest.approx(1.0)
    assert nan(cr.herfindahl([]))


# =========================================================================== conventions adopted by the fixes
def test_xirr_root_choice_and_multiple_root_flag():
    # -100, +230, -132: roots 10% and 20%; the reported IRR is the root closest to the 10% seed, and the
    # stream is flagged as having several IRRs.
    irr, n = cf.xirr_with_roots([-100, 230, -132], ["2021-01-01", "2022-01-01", "2023-01-01"])
    assert irr == pytest.approx(0.10, abs=IRR_TOL) and n == 2
    irr, n = cf.xirr_with_roots([-100, 121], ["2021-01-01", "2023-01-01"])  # 1.21^(365/730) - 1 = 10%
    assert irr == pytest.approx(0.10, abs=IRR_TOL) and n == 1
    assert cf.xirr_roots([-100, -5], ["2021-01-01", "2022-01-01"]) == []


def test_dietz_day_weights_and_undefined_denominator():
    # Q2 2024: 2024-03-31 -> 2024-06-30 = 91 days. A flow on 2024-05-15 is invested for 46 days: W = 46/91.
    w = cf.dietz_weights(["2024-05-15", "2024-06-30", "2024-04-01"], "2024-03-31", "2024-06-30")
    assert w == pytest.approx([46 / 91, 0.0, 90 / 91])
    # BMV 100, +10 contributed on 2024-05-15, EMV 115: (115 - 100 - 10) / (100 + 10*46/91) = 4.7525%
    assert cf.modified_dietz(100, 115, [10], [46 / 91]) == pytest.approx(5 / (100 + 10 * 46 / 91), abs=TIGHT)
    # fee-only quarter with no NAV: BMV 0, fee 1 called on the last day -> average capital 0 -> undefined
    assert nan(cf.modified_dietz(0.0, 0.0, [1.0], [0.0]))
    # fee 1 called mid-quarter and paid away, no NAV at either end: (0 - 0 - 1)/(0.5) = -200% is meaningless -> undefined
    assert nan(cf.modified_dietz(0.0, 0.0, [1.0], [0.5]))


def test_multiples_ilpa_unfunded_adds_back_recallable():
    # commitment 100, paid in 90, 20 of distributions recallable: unfunded = 100 - 90 + 20 = 30
    assert fm.multiples(90, 50, 60, 100, recallable_distributed=20).unfunded == pytest.approx(30.0)
    # LP view: contributions against the commitment per the capital account (85) differ from cash paid in (90,
    # e.g. equalisation interest outside the commitment): unfunded = 100 - 85 + 20 = 35
    m = fm.multiples(90, 50, 60, 100, recallable_distributed=20, paid_in_against_commitment=85)
    assert m.unfunded == pytest.approx(35.0) and m.exposure == pytest.approx(95.0)


def test_peer_rank_mid_rank_ties_and_linear_boundaries():
    # golden GB01 TVPI 2.0625 vs peers (1.40, 1.80, 2.0625, 2.50, 2.90): 2 below + half of 1 tie -> (2 + 0.5)/5 = 50.
    # Linear boundaries: LQ = 1.80, median = 2.0625, UQ = 2.50; 2.0625 >= median -> quartile 2.
    r = fm.peer_rank(2.0625, [1.40, 1.80, 2.0625, 2.50, 2.90])
    assert r["percentile"] == pytest.approx(50.0)
    assert (r["lower_quartile"], r["median"], r["upper_quartile"]) == pytest.approx((1.80, 2.0625, 2.50))
    assert r["quartile"] == 2
    none = fm.peer_rank(float("nan"), [1.0, 2.0])
    assert none["quartile"] is None and nan(none["percentile"]) and none["median"] == pytest.approx(1.5)


def test_pme_plus_unreliable_outside_lambda_band():
    # FV(C) = 100*200/100 = 200, FV(D) = 1*200/150 = 1.333, NAV 150: lambda = (200 - 150)/1.333 = 37.5 > 10
    args = dict(dates=[pd.Timestamp("2015-01-01"), pd.Timestamp("2017-01-01")], contributions=[100.0, 0.0],
                distributions=[0.0, 1.0], index_at_flow=[100.0, 150.0], index_at_asof=200.0, nav=150.0,
                as_of=pd.Timestamp("2020-01-01"))
    r = pm.compute_pme(**args)
    assert r.pme_plus_lambda == pytest.approx(37.5)
    assert nan(r.pme_plus_irr) and r.pme_plus_reliable is False
    assert pm.compute_pme(**PME_CASE).pme_plus_reliable is True


def test_clean_price_subtracts_accrued_interest():
    # 4.6y loan: coupon dates at 0.1, 0.35, ..., 4.6 -> 0.15y of the current period has accrued:
    # accrued = 100 * 9% * 0.15 = 1.35 per 100 of par; clean = dirty - 1.35
    assert cr.accrued_interest(0.09, 4.6) == pytest.approx(1.35)
    dirty = R.ref_price(0.10, 0.09, 4.6)
    assert cr.price_from_yield(0.10, 0.09, 4.6, clean=True) == pytest.approx(dirty - 1.35, abs=1e-9)
    assert cr.yield_from_price(dirty - 1.35, 0.09, 4.6, clean=True) == pytest.approx(0.10, abs=1e-10)
    # whole quarters: nothing accrued, clean == dirty
    assert cr.accrued_interest(0.09, 5.0) == 0.0


def test_durations_broken_period_vs_reference_and_wal_within_term():
    d = cr.durations(0.09, 0.09, 4.86, 0.01)
    ref = R.ref_durations(0.09, 0.09, 4.86, 0.01)
    for k in ref:
        assert d[k] == pytest.approx(ref[k], abs=1e-9), k
    assert d["wal_years"] <= 4.86 and d["macaulay_duration"] <= 4.86


def test_call_schedule_price_in_force_on_each_coupon_date():
    # '102/101', 3y to maturity, 0.5y since origination: coupon dates 0.25..2.75 (maturity excluded).
    # contract year = floor(0.5 + c): c = 0.25 -> year 0 -> 102; c = 0.5, 0.75, 1.0, 1.25 -> year 1 -> 101; c >= 1.5 -> par
    cs = cr.call_schedule("102/101", 3.0, 0.5)
    assert [t for t, _ in cs] == pytest.approx([0.25 * k for k in range(1, 12)])
    assert [p for _, p in cs] == [102.0, 101.0, 101.0, 101.0, 101.0] + [100.0] * 6
    # missing protection (None / NaN): prepayable at par on every coupon date >= 1 month away
    assert cr.call_schedule(float("nan"), 0.6, 0.0) == [(pytest.approx(0.1), 100.0), (pytest.approx(0.35), 100.0)]
    assert cr.call_schedule(None, 0.6, 0.0)[0][1] == 100.0


def test_ytw_call_exercisable_now():
    # golden GC01-L3: '102/101', age 2.75y, 3y left, price 102.5, 9% coupon. Next quarter (age 3.0) is in the par
    # window: yield to a par call in 0.25y = 4 * ((100 + 2.25)/102.5 - 1) = -0.9756%
    import pandas as pd_  # noqa: F401
    row = pd.DataFrame([dict(price_pct=102.5, total_coupon=0.09, years_to_maturity=3.0, amort_rate=0.0,
                             years_since_origination=2.75, call_protection="102/101")])
    out = cr.credit_yield_frame(row).iloc[0]
    assert out["ytw"] == pytest.approx(4 * (102.25 / 102.5 - 1), abs=1e-9)
    # golden GC01-L1: no protection (NaN), price 100.5, 10.3% coupon: 4 * ((100 + 2.575)/100.5 - 1) = 8.2587%
    row = pd.DataFrame([dict(price_pct=100.5, total_coupon=0.103, years_to_maturity=3.0, amort_rate=0.0,
                             years_since_origination=1.0, call_protection=float("nan"))])
    assert cr.credit_yield_frame(row).iloc[0]["ytw"] == pytest.approx(4 * (102.575 / 100.5 - 1), abs=1e-9)


def test_xirr_degenerate_stream_below_floor_is_null():
    """Glossary: an IRR below -99% (e.g. -100 then +0.01 a year later: -99.99%) is not meaningful -> NULL, in the engine
    and the reference alike; -99% itself is kept (test_xirr_near_total_loss)."""
    amounts, dates = [-100, 0.01], ["2021-01-01", "2022-01-01"]
    assert math.isnan(cf.xirr(amounts, dates))
    assert math.isnan(R.ref_xirr(amounts, dates))

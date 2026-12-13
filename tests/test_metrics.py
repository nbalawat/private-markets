import math

import numpy as np
import pandas as pd
import pytest

from pm_analytics import (
    FundTerms,
    accrued_preferred_return,
    compute_pme,
    covenant_headroom,
    current_coupon,
    european_waterfall,
    loss_ratio,
    multiples,
    performance_summary,
    price_from_yield,
    quartile_rank,
    value_creation_bridge,
    xirr,
    yield_from_price,
)
from pm_analytics.credit import credit_yield_frame, durations
from pm_analytics.forecasting import TAParams, calibrate, project, simulate_from_inception
from pm_analytics.spark_udfs import performance_for_group


def test_xirr_simple_one_year():
    assert xirr([-100, 110], ["2020-01-01", "2020-12-31"]) == pytest.approx(0.10, abs=2e-4)


def test_xirr_matches_excel_reference():
    # Excel XIRR example: -10000, 2750, 4250, 3250, 2750 -> 37.34%
    flows = [-10000, 2750, 4250, 3250, 2750]
    dates = ["2008-01-01", "2008-03-01", "2008-10-30", "2009-02-15", "2009-04-01"]
    assert xirr(flows, dates) == pytest.approx(0.373363, abs=1e-5)


def test_xirr_negative_and_undefined():
    assert xirr([-100, 50], ["2021-01-01", "2022-01-01"]) == pytest.approx(-0.5, abs=1e-4)
    assert math.isnan(xirr([-100, -50], ["2020-01-01", "2021-01-01"]))


def test_multiples():
    m = multiples(paid_in=100, distributed=60, nav=90, commitment=125)
    assert m.tvpi == pytest.approx(1.5)
    assert m.dpi == pytest.approx(0.6)
    assert m.rvpi == pytest.approx(0.9)
    assert m.pic == pytest.approx(0.8)
    assert m.unfunded == pytest.approx(25)


def test_pme_equals_one_when_fund_tracks_index():
    # Fund invests 100 and its NAV grows exactly like the index -> KS-PME 1, direct alpha 0
    dates = [pd.Timestamp("2015-01-01")]
    idx_flow = [100.0]
    idx_t = 150.0
    r = compute_pme(dates, [100.0], [0.0], idx_flow, idx_t, nav=150.0, as_of=pd.Timestamp("2020-01-01"))
    assert r.ks_pme == pytest.approx(1.0)
    assert r.direct_alpha == pytest.approx(0.0, abs=1e-6)
    assert r.ln_pme_nav == pytest.approx(150.0)


def test_pme_outperformance():
    dates = [pd.Timestamp("2015-01-01"), pd.Timestamp("2018-01-01")]
    r = compute_pme(dates, [100.0, 0.0], [0.0, 120.0], [100.0, 120.0], 130.0, nav=80.0, as_of=pd.Timestamp("2020-01-01"))
    # FV contributions = 130 ; FV distributions = 120*130/120 = 130 ; KS = (130+80)/130
    assert r.ks_pme == pytest.approx(210 / 130)
    assert r.direct_alpha > 0
    assert r.pme_plus_lambda == pytest.approx((130 - 80) / 130)


def test_waterfall_tiers_sum_and_carry_share():
    terms = FundTerms(carry_rate=0.2, pref_rate=0.08, catch_up_rate=1.0)
    w = european_waterfall(total_distributable=200, paid_in=100, pref_accrued=20, terms=terms)
    assert w["lp_total"] + w["gp_total"] == pytest.approx(200)
    # full catch-up reached -> GP has exactly 20% of profits (100)
    assert w["gp_total"] == pytest.approx(20)
    # below hurdle -> no carry
    w2 = european_waterfall(115, 100, 20, terms)
    assert w2["gp_total"] == 0 and w2["lp_total"] == pytest.approx(115)


def test_waterfall_partial_catch_up():
    terms = FundTerms(carry_rate=0.2, pref_rate=0.08, catch_up_rate=0.8)
    # catch-up size = 0.2*20/(0.8-0.2)=6.667 -> GP 5.333 during catch-up
    w = european_waterfall(126.6667, 100, 20, terms)
    assert w["gp_catch_up"] == pytest.approx(0.8 * 6.6667, rel=1e-3)


def test_accrued_pref():
    p = accrued_preferred_return(["2020-01-01"], [100.0], [], [], "2021-01-01", 0.08)
    assert p == pytest.approx(100 * (1.08 ** (366 / 365) - 1), rel=1e-6)


def test_value_creation_bridge_reconciles():
    b = value_creation_bridge(0.8, 100, 20, 10, 100, 150, 36, 11, 60)
    eq0 = 20 * 10 - 100
    eq1 = 36 * 11 - 60
    assert b["vc_total"] == pytest.approx(0.8 * (eq1 - eq0))
    assert b["vc_deleveraging"] == pytest.approx(0.8 * 40)


def test_credit_yields_round_trip():
    p = price_from_yield(0.10, 0.09, 5, amort_rate=0.01)
    assert p < 100
    assert yield_from_price(p, 0.09, 5, amort_rate=0.01) == pytest.approx(0.10, abs=1e-8)
    assert yield_from_price(100, 0.09, 5) == pytest.approx(0.09, abs=1e-8)
    d = durations(0.09, 0.09, 5)
    assert 3.5 < d["macaulay_duration"] < 4.5


def test_coupon_floor_and_headroom():
    c = current_coupon("FLOATING", 0.002, 550, 100, None)
    assert c["cash_coupon"] == pytest.approx(0.065)
    assert covenant_headroom(5.0, 6.0, "MAX") == pytest.approx(1 / 6)
    assert covenant_headroom(1.5, 2.0, "MIN") == pytest.approx(-0.25)


def test_credit_yield_frame_ytw_below_ytm_for_premium():
    df = pd.DataFrame(
        {"price_pct": [101.5], "total_coupon": [0.11], "years_to_maturity": [5.0], "amort_rate": [0.0], "years_since_origination": [2.0], "call_protection": [None]}
    )
    out = credit_yield_frame(df)
    assert out["ytw"].iloc[0] <= out["ytm"].iloc[0]


def test_quartile_and_loss_ratio():
    q, pct = quartile_rank(0.25, [0.05, 0.1, 0.15, 0.2])
    assert q == 1 and pct == 100
    lr = loss_ratio([100, 100, 100], [0, 200, 50])
    assert lr["loss_ratio"] == pytest.approx(150 / 300)
    assert lr["batting_average"] == pytest.approx(1 / 3)


def test_performance_summary_and_group_engine():
    pdf = pd.DataFrame(
        {
            "fund_id": ["F1"] * 3,
            "as_of_date": [pd.Timestamp("2020-12-31")] * 3,
            "flow_date": pd.to_datetime(["2016-01-15", "2017-06-30", "2019-03-31"]),
            "contribution": [100.0, 50.0, 0.0],
            "distribution": [0.0, 0.0, 80.0],
            "nav_at_asof": [140.0] * 3,
            "commitment": [200.0] * 3,
            "index_at_flow": [100.0, 110.0, 120.0],
            "index_at_asof": [130.0] * 3,
        }
    )
    out = performance_for_group(pdf, ["fund_id", "as_of_date"])
    row = out.iloc[0]
    assert row["tvpi"] == pytest.approx(220 / 150)
    assert row["unfunded"] == pytest.approx(50)
    assert 0 < row["irr"] < 0.2
    assert row["ks_pme"] > 1
    s = performance_summary(pdf["flow_date"], pdf["contribution"], pdf["distribution"], 140, "2020-12-31")
    assert s["irr"] == pytest.approx(row["irr"])


def test_takahashi_alexander_projection_and_calibration():
    p = TAParams(rate_of_contribution=[0.25, 0.45, 0.6], bow=2.5, growth=0.12, life_years=12)
    sim = simulate_from_inception(p, 1.0, 48)
    assert sim["paid_in"].iloc[-1] <= 1.0 + 1e-9
    assert (sim["nav"] >= -1e-9).all()
    hist = sim.assign(
        fund_id="X",
        cum_contribution_pct=sim["contribution"].cumsum(),
        cum_distribution_pct=sim["distribution"].cumsum(),
        nav_pct=sim["nav"],
    )
    best, rmse = calibrate(hist)
    assert rmse < 0.05
    fwd = project(best, 100.0, 20, 70.0, 80.0, 8)
    assert len(fwd) == 8

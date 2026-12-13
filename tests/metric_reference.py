"""Independent reference implementations of the private-markets metrics.

Written from industry definitions only (ILPA, GIPS, CFA Institute, standard
fixed-income maths, Kaplan-Schoar 2005, Gredil-Griffiths-Stucke 2014 Direct
Alpha, Long-Nickels ICM, Rouvinez 2003 PME+, Basel EL = PD x LGD x EAD), *without*
reference to ``pm_analytics``. Plain Python / numpy only so the two code paths
share nothing but the inputs.

Sign convention (LP perspective, as in the engine's module docs):
contributions negative, distributions positive, NAV a final positive flow.
"""

from __future__ import annotations

import datetime as _dt
import math
from typing import Iterable, Sequence

import numpy as np

DAYS_PER_YEAR = 365.0  # ACT/365 Fixed (Excel XIRR / XNPV convention)


# --------------------------------------------------------------------------- dates
def to_date(d) -> _dt.date:
    if isinstance(d, _dt.datetime):
        return d.date()
    if isinstance(d, _dt.date):
        return d
    if hasattr(d, "to_pydatetime"):  # pandas Timestamp
        return d.to_pydatetime().date()
    if isinstance(d, np.datetime64):
        return _dt.date.fromisoformat(str(d.astype("datetime64[D]")))
    return _dt.date.fromisoformat(str(d)[:10])


def ref_year_fractions(dates: Iterable, base=None) -> list[float]:
    ds = [to_date(d) for d in dates]
    b = to_date(base) if base is not None else min(ds)
    return [(d - b).days / DAYS_PER_YEAR for d in ds]


# --------------------------------------------------------------------------- NPV / IRR
def ref_xnpv(rate: float, amounts: Sequence[float], dates: Iterable, base=None) -> float:
    t = ref_year_fractions(dates, base)
    return float(sum(a / (1.0 + rate) ** ti for a, ti in zip(amounts, t)))


def _bisect(f, lo, hi, tol=1e-13, it=400):
    flo = f(lo)
    for _ in range(it):
        mid = 0.5 * (lo + hi)
        fm = f(mid)
        if fm == 0 or (hi - lo) < tol * max(1.0, abs(mid)):
            return mid
        if (fm > 0) == (flo > 0):
            lo, flo = mid, fm
        else:
            hi = mid
    return 0.5 * (lo + hi)


# glossary: IRRs below -99% are not meaningful (degenerate streams) -> NULL
_GRID = np.concatenate([np.linspace(-0.990001, -0.5, 400), np.linspace(-0.5, 2.0, 5000)[1:], np.geomspace(2.0, 1e4, 3000)[1:]])


def ref_xirr_all_roots(amounts: Sequence[float], dates: Iterable) -> list[float]:
    """Every root of XNPV(r)=0 on (-99%, 1e6%) found by a dense grid + bisection."""
    a = np.asarray([float(x) for x in amounts])
    if not ((a > 0).any() and (a < 0).any()):
        return []
    t = np.asarray(ref_year_fractions(dates))
    if np.ptp(t) == 0:  # every flow on the same day: IRR undefined
        return []

    def f(r):
        return float(np.sum(a / (1.0 + r) ** t))

    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        vals = (a[None, :] / np.power(1.0 + _GRID[:, None], t[None, :])).sum(axis=1)
    roots = []
    for i in np.nonzero(np.isfinite(vals[:-1]) & np.isfinite(vals[1:]) & ((vals[:-1] > 0) != (vals[1:] > 0)) | (vals[:-1] == 0))[0]:
        roots.append(float(_GRID[i]) if vals[i] == 0 else _bisect(f, float(_GRID[i]), float(_GRID[i + 1])))
    return [r for r in roots if r >= -0.99 - 1e-9]


def ref_xirr(amounts: Sequence[float], dates: Iterable, guess: float = 0.1) -> float:
    """Annualised IRR; with several roots return the one closest to ``guess`` (Excel-like)."""
    roots = ref_xirr_all_roots(amounts, dates)
    if not roots:
        return float("nan")
    return min(roots, key=lambda r: abs(r - guess))


def ref_irr_with_terminal_value(amounts, dates, terminal_value, as_of) -> float:
    return ref_xirr(list(amounts) + [terminal_value], list(dates) + [as_of])


# --------------------------------------------------------------------------- TWR / MWR
def ref_modified_dietz(begin_value, end_value, flows, weights) -> float:
    """GIPS / CFA: R = (EMV - BMV - sum CF) / (BMV + sum w_i CF_i)."""
    num = end_value - begin_value - sum(flows)
    den = begin_value + sum(w * f for w, f in zip(weights, flows))
    return num / den if den != 0 else float("nan")


def ref_chain_link(rs: Sequence[float]) -> float:
    p = 1.0
    for r in rs:
        p *= 1.0 + r
    return p - 1.0


def ref_annualise(cum: float, years: float) -> float:
    """GIPS: (1+R)^(1/years) - 1; GIPS forbids annualising periods < 1 year."""
    if years <= 0 or cum < -1:
        return float("nan")
    return (1.0 + cum) ** (1.0 / years) - 1.0


# --------------------------------------------------------------------------- multiples (ILPA)
def ref_multiples(paid_in, distributed, nav, commitment=None, recallable_distributed=0.0) -> dict:
    nan = float("nan")
    tv = distributed + nav
    out = {
        "total_value": tv,
        "net_gain": tv - paid_in,
        "tvpi": tv / paid_in if paid_in else nan,
        "dpi": distributed / paid_in if paid_in else nan,
        "rvpi": nav / paid_in if paid_in else nan,
    }
    if commitment is not None:
        # ILPA: unfunded = commitment - contributions + recallable distributions
        unf = max(commitment - paid_in + recallable_distributed, 0.0)
        out.update(pic=paid_in / commitment if commitment else nan, unfunded=unf, exposure=nav + unf)
    return out


def ref_j_curve(dates, contributions, distributions) -> dict:
    by = {}
    for d, c, x in zip(dates, contributions, distributions):
        d = to_date(d)
        by[d] = by.get(d, 0.0) + (x - c)
    ds = sorted(by)
    cum, s = [], 0.0
    for d in ds:
        s += by[d]
        cum.append(s)
    i_tr = int(np.argmin(cum))
    be = next((ds[j] for j in range(i_tr + 1, len(ds)) if cum[j] >= 0), None)
    return {
        "trough_net_cash_flow": cum[i_tr],
        "trough_date": ds[i_tr],
        "breakeven_date": be,
        "years_to_breakeven": (be - ds[0]).days / DAYS_PER_YEAR if be else float("nan"),
    }


def ref_capital_weighted_duration(dates, contributions, distributions, as_of) -> float:
    """Distribution-weighted mean time minus contribution-weighted mean time; any
    capital not yet returned (sum C - sum D, if > 0) is treated as returned at as_of."""
    t = ref_year_fractions(list(dates) + [as_of])
    t_flows, T = t[:-1], t[-1]
    C, D = sum(contributions), sum(distributions)
    if C <= 0:
        return float("nan")
    tc = sum(c * ti for c, ti in zip(contributions, t_flows)) / C
    resid = max(C - D, 0.0)
    td = (sum(d * ti for d, ti in zip(distributions, t_flows)) + resid * T) / (D + resid)
    return td - tc


def ref_quartile_boundaries(peers) -> tuple[float, float, float]:
    """(upper quartile, median, lower quartile) of peers - linear interpolation (numpy default),
    the convention used by Cambridge/Burgiss-style quartile tables."""
    p = np.asarray(peers, float)
    return float(np.percentile(p, 75)), float(np.percentile(p, 50)), float(np.percentile(p, 25))


def ref_quartile_from_boundaries(value, peers, higher_is_better=True) -> int:
    uq, med, lq = ref_quartile_boundaries(peers)
    if not higher_is_better:
        uq, lq = lq, uq
        value, uq, med, lq = -value, -uq, -med, -lq
    if value >= uq:
        return 1
    if value >= med:
        return 2
    if value >= lq:
        return 3
    return 4


def ref_loss_ratio(cost, value) -> dict:
    tot = sum(cost)
    lost = sum(c - v for c, v in zip(cost, value) if v < c)
    impaired = sum(c for c, v in zip(cost, value) if v < c)
    return {
        "loss_ratio": lost / tot,
        "batting_average": sum(1 for c, v in zip(cost, value) if v >= c) / len(cost),
        "impaired_cost_share": impaired / tot,
    }


# --------------------------------------------------------------------------- PME family
def ref_pme(dates, contributions, distributions, index_at_flow, index_at_asof, nav, as_of) -> dict:
    """KS-PME, Direct Alpha (GGS 2014), Long-Nickels ICM, PME+ (Rouvinez 2003)."""
    fv = [index_at_asof / i for i in index_at_flow]
    fvC = sum(c * f for c, f in zip(contributions, fv))
    fvD = sum(d * f for d, f in zip(distributions, fv))
    ks = (fvD + nav) / fvC if fvC else float("nan")
    # Direct alpha: IRR of index-future-valued net flows plus NAV
    da_flows = [(d - c) * f for c, d, f in zip(contributions, distributions, fv)] + [nav]
    da = ref_xirr(da_flows, list(dates) + [as_of])
    # Long-Nickels: replicate flows in the index; terminal value = index NAV
    ln_nav = fvC - fvD
    # undefined when the replicating portfolio would be short (ln_nav < 0); ln_nav == 0 is the IRR of the realised flows
    ln_irr = ref_xirr([d - c for c, d in zip(contributions, distributions)] + [ln_nav], list(dates) + [as_of]) if ln_nav >= -1e-9 * fvC else float("nan")
    # PME+: scale distributions by lambda so the index portfolio ends at fund NAV. Platform convention (glossary):
    # outside 0 <= lambda <= 10 the scaled stream is dominated by the scaling and PME+ is reported as unreliable (NaN).
    lam = (fvC - nav) / fvD if fvD else float("nan")
    pp_ok = bool(fvD) and 0.0 <= lam <= 10.0
    pp_irr = ref_xirr([lam * d - c for c, d in zip(contributions, distributions)] + [nav], list(dates) + [as_of]) if pp_ok else float("nan")
    return {
        "ks_pme": ks,
        "direct_alpha": da,
        "direct_alpha_continuous": math.log1p(da) if da == da else float("nan"),
        "ln_pme_nav": ln_nav,
        "ln_pme_irr": ln_irr,
        "pme_plus_lambda": lam,
        "pme_plus_irr": pp_irr,
    }


# --------------------------------------------------------------------------- waterfall / fees
def ref_european_waterfall(total, paid_in, pref, carry=0.2, catch_up=1.0) -> dict:
    rem = total
    roc = min(rem, paid_in); rem -= roc
    pr = min(rem, pref); rem -= pr
    # catch-up tier size X solves catch_up * X = carry * (pref + X)
    if catch_up > carry and catch_up > 0:
        X = carry * pref / (catch_up - carry)
    else:
        X = 0.0
    cu = min(rem, X); rem -= cu
    gp_cu, lp_cu = catch_up * cu, (1 - catch_up) * cu
    gp_split, lp_split = carry * rem, (1 - carry) * rem
    return {
        "lp_return_of_capital": roc, "lp_preferred_return": pr, "gp_catch_up": gp_cu, "lp_catch_up": lp_cu,
        "lp_carry_split": lp_split, "gp_carry_split": gp_split,
        "lp_total": roc + pr + lp_cu + lp_split, "gp_total": gp_cu + gp_split,
    }


def ref_accrued_pref(c_dates, cs, d_dates, ds, as_of, h) -> float:
    T = to_date(as_of)
    yf = lambda d: (T - to_date(d)).days / DAYS_PER_YEAR  # noqa: E731
    fvc = sum(c * (1 + h) ** yf(d) for d, c in zip(c_dates, cs))
    fvd = sum(x * (1 + h) ** yf(d) for d, x in zip(d_dates, ds))
    # Economic definition: hurdle balance (compounded contributions less compounded
    # distributions) minus capital still unreturned, floored at 0.
    pref = (fvc - fvd) - (sum(cs) - sum(ds))
    return max(pref, 0.0)


def ref_management_fee(period_years, in_ip, commitment, invested, nav, rate_ip=0.02, rate_post=0.015, basis="INVESTED_CAPITAL") -> float:
    if in_ip:
        return rate_ip * commitment * period_years
    b = {"INVESTED_CAPITAL": invested, "NAV": nav, "COMMITMENT": commitment}[basis]
    return rate_post * max(b, 0.0) * period_years


def ref_value_creation(w, R0, E0, x0, N0, R1, E1, x1, N1, basis="EBITDA", actual=None) -> dict:
    if basis == "EBITDA":
        m0, m1 = E0 / R0, E1 / R1
        rg = w * (R1 - R0) * m0 * x0
        me = w * R1 * (m1 - m0) * x0
        mx = w * E1 * (x1 - x0)
    else:
        rg = w * (R1 - R0) * x0
        me = 0.0
        mx = w * R1 * (x1 - x0)
    dl = w * (N0 - N1)
    tot4 = rg + me + mx + dl
    other = (actual - tot4) if actual is not None else 0.0
    return {"vc_revenue_growth": rg, "vc_margin_expansion": me, "vc_multiple_expansion": mx,
            "vc_deleveraging": dl, "vc_other": other, "vc_total": tot4 + other}


# --------------------------------------------------------------------------- credit
def ref_current_coupon(rate_type, ref_rate, spread_bps, floor_bps, fixed_coupon, pik_rate=0.0) -> dict:
    pik = pik_rate or 0.0
    if rate_type == "FIXED":
        cash = fixed_coupon
    else:
        floor = (floor_bps or 0.0) / 1e4
        cash = max(ref_rate, floor) + spread_bps / 1e4
    return {"cash_coupon": cash, "pik_coupon": pik, "total_coupon": cash + pik}


def ref_all_in_yield(total_coupon, oid_price, upfront_fee_pct, life=3.0) -> float:
    """Direct-lending 'all-in yield at par': coupon + (OID discount + upfront fee) / 3y."""
    return total_coupon + ((100.0 - oid_price) / 100.0 + upfront_fee_pct) / life


def ref_cash_flows(coupon, years, amort_rate=0.0, redemption=100.0):
    """Quarterly loan cash flows per 100 of par, dated back from maturity
    (t_k = years - (n-k)/4; a broken first period still pays a full coupon,
    i.e. the result is a dirty price). Amortisation is
    amort_rate p.a. of original par paid quarterly; interest on opening balance;
    remaining balance redeemed at ``redemption``% of par at maturity."""
    n = max(int(math.ceil(years * 4 - 1e-9)), 1)
    times = [years - (n - k) / 4.0 for k in range(1, n + 1)]
    bal = 100.0
    out = []
    for k, t in enumerate(times, 1):
        frac = 0.25  # full coupon on every payment date (dirty-price street convention)
        interest = bal * coupon * frac
        if k < n:
            amort = min(bal, 100.0 * amort_rate * frac)
            bal -= amort
            out.append((t, interest + amort, amort))
        else:
            out.append((t, interest + bal * redemption / 100.0, bal))
    return out


def ref_price(y, coupon, years, amort=0.0, redemption=100.0) -> float:
    return sum(cf / (1 + y / 4) ** (4 * t) for t, cf, _ in ref_cash_flows(coupon, years, amort, redemption))


def ref_yield(price, coupon, years, amort=0.0, redemption=100.0) -> float:
    return _bisect(lambda y: ref_price(y, coupon, years, amort, redemption) - price, -0.9, 5.0, tol=1e-15)


def ref_ytw(price, coupon, years, amort, calls) -> float:
    ys = [ref_yield(price, coupon, years, amort)]
    for t, px in calls:
        if 0 < t < years:
            ys.append(ref_yield(price, coupon, t, amort, px))
    return min(ys)


def ref_durations(y, coupon, years, amort=0.0) -> dict:
    cfs = ref_cash_flows(coupon, years, amort)
    pv = [(t, cf / (1 + y / 4) ** (4 * t)) for t, cf, _ in cfs]
    P = sum(v for _, v in pv)
    mac = sum(t * v for t, v in pv) / P
    prin = sum(p for _, _, p in cfs)
    wal = sum(t * p for t, _, p in cfs) / prin
    return {"macaulay_duration": mac, "modified_duration": mac / (1 + y / 4), "wal_years": wal}


def ref_accrued(coupon, maturity) -> float:
    """Interest accrued since the last coupon date per 100 of par: the current period runs from t_1 - 0.25 to
    t_1 = T - (n-1)/4 (coupon dates dated back from maturity); accrued = 100 * coupon * (0.25 - t_1)."""
    n = max(int(math.ceil(maturity * 4 - 1e-9)), 1)
    t1 = maturity - (n - 1) / 4.0
    return 100.0 * coupon * (0.25 - t1)


def ref_flows_to(coupon, horizon, maturity, amort_rate=0.0, redemption=100.0):
    """Flows per 100 of par to a redemption at ``horizon`` <= maturity, on the loan's own coupon grid (dated back from
    maturity). Coupon dates before the horizon pay a full quarter of interest plus amortisation; the redemption pays the
    interest accrued since the previous coupon date plus the balance at ``redemption``% of par."""
    n = max(int(math.ceil(maturity * 4 - 1e-9)), 1)
    grid = [maturity - (n - k) / 4.0 for k in range(1, n + 1)]
    bal, out, prev = 100.0, [], grid[0] - 0.25
    for t in grid:
        if t >= horizon - 1e-9:
            break
        amort = min(bal, 100.0 * amort_rate / 4.0)
        out.append((t, bal * coupon / 4.0 + amort, amort))
        bal -= amort
        prev = t
    out.append((horizon, bal * coupon * (horizon - prev) + bal * redemption / 100.0, bal))
    return out


def ref_yield_clean(price, coupon, horizon, maturity, amort=0.0, redemption=100.0) -> float:
    """Yield (quarterly compounding) solving clean price + accrued = PV of ref_flows_to."""
    target = price + ref_accrued(coupon, maturity)
    flows = ref_flows_to(coupon, horizon, maturity, amort, redemption)
    return _bisect(lambda y: sum(cf / (1 + y / 4) ** (4 * t) for t, cf, _ in flows) - target, -0.9, 5.0, tol=1e-15)


def ref_call_dates(call_protection, maturity, age) -> list:
    """Every coupon date at least one month away and before maturity, at the call price in force on that date:
    premium of contract year floor(age + t) from 'p1/p2/...', par after (and par throughout without protection)."""
    prems = [float(x) for x in call_protection.split("/")] if isinstance(call_protection, str) and call_protection else []
    n = max(int(math.ceil(maturity * 4 - 1e-9)), 1)
    out = []
    for k in range(1, n):
        t = maturity - (n - k) / 4.0
        if t < 1.0 / 12.0:
            continue
        yr = int(math.floor(age + t + 1e-9))
        out.append((t, prems[yr] if yr < len(prems) else 100.0))
    return out


def ref_ytw_clean(price, coupon, maturity, amort, call_protection, age) -> float:
    ys = [ref_yield_clean(price, coupon, maturity, maturity, amort)]
    for t, px in ref_call_dates(call_protection, maturity, age):
        ys.append(ref_yield_clean(price, coupon, t, maturity, amort, px))
    ys = [y for y in ys if y == y]
    return min(ys) if ys else float("nan")


def ref_covenant_headroom(actual, threshold, direction) -> float:
    if not threshold:
        return float("nan")
    if direction == "MAX":
        return (threshold - actual) / threshold
    return (actual - threshold) / threshold


def ref_expected_loss(pd_annual, lgd, ead, horizon=1.0) -> float:
    """Basel EL = PD x LGD x EAD, PD over the horizon compounded from the annual PD."""
    pd_h = 1.0 - (1.0 - pd_annual) ** horizon
    return pd_h * lgd * ead


def ref_annualised_default_rate(defaulted, avg_par, years) -> float:
    """CDR convention: 1 - (1 - period default rate)^(1/years)."""
    if avg_par <= 0 or years <= 0:
        return float("nan")
    return 1.0 - (1.0 - defaulted / avg_par) ** (1.0 / years)


def ref_herfindahl(weights) -> float:
    w = np.asarray([x for x in weights if x == x], float)
    s = w.sum()
    if len(w) == 0 or s == 0:
        return float("nan")
    return float(((w / s) ** 2).sum())

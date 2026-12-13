"""Private credit analytics: coupons, yields, duration, WAL, credit risk and covenants.

Conventions
-----------
* Prices are quoted in % of par (e.g. 98.5).
* Rates are decimals (0.065 = 6.5%); spreads in bps where named ``*_bps``.
* Loans pay quarterly; yields are nominal annual rates with quarterly compounding.
* Floating-rate coupon = max(reference rate, floor) + spread  (+ PIK if any).
* "All-in yield" follows the direct-lending convention of amortising OID and
  upfront fees over an assumed 3-year life.
"""

from __future__ import annotations

import math
from typing import Sequence

import numpy as np
import pandas as pd

FREQ = 4

# Illustrative through-the-cycle PD (annual) by internal risk rating 1..5 and LGD by seniority.
RATING_PD = {1: 0.005, 2: 0.015, 3: 0.04, 4: 0.12, 5: 0.35}
SENIORITY_LGD = {
    "FIRST_LIEN": 0.35,
    "UNITRANCHE": 0.40,
    "REVOLVER": 0.30,
    "SECOND_LIEN": 0.60,
    "MEZZANINE": 0.75,
    "SUBORDINATED": 0.75,
}


def current_coupon(rate_type: str, ref_rate: float, spread_bps: float, floor_bps: float, fixed_coupon: float, pik_rate: float = 0.0) -> dict:
    pik = float(pik_rate or 0.0)
    if str(rate_type).upper() == "FIXED":
        cash = float(fixed_coupon or 0.0)
    else:
        base = max(float(ref_rate or 0.0), float(floor_bps or 0.0) / 1e4)
        cash = base + float(spread_bps or 0.0) / 1e4
    return {"cash_coupon": cash, "pik_coupon": pik, "total_coupon": cash + pik}


def all_in_yield(total_coupon: float, oid_price: float, upfront_fee_pct: float, assumed_life_years: float = 3.0) -> float:
    discount = (100.0 - float(oid_price or 100.0)) / 100.0 + float(upfront_fee_pct or 0.0)
    return float(total_coupon) + discount / assumed_life_years


def coupon_times(maturity: float) -> np.ndarray:
    """Remaining quarterly coupon dates (years from now) of a loan maturing in ``maturity`` years, dated back
    from maturity: t_k = T - (n - k) / 4, k = 1..n, n = ceil(4T). The first period may be broken (t_1 <= 0.25)."""
    n = max(int(math.ceil(max(maturity, 0.0) * FREQ - 1e-9)), 1)
    return maturity - (n - np.arange(1, n + 1)) / FREQ


def accrued_interest(coupon: float, maturity: float) -> float:
    """Interest accrued (per 100 of current par) since the last coupon date: 100 * coupon * (0.25 - t_1)."""
    if maturity is None or not maturity > 0:
        return 0.0
    t1 = float(coupon_times(maturity)[0])
    return 100.0 * float(coupon) * max(1.0 / FREQ - t1, 0.0)


def _schedule(coupon: float, years: float, amort_rate: float, redemption_price: float = 100.0, maturity: float | None = None):
    """Cash flows per 100 of current par to a redemption at ``years`` (maturity or a call date).

    Coupon dates follow the loan's real coupon grid, dated back from ``maturity`` (default ``years``). Every
    coupon date pays a full quarter of interest on the opening balance (so prices are dirty / full prices);
    a redemption between coupon dates also pays the stub interest accrued since the previous coupon date.
    Amortisation (``amort_rate`` p.a. of original par) is paid on each coupon date before redemption."""
    maturity = years if maturity is None else maturity
    grid = coupon_times(maturity)
    eps = 1e-9
    before = grid[grid < years - eps]
    t = np.append(before, years)
    prev = np.append(grid[0] - 1.0 / FREQ, before)  # previous coupon date of each payment
    outstanding = 100.0
    interest, principal = [], []
    per_amort = 100.0 * float(amort_rate or 0.0) / FREQ
    n = len(t)
    for k in range(n):
        interest.append(outstanding * coupon * (t[k] - prev[k]))
        if k == n - 1:
            principal.append(outstanding * redemption_price / 100.0)
        else:
            p = min(per_amort, outstanding)
            principal.append(p)
            outstanding -= p
    return t, np.asarray(interest), np.asarray(principal)


def price_from_yield(
    yld: float, coupon: float, years: float, amort_rate: float = 0.0, redemption_price: float = 100.0, clean: bool = False, maturity: float | None = None
) -> float:
    """Price per 100 of par at a nominal quarterly-compounded yield. Full (dirty) price by default; ``clean=True``
    subtracts the interest accrued since the last coupon date (quoted loan marks are clean)."""
    t, i, p = _schedule(coupon, years, amort_rate, redemption_price, maturity)
    disc = np.power(1 + yld / FREQ, -t * FREQ)
    dirty = float(np.sum((i + p) * disc))
    return dirty - accrued_interest(coupon, years if maturity is None else maturity) if clean else dirty


def yield_from_price(
    price: float, coupon: float, years: float, amort_rate: float = 0.0, redemption_price: float = 100.0, clean: bool = False, maturity: float | None = None
) -> float:
    """Nominal annual yield (quarterly compounding) that discounts the flows to ``price`` (dirty by default; see
    :func:`price_from_yield`). Newton with a bisection fallback on (-95%, 500%)."""
    if price is None or not np.isfinite(price) or price <= 0 or years is None or not years > 0:
        return float("nan")
    t, i, p = _schedule(coupon, years, amort_rate, redemption_price, maturity)
    cf = i + p
    target = float(price) + (accrued_interest(coupon, years if maturity is None else maturity) if clean else 0.0)

    def f(y):
        return float(np.sum(cf * np.power(1 + y / FREQ, -t * FREQ))) - target

    y = float(coupon) if np.isfinite(coupon) else 0.08
    for _ in range(50):
        base = 1 + y / FREQ
        if base <= 0:
            break
        disc = np.power(base, -t * FREQ)
        fv = float(np.sum(cf * disc)) - target
        dfv = float(np.sum(-t * cf * disc / base))
        if not (np.isfinite(fv) and np.isfinite(dfv)) or dfv == 0:
            break
        ny = y - fv / dfv
        if abs(ny - y) < 1e-13:
            if -0.95 < ny < 5.0:
                return float(ny)
            break
        y = ny
    lo, hi = -0.95, 5.0
    f_lo, f_hi = f(lo), f(hi)
    if np.sign(f_lo) == np.sign(f_hi):
        return float("nan")
    for _ in range(200):
        mid = (lo + hi) / 2
        fm = f(mid)
        if abs(fm) < 1e-12:
            break
        if np.sign(fm) == np.sign(f_lo):
            lo, f_lo = mid, fm
        else:
            hi = mid
    return float((lo + hi) / 2)


def yield_to_worst(
    price: float, coupon: float, years: float, amort_rate: float, call_schedule: Sequence[tuple[float, float]] = (), clean: bool = False
) -> float:
    """Minimum of yield-to-maturity and the yields to each future call date at its call price.
    ``call_schedule``: [(years_from_now, call_price_pct), ...]; calls at or before now or at/after maturity are ignored.
    Calls between coupon dates pay the accrued stub interest (coupon grid anchored on maturity)."""
    ylds = [yield_from_price(price, coupon, years, amort_rate, clean=clean)]
    for yrs, px in call_schedule:
        if 0 < yrs < years:
            ylds.append(yield_from_price(price, coupon, yrs, amort_rate, redemption_price=px, clean=clean, maturity=years))
    ylds = [y for y in ylds if np.isfinite(y)]
    return min(ylds) if ylds else float("nan")


CALL_NOTICE_YEARS = 1.0 / 12.0  # a prepayment needs ~30 days' notice: the first callable coupon date is >= 1 month away


def parse_call_protection(cp) -> list[float]:
    """'102/101' -> [102.0, 101.0] (call price in contract year 1, 2, ...; par afterwards). None / NaN / '' -> []."""
    if cp is None or not isinstance(cp, str):
        return []
    return [float(x) for x in cp.split("/") if x.strip()]


def call_schedule(call_protection, years_to_maturity: float, years_since_origination: float) -> list[tuple[float, float]]:
    """Every remaining quarterly coupon date (>= CALL_NOTICE_YEARS away, before maturity) with the call price in force
    on that date: the premium of the contract year it falls in (soft-call schedule), par once protection has expired.
    Loans without call protection are prepayable at par on any coupon date."""
    prems = parse_call_protection(call_protection)
    age = float(years_since_origination or 0.0)
    out = []
    for c in coupon_times(years_to_maturity):
        if c < CALL_NOTICE_YEARS or c >= years_to_maturity - 1e-9:
            continue
        k = int(math.floor(age + c + 1e-9))
        out.append((float(c), prems[k] if 0 <= k < len(prems) else 100.0))
    return out


def durations(yld: float, coupon: float, years: float, amort_rate: float = 0.0) -> dict:
    """Macaulay / modified duration (on full-price PV weights) and WAL, flows dated back from maturity."""
    if not np.isfinite(yld) or years is None or not years > 0:
        return {"macaulay_duration": np.nan, "modified_duration": np.nan, "wal_years": np.nan}
    t, i, p = _schedule(coupon, years, amort_rate)
    cf = i + p
    disc = np.power(1 + yld / FREQ, -t * FREQ)
    pv = cf * disc
    mac = float(np.sum(t * pv) / np.sum(pv))
    return {
        "macaulay_duration": mac,
        "modified_duration": mac / (1 + yld / FREQ),
        "wal_years": float(np.sum(t * p) / np.sum(p)),
    }


def covenant_headroom(actual: float, threshold: float, direction: str) -> float:
    """Headroom as % of threshold; negative = breach.
    direction MAX (e.g. leverage <= 6.0x) or MIN (e.g. interest cover >= 2.0x)."""
    if actual is None or threshold in (None, 0) or not np.isfinite(actual):
        return float("nan")
    if direction.upper() == "MAX":
        return (threshold - actual) / threshold
    return (actual - threshold) / threshold


def expected_loss(pd_annual: float, lgd: float, ead: float, horizon_years: float = 1.0) -> float:
    pd_h = 1 - (1 - pd_annual) ** horizon_years
    return float(pd_h * lgd * ead)


def annualised_default_rate(defaulted_par: float, average_par: float, period_years: float) -> float:
    if not average_par or period_years <= 0:
        return float("nan")
    return 1 - (1 - defaulted_par / average_par) ** (1 / period_years)


def herfindahl(weights: Sequence[float]) -> float:
    w = np.asarray(weights, dtype=float)
    s = w.sum()
    if s <= 0:
        return float("nan")
    w = w / s
    return float(np.sum(w * w))


def credit_yield_frame(pdf: pd.DataFrame) -> pd.DataFrame:
    """Vectorised-ish helper for Spark ``mapInPandas``.

    Expects columns: price_pct (clean mark, points of par), total_coupon, years_to_maturity, amort_rate,
    years_since_origination, call_protection (e.g. "102/101" or None).
    Adds: ytm, ytw, yield_to_3yr, macaulay_duration, modified_duration, wal_years.
    Yields solve clean price + accrued interest = PV of the flows dated back from maturity; YTW is the minimum
    over maturity and every quarterly call date at the call price in force (:func:`call_schedule`).
    """
    out = pdf.copy()
    ytm, ytw, y3, mac, mod, wal = [], [], [], [], [], []
    for r in pdf.itertuples(index=False):
        price = getattr(r, "price_pct")
        cpn = getattr(r, "total_coupon")
        yrs = getattr(r, "years_to_maturity")
        am = getattr(r, "amort_rate")
        am = 0.0 if am is None or pd.isna(am) else float(am)
        if price is None or cpn is None or yrs is None or pd.isna(price) or pd.isna(cpn) or pd.isna(yrs) or yrs <= 0:
            ytm.append(np.nan); ytw.append(np.nan); y3.append(np.nan); mac.append(np.nan); mod.append(np.nan); wal.append(np.nan)  # noqa: E702
            continue
        price, cpn, yrs = float(price), float(cpn), float(yrs)
        y = yield_from_price(price, cpn, yrs, am, clean=True)
        age = getattr(r, "years_since_origination")
        age = 0.0 if age is None or pd.isna(age) else float(age)
        calls = call_schedule(getattr(r, "call_protection"), yrs, age)
        ytm.append(y)
        ytw.append(yield_to_worst(price, cpn, yrs, am, calls, clean=True))
        y3.append(yield_from_price(price, cpn, min(3.0, yrs), am, clean=True, maturity=yrs))
        d = durations(y, cpn, yrs, am)
        mac.append(d["macaulay_duration"]); mod.append(d["modified_duration"]); wal.append(d["wal_years"])  # noqa: E702
    out["ytm"] = ytm
    out["ytw"] = ytw
    out["yield_to_3yr"] = y3
    out["macaulay_duration"] = mac
    out["modified_duration"] = mod
    out["wal_years"] = wal
    return out

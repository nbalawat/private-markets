"""Core cash-flow mathematics: XNPV / XIRR, time-weighted and money-weighted returns.

Sign convention used across the framework (investor / LP perspective):
    * contributions (capital called)  -> negative amounts
    * distributions (capital returned) -> positive amounts
    * a residual value (NAV) at the as-of date is treated as a final positive flow

All functions are pure numpy/pandas so they run identically on a laptop, on a
Databricks driver, and inside Spark ``applyInPandas`` / ``mapInPandas`` workers.
"""

from __future__ import annotations

import math
from typing import Iterable, Sequence

import numpy as np
import pandas as pd

DAYS_PER_YEAR = 365.0


def _to_days(dates: Iterable) -> np.ndarray:
    d = pd.to_datetime(pd.Series(list(dates))).values.astype("datetime64[D]")
    return d.astype("int64").astype(float)


def year_fractions(dates: Iterable, base=None) -> np.ndarray:
    """ACT/365 year fractions of ``dates`` measured from ``base`` (default: earliest date)."""
    days = _to_days(dates)
    if base is None:
        b = days.min()
    else:
        b = _to_days([base])[0]
    return (days - b) / DAYS_PER_YEAR


def xnpv(rate: float, amounts: Sequence[float], dates: Iterable, base=None) -> float:
    a = np.asarray(amounts, dtype=float)
    t = year_fractions(dates, base)
    if rate <= -1.0:
        return float("nan")
    with np.errstate(over="ignore", invalid="ignore"):
        return float(np.sum(a / np.power(1.0 + rate, t)))


def _npv_and_derivative(rate: float, a: np.ndarray, t: np.ndarray) -> tuple[float, float]:
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        disc = np.power(1.0 + rate, -t)
        f = float(np.sum(a * disc))
        df = float(np.sum(-t * a * disc / (1.0 + rate)))
    return f, df


# Rate grid scanned for NPV sign changes (r > -100%). Dense where private-markets IRRs live, geometric above 200%.
# IRRs below -99% are not meaningful (a degenerate stream: everything lost, or a tiny residual long after the
# money went in); they are reported as NULL, like an undefined IRR.
IRR_FLOOR = -0.99

_RATE_GRID = np.unique(
    np.concatenate([np.linspace(IRR_FLOOR - 1e-6, -0.5, 120), np.linspace(-0.5, 2.0, 501), np.geomspace(2.0, 1e4, 120)])
)


def _prepare_flows(amounts: Sequence[float], dates: Iterable):
    """Drop zero / non-finite flows; None when an IRR is undefined (fewer than two flows, no sign change, one date)."""
    a = np.asarray(amounts, dtype=float)
    dates = list(dates)
    mask = np.isfinite(a) & (a != 0)
    if mask.sum() < 2:
        return None
    a = a[mask]
    t = year_fractions([d for d, m in zip(dates, mask) if m])
    if not ((a > 0).any() and (a < 0).any()) or np.ptp(t) == 0:
        return None
    return a, t


def _npv_on_grid(a: np.ndarray, t: np.ndarray, rates: np.ndarray) -> np.ndarray:
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        return np.exp(-np.outer(np.log1p(rates), t)) @ a


def _newton(a: np.ndarray, t: np.ndarray, guess: float, tol: float, max_iter: int) -> float:
    r = guess
    for _ in range(max_iter):
        f, df = _npv_and_derivative(r, a, t)
        if not (math.isfinite(f) and math.isfinite(df)) or df == 0:
            return float("nan")
        nr = r - f / df
        if nr <= -1.0:
            nr = (r - 1.0) / 2.0  # damp towards -100% instead of crossing it
        if abs(nr - r) < tol:
            ok = nr > -1.0 and abs(_npv_and_derivative(nr, a, t)[0]) < 1e-6 * max(1.0, np.abs(a).sum())
            return float(nr) if ok else float("nan")
        r = nr
    return float("nan")


def xirr_roots(amounts: Sequence[float], dates: Iterable, guess: float = 0.10, tol: float = 1e-12) -> list[float]:
    """Every meaningful IRR (root of XNPV with r >= IRR_FLOOR = -99%) of an irregular cash-flow stream, ascending.

    NPV is evaluated on a fixed rate grid (-99% .. +1,000,000%); every sign change is bracketed and
    bisected, and a Newton root from ``guess`` is added if the grid missed it (two roots inside one grid
    cell, or a tangent root). Empty when the flows do not change sign.
    """
    prep = _prepare_flows(amounts, dates)
    if prep is None:
        return []
    a, t = prep
    g = _RATE_GRID
    f = _npv_on_grid(a, t, g)
    roots: list[float] = list(g[f == 0])
    fin = np.isfinite(f)
    s = np.sign(f)
    idx = np.nonzero(fin[:-1] & fin[1:] & (s[:-1] * s[1:] < 0))[0]
    if idx.size:
        lo, hi = g[idx].copy(), g[idx + 1].copy()
        f_lo = f[idx].copy()
        for _ in range(200):
            mid = (lo + hi) / 2.0
            f_mid = _npv_on_grid(a, t, mid)
            same = np.sign(f_mid) == np.sign(f_lo)
            lo = np.where(same, mid, lo)
            f_lo = np.where(same, f_mid, f_lo)
            hi = np.where(same, hi, mid)
            if np.max(hi - lo) < tol:
                break
        roots.extend(((lo + hi) / 2.0).tolist())
    nr = _newton(a, t, guess, 1e-12, 100)
    if math.isfinite(nr) and all(abs(nr - r) > 1e-7 * max(1.0, abs(r)) for r in roots):
        roots.append(nr)
    return sorted(float(r) for r in roots if r >= IRR_FLOOR - 1e-9)


def xirr_with_roots(amounts: Sequence[float], dates: Iterable, guess: float = 0.10) -> tuple[float, int]:
    """(IRR, number of distinct IRRs). The IRR reported is the root closest to ``guess`` (see :func:`xirr`)."""
    roots = xirr_roots(amounts, dates, guess)
    if not roots:
        return float("nan"), 0
    return float(min(roots, key=lambda r: (abs(r - guess), r))), len(roots)


def xirr(
    amounts: Sequence[float],
    dates: Iterable,
    guess: float = 0.10,
    tol: float = 1e-9,
    max_iter: int = 100,
) -> float:
    """Annualised internal rate of return for irregular cash flows (ACT/365, Excel XIRR semantics).

    Root finding is robust: all roots in (-99%, +1e6%) are located by a grid scan for NPV sign changes
    plus bisection (:func:`xirr_roots`), so a root is never missed because Newton diverged.

    Root choice when the stream has several IRRs (more than one sign change can give several): the root
    closest to ``guess`` (default 10%, Excel's Newton seed) is returned; ties go to the lower rate. With a
    unique IRR this is simply that IRR. Callers that need to warn users use :func:`xirr_with_roots`.
    Returns NaN when the flows do not change sign (IRR undefined) and when the only IRRs are below
    IRR_FLOOR (-99%): such a rate describes a degenerate stream, not a meaningful return. ``tol`` / ``max_iter`` are kept for
    API compatibility.
    """
    return xirr_with_roots(amounts, dates, guess)[0]


def irr_with_terminal_value(
    flow_amounts: Sequence[float],
    flow_dates: Iterable,
    terminal_value: float,
    as_of,
) -> float:
    """IRR of a flow series plus a residual value (e.g. NAV) received on ``as_of``."""
    amounts = list(flow_amounts) + [terminal_value]
    dates = list(flow_dates) + [as_of]
    return xirr(amounts, dates)


def dietz_weights(flow_dates: Iterable, period_start, period_end) -> np.ndarray:
    """GIPS day weights W_i = (CD - D_i) / CD: the fraction of the period [period_start, period_end] that the
    flow on day D_i (days after period_start) was invested. A flow on period_end has weight 0."""
    cd = float((pd.Timestamp(period_end) - pd.Timestamp(period_start)).days)
    if cd <= 0:
        raise ValueError("period_end must be after period_start")
    d = _to_days(flow_dates) - _to_days([period_start])[0]
    return (cd - d) / cd


def modified_dietz(begin_value: float, end_value: float, flows: Sequence[float], weights: Sequence[float]) -> float:
    """Modified Dietz period return (GIPS): (EMV - BMV - sum F_i) / (BMV + sum W_i F_i).

    ``flows`` are external flows *into* the portfolio (contributions positive,
    distributions negative); ``weights`` are the fraction of the period each flow
    was invested (1 = start of period, 0 = end), use :func:`dietz_weights` for day weights.
    Undefined (NaN) when the average capital (denominator) is <= 0, or when there are no assets at either end of
    the period (begin = end = 0, e.g. a fee-only quarter before the first investment): money passed through the
    portfolio but nothing was invested, and Dietz would report a meaningless loss beyond -100%.
    """
    f = np.asarray(flows, dtype=float)
    w = np.asarray(weights, dtype=float)
    denom = begin_value + float(np.sum(f * w))
    if not denom > 0 or (begin_value == 0 and end_value == 0):
        return float("nan")
    return (end_value - begin_value - float(np.sum(f))) / denom


def chain_link(period_returns: Sequence[float]) -> float:
    """Geometrically link periodic returns into a cumulative time-weighted return.

    Behaviour by design (documented, not GIPS-complete): NaN / None periods are skipped and the remaining
    periods are linked, so a gap is NOT reported as undefined; an empty input returns NaN. Callers that
    must satisfy GIPS continuity should check for gaps before linking.
    """
    r = np.asarray([x for x in period_returns if x is not None and np.isfinite(x)], dtype=float)
    if r.size == 0:
        return float("nan")
    return float(np.prod(1.0 + r) - 1.0)


def annualise(cumulative_return: float, years: float) -> float:
    """Annualise a cumulative return over ``years``: (1 + R)^(1/years) - 1.

    A total loss (R = -100%) annualises to -100%; R < -100% or years <= 0 give NaN. Periods shorter than one
    year ARE annualised here (pure maths helper); GIPS forbids presenting annualised returns for periods
    under one year, so presentation code must guard that itself.
    """
    if years <= 0 or not np.isfinite(cumulative_return) or cumulative_return < -1:
        return float("nan")
    return (1.0 + cumulative_return) ** (1.0 / years) - 1.0

"""Distribution waterfall, carried interest and management-fee mechanics.

European (whole-of-fund) waterfall:
    1. Return of capital       100% LP until cumulative paid-in is returned
    2. Preferred return        100% LP until hurdle (compounding at pref_rate)
    3. GP catch-up             catch_up_rate to GP until GP has carry_rate of profits
    4. Carried interest split  (1 - carry_rate) LP / carry_rate GP

``european_waterfall`` is evaluated on *cumulative* distributable proceeds, so it
can be used both for actual distributions (difference between successive
evaluations) and for a hypothetical-liquidation carry accrual on NAV.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

import numpy as np

from .cashflows import year_fractions


@dataclass(frozen=True)
class FundTerms:
    carry_rate: float = 0.20
    pref_rate: float = 0.08
    catch_up_rate: float = 1.0
    mgmt_fee_rate: float = 0.02
    post_ip_fee_rate: float = 0.015
    fee_basis_post_ip: str = "INVESTED_CAPITAL"  # or NAV / COMMITMENT


def accrued_preferred_return(
    contribution_dates: Iterable,
    contributions: Sequence[float],
    lp_distribution_dates: Iterable,
    lp_distributions: Sequence[float],
    as_of,
    pref_rate: float,
) -> float:
    """Outstanding compounded hurdle (pref) owed to LPs at ``as_of``.

    pref = sum C_i((1+h)^(T-t_i) - 1) - sum D_j((1+h)^(T-t_j) - 1), floored at 0.
    Prior LP distributions reduce the capital on which the hurdle compounds.
    """
    c = np.asarray(contributions, dtype=float)
    d = np.asarray(lp_distributions, dtype=float)
    cd = list(contribution_dates)
    dd = list(lp_distribution_dates)
    total = 0.0
    if c.size:
        t = year_fractions(cd + [as_of])
        tc = t[-1] - t[:-1]
        total += float(np.sum(c * (np.power(1 + pref_rate, np.clip(tc, 0, None)) - 1)))
    if d.size:
        t = year_fractions(dd + [as_of])
        td = t[-1] - t[:-1]
        total -= float(np.sum(d * (np.power(1 + pref_rate, np.clip(td, 0, None)) - 1)))
    return max(total, 0.0)


def european_waterfall(total_distributable: float, paid_in: float, pref_accrued: float, terms: FundTerms) -> dict:
    """Split cumulative distributable proceeds between LPs and GP."""
    remaining = max(float(total_distributable), 0.0)
    out = {k: 0.0 for k in ("lp_return_of_capital", "lp_preferred_return", "gp_catch_up", "lp_catch_up", "lp_carry_split", "gp_carry_split")}

    roc = min(remaining, paid_in)
    out["lp_return_of_capital"] = roc
    remaining -= roc

    pref = min(remaining, pref_accrued)
    out["lp_preferred_return"] = pref
    remaining -= pref

    carry, cu = terms.carry_rate, terms.catch_up_rate
    if remaining > 0 and carry > 0:
        if cu <= 0:
            catch_up_size = 0.0
        elif cu > carry:
            catch_up_size = carry * pref_accrued / (cu - carry)
        else:
            catch_up_size = float("inf")
        cu_amt = min(remaining, catch_up_size)
        out["gp_catch_up"] = cu_amt * cu
        out["lp_catch_up"] = cu_amt * (1 - cu)
        remaining -= cu_amt

    if remaining > 0:
        out["gp_carry_split"] = remaining * carry
        out["lp_carry_split"] = remaining * (1 - carry)

    out["lp_total"] = out["lp_return_of_capital"] + out["lp_preferred_return"] + out["lp_catch_up"] + out["lp_carry_split"]
    out["gp_total"] = out["gp_catch_up"] + out["gp_carry_split"]
    return out


def management_fee(
    period_years: float,
    in_investment_period: bool,
    commitment: float,
    invested_capital: float,
    nav: float,
    terms: FundTerms,
) -> float:
    """Management fee for a period. Commitment-based during the investment period,
    then ``post_ip_fee_rate`` on invested capital / NAV / commitment."""
    if in_investment_period:
        base, rate = commitment, terms.mgmt_fee_rate
    else:
        rate = terms.post_ip_fee_rate
        base = {"INVESTED_CAPITAL": invested_capital, "NAV": nav, "COMMITMENT": commitment}.get(
            terms.fee_basis_post_ip, invested_capital
        )
    return max(base, 0.0) * rate * period_years

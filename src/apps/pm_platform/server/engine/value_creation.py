"""Equity value-creation bridge (attribution of a deal's equity value change).

For an EBITDA-valued company with ownership share w:

    EV          = multiple * EBITDA,   EBITDA = revenue * margin
    Equity      = EV - net_debt

    revenue growth     = w * (R1 - R0) * m0 * x0
    margin expansion   = w * R1 * (m1 - m0) * x0
    multiple expansion = w * EBITDA1 * (x1 - x0)
    deleveraging       = w * (ND0 - ND1)

The four drivers sum exactly to w * (Equity1 - Equity0). Any difference to the
fund's actual gain (fees, structuring, dividends, FX, ownership dilution) is
reported as ``other``.

For revenue-valued companies (venture / early growth) margin expansion is zero
and the multiple is EV / revenue.
"""

from __future__ import annotations


def value_creation_bridge(
    ownership: float,
    revenue0: float,
    ebitda0: float,
    multiple0: float,
    net_debt0: float,
    revenue1: float,
    ebitda1: float,
    multiple1: float,
    net_debt1: float,
    basis: str = "EBITDA",
    actual_value_change: float | None = None,
) -> dict:
    w = float(ownership or 0.0)
    if basis.upper() == "REVENUE":
        rev_growth = w * (revenue1 - revenue0) * multiple0
        margin = 0.0
        mult = w * revenue1 * (multiple1 - multiple0)
    else:
        m0 = ebitda0 / revenue0 if revenue0 else 0.0
        m1 = ebitda1 / revenue1 if revenue1 else 0.0
        rev_growth = w * (revenue1 - revenue0) * m0 * multiple0
        margin = w * revenue1 * (m1 - m0) * multiple0
        mult = w * ebitda1 * (multiple1 - multiple0)
    delever = w * (net_debt0 - net_debt1)
    explained = rev_growth + margin + mult + delever
    other = (actual_value_change - explained) if actual_value_change is not None else 0.0
    return {
        "vc_revenue_growth": rev_growth,
        "vc_margin_expansion": margin,
        "vc_multiple_expansion": mult,
        "vc_deleveraging": delever,
        "vc_other": other,
        "vc_total": explained + other,
    }

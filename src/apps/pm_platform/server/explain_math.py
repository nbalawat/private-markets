"""Self-contained calculation kernel for the "Explain this number" API.

The deployed Databricks App bundle (src/apps/pm_platform) does not ship ``src/pm_analytics``. The engine
modules whose formulas produce the gold metrics are therefore vendored *verbatim* into ``server/engine``
(``tools/sync_app_engine.py``; ``tests/test_explain.py`` fails when a copy drifts from its original), and
this module re-exports them next to the few Spark SQL semantics the gold SQL relies on. An explanation
therefore always recomputes a number with exactly the code that produced it.

* cash flows / XIRR ...................... engine.cashflows      (pm_analytics.cashflows)
* multiples / J-curve / duration / peers . engine.fund_metrics   (pm_analytics.fund_metrics)
* PME family ............................. engine.pme            (pm_analytics.pme)
* coupons / yields / durations / PD / LGD  engine.credit         (pm_analytics.credit)
* value-creation bridge .................. engine.value_creation (pm_analytics.value_creation)
* months_between / percentile_approx ..... Spark SQL semantics (below)
"""

from __future__ import annotations

import math
from typing import Sequence

import numpy as np
import pandas as pd

from .engine.cashflows import xirr, xirr_with_roots, xnpv, year_fractions  # noqa: F401
from .engine.credit import (  # noqa: F401
    FREQ,
    RATING_PD,
    SENIORITY_LGD,
    _schedule,
    accrued_interest,
    call_schedule,
    credit_yield_frame,
    durations,
    yield_from_price,
)
from .engine.fund_metrics import capital_weighted_duration, fund_liquidated_from, j_curve, peer_rank, performance_summary  # noqa: F401
from .engine.pme import compute_pme  # noqa: F401
from .engine.value_creation import value_creation_bridge  # noqa: F401

DEFAULT_PD = 0.04  # gold: coalesce(RATING_PD[rating], 0.04)
DEFAULT_LGD = 0.45  # gold: coalesce(SENIORITY_LGD[seniority], 0.45)
UNDRAWN_CCF = 0.4  # gold private_credit.UNDRAWN_CCF: client parameter undrawn_ccf, default 40% (Basel III CCF for commitments)


def loan_yields(price, coupon, years, amort, call_protection, years_since_origination) -> dict:
    """ytm, ytw, yield_to_3yr and durations of one loan row, by running credit_yield_frame on that row."""
    pdf = pd.DataFrame([{"price_pct": price, "total_coupon": coupon, "years_to_maturity": years, "amort_rate": amort,
                         "years_since_origination": years_since_origination, "call_protection": call_protection}])
    r = credit_yield_frame(pdf).iloc[0]
    out = {k: float(r[k]) for k in ("ytm", "ytw", "yield_to_3yr", "macaulay_duration", "modified_duration", "wal_years")}
    ok = price is not None and coupon is not None and years is not None and not pd.isna(price) and not pd.isna(years) and years > 0
    out["_calls"] = call_schedule(call_protection, float(years), float(years_since_origination or 0.0)) if ok else []
    return out


# ----------------------------------------------------------------------------- Spark semantics
def months_between(d1, d2) -> float | None:
    """Spark ``months_between(d1, d2)`` for dates (roundOff = true): whole months when both days are equal
    or both are month ends, else (day difference) / 31, rounded to 8 decimals."""
    if d1 is None or d2 is None or pd.isna(d1) or pd.isna(d2):
        return None
    a, b = pd.Timestamp(d1), pd.Timestamp(d2)
    m = (a.year - b.year) * 12 + (a.month - b.month)
    if a.day == b.day or (a.day == a.days_in_month and b.day == b.days_in_month):
        return float(m)
    diff = m + (a.day - b.day) / 31.0
    return math.floor(diff * 1e8 + 0.5) / 1e8


def percentile_approx(values: Sequence[float], p: float) -> float | None:
    """Spark ``percentile_approx(col, p)`` on a small group (exact regime): the smallest value v such that
    at least a fraction p of the values are <= v."""
    v = sorted(float(x) for x in values if x is not None and np.isfinite(x))
    if not v:
        return None
    k = max(int(math.ceil(p * len(v))) - 1, 0)
    return v[min(k, len(v) - 1)]

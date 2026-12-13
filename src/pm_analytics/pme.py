"""Public Market Equivalent (PME) family of benchmark-relative metrics.

Implemented methods (inputs: contributions C_t >= 0, distributions D_t >= 0,
index level I_t at each flow date, index I_T and NAV at the as-of date T):

* Kaplan-Schoar PME (KS-PME)      : (sum D_t * I_T/I_t + NAV) / sum C_t * I_T/I_t
* Direct Alpha (Gredil, Griffiths, Stucke 2014): IRR of index-compounded flows;
                                     reported discrete and continuous (ln(1+a)).
* Long-Nickels PME (LN-PME / ICM) : IRR of fund flows with a terminal value equal
                                     to the index-replicated NAV (NaN when that NAV < 0).
* PME+ (Rouvinez 2003)            : distributions scaled by lambda so the
                                     replicating portfolio ends at the fund NAV
                                     (NULL, flagged unreliable, when lambda < 0 or > 10, and
                                     when there are no distributions: lambda undefined, lambda NULL).
* Excess IRR / IRR spread          : fund IRR minus the LN-PME IRR.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Iterable, Sequence

import numpy as np

from .cashflows import xirr

# PME+ scales every distribution by lambda. Outside this band (negative: the fund NAV exceeds the index-replicated
# value of all contributions; very large: distributions are a tiny fraction of the replicated value) the scaled
# stream is dominated by the scaling and its IRR is not meaningful: pme_plus_irr is NULL and pme_plus_reliable False.
PME_PLUS_LAMBDA_RANGE = (0.0, 10.0)


@dataclass
class PMEResult:
    ks_pme: float
    direct_alpha: float
    direct_alpha_continuous: float
    ln_pme_irr: float
    ln_pme_nav: float
    pme_plus_irr: float
    pme_plus_lambda: float
    index_irr_equivalent: float
    pme_plus_reliable: bool = True

    def as_dict(self) -> dict:
        return asdict(self)


def _nan_result() -> PMEResult:
    n = float("nan")
    return PMEResult(n, n, n, n, n, n, n, n, False)


def compute_pme(
    dates: Iterable,
    contributions: Sequence[float],
    distributions: Sequence[float],
    index_at_flow: Sequence[float],
    index_at_asof: float,
    nav: float,
    as_of,
) -> PMEResult:
    dates = list(dates)
    c = np.nan_to_num(np.asarray(contributions, dtype=float))
    d = np.nan_to_num(np.asarray(distributions, dtype=float))
    idx = np.asarray(index_at_flow, dtype=float)
    nav = 0.0 if nav is None or not np.isfinite(nav) else float(nav)

    if len(dates) == 0 or c.sum() <= 0 or index_at_asof is None or not np.isfinite(index_at_asof):
        return _nan_result()
    if np.any(~np.isfinite(idx)) or np.any(idx <= 0):
        return _nan_result()

    growth = index_at_asof / idx  # compounding factor from each flow date to T
    fv_c = float(np.sum(c * growth))
    fv_d = float(np.sum(d * growth))

    ks = (fv_d + nav) / fv_c if fv_c > 0 else float("nan")

    # Direct Alpha: IRR of flows future-valued to T with the index
    da_amounts = list((d - c) * growth) + [nav]
    da_dates = dates + [as_of]
    da = xirr(da_amounts, da_dates)
    da_cont = float(np.log1p(da)) if np.isfinite(da) and da > -1 else float("nan")

    # Long-Nickels: replicate flows in the index; terminal value = index-replicated NAV
    ln_nav = fv_c - fv_d
    if abs(ln_nav) <= 1e-9 * fv_c:
        ln_nav = 0.0  # replicating portfolio exactly exhausted (round-off)
    # defined for ln_nav >= 0 (a zero terminal value is the IRR of the realised flows); NaN when the replicating
    # portfolio would have to be short (ln_nav < 0, the known LN-PME failure mode)
    ln_irr = xirr(list(d - c) + [ln_nav], da_dates) if ln_nav >= 0 else float("nan")

    # PME+: scale distributions so that the replicating NAV equals fund NAV
    reliable = True
    if fv_d > 0:
        lam = (fv_c - nav) / fv_d
        reliable = PME_PLUS_LAMBDA_RANGE[0] <= lam <= PME_PLUS_LAMBDA_RANGE[1]
        pme_plus = xirr(list(lam * d - c) + [nav], da_dates) if reliable else float("nan")
    else:
        # no distributions: lambda (and so PME+) is undefined -> NULL, flagged not reliable; pme_plus_lambda NULL tells
        # this case apart from an out-of-band lambda. (index_irr_equivalent is the contributions-only index IRR.)
        lam = float("nan")
        reliable = False
        pme_plus = float("nan")

    # IRR an investor would have earned putting contributions only into the index
    index_irr = xirr(list(-c) + [fv_c], da_dates)

    return PMEResult(
        ks_pme=float(ks),
        direct_alpha=float(da),
        direct_alpha_continuous=da_cont,
        ln_pme_irr=float(ln_irr),
        ln_pme_nav=float(ln_nav),
        pme_plus_irr=float(pme_plus),
        pme_plus_lambda=float(lam),
        index_irr_equivalent=float(index_irr),
        pme_plus_reliable=bool(reliable),
    )

"""Takahashi-Alexander (Yale) cash-flow model for commitment pacing and liquidity forecasting.

Quarterly formulation:
    C_t   = RC_t * (Commitment - PaidIn_{t-1})                 contributions
    D_t   = RD_t * NAV_{t-1} * (1 + G)                          distributions
    NAV_t = NAV_{t-1} * (1 + G) + C_t - D_t
    RD_t  = max(Y, (age_years / L) ** B)  (converted to a quarterly rate)

Parameters are calibrated per strategy against observed fund histories by a
coarse-to-fine grid search minimising squared error of the cumulative
contribution, distribution and NAV curves (all scaled by commitment).
"""

from __future__ import annotations

import itertools
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd


@dataclass
class TAParams:
    rate_of_contribution: list[float] = field(default_factory=lambda: [0.25, 0.33, 0.50, 0.50, 0.50])
    bow: float = 2.5
    growth: float = 0.12
    yield_: float = 0.0
    life_years: float = 12.0

    def as_dict(self) -> dict:
        return asdict(self)


def _q(rate_annual: float) -> float:
    rate_annual = min(max(rate_annual, 0.0), 0.9999)
    return 1 - (1 - rate_annual) ** 0.25


def project(params: TAParams, commitment: float, age_quarters: int, paid_in: float, nav: float, horizon_quarters: int = 12) -> pd.DataFrame:
    """Project quarterly contributions, distributions and NAV from the current state."""
    g_q = (1 + params.growth) ** 0.25 - 1
    rows = []
    pi, v = float(paid_in), float(nav)
    for h in range(1, horizon_quarters + 1):
        age_q = age_quarters + h
        year_idx = (age_q - 1) // 4
        rc_a = params.rate_of_contribution[year_idx] if year_idx < len(params.rate_of_contribution) else params.rate_of_contribution[-1]
        c = _q(rc_a) * max(commitment - pi, 0.0)
        age_years = age_q / 4.0
        rd_a = max(params.yield_, min((age_years / params.life_years) ** params.bow, 1.0)) if age_years < params.life_years else 1.0
        d = _q(rd_a) * v * (1 + g_q)
        v = v * (1 + g_q) + c - d
        pi += c
        rows.append({"horizon_q": h, "age_quarters": age_q, "contribution": c, "distribution": d, "nav": v, "paid_in": pi, "unfunded": max(commitment - pi, 0.0)})
    return pd.DataFrame(rows)


def simulate_from_inception(params: TAParams, commitment: float, n_quarters: int) -> pd.DataFrame:
    return project(params, commitment, 0, 0.0, 0.0, n_quarters)


def calibrate(history: pd.DataFrame) -> tuple[TAParams, float]:
    """Calibrate TA parameters to fund histories.

    ``history`` columns: fund_id, age_quarters (1..n), cum_contribution_pct,
    cum_distribution_pct, nav_pct (all as fraction of commitment).
    Returns (best params, RMSE).
    """
    hist = history.dropna(subset=["cum_contribution_pct", "cum_distribution_pct", "nav_pct"])
    max_age = int(hist["age_quarters"].max())
    target = hist.groupby("age_quarters")[["cum_contribution_pct", "cum_distribution_pct", "nav_pct"]].mean()

    def loss(p: TAParams) -> float:
        sim = simulate_from_inception(p, 1.0, max_age).set_index("age_quarters")
        sim["cum_c"] = sim["contribution"].cumsum()
        sim["cum_d"] = sim["distribution"].cumsum()
        j = target.join(sim, how="inner")
        err = (
            (j["cum_contribution_pct"] - j["cum_c"]) ** 2
            + (j["cum_distribution_pct"] - j["cum_d"]) ** 2
            + (j["nav_pct"] - j["nav"]) ** 2
        )
        return float(np.sqrt(err.mean()))

    best, best_l = None, np.inf
    rc_grid = [[a, b, c] for a, b, c in itertools.product([0.15, 0.25, 0.35, 0.5], [0.3, 0.45, 0.6], [0.4, 0.6, 0.8])]
    for rc, bow, g, life in itertools.product(rc_grid, [1.5, 2.5, 3.5, 5.0], [0.04, 0.08, 0.12, 0.16, 0.20], [8.0, 10.0, 12.0, 14.0]):
        p = TAParams(rate_of_contribution=rc, bow=bow, growth=g, life_years=life)
        lval = loss(p)
        if lval < best_l:
            best, best_l = p, lval
    # local refinement on growth / bow
    for g, bow in itertools.product(np.linspace(best.growth - 0.03, best.growth + 0.03, 7), np.linspace(max(best.bow - 0.8, 0.5), best.bow + 0.8, 9)):
        p = TAParams(rate_of_contribution=best.rate_of_contribution, bow=float(bow), growth=float(g), life_years=best.life_years)
        lval = loss(p)
        if lval < best_l:
            best, best_l = p, lval
    return best, best_l

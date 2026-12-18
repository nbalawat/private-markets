"""Fund / investment level performance metrics (money multiples, IRR, J-curve, durations).

Works at any grain that has a cash-flow stream and a residual value:
fund net (LP view), fund gross (deal flows), single LP in a fund, pooled LP
portfolio, single deal / portfolio company, single loan.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Iterable, Sequence

import numpy as np
import pandas as pd

from .cashflows import xirr, xirr_with_roots, year_fractions
from .pme import compute_pme


def safe_div(a: float, b: float) -> float:
    try:
        if b is None or a is None or b == 0 or not np.isfinite(b):
            return float("nan")
        return float(a) / float(b)
    except (TypeError, ValueError):
        return float("nan")


@dataclass
class MultipleMetrics:
    paid_in: float
    distributed: float
    nav: float
    total_value: float
    net_gain: float
    tvpi: float  # (D + NAV) / PI     a.k.a. MOIC when computed on deal flows
    dpi: float  # D / PI              "realisation multiple"
    rvpi: float  # NAV / PI
    pic: float  # PI / commitment     paid-in-capital ratio
    unfunded: float  # ILPA: commitment - contributions + recallable distributions (floored at 0)
    exposure: float  # NAV + unfunded

    def as_dict(self) -> dict:
        return asdict(self)


def multiples(
    paid_in: float,
    distributed: float,
    nav: float,
    commitment: float | None = None,
    recallable_distributed: float = 0.0,
    paid_in_against_commitment: float | None = None,
    commitment_released: bool = False,
) -> MultipleMetrics:
    """Money multiples and commitment metrics.

    ILPA unfunded commitment = max(commitment - contributions against commitment + recallable distributions, 0).
    ``recallable_distributed`` is the part of ``distributed`` the GP may call again (recallable return of capital,
    equalisation returns). ``paid_in_against_commitment`` defaults to ``paid_in``; LP-level callers pass the
    capital-account cumulative contributions, which exclude amounts outside the commitment (equalisation interest,
    secondary purchase price) and include paid-in transferred from a seller.

    ``commitment_released``: the fund has been wound up (liquidated), which releases every uncalled commitment, so
    unfunded is 0 (see :func:`fund_liquidated_from` for the economic liquidation date)."""
    paid_in = float(paid_in or 0.0)
    distributed = float(distributed or 0.0)
    nav = float(nav or 0.0)
    recallable = float(recallable_distributed or 0.0)
    commitment = float(commitment) if commitment else float("nan")
    called = paid_in if paid_in_against_commitment is None or not np.isfinite(paid_in_against_commitment) else float(paid_in_against_commitment)
    unfunded = max(commitment - called + recallable, 0.0) if np.isfinite(commitment) else float("nan")
    if commitment_released and np.isfinite(unfunded):
        unfunded = 0.0
    tv = distributed + nav
    return MultipleMetrics(
        paid_in=paid_in,
        distributed=distributed,
        nav=nav,
        total_value=tv,
        net_gain=tv - paid_in,
        tvpi=safe_div(tv, paid_in),
        dpi=safe_div(distributed, paid_in),
        rvpi=safe_div(nav, paid_in),
        pic=safe_div(paid_in, commitment),
        unfunded=unfunded,
        exposure=nav + (unfunded if np.isfinite(unfunded) else 0.0),
    )


def fund_liquidated_from(flow_dates: Iterable, nav_dates: Iterable, nav_values: Sequence[float], wound_up: bool):
    """Economic liquidation date of a fund: the quarter end of its last fund-level cash flow or, if later, the first
    quarter end after its last positive NAV - from then on the fund holds nothing and has no more cash flows.
    Only for funds that are wound up (current status LIQUIDATED, or term_end_date passed); None otherwise or without
    cash flows. Uncalled commitments are released from this date (unfunded = 0)."""
    flow_dates = [pd.Timestamp(d) for d in flow_dates if d is not None and not pd.isna(d)]
    if not wound_up or not flow_dates:
        return None
    qe = lambda d: (pd.Timestamp(d) + pd.offsets.QuarterEnd(0)).normalize()
    out = qe(max(flow_dates))
    pos = [pd.Timestamp(d) for d, v in zip(nav_dates, nav_values) if v is not None and not pd.isna(v) and v > 0]
    if pos:
        out = max(out, qe(max(pos) + pd.Timedelta(days=1)))
    return out


def j_curve(dates: Iterable, contributions: Sequence[float], distributions: Sequence[float]) -> dict:
    """J-curve shape statistics from the cumulative net cash flow curve.

    Returns trough depth (most negative cumulative net cash flow), trough date,
    break-even date (first date cumulative net cash flow turns >= 0 after the
    trough) and years from first flow to break-even.
    """
    df = pd.DataFrame(
        {"d": pd.to_datetime(list(dates)), "c": np.nan_to_num(contributions), "x": np.nan_to_num(distributions)}
    )
    if df.empty:
        return {"trough_net_cash_flow": np.nan, "trough_date": None, "breakeven_date": None, "years_to_breakeven": np.nan}
    df = df.groupby("d", as_index=False).sum().sort_values("d")
    df["cum"] = (df["x"] - df["c"]).cumsum()
    i_trough = int(df["cum"].values.argmin())
    trough = float(df["cum"].iloc[i_trough])
    trough_date = df["d"].iloc[i_trough]
    after = df.iloc[i_trough:]
    be = after[after["cum"] >= 0]
    be_date = be["d"].iloc[0] if (not be.empty and trough < 0) else None
    years = (
        float(year_fractions([be_date], base=df["d"].iloc[0])[0]) if be_date is not None else float("nan")
    )
    return {
        "trough_net_cash_flow": trough,
        "trough_date": trough_date,
        "breakeven_date": be_date,
        "years_to_breakeven": years,
    }


def capital_weighted_duration(dates: Iterable, contributions: Sequence[float], distributions: Sequence[float], as_of) -> float:
    """Average holding period (years) of capital: distribution-weighted time minus
    contribution-weighted time, with unrealised capital assumed held to ``as_of``.
    A simple, widely used proxy for the 'duration' of a private markets programme."""
    d = pd.to_datetime(list(dates))
    c = np.nan_to_num(np.asarray(contributions, dtype=float))
    x = np.nan_to_num(np.asarray(distributions, dtype=float))
    if c.sum() <= 0:
        return float("nan")
    t = year_fractions(list(d) + [as_of])
    t_flow, t_asof = t[:-1], t[-1]
    t_in = float(np.sum(c * t_flow) / c.sum())
    returned = min(x.sum(), c.sum())
    t_out_realised = float(np.sum(x * t_flow) / x.sum()) if x.sum() > 0 else t_asof
    w = returned / c.sum()
    t_out = w * t_out_realised + (1 - w) * t_asof
    return max(t_out - t_in, 0.0)


# GIPS 2020: annualised returns must not be presented for periods under one year. Since-inception IRRs and
# the PME figures expressed as annualised rates are NULL until the stream is a year old (FND-020: a loan held
# for 3 days annualised to 1e72). Multiples (TVPI, DPI, KS-PME ...) are not annualised and are always shown.
MIN_YEARS_FOR_ANNUALISED = 1.0
ANNUALISED_METRICS = ("irr", "realized_irr", "direct_alpha", "direct_alpha_continuous", "ln_pme_irr", "pme_plus_irr", "index_irr_equivalent")


def performance_summary(
    dates: Iterable,
    contributions: Sequence[float],
    distributions: Sequence[float],
    nav: float,
    as_of,
    commitment: float | None = None,
    index_at_flow: Sequence[float] | None = None,
    index_at_asof: float | None = None,
    recallable_distributions: Sequence[float] | None = None,
    paid_in_against_commitment: float | None = None,
    commitment_released: bool = False,
) -> dict:
    """One-stop metric bundle for a cash-flow stream (used by the Spark gold layer).

    ``recallable_distributions`` (subset of ``distributions``) feed the ILPA unfunded commitment;
    ``commitment_released`` (fund liquidated) sets unfunded to 0.
    Annualised figures (``ANNUALISED_METRICS``) are NaN while the stream is under ``MIN_YEARS_FOR_ANNUALISED`` old (GIPS).
    ``irr_has_multiple_roots`` is True when the since-inception stream has more than one IRR (the reported
    ``irr`` is the root closest to 10%, see :func:`pm_analytics.cashflows.xirr`)."""
    dates = list(pd.to_datetime(list(dates)))
    c = np.nan_to_num(np.asarray(contributions, dtype=float))
    x = np.nan_to_num(np.asarray(distributions, dtype=float))
    rc = 0.0 if recallable_distributions is None else float(np.nansum(np.asarray(recallable_distributions, dtype=float)))
    nav = float(nav) if nav is not None and np.isfinite(nav) else 0.0

    m = multiples(c.sum(), x.sum(), nav, commitment, rc, paid_in_against_commitment, commitment_released)
    net_flows = list(x - c)
    irr, n_roots = xirr_with_roots(net_flows + [nav], dates + [pd.Timestamp(as_of)]) if len(dates) else (float("nan"), 0)
    realised_irr = xirr(net_flows, dates) if len(dates) else float("nan")
    out = m.as_dict()
    out.update(
        {
            "irr": irr,
            "irr_has_multiple_roots": n_roots > 1,
            "realized_irr": realised_irr,
            "first_cash_flow_date": min(dates) if dates else None,
            "years_since_first_flow": float(year_fractions([min(dates), as_of])[1]) if dates else float("nan"),
            "capital_duration_years": capital_weighted_duration(dates, c, x, as_of) if dates else float("nan"),
        }
    )
    out.update(j_curve(dates, c, x))
    if index_at_flow is not None and index_at_asof is not None:
        out.update(compute_pme(dates, c, x, index_at_flow, index_at_asof, nav, as_of).as_dict())
    if not out["years_since_first_flow"] >= MIN_YEARS_FOR_ANNUALISED:  # also NaN (no flows)
        for k in ANNUALISED_METRICS:
            if k in out:
                out[k] = float("nan")
    return out


def peer_rank(value: float, peer_values: Sequence[float], higher_is_better: bool = True) -> dict:
    """The platform's single peer-ranking convention (used by gold.fund_peer_ranking and the library).

    * boundaries: upper quartile / median / lower quartile of the peer values by linear interpolation
      (numpy default / Excel PERCENTILE.INC);
    * percentile: mid-rank percentile rank 100 * (count(peer < value) + 0.5 * count(peer == value)) / n
      (100 - that when lower is better);
    * quartile (1 = top) by comparing the value with the published boundaries: Q1 if value >= upper quartile,
      Q2 if >= median, Q3 if >= lower quartile, else Q4 (mirrored when lower is better), so the quartile is
      always consistent with the boundaries shown next to it.
    A missing value (NULL / NaN) or an empty peer set gives quartile None and percentile NaN; boundaries are
    still returned when peers exist.
    """
    p = np.asarray([v for v in peer_values if v is not None and np.isfinite(v)], dtype=float)
    nan = float("nan")
    out = {"peer_count": int(p.size), "upper_quartile": nan, "median": nan, "lower_quartile": nan, "quartile": None, "percentile": nan}
    if p.size == 0:
        return out
    uq, med, lq = (float(x) for x in np.percentile(p, [75, 50, 25]))
    out.update(upper_quartile=uq, median=med, lower_quartile=lq)
    if value is None or not np.isfinite(value):
        return out
    pct = float((p < value).mean() * 100 + (p == value).mean() * 50)
    if higher_is_better:
        q = 1 if value >= uq else 2 if value >= med else 3 if value >= lq else 4
    else:
        pct = 100 - pct
        q = 1 if value <= lq else 2 if value <= med else 3 if value <= uq else 4
    out.update(quartile=q, percentile=pct)
    return out


def quartile_rank(value: float, peer_values: Sequence[float], higher_is_better: bool = True) -> tuple[int | None, float]:
    """Return (quartile 1..4, percentile 0..100) of ``value`` within ``peer_values`` (see :func:`peer_rank`).
    Quartile 1 = top quartile (industry convention)."""
    r = peer_rank(value, peer_values, higher_is_better)
    return r["quartile"], r["percentile"]


def loss_ratio(cost: Sequence[float], value: Sequence[float]) -> dict:
    """Capital-weighted loss ratio and batting average across deals.

    loss ratio   = sum(cost - value) over deals with value < cost / total cost
    batting avg  = share of deals (count) with value >= cost
    """
    cost = np.asarray(cost, dtype=float)
    value = np.asarray(value, dtype=float)
    if cost.sum() <= 0:
        return {"loss_ratio": np.nan, "batting_average": np.nan, "impaired_cost_share": np.nan}
    impaired = value < cost
    return {
        "loss_ratio": float(np.sum((cost - value)[impaired]) / cost.sum()),
        "batting_average": float((~impaired).mean()),
        "impaired_cost_share": float(cost[impaired].sum() / cost.sum()),
    }

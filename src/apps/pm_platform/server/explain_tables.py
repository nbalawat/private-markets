"""Row recomputers for the explain API: one per gold table.

Each recomputer re-derives a stored gold row from the *raw inputs behind it* (silver rows, which carry
their canonical lineage, or - for marts built on other marts - the contributing gold rows), with the
same formulas the pipeline runs (``explain_math`` = verified port of ``pm_analytics``; Spark SQL
semantics reproduced where the pipeline uses SQL). It fills the explain context with:

* ``calc[column]``    the recomputed value of every column it can rebuild (compared with gold),
* ``steps[column]``   the calculation written out with the real numbers,
* ``inputs[column]``  the input values (with their source row lineage) the column was computed from,
* ``input_rows``      the contributing rows (cash-flow lists, loans with par weights, peer cohorts ...).

Nothing here is hand-written prose with made-up numbers: every number in a step is read from the data
or computed from it in this request.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import explain_math as M

# ------------------------------------------------------------------------------------- helpers


def nz(v):
    """Scalar from a DataFrame cell -> plain Python (None for NULL/NaN/NaT); timestamps stay timestamps."""
    if v is None or v is pd.NaT:
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        return v
    if isinstance(v, np.bool_):
        return bool(v)
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, np.floating):
        return float(v)
    return v


def fin(v):
    """Float or None (NaN/inf -> None), the gold engine's output rule."""
    v = nz(v)
    if v is None:
        return None
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    try:
        f = float(v)
    except (TypeError, ValueError):
        return v
    return f if math.isfinite(f) else None


def add(*xs):
    return None if any(x is None for x in xs) else float(sum(xs))


def sub(a, b):
    return None if a is None or b is None else float(a) - float(b)


def mul(*xs):
    if any(x is None for x in xs):
        return None
    out = 1.0
    for x in xs:
        out *= float(x)
    return out


def div(a, b):
    return None if a is None or b is None or float(b) == 0 else float(a) / float(b)


def coalesce(*xs):
    return next((x for x in xs if x is not None), None)


def ssum(series) -> float | None:
    """SQL SUM: NULLs skipped, NULL when no non-null value."""
    s = pd.to_numeric(pd.Series(series), errors="coerce").dropna()
    return float(s.sum()) if len(s) else None


def f(v, unit: str | None = None) -> str:
    """Number formatting for expressions."""
    v = nz(v)
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (pd.Timestamp,)):
        return v.date().isoformat()
    if isinstance(v, (int,)) and not isinstance(v, bool):
        return f"{v:,d}"
    if isinstance(v, float):
        if abs(v) >= 1000:
            return f"{v:,.2f}"
        if v == 0:
            return "0"
        return f"{v:.6g}" if abs(v) >= 1e-4 else f"{v:.4e}"
    return str(v)


def d10(v) -> str | None:
    v = nz(v)
    return None if v is None else pd.Timestamp(v).date().isoformat()


def ts(v):
    v = nz(v)
    return None if v is None else pd.Timestamp(v)


def step(label: str, expr: str, result) -> dict:
    return {"label": label, "expression_with_numbers": expr, "result": result}


def quarter_end(d) -> pd.Timestamp:
    d = pd.Timestamp(d)
    return (d + pd.offsets.QuarterEnd(0)).normalize()


def prev_quarter_end(d) -> pd.Timestamp:
    return (pd.Timestamp(d) - pd.offsets.QuarterEnd(1)).normalize()


def months_back(d, n: int) -> pd.Timestamp:
    return (pd.Timestamp(d) - pd.DateOffset(months=n) + pd.offsets.MonthEnd(0)).normalize()


def listing(values, n: int = 6) -> str:
    vals = [f(v) for v in values]
    return " + ".join(vals) if len(vals) <= n else " + ".join(vals[:n]) + f" + ... ({len(vals) - n} more)"


# ======================================================================= performance engine tables
ENGINE_NAMES = {
    # gold column -> engine output, per table
    "fund_performance_quarterly": {},
    "lp_fund_performance_quarterly": {},
    "lp_portfolio_performance_quarterly": {},
    "investment_performance_quarterly": {"invested_capital": "paid_in", "realized_proceeds": "distributed", "unrealized_value": "nav", "gross_moic": "tvpi", "gross_irr": "irr",
                                         "gross_irr_has_multiple_roots": "irr_has_multiple_roots"},
    "investment_performance_current": {"invested_capital": "paid_in", "realized_proceeds": "distributed", "unrealized_value": "nav", "gross_moic": "tvpi", "gross_irr": "irr",
                                       "gross_irr_has_multiple_roots": "irr_has_multiple_roots"},
    "loan_performance_quarterly": {"funded_amount": "paid_in", "cash_received": "distributed", "fair_value_incl_accrued": "nav", "moic": "tvpi", "loan_irr": "irr",
                                   "loan_irr_has_multiple_roots": "irr_has_multiple_roots"},
    "fund_gross_performance_quarterly": {"gross_invested": "paid_in", "gross_realized": "distributed", "gross_unrealized_value": "nav", "gross_moic": "tvpi",
                                         "gross_dpi": "dpi", "gross_irr": "irr", "gross_irr_has_multiple_roots": "irr_has_multiple_roots", "gross_ks_pme": "ks_pme",
                                         "gross_direct_alpha": "direct_alpha"},
}
ENGINE_FIELDS = ["commitment", "paid_in", "distributed", "nav", "total_value", "net_gain", "tvpi", "dpi", "rvpi", "pic", "unfunded", "exposure", "irr",
                 "irr_has_multiple_roots", "realized_irr", "first_cash_flow_date", "years_since_first_flow", "capital_duration_years", "trough_net_cash_flow", "trough_date",
                 "breakeven_date", "years_to_breakeven", "ks_pme", "direct_alpha", "direct_alpha_continuous", "ln_pme_irr", "ln_pme_nav", "pme_plus_irr",
                 "pme_plus_lambda", "pme_plus_reliable", "index_irr_equivalent", "irr_excess_vs_ln_pme", "cash_flow_count"]
ENGINE_DATE_FIELDS = {"first_cash_flow_date", "trough_date", "breakeven_date"}
# shared performance schema columns dropped for a single deal (gold drops them)
DEAL_DROPPED = {"commitment", "pic", "unfunded"}


def _engine_columns(table: str) -> dict[str, str]:
    ren = ENGINE_NAMES[table]
    inv = {v: k for k, v in ren.items()}
    cols = {}
    for e in ENGINE_FIELDS:
        if table.startswith("investment_") and e in DEAL_DROPPED:
            continue
        if table == "loan_performance_quarterly" and inv.get(e) is None and e not in ("ks_pme", "direct_alpha"):
            continue
        if table == "fund_gross_performance_quarterly" and inv.get(e) is None:
            continue
        cols[inv.get(e, e)] = e
    return cols


def _index_levels(ctx, bench: str | None, dates: list, as_of) -> dict:
    """Benchmark level per calendar date (silver calendar-day grid, forward-filled), with lineage."""
    if not bench:
        return {}
    lo = min([pd.Timestamp(as_of)] + [pd.Timestamp(d) for d in dates])
    df = ctx.rows("index_levels", "silver", "market_index_level_daily",
                  "index_code = :b AND calendar_date BETWEEN CAST(:d0 AS DATE) AND CAST(:d1 AS DATE)",
                  {"b": bench, "d0": lo.date().isoformat(), "d1": pd.Timestamp(as_of).date().isoformat()},
                  order="calendar_date", keep=False)
    if df.empty:
        return {}
    df["calendar_date"] = pd.to_datetime(df["calendar_date"])
    wanted = {pd.Timestamp(d) for d in dates} | {pd.Timestamp(as_of)}
    used = df[df["calendar_date"].isin(wanted)].copy()
    ctx.add_rows("index_levels", used, "silver", "market_index_level_daily",
                 note=f"{bench} level on each cash-flow date and on the as-of date (calendar-day grid; is_filled = carried forward from the last published level)")
    return {r.calendar_date: (float(r.index_level), bool(r.is_filled) if r.is_filled is not None else False) for r in used.itertuples()}


def run_engine(ctx, *, flows: pd.DataFrame, flow_source: str, id_col: str | None, nav, nav_label: str, nav_source: dict, as_of, commitment,
               commitment_label: str | None, commitment_source: dict | None, bench: str | None, basis_note: str = "", paid_in_against_commitment=None,
               engine_table: str | None = None, liquidated_from=None):
    """Recompute the performance-engine row (performance_for_group) and write the steps for each metric."""
    table = engine_table or ctx.table
    as_of = pd.Timestamp(as_of)
    flows = flows.copy()
    flows["flow_date"] = pd.to_datetime(flows["flow_date"])
    flows = flows[flows["flow_date"].notna() & (flows["flow_date"] <= as_of)].sort_values(["flow_date"] + ([id_col] if id_col else []), kind="stable")
    dates = flows["flow_date"].tolist()
    c = flows["contribution"].fillna(0.0).astype(float).values
    x = flows["distribution"].fillna(0.0).astype(float).values
    nav_v = float(nav) if nav is not None else None
    levels = _index_levels(ctx, bench, dates, as_of)
    idx_asof = levels.get(as_of, (None, None))[0]
    idx_flow = [levels.get(d, (None, None))[0] for d in dates]
    has_index = idx_asof is not None and all(v is not None for v in idx_flow)
    rc = flows["recallable_distribution"].fillna(0.0).astype(float).values if "recallable_distribution" in flows.columns else None
    released = liquidated_from is not None and pd.Timestamp(liquidated_from) <= as_of
    res = M.performance_summary(dates, c, x, nav_v if nav_v is not None else 0.0, as_of, commitment=float(commitment) if commitment is not None else None,
                                index_at_flow=np.asarray(idx_flow, dtype=float) if has_index else None, index_at_asof=float(idx_asof) if has_index else None,
                                recallable_distributions=rc, paid_in_against_commitment=float(paid_in_against_commitment) if paid_in_against_commitment is not None else None,
                                commitment_released=released)
    res["cash_flow_count"] = int(len(flows))
    res["commitment"] = float(commitment) if commitment is not None else float("nan")
    ln = res.get("ln_pme_irr", np.nan)
    res["irr_excess_vs_ln_pme"] = res["irr"] - ln if ln is not None and np.isfinite(ln) else np.nan

    cols = _engine_columns(table)
    lab = {e: g for g, e in cols.items()}  # engine name -> this table's column name
    L = lambda e: lab.get(e, e)  # noqa: E731
    for g, e in cols.items():
        v = res.get(e)
        if e in ENGINE_DATE_FIELDS:
            ctx.calc[g] = d10(v)
        elif e == "cash_flow_count":
            ctx.calc[g] = int(v)
        elif e in ("irr_has_multiple_roots", "pme_plus_reliable"):
            ctx.calc[g] = None if v is None or (isinstance(v, float) and np.isnan(v)) else bool(v)
        else:
            ctx.calc[g] = fin(v)

    # ---- the dated cash-flow list (what the user sees)
    cf = flows.copy()
    cf["net_cash_flow"] = cf["distribution"].fillna(0.0) - cf["contribution"].fillna(0.0)
    if has_index:
        cf["index_at_flow"] = idx_flow
        cf["growth_to_as_of"] = [idx_asof / v for v in idx_flow]
    keep = [c_ for c_ in ([id_col] if id_col else []) + ["flow_date", "transaction_type", "contribution", "distribution", "recallable_distribution", "net_cash_flow", "index_at_flow",
                                                          "growth_to_as_of", "_source_feed", "_source_file"] if c_ in cf.columns]
    term = {"flow_date": as_of, "transaction_type": f"TERMINAL VALUE ({nav_label})", "contribution": 0.0, "distribution": 0.0,
            "net_cash_flow": nav_v if nav_v is not None else 0.0}
    if has_index:
        term.update(index_at_flow=idx_asof, growth_to_as_of=1.0)
    cf_out = pd.concat([cf[keep], pd.DataFrame([term])], ignore_index=True)
    ctx.add_rows("cash_flows", cf_out, "silver", flow_source,
                 note=f"Dated cash flows on or before {as_of.date()} ({'LP perspective' if 'investor' in flow_source else 'fund perspective'}{basis_note}), "
                      f"plus the terminal value at the as-of date", lineage_df=flows)

    n = len(flows)
    first = dates[0].date().isoformat() if n else None
    pi, dist = res["paid_in"], res["distributed"]
    navx = res["nav"]
    flow_src = ctx.agg_source("silver", flow_source, flows)
    inp = {
        "paid_in": ctx.inp(L("paid_in"), pi, flow_src, column="contribution"),
        "distributed": ctx.inp(L("distributed"), dist, flow_src, column="distribution"),
        "nav": ctx.inp(L("nav") + f" ({nav_label})", navx, nav_source, column=L("nav")),
    }
    if commitment_label:
        inp["commitment"] = ctx.inp(commitment_label, commitment, commitment_source, column="commitment")
    if has_index:
        inp["index"] = ctx.inp(f"{bench} index level at {as_of.date()}", idx_asof, ctx.single_source("silver", "market_index_level_daily", ctx.rows_df("index_levels")),
                               column="index_level")

    S = ctx.steps
    S[L("paid_in")] = [step(f"Sum of contributions ({n} flows dated <= {as_of.date()})", f"{L('paid_in')} = {listing(c[c != 0])}", fin(pi))]
    S[L("distributed")] = [step(f"Sum of distributions ({n} flows dated <= {as_of.date()})", f"{L('distributed')} = {listing(x[x != 0]) or '0'}", fin(dist))]
    S[L("nav")] = [step("Terminal value at the as-of date", f"{L('nav')} = {nav_label} = {f(navx)}", fin(navx))]
    tv = res["total_value"]
    S[L("total_value")] = [step("Total value", f"{L('total_value')} = {L('distributed')} + {L('nav')} = {f(dist)} + {f(navx)}", fin(tv))]
    S[L("net_gain")] = [step("Net gain", f"{L('net_gain')} = {L('total_value')} - {L('paid_in')} = {f(tv)} - {f(pi)}", fin(res['net_gain']))]
    S[L("tvpi")] = [step("Total value to paid-in", f"{L('tvpi')} = ({L('distributed')} + {L('nav')}) / {L('paid_in')} = ({f(dist)} + {f(navx)}) / {f(pi)}", fin(res["tvpi"]))]
    S[L("dpi")] = [step("Distributed to paid-in", f"{L('dpi')} = {L('distributed')} / {L('paid_in')} = {f(dist)} / {f(pi)}", fin(res["dpi"]))]
    S[L("rvpi")] = [step("Residual value to paid-in", f"{L('rvpi')} = {L('nav')} / {L('paid_in')} = {f(navx)} / {f(pi)}", fin(res["rvpi"]))]
    if "commitment" in cols:
        S["commitment"] = [step("Commitment", f"commitment = {commitment_label} = {f(commitment)}", fin(res["commitment"]))]
        S["pic"] = [step("Paid-in to committed", f"pic = paid_in / commitment = {f(pi)} / {f(commitment)}", fin(res["pic"]))]
        called = pi if paid_in_against_commitment is None else float(paid_in_against_commitment)
        rcs = float(np.sum(rc)) if rc is not None else 0.0
        S["unfunded"] = [step("ILPA unfunded commitment: commitment - contributions against the commitment + recallable distributions, floored at 0",
                              f"unfunded = max({f(commitment)} - {f(called)} + {f(rcs)}, 0)"
                              + (" (contributions against the commitment = capital account cumulative_contributions)" if paid_in_against_commitment is not None else ""),
                              None if released else fin(res["unfunded"]))]
        if released:
            S["unfunded"].append(step(f"The fund was wound up (liquidated from {pd.Timestamp(liquidated_from).date()}): uncalled commitments are released",
                                      "unfunded = 0", fin(res["unfunded"])))
    S["exposure"] = [step("Exposure", f"exposure = {L('nav')} + coalesce(unfunded, 0) = {f(navx)} + {f(fin(res['unfunded']) or 0.0)}", fin(res["exposure"]))]
    S["cash_flow_count"] = [step("Cash flows counted", f"count(flows with flow_date <= {as_of.date()}) = {n}", n)]
    S["years_since_first_flow"] = [step("Years since first cash flow (ACT/365)", f"({as_of.date()} - {first}) / 365", fin(res["years_since_first_flow"]))]

    # IRR with terminal value + NPV check
    irr = res["irr"]
    amounts = list(x - c) + [navx]
    all_dates = dates + [as_of]
    npv = M.xnpv(irr, amounts, all_dates) if np.isfinite(irr) else None
    S[L("irr")] = [
        step("Dated net cash flows (distribution - contribution) plus the terminal value", f"{n} flows from {first} to {as_of.date()}; sum of net flows = "
             f"{f(float(np.sum(x - c)))}; terminal value +{f(navx)} on {as_of.date()} (see input_rows.cash_flows)", fin(float(np.sum(x - c)) + navx)),
        step("Solve XIRR: the annual rate r that makes the NPV of the dated flows zero (ACT/365, Newton-Raphson from 10%, bisection fallback)",
             f"sum_i CF_i / (1 + r)^((d_i - {first}) / 365) = 0  =>  r = {f(irr)}", fin(irr)),
        step("Check: NPV of the same flows at the solved rate", f"NPV({f(irr)}) = {f(npv) if npv is not None else 'n/a'} (approximately 0)", fin(npv)),
    ]
    nroots = M.xirr_with_roots(amounts, all_dates)[1] if n else 0
    S["irr_has_multiple_roots"] = S[L("irr")][:1] + [step("Count the IRRs of the stream (every sign change of NPV over r in (-100%, +1e6%), plus Newton from 10%)",
                                                      f"{nroots} distinct IRR(s); flag = {nroots} > 1", nroots > 1)]
    rirr = res["realized_irr"]
    S["realized_irr"] = [step("XIRR of the realised flows only (no terminal value)", f"sum_i (distribution_i - contribution_i) / (1 + r)^t_i = 0 => r = {f(rirr)}", fin(rirr))]
    # J-curve
    jc = pd.DataFrame({"d": dates, "net": x - c}).groupby("d", as_index=False)["net"].sum()
    jc["cumulative_net_cash_flow"] = jc["net"].cumsum()
    S["trough_net_cash_flow"] = [step("Most negative cumulative net cash flow (distributions - contributions, summed by date)",
                                      f"min over dates of cumsum(net) = {f(res['trough_net_cash_flow'])} on {d10(res['trough_date'])}", fin(res["trough_net_cash_flow"]))]
    S["years_to_breakeven"] = [step("First date after the trough at which cumulative net cash flow >= 0, in years from the first flow",
                                    f"breakeven {d10(res['breakeven_date']) or 'not reached'}; ({d10(res['breakeven_date'])} - {first}) / 365", fin(res["years_to_breakeven"]))]
    if n:
        t = M.year_fractions(dates + [as_of])
        tin = float(np.sum(c * t[:-1]) / c.sum()) if c.sum() > 0 else None
        w = min(x.sum(), c.sum()) / c.sum() if c.sum() > 0 else None
        tout_r = float(np.sum(x * t[:-1]) / x.sum()) if x.sum() > 0 else float(t[-1])
        S["capital_duration_years"] = [
            step("Contribution-weighted average date (years from first flow)", f"t_in = sum(c_i * t_i) / sum(c_i) = {f(tin)}", fin(tin)),
            step("Share of capital returned", f"w = min(sum D, sum C) / sum C = min({f(x.sum())}, {f(c.sum())}) / {f(c.sum())}", fin(w)),
            step("Exit time: realised capital at its distribution-weighted date, the rest held to the as-of date",
                 f"t_out = w * {f(tout_r)} + (1 - w) * {f(float(t[-1]))}", fin(w * tout_r + (1 - w) * float(t[-1])) if w is not None else None),
            step("Capital duration", "max(t_out - t_in, 0)", fin(res["capital_duration_years"])),
        ]
    # PME family
    if has_index:
        g = idx_asof / np.asarray(idx_flow, dtype=float)
        fvc, fvd = float(np.sum(c * g)), float(np.sum(x * g))
        base = [step(f"Future-value each flow to {as_of.date()} with the benchmark {bench}: growth_i = I_T / I_t (I_T = {f(idx_asof)})",
                     f"FV(contributions) = sum c_i * I_T / I_t = {f(fvc)}; FV(distributions) = sum d_i * I_T / I_t = {f(fvd)}", fin(fvc))]
        S["ks_pme"] = base + [step("Kaplan-Schoar PME", f"KS-PME = (FV(distributions) + NAV) / FV(contributions) = ({f(fvd)} + {f(navx)}) / {f(fvc)}", fin(res["ks_pme"]))]
        S["direct_alpha"] = base + [step("Direct Alpha: XIRR of the index-compounded net flows plus NAV at T",
                                         f"XIRR({{(d_i - c_i) * I_T / I_t}} + {{+{f(navx)} at {as_of.date()}}}) = {f(res['direct_alpha'])}", fin(res["direct_alpha"]))]
        S["direct_alpha_continuous"] = S["direct_alpha"] + [step("Continuous Direct Alpha", f"ln(1 + {f(res['direct_alpha'])})", fin(res["direct_alpha_continuous"]))]
        S["ln_pme_nav"] = base + [step("Long-Nickels replicating NAV", f"LN NAV = FV(contributions) - FV(distributions) = {f(fvc)} - {f(fvd)}", fin(res["ln_pme_nav"]))]
        S["ln_pme_irr"] = S["ln_pme_nav"] + [step("Long-Nickels PME IRR: fund flows with the index-replicated NAV as terminal value",
                                                  f"XIRR({{d_i - c_i}} + {{+{f(res['ln_pme_nav'])} at {as_of.date()}}}) = {f(res['ln_pme_irr'])}", fin(res["ln_pme_irr"]))]
        S["irr_excess_vs_ln_pme"] = [step("Excess IRR over the Long-Nickels PME", f"{L('irr')} - ln_pme_irr = {f(irr)} - {f(res['ln_pme_irr'])}", fin(res["irr_excess_vs_ln_pme"]))]
        S["pme_plus_lambda"] = base + [step("PME+ scaling factor (replicating portfolio ends at the fund NAV)",
                                            f"lambda = (FV(contributions) - NAV) / FV(distributions) = ({f(fvc)} - {f(navx)}) / {f(fvd)}", fin(res["pme_plus_lambda"]))]
        S["pme_plus_reliable"] = S["pme_plus_lambda"] + [step("PME+ is reliable when 0 <= lambda <= 10 (outside, the scaled stream is dominated by the scaling)",
                                                              f"0 <= {f(res['pme_plus_lambda'])} <= 10", res.get("pme_plus_reliable"))]
        S["pme_plus_irr"] = S["pme_plus_reliable"] + [step("PME+ IRR (NULL when not reliable)", f"XIRR({{lambda * d_i - c_i}} + {{+NAV at T}}) = {f(res['pme_plus_irr'])}", fin(res["pme_plus_irr"]))]
        S["index_irr_equivalent"] = base + [step("IRR from investing only the contributions in the index",
                                                 f"XIRR({{-c_i}} + {{+{f(fvc)} at {as_of.date()}}}) = {f(res['index_irr_equivalent'])}", fin(res["index_irr_equivalent"]))]
    elif bench:
        ctx.notes.append(f"PME metrics are NULL: no {bench} level on every cash-flow date and the as-of date (the engine requires all of them).")
    # steps written under the engine name (e.g. ks_pme) also serve the renamed column (gross_ks_pme)
    for g_, e in cols.items():
        if g_ not in S and e in S:
            S[g_] = S[e]
    # inputs per metric
    pick = {"paid_in": ["paid_in"], "distributed": ["distributed"], "nav": ["nav"], "total_value": ["distributed", "nav"], "net_gain": ["distributed", "nav", "paid_in"],
            "tvpi": ["distributed", "nav", "paid_in"], "dpi": ["distributed", "paid_in"], "rvpi": ["nav", "paid_in"], "pic": ["paid_in", "commitment"],
            "unfunded": ["commitment", "paid_in", "distributed"], "exposure": ["nav", "commitment", "paid_in"], "commitment": ["commitment"]}
    for g_, e in cols.items():
        keys = pick.get(e) or (["paid_in", "distributed", "nav", "index"] if e in ("ks_pme", "direct_alpha", "direct_alpha_continuous", "ln_pme_irr", "ln_pme_nav",
                                                                                 "pme_plus_irr", "pme_plus_lambda", "pme_plus_reliable", "index_irr_equivalent", "irr_excess_vs_ln_pme")
                               else ["paid_in", "distributed", "nav"])
        ctx.inputs[g_] = [inp[k] for k in keys if k in inp]
    return res


# = pm_analytics.lakeflow_config.LP_TO_LP_SUBTYPES (the app bundle does not ship pm_analytics)
EQUALIZATION_SUBTYPES = ("EQUALIZATION", "EQUALIZATION_RETURN", "EQUALIZATION_INTEREST", "TRANSFER_IN", "TRANSFER_OUT")
FUND_FLOW_FILTER = "(transaction_subtype IS NULL OR transaction_subtype NOT IN (" + ", ".join(f"'{x}'" for x in EQUALIZATION_SUBTYPES) + "))"
FUND_FLOW_NOTE = ("LP-to-LP fund transactions (subsequent-close equalisation legs EQUALIZATION, EQUALIZATION_RETURN, EQUALIZATION_INTEREST and "
                  "secondary transfers TRANSFER_IN, TRANSFER_OUT) reallocate capital between LPs and are excluded from fund-level flows.")
# LP returns exclude equalisation interest (paid outside the commitment; ILPA template FAQ); it remains an LP cash flow
LP_RETURN_FLOW_FILTER = "(transaction_subtype IS NULL OR transaction_subtype <> 'EQUALIZATION_INTEREST')"


def _recallable(df: pd.DataFrame, dist_col: str = "distribution") -> pd.DataFrame:
    """Fund flows: recallable_distribution = the distribution when the notice is recallable (gold _fund_flows)."""
    rec = df["recallable"].map(lambda v: bool(nz(v)) if nz(v) is not None else False) & (pd.to_numeric(df["distribution"], errors="coerce").fillna(0) > 0)
    return df.assign(recallable_distribution=np.where(rec, pd.to_numeric(df[dist_col], errors="coerce").fillna(0.0), 0.0))


def _fund(ctx, fund_id) -> dict:
    df = ctx.rows("fund", "silver", "dim_fund", "fund_id = :f AND __END_AT IS NULL", {"f": fund_id})
    return ctx.one(df)


def _liquidated_from(ctx, fund_id):
    """Economic liquidation date (gold spark_udfs.fund_liquidation_dates): for a wound-up fund (current status LIQUIDATED or
    term_end_date on/before the last NAV period in the data), the quarter end of its last fund-level cash flow or, if later,
    the first quarter end after its last positive NAV. None for running funds. Notes the rule when it applies."""
    cache = ctx.__dict__.setdefault("_liq_cache", {})
    if fund_id in cache:
        return cache[fund_id]
    q = ctx.b.query(
        "SELECT d.fund_status, d.term_end_date, (SELECT max(period_end_date) FROM {silver}.fact_fund_nav) AS data_end, "
        f"(SELECT max(flow_date) FROM {{silver}}.fact_fund_cash_flow WHERE fund_id = :f AND {FUND_FLOW_FILTER}) AS last_flow, "
        "(SELECT max(period_end_date) FROM {silver}.fact_fund_nav WHERE fund_id = :f AND net_asset_value > 0) AS last_pos_nav "
        "FROM {silver}.dim_fund d WHERE d.fund_id = :f AND d.__END_AT IS NULL", {"f": fund_id})
    out = None
    if len(q):
        r0 = q.iloc[0]
        term, data_end = nz(r0["term_end_date"]), nz(r0["data_end"])
        wound = r0["fund_status"] == "LIQUIDATED" or (term is not None and data_end is not None and pd.Timestamp(term) <= pd.Timestamp(data_end))
        lp = nz(r0["last_pos_nav"])
        out = M.fund_liquidated_from([nz(r0["last_flow"])], [lp] if lp is not None else [], [1.0] if lp is not None else [], bool(wound))
    if out is not None:
        ctx.notes.append(f"{fund_id} is wound up (status / term ended): liquidated from {out.date()} = quarter of its last fund cash flow or first quarter "
                         "after its last positive NAV (the SCD2 load date of the LIQUIDATED version is not the economic date). Uncalled commitments are "
                         "released from then on: unfunded = 0.")
    cache[fund_id] = out
    return out


def _fx_spot(ctx, currency, month_end) -> tuple[float | None, dict]:
    df = ctx.rows(f"fx_{currency}", "silver", "market_fx_rate_monthly", "currency = :c AND month_end = CAST(:d AS DATE)",
                  {"c": currency, "d": d10(month_end)})
    r = ctx.one(df)
    return (nz(r.get("spot_rate")) if r else None), ctx.single_source("silver", "market_fx_rate_monthly", df)


def rc_fund_performance(ctx):
    r = ctx.row
    fid, as_of, basis, bench = r["fund_id"], ts(r["as_of_date"]), r["currency_basis"], r["benchmark_code"]
    fund = _fund(ctx, fid)
    nav_df = ctx.rows("nav", "silver", "fact_fund_nav", "fund_id = :f AND period_end_date = CAST(:d AS DATE)", {"f": fid, "d": d10(as_of)})
    nav_r = ctx.one(nav_df)
    flows = ctx.rows("flows", "silver", "fact_fund_cash_flow", f"fund_id = :f AND flow_date <= CAST(:d AS DATE) AND {FUND_FLOW_FILTER}", {"f": fid, "d": d10(as_of)},
                     order="flow_date, transaction_id", keep=False)
    ctx.notes.append(FUND_FLOW_NOTE)
    nav = nz(nav_r.get("net_asset_value"))
    commitment = nz(fund.get("fund_size"))
    label = f"net_asset_value {nav_r.get('report_status')} reported {d10(nav_r.get('reported_at'))}"
    nav_src = ctx.single_source("silver", "fact_fund_nav", nav_df)
    com_src = ctx.single_source("silver", "dim_fund", ctx.rows_df("fund"))
    if basis == "USD":
        spot, fx_src = _fx_spot(ctx, nav_r.get("currency"), as_of)
        nav, commitment = mul(nav, spot), mul(commitment, spot)
        label += f" x spot {f(spot)} {nav_r.get('currency')}/USD"
        flows = _recallable(flows, "distribution_usd").assign(contribution=flows["contribution_usd"], distribution=flows["distribution_usd"])
        ctx.notes.append("USD basis: each flow converted at its month's average FX rate (silver contribution_usd / distribution_usd); NAV and commitment at the as-of month-end spot rate.")
    else:
        flows = _recallable(flows)
    ctx.notes.append(f"NAV used as terminal value: {nav_r.get('report_status')} report (latest wins: RESTATED > FINAL > ESTIMATE, then latest reported_at).")
    run_engine(ctx, flows=flows, flow_source="fact_fund_cash_flow", id_col="transaction_id", nav=nav, nav_label=label, nav_source=nav_src, as_of=as_of,
               commitment=commitment, commitment_label="fund_size (dim_fund)" + (" x spot" if basis == "USD" else ""), commitment_source=com_src, bench=bench,
               basis_note=", USD" if basis == "USD" else ", local currency", liquidated_from=_liquidated_from(ctx, fid))
    fy = M.months_between(as_of, fund.get("first_close_date"))
    ctx.calc["fund_age_years"] = None if fy is None else fy / 12
    ctx.steps["fund_age_years"] = [step("Fund age", f"months_between({as_of.date()}, {d10(fund.get('first_close_date'))}) / 12 = {f(fy)} / 12", ctx.calc["fund_age_years"])]
    ctx.inputs["fund_age_years"] = [ctx.inp("first_close_date", d10(fund.get("first_close_date")), com_src, column="first_close_date")]


def _gross_flows_values(ctx, fid, as_of):
    pe = ctx.rows("deal_flows", "silver", "fact_investment_transaction", "fund_id = :f AND flow_date <= CAST(:d AS DATE)", {"f": fid, "d": d10(as_of)},
                  order="flow_date, transaction_id", keep=False)
    cr = ctx.rows("loan_flows", "silver", "fact_loan_transaction", "fund_id = :f AND flow_date <= CAST(:d AS DATE)", {"f": fid, "d": d10(as_of)},
                  order="flow_date, transaction_id", keep=False)
    flows = pd.concat([pe.assign(_src="fact_investment_transaction"), cr.assign(_src="fact_loan_transaction")], ignore_index=True)
    val = ctx.rows("deal_values", "silver", "fact_valuation", "fund_id = :f AND valuation_date = CAST(:d AS DATE)", {"f": fid, "d": d10(as_of)})
    pos = ctx.rows("loan_values", "silver", "fact_loan_position", "fund_id = :f AND as_of_date = CAST(:d AS DATE)", {"f": fid, "d": d10(as_of)})
    pe_v = ssum(val["fair_value"]) if len(val) else None
    cr_v = ssum(pos["fair_value"] + pos["accrued_interest"].fillna(0.0)) if len(pos) else None
    gross_value = coalesce(pe_v, cr_v, 0.0) if not (pe_v is not None and cr_v is not None) else pe_v + cr_v
    src = ctx.agg_source("silver", "fact_valuation" if len(val) else "fact_loan_position", val if len(val) else pos)
    label = (f"sum of {len(val)} deal fair values at {as_of.date()}" if len(val) else "") + \
            (f"sum of {len(pos)} loan fair values + accrued interest at {as_of.date()}" if len(pos) else "") or "no unrealised value (0)"
    return flows, gross_value, label, src


def rc_fund_gross(ctx):
    r = ctx.row
    fid, as_of = r["fund_id"], ts(r["as_of_date"])
    fund = _fund(ctx, fid)
    flows, gv, label, src = _gross_flows_values(ctx, fid, as_of)
    ctx.notes.append("Gross returns: deal / loan cash flows (investments and fundings are contributions; proceeds, income and principal are distributions) "
                     "and unrealised value, before management fees, fund expenses and carried interest.")
    run_engine(ctx, flows=flows, flow_source="fact_investment_transaction" if (flows["_src"] == "fact_investment_transaction").any() else "fact_loan_transaction",
               id_col="transaction_id", nav=gv, nav_label=label, nav_source=src, as_of=as_of, commitment=None, commitment_label=None, commitment_source=None,
               bench=fund.get("primary_benchmark"), engine_table="fund_gross_performance_quarterly")


def rc_fund_gross_to_net(ctx):
    r = ctx.row
    fid, as_of = r["fund_id"], ts(r["as_of_date"])
    rc_fund_gross(ctx)
    # net side: the fund's own LOCAL / primary benchmark row of fund_performance_quarterly (recomputed by that explainer)
    net = ctx.one(ctx.rows("net_performance", "gold", "fund_performance_quarterly",
                           "fund_id = :f AND as_of_date = CAST(:d AS DATE) AND currency_basis = 'LOCAL' AND benchmark_code = primary_benchmark", {"f": fid, "d": d10(as_of)}))
    gsrc = ctx.single_source("gold", "fund_performance_quarterly", ctx.rows_df("net_performance"))
    for col, src_col in (("net_irr", "irr"), ("net_tvpi", "tvpi"), ("net_paid_in", "paid_in")):
        ctx.calc[col] = fin(net.get(src_col))
        ctx.steps[col] = [step(f"Net {src_col} from fund_performance_quarterly (LOCAL, primary benchmark)", f"{col} = fund_performance_quarterly.{src_col} = {f(net.get(src_col))}", ctx.calc[col])]
        ctx.inputs[col] = [ctx.inp(f"fund_performance_quarterly.{src_col}", net.get(src_col), gsrc, column=src_col)]
    cf = ctx.rows("fee_flows", "silver", "fact_fund_cash_flow", f"fund_id = :f AND flow_date <= CAST(:d AS DATE) AND transaction_type IN ('MANAGEMENT_FEE', 'FUND_EXPENSES') AND {FUND_FLOW_FILTER}",
                  {"f": fid, "d": d10(as_of)}, order="flow_date, transaction_id")
    nav = ctx.one(ctx.rows("nav", "silver", "fact_fund_nav", "fund_id = :f AND period_end_date = CAST(:d AS DATE)", {"f": fid, "d": d10(as_of)}))
    nsrc = ctx.single_source("silver", "fact_fund_nav", ctx.rows_df("nav"))
    fsrc = ctx.agg_source("silver", "fact_fund_cash_flow", cf)
    mf = cf[cf["transaction_type"] == "MANAGEMENT_FEE"]["contribution"]
    fe = cf[cf["transaction_type"] == "FUND_EXPENSES"]["contribution"]
    C = ctx.calc
    C["cumulative_management_fees"] = float(mf.fillna(0).sum()) if len(cf) else None
    C["cumulative_fund_expenses"] = float(fe.fillna(0).sum()) if len(cf) else None
    ctx.steps["cumulative_management_fees"] = [step("Management fees called up to the as-of date", f"sum(contribution where transaction_type = MANAGEMENT_FEE) = {listing(mf)}", C["cumulative_management_fees"])]
    ctx.steps["cumulative_fund_expenses"] = [step("Fund expenses called up to the as-of date", f"sum(contribution where transaction_type = FUND_EXPENSES) = {listing(fe)}", C["cumulative_fund_expenses"])]
    ctx.inputs["cumulative_management_fees"] = [ctx.inp("management fee calls", C["cumulative_management_fees"], fsrc, column="contribution")]
    ctx.inputs["cumulative_fund_expenses"] = [ctx.inp("fund expense calls", C["cumulative_fund_expenses"], fsrc, column="contribution")]
    for col in ("accrued_carried_interest", "cumulative_carried_interest_paid"):
        C[col] = fin(nav.get(col))
        ctx.steps[col] = [step(f"{col} reported on the NAV statement ({nav.get('report_status')})", f"{col} = {f(nav.get(col))}", C[col])]
        ctx.inputs[col] = [ctx.inp(col, nav.get(col), nsrc, column=col)]
    acc, paid = coalesce(C["accrued_carried_interest"], 0.0), coalesce(C["cumulative_carried_interest_paid"], 0.0)
    C["total_carry"] = acc + paid
    ctx.steps["total_carry"] = [step("Carry paid plus accrued", f"coalesce(accrued_carried_interest, 0) + coalesce(cumulative_carried_interest_paid, 0) = {f(acc)} + {f(paid)}", C["total_carry"])]
    ctx.inputs["total_carry"] = [ctx.inputs["accrued_carried_interest"][0], ctx.inputs["cumulative_carried_interest_paid"][0]]
    C["irr_gross_net_spread"] = sub(C.get("gross_irr"), C["net_irr"])
    ctx.steps["irr_gross_net_spread"] = [step("Gross IRR minus net IRR (fee, expense and carry drag)", f"{f(C.get('gross_irr'))} - {f(C['net_irr'])}", C["irr_gross_net_spread"])]
    C["multiple_gross_net_spread"] = sub(C.get("gross_moic"), C["net_tvpi"])
    ctx.steps["multiple_gross_net_spread"] = [step("Gross MOIC minus net TVPI", f"{f(C.get('gross_moic'))} - {f(C['net_tvpi'])}", C["multiple_gross_net_spread"])]
    fs = nz(r.get("fund_size"))
    C["fees_pct_of_commitment"] = div(C["cumulative_management_fees"], fs)
    ctx.steps["fees_pct_of_commitment"] = [step("Management fees as % of fund size", f"{f(C['cumulative_management_fees'])} / {f(fs)}", C["fees_pct_of_commitment"])]
    tot = add(C["cumulative_management_fees"], C["cumulative_fund_expenses"], C["total_carry"])
    C["total_cost_pct_of_paid_in"] = div(tot, C["net_paid_in"])
    ctx.steps["total_cost_pct_of_paid_in"] = [step("(Fees + expenses + total carry) / net paid-in",
                                                   f"({f(C['cumulative_management_fees'])} + {f(C['cumulative_fund_expenses'])} + {f(C['total_carry'])}) / {f(C['net_paid_in'])}",
                                                   C["total_cost_pct_of_paid_in"])]
    for col, ins in (("irr_gross_net_spread", ["gross_irr", "net_irr"]), ("multiple_gross_net_spread", ["gross_moic", "net_tvpi"]),
                     ("fees_pct_of_commitment", ["cumulative_management_fees"]), ("total_cost_pct_of_paid_in", ["cumulative_management_fees", "cumulative_fund_expenses", "total_carry", "net_paid_in"])):
        ctx.inputs[col] = [i for k in ins for i in (ctx.inputs.get(k) or [ctx.inp(k, C.get(k), ctx.derived(k))])][:6]


def rc_investment_quarterly(ctx):
    r = ctx.row
    iid, as_of = r["investment_id"], ts(r["as_of_date"])
    inv = ctx.one(ctx.rows("investment", "silver", "fact_investment", "investment_id = :i", {"i": iid}))
    fund = _fund(ctx, inv.get("fund_id") or r.get("fund_id"))
    flows = ctx.rows("flows", "silver", "fact_investment_transaction", "investment_id = :i AND flow_date <= CAST(:d AS DATE)", {"i": iid, "d": d10(as_of)},
                     order="flow_date, transaction_id", keep=False)
    val_df = ctx.rows("valuation", "silver", "fact_valuation", "investment_id = :i AND valuation_date = CAST(:d AS DATE)", {"i": iid, "d": d10(as_of)})
    val = ctx.one(val_df)
    fv = nz(val.get("fair_value")) if val else None
    label = f"fair_value at {as_of.date()} (version {val.get('version')}, {val.get('valuation_method')})" if val else f"no valuation at {as_of.date()} (exit quarter): 0"
    run_engine(ctx, flows=flows, flow_source="fact_investment_transaction", id_col="transaction_id", nav=fv if fv is not None else 0.0, nav_label=label,
               nav_source=ctx.single_source("silver", "fact_valuation", val_df), as_of=as_of, commitment=None, commitment_label=None, commitment_source=None,
               bench=fund.get("primary_benchmark"))
    return inv, fund


def rc_investment_current(ctx):
    r = ctx.row
    iid = r["investment_id"]
    inv, fund = rc_investment_quarterly(ctx)
    C, S, I = ctx.calc, ctx.steps, ctx.inputs
    tx = ctx.rows("all_deal_flows", "silver", "fact_investment_transaction", "investment_id = :i", {"i": iid}, order="flow_date, transaction_id", keep=False)
    tt = tx["transaction_type"]
    exit_dates = tx.loc[tt.isin(["FULL_REALIZATION", "WRITE_OFF"]), "flow_date"]
    exit_date = ts(pd.to_datetime(exit_dates).max()) if len(exit_dates) else None
    wo, partial, follow = (tt == "WRITE_OFF").any(), (tt == "PARTIAL_REALIZATION").any(), (tt == "FOLLOW_ON_INVESTMENT").any()
    C["exit_date"] = d10(exit_date)
    C["realization_status"] = "WRITTEN_OFF" if wo else "REALIZED" if exit_date is not None else "PARTIALLY_REALIZED" if partial else "UNREALIZED"
    C["had_follow_on"] = bool(follow)
    S["realization_status"] = [step("Realisation status from the deal's transaction types",
                                    f"WRITE_OFF present: {bool(wo)}; FULL_REALIZATION/WRITE_OFF exit date: {d10(exit_date)}; PARTIAL_REALIZATION present: {bool(partial)}",
                                    C["realization_status"])]
    S["had_follow_on"] = [step("Any FOLLOW_ON_INVESTMENT transaction", f"{int((tt == 'FOLLOW_ON_INVESTMENT').sum())} follow-on transaction(s)", C["had_follow_on"])]
    txs = ctx.agg_source("silver", "fact_investment_transaction", tx)
    I["realization_status"] = I["had_follow_on"] = [ctx.inp("deal transaction types", ", ".join(sorted(set(tt))), txs, column="transaction_type")]
    as_of = ts(r["as_of_date"])
    hp = M.months_between(coalesce(exit_date, as_of), inv.get("investment_date"))
    C["holding_period_years"] = None if hp is None else hp / 12
    S["holding_period_years"] = [step("Holding period", f"months_between(coalesce(exit_date, as_of_date), investment_date) / 12 = months_between({d10(coalesce(exit_date, as_of))}, "
                                      f"{d10(inv.get('investment_date'))}) / 12 = {f(hp)} / 12", C["holding_period_years"])]
    isrc = ctx.single_source("silver", "fact_investment", ctx.rows_df("investment"))
    I["holding_period_years"] = [ctx.inp("investment_date", d10(inv.get("investment_date")), isrc, column="investment_date"),
                                 ctx.inp("exit_date", d10(exit_date), txs, column="flow_date")]
    tv = add(C["realized_proceeds"], C["unrealized_value"])
    C["total_value"] = tv
    C["value_gain"] = sub(tv, C["invested_capital"])
    C["is_loss"] = None if tv is None or C["invested_capital"] is None else tv < C["invested_capital"]
    C["actual_value_change"] = C["value_gain"]
    S["total_value"] = [step("Deal total value", f"realized_proceeds + unrealized_value = {f(C['realized_proceeds'])} + {f(C['unrealized_value'])}", tv)]
    S["value_gain"] = [step("Value gain", f"total_value - invested_capital = {f(tv)} - {f(C['invested_capital'])}", C["value_gain"])]
    S["actual_value_change"] = [step("Actual value change attributed by the bridge = value gain", f"value_gain = {f(C['value_gain'])}", C["value_gain"])]
    S["is_loss"] = [step("Loss deal?", f"total_value < invested_capital: {f(tv)} < {f(C['invested_capital'])}", C["is_loss"])]
    for k in ("total_value", "value_gain", "actual_value_change", "is_loss"):
        I[k] = I.get("tvpi", I.get("gross_moic", []))
    # last valuation (operating metrics) for the bridge
    lv_df = ctx.rows("last_valuation", "silver", "fact_valuation", "investment_id = :i", {"i": iid}, order="valuation_date DESC", limit=1)
    lv = ctx.one(lv_df)
    lsrc = ctx.single_source("silver", "fact_valuation", lv_df)
    own = coalesce(nz(lv.get("ownership_pct")), nz(inv.get("initial_ownership_pct")))
    C["ownership"] = own
    S["ownership"] = [step("Ownership: latest valuation's ownership_pct, else the entry ownership",
                           f"coalesce({f(lv.get('ownership_pct'))}, {f(inv.get('initial_ownership_pct'))})", own)]
    I["ownership"] = [ctx.inp("ownership_pct (latest valuation)", lv.get("ownership_pct"), lsrc, column="ownership_pct"),
                      ctx.inp("initial_ownership_pct", inv.get("initial_ownership_pct"), isrc, column="initial_ownership_pct")]
    fin_df = ctx.rows("company_financials", "silver", "fact_company_financials", "company_id = :c AND period_end_date = CAST(:d AS DATE)",
                      {"c": inv.get("company_id"), "d": d10(lv.get("valuation_date"))})
    fr = ctx.one(fin_df)
    fsrc = ctx.single_source("silver", "fact_company_financials", fin_df)
    rev1, eb1, mult1, nd1 = nz(fr.get("revenue_ltm")), nz(fr.get("ebitda_ltm")), nz(lv.get("valuation_multiple")), nz(lv.get("net_debt"))
    rev0, eb0, mult0, nd0 = (nz(inv.get(k)) for k in ("entry_revenue_ltm", "entry_ebitda_ltm", "entry_multiple", "entry_net_debt"))
    basis = inv.get("valuation_basis") or "EBITDA"
    if rev1 is not None and eb1 is not None and mult1 is not None:
        b = M.value_creation_bridge(own, rev0, eb0, mult0, nd0, rev1, eb1, mult1, nd1, basis, C["value_gain"])
        for k, v in b.items():
            C[k] = fin(v)
        m0, m1 = (div(eb0, rev0) or 0.0), (div(eb1, rev1) or 0.0)
        w = own or 0.0
        if basis.upper() == "REVENUE":
            S["vc_revenue_growth"] = [step("Revenue growth (revenue-valued)", f"ownership * (revenue_1 - revenue_0) * entry_multiple = {f(w)} * ({f(rev1)} - {f(rev0)}) * {f(mult0)}", C["vc_revenue_growth"])]
            S["vc_margin_expansion"] = [step("Margin expansion is zero for revenue-valued companies", "0", C["vc_margin_expansion"])]
            S["vc_multiple_expansion"] = [step("Multiple expansion", f"ownership * revenue_1 * (multiple_1 - multiple_0) = {f(w)} * {f(rev1)} * ({f(mult1)} - {f(mult0)})", C["vc_multiple_expansion"])]
        else:
            S["vc_revenue_growth"] = [step("Revenue growth at entry margin and entry multiple", f"ownership * (revenue_1 - revenue_0) * margin_0 * multiple_0 = {f(w)} * ({f(rev1)} - {f(rev0)}) * {f(m0)} * {f(mult0)}", C["vc_revenue_growth"])]
            S["vc_margin_expansion"] = [step("Margin expansion at entry multiple", f"ownership * revenue_1 * (margin_1 - margin_0) * multiple_0 = {f(w)} * {f(rev1)} * ({f(m1)} - {f(m0)}) * {f(mult0)}", C["vc_margin_expansion"])]
            S["vc_multiple_expansion"] = [step("Multiple expansion on current EBITDA", f"ownership * ebitda_1 * (multiple_1 - multiple_0) = {f(w)} * {f(eb1)} * ({f(mult1)} - {f(mult0)})", C["vc_multiple_expansion"])]
        S["vc_deleveraging"] = [step("Deleveraging", f"ownership * (net_debt_0 - net_debt_1) = {f(w)} * ({f(nd0)} - {f(nd1)})", C["vc_deleveraging"])]
        expl = add(C["vc_revenue_growth"], C["vc_margin_expansion"], C["vc_multiple_expansion"], C["vc_deleveraging"])
        S["vc_other"] = [step("Residual: actual value change not explained by the four drivers (fees, dividends, FX, dilution)",
                              f"actual_value_change - explained = {f(C['value_gain'])} - {f(expl)}", C["vc_other"])]
        S["vc_total"] = [step("Bridge total = explained drivers + other = actual value change", f"{f(expl)} + {f(C['vc_other'])}", C["vc_total"])]
        bridge_inputs = [ctx.inp("ownership", own, lsrc, column="ownership_pct"), ctx.inp("entry_revenue_ltm", rev0, isrc, column="entry_revenue_ltm"),
                         ctx.inp("entry_ebitda_ltm", eb0, isrc, column="entry_ebitda_ltm"), ctx.inp("entry_multiple", mult0, isrc, column="entry_multiple"),
                         ctx.inp("entry_net_debt", nd0, isrc, column="entry_net_debt"), ctx.inp(f"revenue_ltm at {d10(lv.get('valuation_date'))}", rev1, fsrc, column="revenue_ltm"),
                         ctx.inp(f"ebitda_ltm at {d10(lv.get('valuation_date'))}", eb1, fsrc, column="ebitda_ltm"),
                         ctx.inp("valuation_multiple (latest valuation)", mult1, lsrc, column="valuation_multiple"), ctx.inp("net_debt (latest valuation)", nd1, lsrc, column="net_debt"),
                         ctx.inp("actual_value_change", C["value_gain"], ctx.derived("value_gain"))]
        for k in b:
            I[k] = bridge_inputs
    # pass-through context columns
    for col, src, df in (("revenue_ltm", fr, fin_df), ("ebitda_ltm", fr, fin_df)):
        C[col] = fin(src.get(col)) if src else None
        S[col] = [step(f"{col} of the company at the latest valuation date {d10(lv.get('valuation_date'))}", f"{col} = {f(C[col])}", C[col])]
        I[col] = [ctx.inp(col, C[col], fsrc, column=col)]
    for col in ("ownership_pct", "valuation_multiple", "net_debt", "enterprise_value", "was_restated"):
        C[col] = nz(lv.get(col))
        S[col] = [step(f"{col} of the latest valuation ({d10(lv.get('valuation_date'))}, version {lv.get('version')})", f"{col} = {f(C[col])}", C[col])]
        I[col] = [ctx.inp(col, C[col], lsrc, column=col)]
    for col in ("initial_ownership_pct", "entry_enterprise_value", "entry_equity_value", "entry_net_debt", "entry_revenue_ltm", "entry_ebitda_ltm", "entry_multiple"):
        C[col] = fin(inv.get(col))
        S[col] = [step(f"{col} from the deal entry terms", f"{col} = {f(C[col])}", C[col])]
        I[col] = [ctx.inp(col, C[col], isrc, column=col)]


def rc_loan_performance(ctx):
    r = ctx.row
    lid, as_of = r["loan_id"], ts(r["as_of_date"])
    fund = _fund(ctx, r["fund_id"])
    flows = ctx.rows("flows", "silver", "fact_loan_transaction", "loan_id = :l AND flow_date <= CAST(:d AS DATE)", {"l": lid, "d": d10(as_of)},
                     order="flow_date, transaction_id", keep=False)
    pos_df = ctx.rows("position", "silver", "fact_loan_position", "loan_id = :l AND as_of_date = CAST(:d AS DATE)", {"l": lid, "d": d10(as_of)})
    pos = ctx.one(pos_df)
    fv = nz(pos.get("fair_value"))
    nav = None if fv is None else fv + coalesce(nz(pos.get("accrued_interest")), 0.0)
    ctx.notes.append("Loan flows (fund perspective): fundings / purchases / revolver draws are contributions; interest, fees, principal and recoveries are distributions; "
                     "PIK capitalisation and write-offs are non-cash and carry no amount in either column.")
    run_engine(ctx, flows=flows, flow_source="fact_loan_transaction", id_col="transaction_id", nav=nav, nav_label=f"fair_value {f(fv)} + accrued_interest {f(pos.get('accrued_interest'))}",
               nav_source=ctx.single_source("silver", "fact_loan_position", pos_df), as_of=as_of, commitment=None, commitment_label=None, commitment_source=None,
               bench=fund.get("primary_benchmark"))


def rc_lp_fund(ctx):
    r = ctx.row
    inv_id, fid, as_of = r["investor_id"], r["fund_id"], ts(r["as_of_date"])
    fund = _fund(ctx, fid)
    ca_df = ctx.rows("capital_account", "silver", "fact_capital_account", "investor_id = :i AND fund_id = :f AND period_end_date = CAST(:d AS DATE)",
                     {"i": inv_id, "f": fid, "d": d10(as_of)})
    ca = ctx.one(ca_df)
    flows = ctx.rows("flows", "silver", "fact_investor_cash_flow", f"investor_id = :i AND fund_id = :f AND flow_date <= CAST(:d AS DATE) AND {LP_RETURN_FLOW_FILTER}",
                     {"i": inv_id, "f": fid, "d": d10(as_of)}, order="flow_date, investor_transaction_id", keep=False)
    src = ctx.single_source("silver", "fact_capital_account", ca_df)
    run_engine(ctx, flows=flows, flow_source="fact_investor_cash_flow", id_col="investor_transaction_id", nav=nz(ca.get("ending_balance")),
               nav_label=f"capital account ending_balance (statement {ca.get('statement_id')})", nav_source=src, as_of=as_of,
               commitment=nz(ca.get("commitment_amount")), commitment_label="commitment_amount on the capital account statement", commitment_source=src,
               bench=fund.get("primary_benchmark"), basis_note=", local currency", paid_in_against_commitment=nz(ca.get("cumulative_contributions")),
               liquidated_from=_liquidated_from(ctx, fid))
    if "unfunded" in ctx.inputs:
        ctx.inputs["unfunded"] = ctx.inputs["unfunded"] + [ctx.inp("cumulative_contributions (capital account)", ca.get("cumulative_contributions"), src, column="cumulative_contributions")]


def _lp_positions(ctx, inv_id, scope, as_of):
    """Per-fund LP positions at as_of (gold investors._lp_fund_positions): every fund with a statement on/before as_of, NAV at the
    as-of spot, latest stated commitment at the commitment FX, ILPA unfunded carried forward from the latest lp_fund row (0 once the
    fund is liquidated) at the as-of spot. Shared by the LP portfolio and LP liquidity explainers (one programme unfunded)."""
    end = ts(ctx.b.query("SELECT max(period_end_date) AS d FROM {silver}.fact_capital_account")["d"].iloc[0])
    ca = ctx.rows("capital_accounts", "silver", "fact_capital_account", "investor_id = :i AND period_end_date <= CAST(:d AS DATE)", {"i": inv_id, "d": d10(as_of)},
                  order="fund_id, period_end_date", keep=False)
    funds = ctx.rows("funds", "silver", "dim_fund", "__END_AT IS NULL", {}, keep=False)[["fund_id", "fund_name", "strategy"]]
    ca = ca.merge(funds, on="fund_id", how="inner")
    if scope != "ALL":
        ca = ca[ca["strategy"] == scope]
    ca["period_end_date"] = pd.to_datetime(ca["period_end_date"])
    lpf = ctx.rows("lp_fund_unfunded", "gold", "lp_fund_performance_quarterly", "investor_id = :i AND as_of_date <= CAST(:d AS DATE)", {"i": inv_id, "d": d10(as_of)},
                   cols="fund_id, as_of_date, unfunded", keep=False)
    lpf["as_of_date"] = pd.to_datetime(lpf["as_of_date"])
    fx = ctx.rows("fx", "silver", "market_fx_rate_monthly", "month_end <= CAST(:d AS DATE)", {"d": d10(as_of)}, keep=False)[["currency", "month_end", "spot_rate", "_source_feed", "_source_file"]]
    fx["month_end"] = pd.to_datetime(fx["month_end"])
    spot = {(c_, m_): v for c_, m_, v in zip(fx["currency"], fx["month_end"], fx["spot_rate"])}
    cm = ctx.rows("commitments", "silver", "fact_commitment", "investor_id = :i", {"i": inv_id}, keep=False)
    commit_fx = {}
    for fid_, g in cm.groupby("fund_id"):
        den = pd.to_numeric(g["commitment_amount"], errors="coerce").sum()
        commit_fx[fid_] = float(pd.to_numeric(g["commitment_amount_usd"], errors="coerce").sum() / den) if den else None
    per = []
    for fid_, g in ca.groupby("fund_id"):
        g = g.sort_values("period_end_date")
        if g["period_end_date"].min() > as_of or as_of > end:
            continue
        cur = g[g["period_end_date"] == as_of]
        ccy = g["currency"].dropna().iloc[-1] if g["currency"].notna().any() else None
        com_local = pd.to_numeric(g["commitment_amount"], errors="coerce").dropna()
        com_local = float(com_local.iloc[-1]) if len(com_local) else None
        unf = lpf[(lpf["fund_id"] == fid_)].sort_values("as_of_date")["unfunded"].dropna()
        unf = float(unf.iloc[-1]) if len(unf) else None
        liq = _liquidated_from(ctx, fid_)
        if liq is not None and liq <= as_of:
            unf = 0.0  # wound up: uncalled commitment released even if the last statement predates the wind-up
        s_asof = spot.get((ccy, as_of))
        first_spot = spot.get((g["currency"].iloc[0], g["period_end_date"].iloc[0]))
        cfx = commit_fx.get(fid_)
        nav_local = float(cur["ending_balance"].iloc[0]) if len(cur) and nz(cur["ending_balance"].iloc[0]) is not None else 0.0
        per.append({"fund_id": fid_, "fund_name": g["fund_name"].iloc[0], "statement_this_quarter": bool(len(cur)), "currency": ccy, "ending_balance": nav_local,
                    "spot_rate_at_as_of": s_asof, "nav_usd": mul(nav_local, s_asof), "commitment_local": com_local,
                    "commitment_fx": coalesce(cfx, first_spot), "commitment_usd": mul(com_local, coalesce(cfx, first_spot)),
                    "liquidated_from": d10(liq) if liq is not None else None,
                    "unfunded_local_ilpa": unf, "unfunded_usd": mul(coalesce(unf, 0.0), s_asof)})
    return pd.DataFrame(per), ca, lpf, funds


def rc_lp_portfolio(ctx):
    """Pooled LP programme (USD): per-fund positions on a continuous quarter spine, then one cash-flow stream."""
    r = ctx.row
    inv_id, scope, as_of = r["investor_id"], r["portfolio_scope"], ts(r["as_of_date"])
    pos, ca, lpf, funds = _lp_positions(ctx, inv_id, scope, as_of)
    ctx.add_table("fund_positions", pos, f"Each fund of the programme at {as_of.date()} (USD): NAV at the as-of spot, the latest stated commitment at the commitment-date FX, "
                                         "and the fund's ILPA unfunded (lp_fund_performance_quarterly) carried forward at the as-of spot (0 once the fund is liquidated)")
    nav = ssum(pos["nav_usd"]) if len(pos) else None
    commitment = ssum(pos["commitment_usd"]) if len(pos) else None
    unfunded = ssum(pos["unfunded_usd"]) if len(pos) else None
    flows = ctx.rows("flows", "silver", "fact_investor_cash_flow", f"investor_id = :i AND flow_date <= CAST(:d AS DATE) AND {LP_RETURN_FLOW_FILTER}", {"i": inv_id, "d": d10(as_of)},
                     order="flow_date, investor_transaction_id", keep=False).merge(funds[["fund_id", "strategy"]], on="fund_id", how="inner")
    if scope != "ALL":
        flows = flows[flows["strategy"] == scope]
    flows = flows.assign(contribution=flows["contribution_usd"], distribution=flows["distribution_usd"]).drop(columns=["recallable_distribution"], errors="ignore")
    ctx.notes.append(f"Pooled programme ({scope}): every fund's LP flows in USD (month-average FX) treated as one cash-flow stream, benchmark GLOBAL_EQUITY_TR. "
                     "Unfunded is not netted across funds: it is the sum of each fund's ILPA unfunded.")
    src = ctx.agg_source("silver", "fact_capital_account", ca[ca["period_end_date"] == as_of])
    run_engine(ctx, flows=flows, flow_source="fact_investor_cash_flow", id_col="investor_transaction_id", nav=nav,
               nav_label=f"sum of {int(pos['statement_this_quarter'].sum()) if len(pos) else 0} fund NAVs in USD", nav_source=src, as_of=as_of,
               commitment=commitment, commitment_label="sum of fund commitments in USD (see input_rows.fund_positions)", commitment_source=src, bench="GLOBAL_EQUITY_TR",
               basis_note=", USD")
    C, S, I = ctx.calc, ctx.steps, ctx.inputs
    C["unfunded"] = unfunded
    C["exposure"] = add(C.get("nav"), coalesce(unfunded, 0.0))
    S["unfunded"] = [step("Sum of each fund's ILPA unfunded commitment (carried forward; 0 once the fund is liquidated) at the as-of spot",
                          f"{listing(pos['unfunded_usd']) if len(pos) else '0'}", unfunded)]
    S["exposure"] = [step("Exposure = NAV + unfunded", f"{f(C.get('nav'))} + {f(coalesce(unfunded, 0.0))}", C["exposure"])]
    usrc = ctx.agg_source("gold", "lp_fund_performance_quarterly", lpf)
    I["unfunded"] = [ctx.inp("fund ILPA unfunded (local)", ssum(pos["unfunded_local_ilpa"]) if len(pos) else None, usrc, column="unfunded")]
    I["exposure"] = I.get("nav", []) + I["unfunded"]


# ===================================================================================== NAV bridge
def rc_nav_bridge(ctx):
    r = ctx.row
    fid, as_of = r["fund_id"], ts(r["as_of_date"])
    navs = ctx.rows("nav_reports", "silver", "fact_fund_nav", "fund_id = :f AND period_end_date <= CAST(:d AS DATE)", {"f": fid, "d": d10(as_of)},
                    order="period_end_date DESC", limit=2)
    cur = ctx.one(navs.head(1))
    prev = ctx.one(navs.iloc[1:2]) if len(navs) > 1 else {}
    nsrc = ctx.single_source("silver", "fact_fund_nav", navs.head(1))
    psrc = ctx.single_source("silver", "fact_fund_nav", navs.iloc[1:2]) if prev else ctx.derived("no prior NAV (first quarter): 0")
    cash = coalesce(nz(cur.get("cash_and_equivalents")), 0.0)
    iav = sub(nz(cur.get("gross_asset_value")), cash)
    C, S, I = ctx.calc, ctx.steps, ctx.inputs

    def lag(col, default=0.0):
        return coalesce(nz(prev.get(col)), default) if prev else default

    pcash = lag("cash_and_equivalents")
    prev_iav = sub(nz(prev.get("gross_asset_value")), coalesce(nz(prev.get("cash_and_equivalents")), 0.0)) if prev else None
    C.update(net_asset_value=fin(cur.get("net_asset_value")), gross_asset_value=fin(cur.get("gross_asset_value")), accrued_carried_interest=fin(cur.get("accrued_carried_interest")),
             cumulative_carried_interest_paid=fin(cur.get("cumulative_carried_interest_paid")), cash_and_equivalents=cash, investments_at_value=iav,
             begin_nav=lag("net_asset_value"), begin_investments_at_value=coalesce(prev_iav, 0.0), begin_cash=pcash,
             begin_accrued_carry=lag("accrued_carried_interest"), begin_carry_paid=lag("cumulative_carried_interest_paid"), prev_as_of=d10(prev.get("period_end_date")) if prev else None)
    qs = prev_quarter_end(as_of)
    cf = ctx.rows("fund_flows_in_quarter", "silver", "fact_fund_cash_flow", f"fund_id = :f AND quarter_end = CAST(:d AS DATE) AND {FUND_FLOW_FILTER}", {"f": fid, "d": d10(as_of)},
                  order="flow_date, transaction_id")
    pe = ctx.rows("deal_flows_in_quarter", "silver", "fact_investment_transaction", "fund_id = :f AND flow_date > CAST(:s AS DATE) AND flow_date <= CAST(:d AS DATE)",
                  {"f": fid, "s": d10(qs), "d": d10(as_of)}, order="flow_date, transaction_id")
    lt = ctx.rows("loan_flows_in_quarter", "silver", "fact_loan_transaction", "fund_id = :f AND flow_date > CAST(:s AS DATE) AND flow_date <= CAST(:d AS DATE)",
                  {"f": fid, "s": d10(qs), "d": d10(as_of)}, order="flow_date, transaction_id")
    tt = cf["transaction_type"] if len(cf) else pd.Series(dtype=object)
    C["contributions"] = float(cf["contribution"].fillna(0).sum()) if len(cf) else 0.0
    C["distributions"] = float(cf["distribution"].fillna(0).sum()) if len(cf) else 0.0
    C["management_fees"] = float(cf.loc[tt == "MANAGEMENT_FEE", "contribution"].fillna(0).sum()) if len(cf) else 0.0
    C["fund_expenses"] = float(cf.loc[tt == "FUND_EXPENSES", "contribution"].fillna(0).sum()) if len(cf) else 0.0
    gflows = pd.concat([pe, lt], ignore_index=True)
    C["gross_investments"] = float(gflows["contribution"].fillna(0).sum()) if len(gflows) else 0.0
    C["gross_proceeds"] = float(gflows["distribution"].fillna(0).sum()) if len(gflows) else 0.0
    C["carry_paid_in_quarter"] = sub(C["cumulative_carried_interest_paid"], C["begin_carry_paid"])
    C["gross_value_change"] = add(sub(iav, C["begin_investments_at_value"]), -C["gross_investments"], C["gross_proceeds"]) if iav is not None else None
    C["fees_and_expenses"] = -(C["management_fees"] + C["fund_expenses"])
    cic = add(sub(C["accrued_carried_interest"], C["begin_accrued_carry"]), C["carry_paid_in_quarter"])
    C["carried_interest_change"] = None if cic is None else -cic
    C["net_value_change"] = add(sub(C["net_asset_value"], C["begin_nav"]), -C["contributions"], C["distributions"]) if C["net_asset_value"] is not None else None
    C["other"] = None if None in (C["net_value_change"], C["gross_value_change"], C["carried_interest_change"]) else \
        C["net_value_change"] - C["gross_value_change"] - C["fees_and_expenses"] - C["carried_interest_change"]
    C["other_pct_of_begin_nav"] = div(C["other"], C["begin_nav"])
    C["end_nav"] = C["net_asset_value"]
    q_start = (as_of - pd.offsets.MonthEnd(3)).normalize()
    cd = float((as_of - q_start).days)
    if len(cf):
        fd = pd.to_datetime(cf["flow_date"])
        wts = (as_of - fd).dt.days / cd
        net_in = cf["contribution"].fillna(0).astype(float) - cf["distribution"].fillna(0).astype(float)
        weighted = float((net_in * wts).sum())
    else:
        wts, net_in, weighted = pd.Series(dtype=float), pd.Series(dtype=float), 0.0
    denom = add(C["begin_nav"], weighted)
    C["quarterly_net_return_modified_dietz"] = div(C["net_value_change"], denom) if denom is not None and denom > 0 else None
    p = f"{d10(prev.get('period_end_date'))}" if prev else "none"
    S.update({
        "begin_nav": [step(f"Begin NAV = prior quarter's NAV ({p}, {prev.get('report_status', 'n/a')})", f"begin_nav = {f(C['begin_nav'])}", C["begin_nav"])],
        "end_nav": [step(f"End NAV = this quarter's NAV ({cur.get('report_status')}, reported {d10(cur.get('reported_at'))})", f"end_nav = net_asset_value = {f(C['end_nav'])}", C["end_nav"])],
        "net_asset_value": [step("NAV reported for the quarter", f"net_asset_value = {f(C['net_asset_value'])} ({cur.get('report_status')})", C["net_asset_value"])],
        "investments_at_value": [step("Investments at value (excludes cash, which earns no investment return)",
                                      f"gross_asset_value - coalesce(cash_and_equivalents, 0) = {f(cur.get('gross_asset_value'))} - {f(cash)}", iav)],
        "begin_investments_at_value": [step("Prior quarter's investments at value", f"{f(prev.get('gross_asset_value'))} - {f(pcash)}" if prev else "0 (first quarter)", C["begin_investments_at_value"])],
        "contributions": [step(f"Capital called in the quarter ({len(cf)} flows)", f"sum(contribution) = {listing(cf['contribution'][cf['contribution'] != 0]) if len(cf) else '0'}", C["contributions"])],
        "distributions": [step("Capital distributed in the quarter", f"sum(distribution) = {listing(cf['distribution'][cf['distribution'] != 0]) if len(cf) else '0'}", C["distributions"])],
        "management_fees": [step("Management fees called in the quarter", f"sum(contribution where MANAGEMENT_FEE) = {f(C['management_fees'])}", C["management_fees"])],
        "fund_expenses": [step("Fund expenses called in the quarter", f"sum(contribution where FUND_EXPENSES) = {f(C['fund_expenses'])}", C["fund_expenses"])],
        "gross_investments": [step(f"Deal investments / loan fundings in the quarter ({len(gflows)} flows)", f"sum(contribution) = {f(C['gross_investments'])}", C["gross_investments"])],
        "gross_proceeds": [step("Deal proceeds / loan income and principal in the quarter", f"sum(distribution) = {f(C['gross_proceeds'])}", C["gross_proceeds"])],
        "carry_paid_in_quarter": [step("Carried interest paid in the quarter", f"cumulative_carried_interest_paid - begin_carry_paid = {f(C['cumulative_carried_interest_paid'])} - {f(C['begin_carry_paid'])}", C["carry_paid_in_quarter"])],
        "gross_value_change": [step("Gross investment value change", f"(investments_at_value - begin_investments_at_value) - gross_investments + gross_proceeds = ({f(iav)} - {f(C['begin_investments_at_value'])}) - {f(C['gross_investments'])} + {f(C['gross_proceeds'])}", C["gross_value_change"])],
        "fees_and_expenses": [step("Fees and expenses (negative = reduces NAV)", f"-(management_fees + fund_expenses) = -({f(C['management_fees'])} + {f(C['fund_expenses'])})", C["fees_and_expenses"])],
        "carried_interest_change": [step("Change in carry (accrued + paid)", f"-((accrued_carried_interest - begin_accrued_carry) + carry_paid_in_quarter) = -(({f(C['accrued_carried_interest'])} - {f(C['begin_accrued_carry'])}) + {f(C['carry_paid_in_quarter'])})", C["carried_interest_change"])],
        "net_value_change": [step("Net value change (NAV change not explained by flows)", f"end NAV - begin NAV - contributions + distributions = {f(C['net_asset_value'])} - {f(C['begin_nav'])} - {f(C['contributions'])} + {f(C['distributions'])}", C["net_value_change"])],
        "other": [step("Roll-forward: begin + contributions - distributions + gross value change + fees + carry change + other = end", f"other = {f(C['net_value_change'])} - {f(C['gross_value_change'])} - ({f(C['fees_and_expenses'])}) - ({f(C['carried_interest_change'])})", C["other"])],
        "other_pct_of_begin_nav": [step("Unexplained residual as % of begin NAV", f"{f(C['other'])} / {f(C['begin_nav'])}", C["other_pct_of_begin_nav"])],
        "quarterly_net_return_modified_dietz": [
            step(f"GIPS day weights W_i = days(flow -> {as_of.date()}) / {int(cd)} days in the quarter", "; ".join(f"{d10(d)}: {f(a)} x {f(w_)}" for d, a, w_ in zip(cf["flow_date"].head(6), net_in.head(6), wts.head(6))) or "no flows", weighted),
            step("Modified Dietz (GIPS, actual flow dates; NULL when average capital <= 0)", f"net_value_change / (begin_nav + sum(W_i x (contribution_i - distribution_i))) = {f(C['net_value_change'])} / ({f(C['begin_nav'])} + {f(weighted)})", C["quarterly_net_return_modified_dietz"])],
    })
    for k in ("gross_asset_value", "accrued_carried_interest", "cumulative_carried_interest_paid", "cash_and_equivalents"):
        S[k] = [step(f"{k} on the NAV report ({cur.get('report_status')})", f"{k} = {f(C[k])}", C[k])]
        I[k] = [ctx.inp(k, C[k], nsrc, column=k)]
    for k, col in (("begin_nav", "net_asset_value"), ("begin_cash", "cash_and_equivalents"), ("begin_accrued_carry", "accrued_carried_interest"), ("begin_carry_paid", "cumulative_carried_interest_paid")):
        S.setdefault(k, [step(f"Prior quarter's {col} ({p})", f"{k} = {f(C[k])}", C[k])])
        I[k] = [ctx.inp(f"{col} at {p}", C[k], psrc, column=col)]
    fsrc, gsrc = ctx.agg_source("silver", "fact_fund_cash_flow", cf), ctx.agg_source("silver", "fact_investment_transaction" if len(pe) else "fact_loan_transaction", gflows)
    for k in ("contributions", "distributions", "management_fees", "fund_expenses"):
        I[k] = [ctx.inp(f"{k} in quarter", C[k], fsrc, column="amount")]
    for k in ("gross_investments", "gross_proceeds"):
        I[k] = [ctx.inp(f"{k} in quarter", C[k], gsrc, column="amount")]
    roll = [ctx.inp("begin_nav", C["begin_nav"], psrc, column="net_asset_value"), ctx.inp("contributions", C["contributions"], fsrc, column="contribution"),
            ctx.inp("distributions", C["distributions"], fsrc, column="distribution"), ctx.inp("end NAV", C["net_asset_value"], nsrc, column="net_asset_value")]
    for k in ("net_value_change", "other", "other_pct_of_begin_nav", "quarterly_net_return_modified_dietz", "end_nav", "net_asset_value"):
        I[k] = roll
    for k in ("investments_at_value", "begin_investments_at_value", "gross_value_change"):
        I[k] = [ctx.inp("gross_asset_value", C["gross_asset_value"], nsrc, column="gross_asset_value"), ctx.inp("cash_and_equivalents", cash, nsrc, column="cash_and_equivalents"),
                ctx.inp("gross_investments", C["gross_investments"], gsrc, column="contribution"), ctx.inp("gross_proceeds", C["gross_proceeds"], gsrc, column="distribution")]
    for k in ("carry_paid_in_quarter", "carried_interest_change", "fees_and_expenses"):
        I[k] = [ctx.inp("accrued_carried_interest", C["accrued_carried_interest"], nsrc, column="accrued_carried_interest"),
                ctx.inp("cumulative_carried_interest_paid", C["cumulative_carried_interest_paid"], nsrc, column="cumulative_carried_interest_paid"),
                ctx.inp("management_fees", C["management_fees"], fsrc, column="contribution"), ctx.inp("fund_expenses", C["fund_expenses"], fsrc, column="contribution")]
    bridge = [{"component": k, "amount": C[k]} for k in ("begin_nav", "contributions", "distributions", "gross_value_change", "fees_and_expenses", "carried_interest_change", "other", "end_nav")]
    bridge[2]["amount"] = -C["distributions"]
    ctx.add_table("roll_forward", pd.DataFrame(bridge), "begin NAV + contributions - distributions + gross value change + fees & expenses + carry change + other = end NAV")


# ======================================================================================== peers
def rc_peer_ranking(ctx):
    r = ctx.row
    fid, as_of = r["fund_id"], ts(r["as_of_date"])
    net = ctx.one(ctx.rows("fund_performance", "gold", "fund_performance_quarterly",
                           "fund_id = :f AND as_of_date = CAST(:d AS DATE) AND currency_basis = 'LOCAL' AND benchmark_code = primary_benchmark", {"f": fid, "d": d10(as_of)}))
    gsrc = ctx.single_source("gold", "fund_performance_quarterly", ctx.rows_df("fund_performance"))
    peers = ctx.rows("peer_cohort", "silver", "market_peer_benchmark", "sub_strategy = :s AND vintage_year = :v AND as_of_date = CAST(:d AS DATE)",
                     {"s": r["sub_strategy"], "v": int(r["vintage_year"]), "d": d10(as_of)}, order="net_irr DESC")
    psrc = ctx.agg_source("silver", "market_peer_benchmark", peers)
    C, S, I = ctx.calc, ctx.steps, ctx.inputs
    C["peer_count"] = int(len(peers))
    S["peer_count"] = [step(f"Peer funds with sub-strategy {r['sub_strategy']}, vintage {r['vintage_year']} reported at {as_of.date()}", f"count = {len(peers)}", len(peers))]
    I["peer_count"] = [ctx.inp("peer cohort", len(peers), psrc, column="peer_fund_id")]
    for m, pc in (("irr", "net_irr"), ("tvpi", "tvpi"), ("dpi", "dpi")):
        x = nz(net.get(m))
        C[m] = fin(x)
        S[m] = [step(f"Fund {m} from fund_performance_quarterly (LOCAL, primary benchmark)", f"{m} = {f(x)}", C[m])]
        I[m] = [ctx.inp(f"fund {m}", x, gsrc, column=m)]
        vals = [float(v) for v in pd.to_numeric(peers[pc], errors="coerce")]
        r_ = M.peer_rank(None if x is None else float(x), vals)
        C[f"{m}_percentile"] = fin(r_["percentile"]) if r_["quartile"] is not None else None
        C[f"{m}_quartile"] = r_["quartile"]
        C[f"peer_{m}_median"] = fin(r_["median"])
        if m != "dpi":
            C[f"peer_{m}_upper_quartile"] = fin(r_["upper_quartile"])
            C[f"peer_{m}_lower_quartile"] = fin(r_["lower_quartile"])
        p_ok = np.asarray([v for v in vals if np.isfinite(v)])
        below = int((p_ok < x).sum()) if x is not None else 0
        ties = int((p_ok == x).sum()) if x is not None else 0
        S[f"{m}_percentile"] = [step("Mid-rank percentile: share of peers below the fund plus half the ties, x 100",
                                     f"100 x ({below} + 0.5 x {ties}) / {len(p_ok)}", C[f"{m}_percentile"])]
        bounds = [step(f"Peer {pc} boundaries by linear interpolation (Excel PERCENTILE.INC) over {len(p_ok)} peers",
                       f"upper quartile {f(r_['upper_quartile'])}, median {f(r_['median'])}, lower quartile {f(r_['lower_quartile'])}", fin(r_["median"]))]
        S[f"{m}_quartile"] = bounds + [step("Quartile (1 = top) by comparing the fund with the boundaries: 1 if >= upper quartile, 2 if >= median, 3 if >= lower quartile, else 4",
                                            f"{f(x)} vs ({f(r_['upper_quartile'])}, {f(r_['median'])}, {f(r_['lower_quartile'])}) -> {r_['quartile']}", r_["quartile"])]
        peer_inp = ctx.inp(f"peer {pc} values (n={len(p_ok)})", len(p_ok), psrc, column=pc)
        I[f"{m}_percentile"] = I[f"{m}_quartile"] = [I[m][0], peer_inp]
        for name, q in (("upper_quartile", 75), ("median", 50), ("lower_quartile", 25)):
            col = f"peer_{m}_{name}"
            if col in C:
                srt = np.sort(p_ok)
                pos = (len(srt) - 1) * q / 100
                lo_, hi_ = (int(math.floor(pos)), int(math.ceil(pos))) if len(srt) else (0, 0)
                S[col] = [step(f"{q}th percentile of {len(srt)} peer {pc} values, linear interpolation: position (n - 1) x {q / 100:.2f} = {f(pos)}",
                               f"{f(srt[lo_]) if len(srt) else 'n/a'} + ({f(pos)} - {lo_}) x ({f(srt[hi_]) if len(srt) else 'n/a'} - {f(srt[lo_]) if len(srt) else 'n/a'})", C[col])]
                I[col] = [peer_inp]
    for m in ("irr", "tvpi"):
        C[f"{m}_vs_median"] = sub(C[m], C[f"peer_{m}_median"])
        S[f"{m}_vs_median"] = [step(f"Fund {m} minus peer median", f"{f(C[m])} - {f(C[f'peer_{m}_median'])}", C[f"{m}_vs_median"])]
        I[f"{m}_vs_median"] = [I[m][0], I[f"peer_{m}_median"][0]]
    peers = peers.copy()
    peers["below_fund_irr"] = pd.to_numeric(peers["net_irr"], errors="coerce") < (nz(net.get("irr")) if net.get("irr") is not None else np.inf)
    ctx.add_rows("peer_cohort", peers, "silver", "market_peer_benchmark", note="Peer cohort (same sub-strategy and vintage, same as-of date), ranked by net IRR")


# ======================================================================================= J-curve
def rc_jcurve(ctx):
    r = ctx.row
    fid, qe = r["fund_id"], ts(r["quarter_end"])
    fund = _fund(ctx, fid)
    cf = ctx.rows("flows", "silver", "fact_fund_cash_flow", f"fund_id = :f AND quarter_end <= CAST(:d AS DATE) AND {FUND_FLOW_FILTER}", {"f": fid, "d": d10(qe)},
                  order="flow_date, transaction_id", keep=False)
    cf["quarter_end"] = pd.to_datetime(cf["quarter_end"])
    byq = cf.groupby("quarter_end").agg(contributions=("contribution", "sum"), distributions=("distribution", "sum")).sort_index()
    byq["cum_contributions"] = byq["contributions"].cumsum()
    byq["cum_distributions"] = byq["distributions"].cumsum()
    byq["cum_net_cash_flow"] = byq["cum_distributions"] - byq["cum_contributions"]
    ctx.add_table("quarterly_flows", byq.reset_index(), f"Fund cash flows summed by quarter and accumulated up to {qe.date()}")
    ctx.add_rows("flows", cf[cf["quarter_end"] == qe], "silver", "fact_fund_cash_flow", note=f"Flows in the quarter ending {qe.date()}", lineage_df=cf)
    q = byq.loc[qe] if qe in byq.index else None
    size = nz(fund.get("fund_size"))
    C, S, I = ctx.calc, ctx.steps, ctx.inputs
    src = ctx.agg_source("silver", "fact_fund_cash_flow", cf)
    fsrc = ctx.single_source("silver", "dim_fund", ctx.rows_df("fund"))
    if q is not None:
        for k in ("contributions", "distributions", "cum_contributions", "cum_distributions", "cum_net_cash_flow"):
            C[k] = float(q[k])
        C["cum_contributions_pct"] = div(C["cum_contributions"], size)
        C["cum_distributions_pct"] = div(C["cum_distributions"], size)
        C["cum_net_cash_flow_pct"] = div(C["cum_net_cash_flow"], size)
        S["contributions"] = [step(f"Contributions in quarter {qe.date()}", "sum(contribution)", C["contributions"])]
        S["distributions"] = [step(f"Distributions in quarter {qe.date()}", "sum(distribution)", C["distributions"])]
        S["cum_contributions"] = [step(f"Running sum of quarterly contributions over {int((byq.index <= qe).sum())} quarters", f"{listing(byq['contributions'])}", C["cum_contributions"])]
        S["cum_distributions"] = [step("Running sum of quarterly distributions", f"{listing(byq['distributions'])}", C["cum_distributions"])]
        S["cum_net_cash_flow"] = [step("Cumulative distributions - cumulative contributions", f"{f(C['cum_distributions'])} - {f(C['cum_contributions'])}", C["cum_net_cash_flow"])]
        for k in ("cum_contributions", "cum_distributions", "cum_net_cash_flow"):
            S[f"{k}_pct"] = S[k] + [step("As a share of fund size", f"{f(C[k])} / {f(size)}", C[f"{k}_pct"])]
            I[f"{k}_pct"] = [ctx.inp(k, C[k], src, column="amount"), ctx.inp("fund_size", size, fsrc, column="fund_size")]
            I[k] = [ctx.inp(k, C[k], src, column="amount")]
        I["contributions"] = I["distributions"] = [ctx.inp("flows in quarter", C["contributions"], src, column="amount")]
    age = M.months_between(qe, fund.get("first_close_date"))
    C["fund_age_quarters"] = int(math.floor(age / 3)) + 1 if age is not None else None
    S["fund_age_quarters"] = [step("Fund age in quarters", f"floor(months_between({qe.date()}, {d10(fund.get('first_close_date'))}) / 3) + 1 = floor({f(age)} / 3) + 1", C["fund_age_quarters"])]
    I["fund_age_quarters"] = [ctx.inp("first_close_date", d10(fund.get("first_close_date")), fsrc, column="first_close_date")]


# ===================================================================================== firm AUM
def rc_firm_aum(ctx):
    r = ctx.row
    as_of = ts(r["as_of_date"])
    rows = ctx.rows("funds", "gold", "fund_performance_quarterly",
                    "as_of_date = CAST(:d AS DATE) AND strategy = :s AND sub_strategy = :ss AND currency_basis = 'USD' AND benchmark_code = 'GLOBAL_EQUITY_TR'",
                    {"d": d10(as_of), "s": r["strategy"], "ss": r["sub_strategy"]}, order="fund_id",
                    cols="fund_id, fund_name, as_of_date, nav, unfunded, exposure, commitment, paid_in, distributed")
    src = ctx.agg_source("gold", "fund_performance_quarterly", rows)
    C, S, I = ctx.calc, ctx.steps, ctx.inputs
    C["fund_count"] = int(rows["fund_id"].nunique())
    S["fund_count"] = [step("Distinct funds in the strategy at the as-of date", f"count(distinct fund_id) = {C['fund_count']}", C["fund_count"])]
    I["fund_count"] = [ctx.inp("funds", C["fund_count"], src, column="fund_id")]
    for col, srcc in (("nav_usd", "nav"), ("dry_powder_usd", "unfunded"), ("aum_usd", "exposure"), ("commitments_usd", "commitment"), ("paid_in_usd", "paid_in"),
                      ("distributed_usd", "distributed")):
        C[col] = ssum(rows[srcc])
        S[col] = [step(f"Sum of fund {srcc} (USD basis) over {len(rows)} funds", f"{col} = {listing(rows[srcc])}", C[col])]
        I[col] = [ctx.inp(f"fund {srcc} (USD)", C[col], src, column=srcc)]


# ============================================================================= NAV restatements
def rc_restatement(ctx):
    r = ctx.row
    h = ctx.rows("nav_report_history", "silver", "fund_nav_report_history", "fund_id = :f AND period_end_date = CAST(:d AS DATE)",
                 {"f": r["fund_id"], "d": d10(r["period_end_date"])}, order="reported_at")
    src = ctx.agg_source("silver", "fund_nav_report_history", h)
    C, S, I = ctx.calc, ctx.steps, ctx.inputs

    def mx(status):
        v = pd.to_numeric(h.loc[h["report_status"] == status, "net_asset_value"], errors="coerce").dropna()
        return float(v.max()) if len(v) else None

    C["estimate_nav"], C["final_nav"], C["restated_nav"] = mx("ESTIMATE"), mx("FINAL"), mx("RESTATED")
    fr = pd.to_datetime(h.loc[h["report_status"] == "FINAL", "reported_at"]).dropna()
    final_at = fr.min() if len(fr) else None
    C["report_versions"] = int(len(h))
    C["authoritative_nav"] = coalesce(C["restated_nav"], C["final_nav"], C["estimate_nav"])
    C["estimate_vs_final_pct"] = None if div(C["estimate_nav"], C["final_nav"]) is None else div(C["estimate_nav"], C["final_nav"]) - 1
    C["restatement_pct"] = None if div(C["restated_nav"], C["final_nav"]) is None else div(C["restated_nav"], C["final_nav"]) - 1
    C["was_restated"] = C["restated_nav"] is not None
    C["days_to_final"] = int((final_at.normalize() - ts(r["period_end_date"])).days) if final_at is not None else None
    for k, status in (("estimate_nav", "ESTIMATE"), ("final_nav", "FINAL"), ("restated_nav", "RESTATED")):
        S[k] = [step(f"NAV of the {status} report version", f"max(net_asset_value where report_status = {status}) = {f(C[k])}", C[k])]
    S["report_versions"] = [step("Report versions received", f"count = {len(h)} ({', '.join(h['report_status'].astype(str))})", len(h))]
    S["authoritative_nav"] = [step("Latest-wins NAV", f"coalesce(restated {f(C['restated_nav'])}, final {f(C['final_nav'])}, estimate {f(C['estimate_nav'])})", C["authoritative_nav"])]
    S["estimate_vs_final_pct"] = [step("Estimate vs final", f"{f(C['estimate_nav'])} / {f(C['final_nav'])} - 1", C["estimate_vs_final_pct"])]
    S["restatement_pct"] = [step("Restatement vs final", f"{f(C['restated_nav'])} / {f(C['final_nav'])} - 1", C["restatement_pct"])]
    S["was_restated"] = [step("A RESTATED version exists", f"restated_nav is not null: {C['was_restated']}", C["was_restated"])]
    S["days_to_final"] = [step("Days from period end to the first FINAL report", f"datediff({d10(final_at)}, {d10(r['period_end_date'])})", C["days_to_final"])]
    for k in C:
        I[k] = [ctx.inp("NAV report versions", len(h), src, column="net_asset_value")]


# ======================================================================== portfolio company KPIs
def rc_company_kpis(ctx):
    r = ctx.row
    cid, pe = r["company_id"], ts(r["period_end_date"])
    fins = ctx.rows("financials", "silver", "fact_company_financials", "company_id = :c", {"c": cid}, order="period_end_date", keep=False)
    fins["period_end_date"] = pd.to_datetime(fins["period_end_date"])
    fins = fins.reset_index(drop=True)
    i = fins.index[fins["period_end_date"] == pe]
    if not len(i):
        return
    i = int(i[0])
    cur = fins.iloc[i]
    prior = fins.iloc[i - 4] if i >= 4 else None
    ctx.add_rows("financials", fins.iloc[max(i - 4, 0): i + 2], "silver", "fact_company_financials",
                 note="This quarter's LTM financials, the row 4 quarters earlier (year-ago comparison) and the neighbours used by the units check", lineage_df=fins.iloc[[i]])
    src = ctx.single_source("silver", "fact_company_financials", fins.iloc[[i]])
    psrc = ctx.single_source("silver", "fact_company_financials", fins.iloc[[i - 4]]) if prior is not None else ctx.derived("no row 4 quarters earlier")
    C, S, I = ctx.calc, ctx.steps, ctx.inputs
    # silver: units-error correction
    rep = nz(cur["revenue_ltm_reported"])
    neighbour = nz(fins.iloc[i - 1]["revenue_ltm_reported"]) if i > 0 else None
    if neighbour is None and i + 1 < len(fins):
        neighbour = nz(fins.iloc[i + 1]["revenue_ltm_reported"])
    units = neighbour is not None and div(rep, neighbour) is not None and div(rep, neighbour) >= 100
    C["dq_units_error_corrected"] = bool(units)
    C["revenue_ltm_reported"] = rep
    C["revenue_ltm"] = rep / 1000 if units else rep
    S["dq_units_error_corrected"] = [step("Units check: reported LTM revenue >= 100x the neighbouring quarter means thousands were reported as units",
                                          f"{f(rep)} / {f(neighbour)} = {f(div(rep, neighbour))} >= 100 ?", C["dq_units_error_corrected"])]
    S["revenue_ltm"] = [step("LTM revenue after the units correction", f"{f(rep)}" + (" / 1000" if units else " (no correction)"), C["revenue_ltm"])]
    S["revenue_ltm_reported"] = [step("LTM revenue as reported", f"{f(rep)}", rep)]
    for k in ("ebitda_ltm", "net_debt", "cash_balance", "capex_ltm", "employees"):
        C[k] = nz(cur[k])
        S[k] = [step(f"{k} reported for {pe.date()}", f"{k} = {f(C[k])}", C[k])]
        I[k] = [ctx.inp(k, C[k], src, column=k)]
    for k in ("dq_units_error_corrected", "revenue_ltm", "revenue_ltm_reported"):
        I[k] = [ctx.inp("revenue_ltm_reported", rep, src, column="revenue_ltm_reported"), ctx.inp("neighbouring quarter revenue_ltm_reported", neighbour, src, column="revenue_ltm_reported")]
    fx, fxsrc = _fx_spot(ctx, cur.get("currency"), pe)
    C["fx_spot_to_usd"] = fx
    S["fx_spot_to_usd"] = [step(f"Month-end spot {cur.get('currency')}/USD at {pe.date()}", f"{f(fx)}", fx)]
    I["fx_spot_to_usd"] = [ctx.inp("spot_rate", fx, fxsrc, column="spot_rate")]
    for k, base in (("revenue_ltm_usd", "revenue_ltm"), ("ebitda_ltm_usd", "ebitda_ltm"), ("net_debt_usd", "net_debt")):
        C[k] = mul(C[base], fx)
        S[k] = [step(f"{base} in USD at month-end spot", f"{f(C[base])} x {f(fx)}", C[k])]
        I[k] = [ctx.inp(base, C[base], src, column=base), ctx.inp("spot_rate", fx, fxsrc, column="spot_rate")]
    # gold KPIs (prior-year row = 4 rows earlier, silver values after the units correction)
    rev, eb = C["revenue_ltm"], C["ebitda_ltm"]
    rev_py = nz(prior["revenue_ltm"]) if prior is not None else None
    eb_py = nz(prior["ebitda_ltm"]) if prior is not None else None
    C["revenue_ltm_prior_year"], C["ebitda_ltm_prior_year"] = rev_py, eb_py
    S["revenue_ltm_prior_year"] = [step("LTM revenue 4 quarterly reports earlier", f"{f(rev_py)} ({d10(prior['period_end_date']) if prior is not None else 'n/a'})", rev_py)]
    S["ebitda_ltm_prior_year"] = [step("LTM EBITDA 4 quarterly reports earlier", f"{f(eb_py)}", eb_py)]
    I["revenue_ltm_prior_year"] = [ctx.inp("revenue_ltm (year earlier)", rev_py, psrc, column="revenue_ltm")]
    I["ebitda_ltm_prior_year"] = [ctx.inp("ebitda_ltm (year earlier)", eb_py, psrc, column="ebitda_ltm")]
    C["revenue_growth_yoy"] = None if div(rev, rev_py) is None else div(rev, rev_py) - 1
    C["ebitda_growth_yoy"] = (eb / eb_py - 1) if eb_py is not None and eb_py > 0 and eb is not None else None
    C["ebitda_margin"] = div(eb, rev)
    pm_ = div(eb_py, rev_py)
    C["ebitda_margin_change_yoy_bps"] = None if C["ebitda_margin"] is None or pm_ is None else (C["ebitda_margin"] - pm_) * 1e4
    C["net_leverage"] = div(C["net_debt"], eb) if eb is not None and eb > 0 else None
    C["capex_intensity"] = div(C["capex_ltm"], rev)
    C["rule_of_40"] = None if C["revenue_growth_yoy"] is None or C["ebitda_margin"] is None else (C["revenue_growth_yoy"] + C["ebitda_margin"]) * 100
    C["revenue_per_employee"] = div(rev, C["employees"])
    S["revenue_growth_yoy"] = [step("Year-on-year LTM revenue growth", f"{f(rev)} / {f(rev_py)} - 1", C["revenue_growth_yoy"])]
    S["ebitda_growth_yoy"] = [step("Year-on-year LTM EBITDA growth (only when prior EBITDA > 0)", f"{f(eb)} / {f(eb_py)} - 1", C["ebitda_growth_yoy"])]
    S["ebitda_margin"] = [step("EBITDA margin", f"{f(eb)} / {f(rev)}", C["ebitda_margin"])]
    S["ebitda_margin_change_yoy_bps"] = [step("Margin change vs a year earlier, in bps", f"({f(C['ebitda_margin'])} - {f(eb_py)} / {f(rev_py)}) x 10000", C["ebitda_margin_change_yoy_bps"])]
    S["net_leverage"] = [step("Net leverage (only when EBITDA > 0)", f"net_debt / ebitda_ltm = {f(C['net_debt'])} / {f(eb)}", C["net_leverage"])]
    S["capex_intensity"] = [step("Capex intensity", f"{f(C['capex_ltm'])} / {f(rev)}", C["capex_intensity"])]
    S["rule_of_40"] = [step("Rule of 40", f"({f(C['revenue_growth_yoy'])} + {f(C['ebitda_margin'])}) x 100", C["rule_of_40"])]
    S["revenue_per_employee"] = [step("Revenue per employee", f"{f(rev)} / {f(C['employees'])}", C["revenue_per_employee"])]
    for k, ins in (("revenue_growth_yoy", ("revenue_ltm", "revenue_ltm_prior_year")), ("ebitda_growth_yoy", ("ebitda_ltm", "ebitda_ltm_prior_year")),
                   ("ebitda_margin", ("ebitda_ltm", "revenue_ltm")), ("ebitda_margin_change_yoy_bps", ("ebitda_ltm", "revenue_ltm", "ebitda_ltm_prior_year", "revenue_ltm_prior_year")),
                   ("net_leverage", ("net_debt", "ebitda_ltm")), ("capex_intensity", ("capex_ltm", "revenue_ltm")), ("rule_of_40", ("revenue_ltm", "revenue_ltm_prior_year", "ebitda_ltm")),
                   ("revenue_per_employee", ("revenue_ltm", "employees"))):
        I[k] = [ctx.inp(x, C[x], psrc if x.endswith("prior_year") else src, column=x.replace("_prior_year", "")) for x in ins]
    # deal & valuation context
    inv_id = nz(r.get("investment_id"))
    if inv_id is not None:
        inv_df = ctx.rows("investment", "silver", "fact_investment", "investment_id = :i", {"i": inv_id})
        inv = ctx.one(inv_df)
        isrc = ctx.single_source("silver", "fact_investment", inv_df)
        for k in ("entry_revenue_ltm", "entry_ebitda_ltm", "entry_multiple"):
            C[k] = nz(inv.get(k))
            S[k] = [step(f"{k} from the deal entry terms", f"{f(C[k])}", C[k])]
            I[k] = [ctx.inp(k, C[k], isrc, column=k)]
        yrs_m = M.months_between(pe, inv.get("investment_date"))
        yrs = None if yrs_m is None else yrs_m / 12
        ok = yrs is not None and yrs >= 1
        C["revenue_cagr_since_entry"] = (div(rev, C["entry_revenue_ltm"]) ** (1 / yrs) - 1) if ok and div(rev, C["entry_revenue_ltm"]) is not None else None
        C["ebitda_cagr_since_entry"] = (math.pow(eb / C["entry_ebitda_ltm"], 1 / yrs) - 1) if ok and (C["entry_ebitda_ltm"] or 0) > 0 and (eb or 0) > 0 else None
        S["revenue_cagr_since_entry"] = [step(f"Years since investment = months_between({pe.date()}, {d10(inv.get('investment_date'))}) / 12 (CAGR only when >= 1)", f"{f(yrs_m)} / 12", yrs),
                                         step("Revenue CAGR since entry", f"({f(rev)} / {f(C['entry_revenue_ltm'])})^(1 / {f(yrs)}) - 1", C["revenue_cagr_since_entry"])]
        S["ebitda_cagr_since_entry"] = [S["revenue_cagr_since_entry"][0], step("EBITDA CAGR since entry (both EBITDAs > 0)", f"({f(eb)} / {f(C['entry_ebitda_ltm'])})^(1 / {f(yrs)}) - 1", C["ebitda_cagr_since_entry"])]
        I["revenue_cagr_since_entry"] = [ctx.inp("revenue_ltm", rev, src, column="revenue_ltm"), ctx.inp("entry_revenue_ltm", C["entry_revenue_ltm"], isrc, column="entry_revenue_ltm"),
                                         ctx.inp("investment_date", d10(inv.get("investment_date")), isrc, column="investment_date")]
        I["ebitda_cagr_since_entry"] = [ctx.inp("ebitda_ltm", eb, src, column="ebitda_ltm"), ctx.inp("entry_ebitda_ltm", C["entry_ebitda_ltm"], isrc, column="entry_ebitda_ltm"),
                                        I["revenue_cagr_since_entry"][2]]
    val_df = ctx.rows("valuation", "silver", "fact_valuation", "investment_id = :i AND valuation_date = CAST(:d AS DATE)", {"i": inv_id, "d": d10(pe)}) \
        if inv_id is not None else pd.DataFrame()
    val = ctx.one(val_df.head(1))
    vsrc = ctx.single_source("silver", "fact_valuation", val_df.head(1)) if len(val_df) else ctx.derived(f"no valuation at {pe.date()}")
    for k in ("enterprise_value", "valuation_multiple", "fair_value"):
        C[k] = nz(val.get(k)) if val else None
        S[k] = [step(f"{k} of the valuation at {pe.date()}", f"{f(C[k])}", C[k])]
        I[k] = [ctx.inp(k, C[k], vsrc, column=k)]
    C["is_held"] = C["fair_value"] is not None
    S["is_held"] = [step("Held at the period end = a valuation exists", f"fair_value is not null: {C['is_held']}", C["is_held"])]
    I["is_held"] = I["fair_value"]
    ev = C["enterprise_value"]
    C["ev_to_ebitda"] = div(ev, eb) if eb is not None and eb > 0 else None
    C["ev_to_revenue"] = div(ev, rev)
    S["ev_to_ebitda"] = [step("EV / EBITDA (only when EBITDA > 0)", f"{f(ev)} / {f(eb)}", C["ev_to_ebitda"])]
    S["ev_to_revenue"] = [step("EV / revenue", f"{f(ev)} / {f(rev)}", C["ev_to_revenue"])]
    I["ev_to_ebitda"] = [I["enterprise_value"][0], ctx.inp("ebitda_ltm", eb, src, column="ebitda_ltm")]
    I["ev_to_revenue"] = [I["enterprise_value"][0], ctx.inp("revenue_ltm", rev, src, column="revenue_ltm")]
    if "entry_multiple" in C:
        C["multiple_change_since_entry"] = sub(C["valuation_multiple"], C["entry_multiple"])
        S["multiple_change_since_entry"] = [step("Valuation multiple change since entry", f"{f(C['valuation_multiple'])} - {f(C['entry_multiple'])}", C["multiple_change_since_entry"])]
        I["multiple_change_since_entry"] = [I["valuation_multiple"][0], I["entry_multiple"][0]]


# ======================================================================== portfolio risk (deals)
def rc_portfolio_risk(ctx):
    r = ctx.row
    d = ctx.rows("deals", "gold", "investment_performance_current", "fund_id = :f", {"f": r["fund_id"]}, order="unrealized_value DESC, investment_id",
                 cols="investment_id, company_name, realization_status, invested_capital, realized_proceeds, unrealized_value, total_value, is_loss, gross_moic, "
                      "holding_period_years, vc_revenue_growth, vc_margin_expansion, vc_multiple_expansion, vc_deleveraging, vc_other")
    src = ctx.agg_source("gold", "investment_performance_current", d)
    C, S, I = ctx.calc, ctx.steps, ctx.inputs
    n = len(d)
    inv = pd.to_numeric(d["invested_capital"], errors="coerce")
    tv = pd.to_numeric(d["total_value"], errors="coerce")
    loss = d["is_loss"].map(lambda v: None if nz(v) is None else bool(v))
    moic = pd.to_numeric(d["gross_moic"], errors="coerce")
    uv = pd.to_numeric(d["unrealized_value"], errors="coerce")
    tot_inv = ssum(inv)
    C["deal_count"] = n
    C["realized_deal_count"] = int(d["realization_status"].isin(["REALIZED", "WRITTEN_OFF"]).sum())
    C["total_invested"] = tot_inv
    C["total_value"] = ssum(tv)
    lossmask = loss.map(lambda v: v is True)
    C["loss_ratio"] = div(float((inv - tv)[lossmask].fillna(0).sum()) if lossmask.any() else 0.0, tot_inv)
    C["impaired_capital_share"] = div(float(inv[lossmask].fillna(0).sum()) if lossmask.any() else 0.0, tot_inv)
    known = loss.dropna()
    C["batting_average"] = float((~known.astype(bool)).mean()) if len(known) else None
    C["home_run_rate"] = float((moic >= 3).astype(float).mean()) if n else None
    C["write_off_count"] = int((d["realization_status"] == "WRITTEN_OFF").sum())
    C["median_deal_moic"] = M.percentile_approx(moic, 0.5)
    C["deal_moic_stddev"] = float(moic.dropna().std(ddof=1)) if moic.notna().sum() >= 2 else None
    C["p90_deal_moic"] = M.percentile_approx(moic, 0.9)
    C["avg_holding_period_years"] = float(pd.to_numeric(d["holding_period_years"], errors="coerce").mean()) if n else None
    nav_tot = ssum(uv)
    ranked = uv.sort_values(ascending=False, na_position="last")
    C["top5_nav_concentration"] = div(float(ranked.head(5).fillna(0).sum()), nav_tot)
    C["nav_hhi"] = ssum((uv / nav_tot) ** 2) if nav_tot else None
    for k in ("vc_revenue_growth", "vc_margin_expansion", "vc_multiple_expansion", "vc_deleveraging", "vc_other"):
        C[k] = ssum(d[k])
        S[k] = [step(f"Sum of deal-level {k} over the fund's deals", f"{listing(pd.to_numeric(d[k], errors='coerce').dropna())}", C[k])]
    S.update({
        "deal_count": [step("Deals in the fund", f"count = {n}", n)],
        "realized_deal_count": [step("Deals REALIZED or WRITTEN_OFF", f"count = {C['realized_deal_count']}", C["realized_deal_count"])],
        "total_invested": [step("Sum of invested capital", f"{listing(inv)}", tot_inv)],
        "total_value": [step("Sum of deal total value (proceeds + unrealised)", f"{listing(tv)}", C["total_value"])],
        "loss_ratio": [step("Capital-weighted loss ratio", f"sum(invested - total value over {int(lossmask.sum())} loss deals) / total invested = "
                            f"{f(float((inv - tv)[lossmask].sum()))} / {f(tot_inv)}", C["loss_ratio"])],
        "impaired_capital_share": [step("Share of capital in loss deals", f"{f(float(inv[lossmask].sum()))} / {f(tot_inv)}", C["impaired_capital_share"])],
        "batting_average": [step("Share of deals (known outcome) with total value >= cost", f"{int((~known.astype(bool)).sum())} / {len(known)}", C["batting_average"])],
        "home_run_rate": [step("Share of deals with gross MOIC >= 3.0x", f"{int((moic >= 3).sum())} / {n}", C["home_run_rate"])],
        "write_off_count": [step("Deals WRITTEN_OFF", f"count = {C['write_off_count']}", C["write_off_count"])],
        "median_deal_moic": [step("Median deal MOIC (percentile_approx 0.5)", f"sorted {int(moic.notna().sum())} MOICs -> {f(C['median_deal_moic'])}", C["median_deal_moic"])],
        "p90_deal_moic": [step("90th percentile deal MOIC (percentile_approx 0.9)", f"sorted {int(moic.notna().sum())} MOICs -> {f(C['p90_deal_moic'])}", C["p90_deal_moic"])],
        "deal_moic_stddev": [step("Sample standard deviation of deal MOIC", f"stddev({int(moic.notna().sum())} values)", C["deal_moic_stddev"])],
        "avg_holding_period_years": [step("Average holding period", f"mean of {n} holding periods", C["avg_holding_period_years"])],
        "top5_nav_concentration": [step("Share of unrealised value in the 5 largest positions", f"({listing(ranked.head(5))}) / {f(nav_tot)}", C["top5_nav_concentration"])],
        "nav_hhi": [step("Herfindahl index of unrealised value", f"sum((unrealized_value_i / {f(nav_tot)})^2) over {int(uv.notna().sum())} deals", C["nav_hhi"])],
    })
    d = d.copy()
    d["nav_weight"] = uv / nav_tot if nav_tot else None
    ctx.add_rows("deals", d, "gold", "investment_performance_current", note="The fund's deals (latest snapshot) with their weight in unrealised value")
    for k in C:
        I[k] = [ctx.inp(f"{n} deals of the fund", n, src, column=k if k in d.columns else "invested_capital")]


# ============================================================================== exposure (fund)
def _fund_exposure_items(ctx, fund_ids: list[str], as_of, name="holdings"):
    """PE deal fair values and open-loan fair values (USD) at the as-of date with their dimensions."""
    from pmapp.backends import in_clause

    clause, params = in_clause("f", fund_ids)
    params["d"] = d10(as_of)
    pe = ctx.b.query(f"""SELECT v.fund_id, v.investment_id AS holding_id, v.fair_value_usd, c.sector, c.region, c.country_code, v.valuation_method AS instrument_or_method,
                               v._source_feed, v._source_file, v._mapping_version
                        FROM {{silver}}.fact_valuation v JOIN {{silver}}.dim_company c ON c.company_id = v.company_id
                        WHERE v.fund_id IN {clause} AND v.valuation_date = CAST(:d AS DATE)""", params)
    cr = ctx.b.query(f"""SELECT p.fund_id, p.loan_id AS holding_id, p.fair_value_usd, b.sector, b.region, b.country_code, lf.seniority AS instrument_or_method,
                               p._source_feed, p._source_file, p._mapping_version
                        FROM {{silver}}.fact_loan_position p JOIN {{silver}}.dim_loan_facility lf ON lf.loan_id = p.loan_id
                        JOIN {{silver}}.dim_borrower b ON b.borrower_id = lf.borrower_id
                        WHERE p.is_open AND p.fund_id IN {clause} AND p.as_of_date = CAST(:d AS DATE)""", params)
    out = pd.concat([pe.assign(_table="fact_valuation"), cr.assign(_table="fact_loan_position")], ignore_index=True)
    ctx.track_lineage("silver", "fact_valuation", pe)
    ctx.track_lineage("silver", "fact_loan_position", cr)
    return out


DIM_COL = {"SECTOR": "sector", "REGION": "region", "COUNTRY": "country_code", "INSTRUMENT_OR_METHOD": "instrument_or_method"}


def _same(a, b) -> bool:
    return (nz(a) is None and nz(b) is None) or (nz(a) is not None and nz(b) is not None and str(a) == str(b))


def rc_fund_exposure(ctx):
    r = ctx.row
    as_of = ts(r["as_of_date"])
    items = _fund_exposure_items(ctx, [r["fund_id"]], as_of)
    col = DIM_COL[r["dimension"]]
    hit = items[items[col].map(lambda v: _same(v, r["dimension_value"]))]
    total = ssum(items["fair_value_usd"])
    C, S, I = ctx.calc, ctx.steps, ctx.inputs
    C["fair_value_usd"] = ssum(hit["fair_value_usd"])
    C["weight"] = div(C["fair_value_usd"], total)
    ctx.add_rows("holdings", hit, "silver", hit["_table"].iloc[0] if len(hit) else "fact_valuation",
                 note=f"Holdings of the fund at {as_of.date()} with {r['dimension']} = {r['dimension_value']} (USD fair value)")
    src = ctx.agg_source("silver", hit["_table"].iloc[0] if len(hit) else "fact_valuation", hit)
    S["fair_value_usd"] = [step(f"Sum of USD fair value of the {len(hit)} holdings with {r['dimension']} = {r['dimension_value']}", f"{listing(hit['fair_value_usd'])}", C["fair_value_usd"])]
    S["weight"] = S["fair_value_usd"] + [step(f"Share of the fund's total USD fair value across all {r['dimension']} values", f"{f(C['fair_value_usd'])} / {f(total)}", C["weight"])]
    I["fair_value_usd"] = [ctx.inp("holding fair values (USD)", C["fair_value_usd"], src, column="fair_value_usd")]
    I["weight"] = I["fair_value_usd"] + [ctx.inp("fund total fair value (USD)", total, ctx.agg_source("silver", "fact_valuation", items), column="fair_value_usd")]


def _fixed_rate_benchmark(ctx, currency, as_of, years):
    """Same-tenor reference rate for a fixed-rate loan (gold private_credit._fixed_rate_benchmark): the currency's reference
    rates of the as-of month, quotes at one tenor averaged, linear in tenor at the remaining maturity, flat outside."""
    if currency is None or years is None:
        return None, "no benchmark"
    q = ctx.rows("reference_curve", "silver", "market_reference_rate_monthly", "currency = :c AND month_end = CAST(:d AS DATE)", {"c": currency, "d": d10(as_of)}, keep=False)
    pts: dict[float, list[float]] = {}
    for x in q.itertuples():
        t = str(x.tenor or "").strip().upper()
        if len(t) > 1 and t[-1] in "MY" and t[:-1].replace(".", "", 1).isdigit():
            pts.setdefault(float(t[:-1]) / (12.0 if t[-1] == "M" else 1.0), []).append(float(x.rate))
    if not pts:
        return None, f"no {currency} reference rates for {as_of.date()}"
    curve = sorted((k, sum(v) / len(v)) for k, v in pts.items())
    lo = [c for c in curve if c[0] <= years]
    hi = [c for c in curve if c[0] >= years]
    if not lo:
        v = hi[0][1]
    elif not hi or hi[0][0] == lo[-1][0]:
        v = lo[-1][1]
    else:
        (t0, r0), (t1, r1) = lo[-1], hi[0]
        v = r0 + (r1 - r0) * (years - t0) / (t1 - t0)
    return v, f"{currency} reference rate at {f(years)}y {f(v)} (curve {', '.join(f'{t:g}y {f(x)}' for t, x in curve)})"


def rc_lp_look_through(ctx):
    r = ctx.row
    inv_id, as_of = r["investor_id"], ts(r["as_of_date"])
    # economic share = LP capital-account NAV / fund NAV at the as-of (gold investors.lp_look_through_exposure, KG HAS_STAKE_IN)
    lp = ctx.rows("lp_positions", "gold", "lp_fund_performance_quarterly", "investor_id = :i AND as_of_date = CAST(:d AS DATE)", {"i": inv_id, "d": d10(as_of)},
                  order="fund_id", cols="investor_id, fund_id, fund_name, as_of_date, nav")
    fn = ctx.rows("fund_nav", "gold", "fund_performance_quarterly", "as_of_date = CAST(:d AS DATE) AND currency_basis = 'LOCAL' AND benchmark_code = primary_benchmark",
                  {"d": d10(as_of)}, keep=False, cols="fund_id, nav")
    cm = lp.rename(columns={"nav": "lp_nav"}).merge(fn.rename(columns={"nav": "fund_nav"}), on="fund_id", how="inner")
    cm = cm[pd.to_numeric(cm["fund_nav"], errors="coerce") > 0]
    cm["ownership_share"] = cm["lp_nav"] / cm["fund_nav"]
    ex = ctx.rows("fund_exposure", "gold", "fund_exposure_quarterly", "as_of_date = CAST(:d AS DATE) AND dimension = :dim", {"d": d10(as_of), "dim": r["dimension"]}, keep=False)
    j = ex.drop(columns=["fund_name"], errors="ignore").merge(cm[["fund_id", "fund_name", "lp_nav", "fund_nav", "ownership_share"]], on="fund_id", how="inner")
    j["look_through_usd"] = j["fair_value_usd"] * j["ownership_share"]
    hit = j[j["dimension_value"].map(lambda v: _same(v, r["dimension_value"]))]
    C, S, I = ctx.calc, ctx.steps, ctx.inputs
    C["look_through_value_usd"] = ssum(hit["look_through_usd"])
    per_value = j.groupby(j["dimension_value"].astype(str), dropna=False)["look_through_usd"].sum()
    total = float(per_value.sum())
    C["weight"] = div(C["look_through_value_usd"], total)
    show = hit[["fund_id", "fund_name", "fair_value_usd", "lp_nav", "fund_nav", "ownership_share", "look_through_usd"]]
    ctx.add_table("look_through", show, f"LP share x fund exposure to {r['dimension']} = {r['dimension_value']} at {as_of.date()}, per fund")
    csrc = ctx.agg_source("gold", "lp_fund_performance_quarterly", cm)
    gsrc = ctx.agg_source("gold", "fund_exposure_quarterly", hit)
    S["look_through_value_usd"] = [step("Economic share of each fund = LP capital-account NAV / fund NAV at the as-of date",
                                        "; ".join(f"{x.fund_id}: {f(x.lp_nav)} / {f(x.fund_nav)} = {f(x.ownership_share)}" for x in show.head(6).itertuples()), None),
                                   step("Look-through = sum over funds of fund fair_value_usd x ownership share",
                                        " + ".join(f"{f(x.fair_value_usd)} x {f(x.ownership_share)}" for x in show.head(6).itertuples()) + (" + ..." if len(show) > 6 else ""),
                                        C["look_through_value_usd"])]
    S["weight"] = S["look_through_value_usd"] + [step(f"Share of the LP's total look-through across all {r['dimension']} values", f"{f(C['look_through_value_usd'])} / {f(total)}", C["weight"])]
    I["look_through_value_usd"] = [ctx.inp("fund exposure (USD)", ssum(hit["fair_value_usd"]), gsrc, column="fair_value_usd"),
                                   ctx.inp("LP NAV (capital account)", ssum(cm["lp_nav"]), csrc, column="nav")]
    I["weight"] = I["look_through_value_usd"] + [ctx.inp("LP total look-through (dimension)", total, gsrc, column="fair_value_usd")]
    # lineage of the underlying holdings
    ctx.track_lineage("silver", "fact_valuation", ctx.b.query("SELECT _source_feed, _source_file, _mapping_version FROM {silver}.fact_valuation WHERE valuation_date = CAST(:d AS DATE) LIMIT 50", {"d": d10(as_of)}))


# =================================================================================== LP liquidity
def rc_lp_liquidity(ctx):
    r = ctx.row
    inv_id, as_of = r["investor_id"], ts(r["as_of_date"])
    first = ctx.b.query("SELECT min(period_end_date) AS d FROM {silver}.fact_capital_account WHERE investor_id = :i", {"i": inv_id})["d"].iloc[0]
    ca = ctx.rows("capital_accounts", "silver", "fact_capital_account", "investor_id = :i AND period_end_date = CAST(:d AS DATE)", {"i": inv_id, "d": d10(as_of)}, order="fund_id")
    q4 = sorted({quarter_end(as_of - pd.DateOffset(months=3 * k)) for k in range(4)})
    q4 = [q for q in q4 if q >= quarter_end(first)]
    start = prev_quarter_end(q4[0])
    fl = ctx.rows("flows", "silver", "fact_investor_cash_flow", "investor_id = :i AND flow_date > CAST(:s AS DATE) AND flow_date <= CAST(:d AS DATE)",
                  {"i": inv_id, "s": d10(start), "d": d10(as_of)}, order="flow_date, investor_transaction_id")
    fl["q"] = pd.to_datetime(fl["flow_date"]).map(quarter_end)
    C, S, I = ctx.calc, ctx.steps, ctx.inputs
    csrc, fsrc = ctx.agg_source("silver", "fact_capital_account", ca), ctx.agg_source("silver", "fact_investor_cash_flow", fl)
    C["nav_usd"] = ssum(ca["ending_balance_usd"]) if len(ca) else 0.0
    # programme unfunded, defined once: the same per-fund positions as lp_portfolio_performance_quarterly (scope ALL)
    pos, _ca_all, lpf, _funds = _lp_positions(ctx, inv_id, "ALL", as_of)
    ctx.add_table("fund_positions", pos, f"Each fund held at {as_of.date()}: ILPA unfunded (lp_fund_performance_quarterly) carried forward from its latest statement "
                                         "(0 once the fund is liquidated) at the as-of spot - the same positions as the LP portfolio (ALL)")
    usrc = ctx.agg_source("gold", "lp_fund_performance_quarterly", lpf)
    C["unfunded_usd"] = ssum(pos["unfunded_usd"]) if len(pos) else 0.0
    C["nav_usd"] = coalesce(C["nav_usd"], 0.0)
    C["unfunded_usd"] = coalesce(C["unfunded_usd"], 0.0)
    C["active_funds"] = int(ca["fund_id"].nunique())
    cur = fl[fl["q"] == as_of]
    C["calls_usd"] = float(cur["contribution_usd"].fillna(0).sum())
    C["distributions_usd"] = float(cur["distribution_usd"].fillna(0).sum())
    C["net_cash_flow_usd"] = C["distributions_usd"] - C["calls_usd"]
    C["calls_ltm_usd"] = float(fl["contribution_usd"].fillna(0).sum())
    C["distributions_ltm_usd"] = float(fl["distribution_usd"].fillna(0).sum())
    C["net_cash_flow_ltm_usd"] = C["distributions_ltm_usd"] - C["calls_ltm_usd"]
    C["distribution_to_call_ratio_ltm"] = div(C["distributions_ltm_usd"], C["calls_ltm_usd"])
    C["total_exposure_usd"] = C["nav_usd"] + C["unfunded_usd"]
    C["unfunded_to_nav_ratio"] = div(C["unfunded_usd"], C["nav_usd"])
    byq = fl.groupby("q").agg(calls_usd=("contribution_usd", "sum"), distributions_usd=("distribution_usd", "sum")).reset_index()
    ctx.add_table("ltm_quarters", byq, f"Calls and distributions (USD) per quarter in the trailing window {', '.join(d10(q) for q in q4)}")
    S.update({
        "nav_usd": [step(f"Sum of {len(ca)} capital account ending balances (USD) at {as_of.date()}", f"{listing(ca['ending_balance_usd'])}", C["nav_usd"])],
        "unfunded_usd": [step("Sum over every fund held of its ILPA unfunded (latest statement, 0 once liquidated) x as-of spot = lp_portfolio_performance_quarterly (ALL) unfunded",
                              " + ".join(f"{f(u)} x {f(x_)}" for u, x_ in zip(pos["unfunded_local_ilpa"].head(6), pos["spot_rate_at_as_of"].head(6))) + (" + ..." if len(pos) > 6 else "") if len(pos) else "0",
                              C["unfunded_usd"])],
        "active_funds": [step("Funds with a capital account statement this quarter", f"count(distinct fund_id) = {C['active_funds']}", C["active_funds"])],
        "calls_usd": [step("Capital calls paid in the quarter (USD, month-average FX)", f"sum(contribution_usd) over {len(cur)} notices", C["calls_usd"])],
        "distributions_usd": [step("Distributions received in the quarter (USD)", f"sum(distribution_usd) over {len(cur)} notices", C["distributions_usd"])],
        "net_cash_flow_usd": [step("Net cash flow", f"{f(C['distributions_usd'])} - {f(C['calls_usd'])}", C["net_cash_flow_usd"])],
        "calls_ltm_usd": [step(f"Calls over the last {len(q4)} quarters", f"{listing(byq['calls_usd'])}", C["calls_ltm_usd"])],
        "distributions_ltm_usd": [step(f"Distributions over the last {len(q4)} quarters", f"{listing(byq['distributions_usd'])}", C["distributions_ltm_usd"])],
        "net_cash_flow_ltm_usd": [step("LTM net cash flow", f"{f(C['distributions_ltm_usd'])} - {f(C['calls_ltm_usd'])}", C["net_cash_flow_ltm_usd"])],
        "distribution_to_call_ratio_ltm": [step("LTM distributions / LTM calls", f"{f(C['distributions_ltm_usd'])} / {f(C['calls_ltm_usd'])}", C["distribution_to_call_ratio_ltm"])],
        "total_exposure_usd": [step("NAV + unfunded", f"{f(C['nav_usd'])} + {f(C['unfunded_usd'])}", C["total_exposure_usd"])],
        "unfunded_to_nav_ratio": [step("Unfunded / NAV", f"{f(C['unfunded_usd'])} / {f(C['nav_usd'])}", C["unfunded_to_nav_ratio"])],
    })
    for k in ("nav_usd", "unfunded_usd", "active_funds", "total_exposure_usd", "unfunded_to_nav_ratio"):
        I[k] = [ctx.inp("capital account statements", len(ca), csrc, column="ending_balance_usd")]
    for k in ("unfunded_usd", "total_exposure_usd", "unfunded_to_nav_ratio"):
        I[k] = I[k] + [ctx.inp("fund ILPA unfunded (local, carried forward)", ssum(pos["unfunded_local_ilpa"]) if len(pos) else None, usrc, column="unfunded")]
    for k in ("calls_usd", "distributions_usd", "net_cash_flow_usd", "calls_ltm_usd", "distributions_ltm_usd", "net_cash_flow_ltm_usd", "distribution_to_call_ratio_ltm"):
        I[k] = [ctx.inp("LP call / distribution notices", len(fl), fsrc, column="amount")]


# ====================================================================================== loans
def rc_loan_metrics(ctx):
    r = ctx.row
    lid, as_of = r["loan_id"], ts(r["as_of_date"])
    hist = ctx.rows("positions", "silver", "fact_loan_position", "loan_id = :l AND as_of_date <= CAST(:d AS DATE)", {"l": lid, "d": d10(as_of)}, order="as_of_date", keep=False)
    hist = hist.reset_index(drop=True)
    p = hist.iloc[-1]
    ctx.add_rows("positions", hist.tail(5), "silver", "fact_loan_position", note="This quarter's position and the 4 before it (prior rating / status)", lineage_df=hist.tail(1))
    psrc = ctx.single_source("silver", "fact_loan_position", hist.tail(1))
    lf_df = ctx.rows("facility_terms_in_force", "silver", "dim_loan_facility_history",
                     "loan_id = :l AND valid_from <= CAST(:d AS DATE) AND valid_to > CAST(:d AS DATE)", {"l": lid, "d": d10(as_of)})
    lf = ctx.one(lf_df)
    lsrc = ctx.single_source("silver", "dim_loan_facility_history", lf_df)
    ctx.notes.append(f"Loan terms are the point-in-time terms in force on {as_of.date()} (dim_loan_facility_history, valid {d10(lf.get('valid_from'))} to {d10(lf.get('valid_to'))}): "
                     "amendments, PIK toggles and repricings dated later are rolled back.")
    b_df = ctx.rows("borrower", "silver", "dim_borrower", "borrower_id = :b", {"b": lf.get("borrower_id")})
    bsrc = ctx.single_source("silver", "dim_borrower", b_df)
    rr_df = ctx.rows("reference_rate", "silver", "market_reference_rate_monthly", "rate_code = :r AND month_end = CAST(:d AS DATE)", {"r": lf.get("reference_rate"), "d": d10(as_of)})
    rr = ctx.one(rr_df)
    rsrc = ctx.single_source("silver", "market_reference_rate_monthly", rr_df) if len(rr_df) else ctx.derived(f"no {lf.get('reference_rate')} fixing for {as_of.date()}")
    bf_df = ctx.rows("borrower_financials", "silver", "fact_borrower_financials", "borrower_id = :b AND period_end_date = CAST(:d AS DATE)", {"b": lf.get("borrower_id"), "d": d10(as_of)})
    bf = ctx.one(bf_df)
    fsrc = ctx.single_source("silver", "fact_borrower_financials", bf_df) if len(bf_df) else ctx.derived(f"no compliance certificate for {as_of.date()}")
    cov = ctx.rows("covenant_tests", "silver", "fact_covenant_test", "loan_id = :l AND test_date = CAST(:d AS DATE)", {"l": lid, "d": d10(as_of)}, order="covenant_type")
    csrc = ctx.agg_source("silver", "fact_covenant_test", cov)
    fx, fxsrc = _fx_spot(ctx, p.get("currency"), as_of)
    C, S, I = ctx.calc, ctx.steps, ctx.inputs

    def put(col, val, label, expr, ins):
        C[col] = val
        S[col] = [step(label, expr, val)]
        I[col] = ins

    def raw(col, src, row, label=None):
        v = nz(row.get(col)) if row is not None else None
        put(col, v, label or f"{col} as delivered", f"{col} = {f(v)}", [ctx.inp(col, v, src, column=col)])
        return v

    # --- silver position fields
    prep = raw("principal_reported", psrc, p)
    put("dq_sign_corrected", prep is not None and prep < 0, "Sign check: negative reported principal is a sign error", f"{f(prep)} < 0", [I["principal_reported"][0]])
    par = abs(prep) if prep is not None else None
    put("principal_outstanding", par, "Principal outstanding (sign corrected)", f"abs({f(prep)})", [I["principal_reported"][0]])
    for col in ("unfunded_commitment", "amortized_cost", "accrued_interest", "fair_value_price", "fair_value", "internal_risk_rating", "loan_status", "non_accrual_flag", "days_past_due"):
        raw(col, psrc, p)
    status = C["loan_status"]
    put("is_open", status in ("PERFORMING", "WATCHLIST", "NON_ACCRUAL"), "Open = status PERFORMING, WATCHLIST or NON_ACCRUAL", f"loan_status = {status}", [I["loan_status"][0]])
    put("fx_spot_to_usd", fx, f"Month-end spot {p.get('currency')}/USD", f"{f(fx)}", [ctx.inp("spot_rate", fx, fxsrc, column="spot_rate")])
    for col, base in (("principal_outstanding_usd", "principal_outstanding"), ("fair_value_usd", "fair_value"), ("unfunded_commitment_usd", "unfunded_commitment")):
        put(col, mul(C[base], fx), f"{base} in USD", f"{f(C[base])} x {f(fx)}", [ctx.inp(base, C[base], psrc, column=base), I["fx_spot_to_usd"][0]])
    # --- facility terms
    for col in ("commitment_amount", "spread_bps", "floor_bps", "fixed_coupon", "pik_rate", "oid_price", "upfront_fee_pct", "amortization_pct_annual", "covenant_lite",
                "max_net_leverage_covenant", "min_interest_coverage_covenant", "entry_senior_leverage", "entry_total_leverage", "entry_ltv", "entry_ev_multiple",
                "internal_rating_at_close"):
        raw(col, lsrc, lf, f"{col} from the facility terms")
    orig, mat = lf.get("origination_date"), lf.get("maturity_date")
    ot = M.months_between(mat, orig)
    put("original_tenor_years", None if ot is None else ot / 12, "Original tenor", f"months_between({d10(mat)}, {d10(orig)}) / 12 = {f(ot)} / 12",
        [ctx.inp("maturity_date", d10(mat), lsrc, column="maturity_date"), ctx.inp("origination_date", d10(orig), lsrc, column="origination_date")])
    raw("sponsor_backed", bsrc, ctx.one(b_df))
    # --- pricing
    base = nz(rr.get("rate")) if rr else None
    put("base_rate", base, f"{lf.get('reference_rate')} fixing for {as_of.date()}", f"base_rate = {f(base)}", [ctx.inp(f"{lf.get('reference_rate')} rate", base, rsrc, column="rate")])
    floating = lf.get("rate_type") == "FLOATING"
    put("is_floating", floating, "Floating-rate loan", f"rate_type = {lf.get('rate_type')}", [ctx.inp("rate_type", lf.get("rate_type"), lsrc, column="rate_type")])
    flr = coalesce(nz(lf.get("floor_bps")), 0.0)
    eff = max(coalesce(base, 0.0), flr / 1e4) if floating else None
    put("effective_base_rate", eff, "Effective base rate = max(base rate, floor)", f"greatest(coalesce({f(base)}, 0), {f(flr)} / 10000)" if floating else "fixed-rate loan: NULL",
        [I["base_rate"][0], I["floor_bps"][0]])
    put("floor_in_the_money", bool(floating and flr / 1e4 > coalesce(base, 0.0)), "Floor binding: floor above the base rate", f"{f(flr)} / 10000 > {f(coalesce(base, 0.0))}",
        [I["base_rate"][0], I["floor_bps"][0]])
    spread = nz(lf.get("spread_bps"))
    cash = add(eff, div(spread, 1e4)) if floating else nz(lf.get("fixed_coupon"))
    put("cash_coupon", cash, "Cash coupon", f"effective_base_rate + spread_bps / 10000 = {f(eff)} + {f(spread)} / 10000" if floating else f"fixed_coupon = {f(cash)}",
        [I["base_rate"][0], I["floor_bps"][0], I["spread_bps"][0]] if floating else [I["fixed_coupon"][0]])
    pik = coalesce(nz(lf.get("pik_rate")), 0.0)
    put("pik_coupon", pik, "PIK coupon", f"coalesce(pik_rate, 0) = {f(pik)}", [I["pik_rate"][0]])
    tot = add(cash, pik)
    put("total_coupon", tot, "Total coupon", f"cash_coupon + pik_coupon = {f(cash)} + {f(pik)}", I["cash_coupon"] + [I["pik_rate"][0]])
    put("pik_share_of_coupon", div(pik, tot), "PIK share of the coupon", f"{f(pik)} / {f(tot)}", I["total_coupon"])
    oid, fee = nz(lf.get("oid_price")), nz(lf.get("upfront_fee_pct"))
    aiy = None if None in (tot, oid, fee) else tot + ((100 - oid) / 100 + fee) / 3
    put("all_in_yield_at_par", aiy, "All-in yield: coupon + OID and upfront fee amortised over an assumed 3-year life",
        f"{f(tot)} + ((100 - {f(oid)}) / 100 + {f(fee)}) / 3", I["total_coupon"] + [I["oid_price"][0], I["upfront_fee_pct"][0]])
    fvp = C["fair_value_price"]
    put("current_yield", div(mul(cash, 100), fvp), "Current yield (cash coupon; PIK is non-cash and excluded)", f"cash_coupon x 100 / fair_value_price = {f(cash)} x 100 / {f(fvp)}", I["cash_coupon"] + [I["fair_value_price"][0]])
    ytm_years = M.months_between(mat, as_of)
    yrs = None if ytm_years is None else ytm_years / 12
    put("years_to_maturity", yrs, "Years to maturity", f"months_between({d10(mat)}, {as_of.date()}) / 12 = {f(ytm_years)} / 12", [ctx.inp("maturity_date", d10(mat), lsrc, column="maturity_date")])
    yso = M.months_between(as_of, orig)
    age = None if yso is None else yso / 12
    put("years_since_origination", age, "Years since origination", f"months_between({as_of.date()}, {d10(orig)}) / 12", [ctx.inp("origination_date", d10(orig), lsrc, column="origination_date")])
    open_ = C["is_open"]
    price = fvp if (open_ and status != "NON_ACCRUAL" and fvp is not None and fvp > 0) else None
    put("price_pct", price, "Price used for yields (open, accruing, priced loans only)", f"fair_value_price = {f(fvp)} (status {status})", [I["fair_value_price"][0], I["loan_status"][0]])
    amort = coalesce(nz(lf.get("amortization_pct_annual")), 0.0)
    put("amort_rate", amort, "Annual amortisation rate", f"coalesce(amortization_pct_annual, 0) = {f(amort)}", [I["amortization_pct_annual"][0]])
    y = M.loan_yields(price, tot, yrs, amort, lf.get("call_protection"), age)
    yin = [I["price_pct"][0], *I["total_coupon"], I["years_to_maturity"][0], I["amortization_pct_annual"][0]]
    for k in ("ytm", "ytw", "yield_to_3yr", "macaulay_duration", "modified_duration", "wal_years"):
        C[k] = fin(y.get(k))
        I[k] = yin + ([ctx.inp("call_protection", lf.get("call_protection"), lsrc, column="call_protection")] if k == "ytw" else [])
    if price is not None and tot is not None and yrs is not None and yrs > 0:
        t, inte, prin = M._schedule(tot, yrs, amort)
        disc = np.power(1 + (C["ytm"] or 0.0) / M.FREQ, -t * M.FREQ)
        acc = M.accrued_interest(tot, yrs)
        sched = pd.DataFrame({"t_years": t, "interest_per_100": inte, "principal_per_100": prin, "cash_flow_per_100": inte + prin, "discount_factor_at_ytm": disc,
                              "pv_at_ytm": (inte + prin) * disc})
        ctx.add_table("projected_cash_flows", sched, f"Projected cash flows per 100 of par on the loan's quarterly coupon grid (dated back from maturity in {f(yrs)} years): "
                                                     f"coupon {f(tot)} on the outstanding balance, amortisation {f(amort)} p.a., bullet at maturity")
        S["ytm"] = [step("Projected schedule per 100 par: quarterly coupon dates dated back from maturity (first period may be broken), coupon on outstanding, amortisation, bullet",
                         f"{len(t)} cash flows totalling {f(float(np.sum(inte + prin)))}", float(np.sum(inte + prin))),
                    step("Solve the yield at which the flows are worth the clean mark plus accrued interest (quarterly compounding, Newton with bisection fallback)",
                         f"{f(price)} + accrued {f(acc)} = sum_k CF_k / (1 + y/4)^(4 t_k)  =>  y = {f(C['ytm'])}", C["ytm"]),
                    step("Check: price of the schedule at the solved yield", f"PV = {f(float(np.sum((inte + prin) * disc)))}", float(np.sum((inte + prin) * disc)))]
        calls = y.get("_calls") or []
        cy = [(c_t, px, M.yield_from_price(price, tot, c_t, amort, redemption_price=px, clean=True, maturity=yrs)) for c_t, px in calls if 0 < c_t < yrs]
        worst = min(cy, key=lambda z: z[2] if np.isfinite(z[2]) else np.inf) if cy else None
        S["ytw"] = [S["ytm"][1], step(f"Call schedule ({lf.get('call_protection') or 'no protection: callable at par'}): {len(cy)} future quarterly call dates >= 1 month away, "
                                      "each at the call price in force", "; ".join(f"{f(c_t)}y @ {f(px)}: {f(yc)}" for c_t, px, yc in cy[:8]) + (" ..." if len(cy) > 8 else ""),
                                      fin(worst[2]) if worst else None),
                    step("Yield to worst = lowest of yield to maturity and every yield to call", f"min({f(C['ytm'])}, {f(worst[2]) if worst else 'no calls'})", C["ytw"])]
        S["yield_to_3yr"] = [step("Yield assuming repayment at par in min(3, years to maturity) years (same coupon grid)", f"{f(price)} + accrued {f(acc)} = PV(flows to {f(min(3.0, yrs))} years) => y = {f(C['yield_to_3yr'])}", C["yield_to_3yr"])]
        pv = (inte + prin) * disc
        S["macaulay_duration"] = S["ytm"][1:2] + [step("Macaulay duration = PV-weighted average time of the cash flows", f"sum(t x PV) / sum(PV) = {f(float(np.sum(t * pv)))} / {f(float(np.sum(pv)))}", C["macaulay_duration"])]
        S["modified_duration"] = S["macaulay_duration"] + [step("Modified duration", f"{f(C['macaulay_duration'])} / (1 + {f(C['ytm'])} / 4)", C["modified_duration"])]
        S["wal_years"] = [step("Weighted average life = principal-weighted time", f"sum(t x principal) / sum(principal) = {f(float(np.sum(t * prin)))} / {f(float(np.sum(prin)))}", C["wal_years"])]
    else:
        for k in ("ytm", "ytw", "yield_to_3yr", "macaulay_duration", "modified_duration", "wal_years"):
            S[k] = [step("Not computed: yields need an open, accruing loan with a price and time to maturity", f"price_pct = {f(price)}, years_to_maturity = {f(yrs)}", None)]
    if floating:
        bench, bench_label = coalesce(base, 0.0), f"base rate {f(coalesce(base, 0.0))}"
    else:
        bench, bench_label = _fixed_rate_benchmark(ctx, r.get("currency"), as_of, yrs)
    put("spread_to_maturity_bps", None if C["ytm"] is None or bench is None else (C["ytm"] - bench) * 1e4,
        "Spread to maturity (floating: over the base rate; fixed: over the same-tenor reference rate)", f"({f(C['ytm'])} - {bench_label}) x 10000",
        [*yin[:1], I["base_rate"][0]])
    S["spread_to_maturity_bps"] = S.get("ytm", [])[1:2] + S["spread_to_maturity_bps"]
    # --- ratings & status history
    prev = hist.iloc[-2] if len(hist) >= 2 else None
    p4 = hist.iloc[-5] if len(hist) >= 5 else None
    hsrc = ctx.agg_source("silver", "fact_loan_position", hist.tail(5))
    pr = nz(prev["internal_risk_rating"]) if prev is not None else None
    put("prev_rating", pr, "Internal rating on the previous position report", f"{f(pr)} ({d10(prev['as_of_date']) if prev is not None else 'none'})", [ctx.inp("prior rating", pr, hsrc, column="internal_risk_rating")])
    r4 = nz(p4["internal_risk_rating"]) if p4 is not None else None
    put("rating_4q_ago", r4, "Internal rating 4 position reports earlier", f"{f(r4)}", [ctx.inp("rating 4 reports earlier", r4, hsrc, column="internal_risk_rating")])
    rcq = sub(C["internal_risk_rating"], pr)
    put("rating_change_qoq", None if rcq is None else int(rcq), "Rating change (positive = downgrade, 5 = worst)", f"{f(C['internal_risk_rating'])} - {f(pr)}", [I["internal_risk_rating"][0], I["prev_rating"][0]])
    put("is_downgrade", None if rcq is None else rcq > 0, "Downgrade this quarter", f"rating_change_qoq {f(rcq)} > 0", I["rating_change_qoq"])
    ps = nz(prev["loan_status"]) if prev is not None else None
    put("defaulted_this_quarter", status == "NON_ACCRUAL" and coalesce(ps, "") != "NON_ACCRUAL", "First quarter on non-accrual", f"status {status}, previous status {ps}",
        [I["loan_status"][0], ctx.inp("previous status", ps, hsrc, column="loan_status")])
    # --- borrower credit statistics (recomputed from the compliance certificate)
    td, sd, cb, eb, ie, cx, evv = (nz(bf.get(k)) if bf else None for k in ("total_debt", "senior_debt", "cash_balance", "ebitda_ltm", "interest_expense_ltm", "capex_ltm", "enterprise_value_estimate"))
    bin_ = {k: ctx.inp(k, v, fsrc, column=k) for k, v in (("total_debt", td), ("senior_debt", sd), ("cash_balance", cb), ("ebitda_ltm", eb), ("interest_expense_ltm", ie),
                                                         ("capex_ltm", cx), ("enterprise_value_estimate", evv))}
    put("ebitda_ltm", eb, "Borrower LTM EBITDA (compliance certificate)", f"{f(eb)}", [bin_["ebitda_ltm"]])
    put("enterprise_value_estimate", evv, "Borrower enterprise value estimate", f"{f(evv)}", [bin_["enterprise_value_estimate"]])
    nd = sub(td, cb)
    put("net_leverage", div(nd, eb), "Net leverage", f"(total_debt - cash_balance) / ebitda_ltm = ({f(td)} - {f(cb)}) / {f(eb)}", [bin_["total_debt"], bin_["cash_balance"], bin_["ebitda_ltm"]])
    put("senior_leverage", div(sd, eb), "Senior leverage", f"senior_debt / ebitda_ltm = {f(sd)} / {f(eb)}", [bin_["senior_debt"], bin_["ebitda_ltm"]])
    put("interest_coverage", div(eb, ie), "Interest coverage", f"ebitda_ltm / interest_expense_ltm = {f(eb)} / {f(ie)}", [bin_["ebitda_ltm"], bin_["interest_expense_ltm"]])
    put("fixed_charge_coverage", div(sub(eb, cx), ie), "Fixed charge coverage", f"(ebitda_ltm - capex_ltm) / interest_expense_ltm = ({f(eb)} - {f(cx)}) / {f(ie)}",
        [bin_["ebitda_ltm"], bin_["capex_ltm"], bin_["interest_expense_ltm"]])
    put("loan_to_value", div(td, evv), "Loan to value", f"total_debt / enterprise_value_estimate = {f(td)} / {f(evv)}", [bin_["total_debt"], bin_["enterprise_value_estimate"]])
    put("leverage_change_vs_entry", sub(C["net_leverage"], C["entry_total_leverage"]), "Net leverage change since close", f"{f(C['net_leverage'])} - {f(C['entry_total_leverage'])}",
        I["net_leverage"] + [I["entry_total_leverage"][0]])
    # --- covenants
    if len(cov):
        cv = cov.copy()
        cv["headroom_recomputed"] = [((t - a) / t if dirn == "MAX" else (a - t) / t) if t not in (None, 0) and a is not None and not pd.isna(t) and t != 0 else None
                                     for t, a, dirn in zip(pd.to_numeric(cv["threshold"]), pd.to_numeric(cv["actual_value"]), cv["direction"])]
        mh = pd.to_numeric(cv["headroom_recomputed"], errors="coerce").min()
        ctx.add_rows("covenant_tests", cv, "silver", "fact_covenant_test", note=f"Covenant tests dated {as_of.date()}")
        put("min_covenant_headroom", fin(mh), "Tightest covenant headroom this quarter",
            "min(" + ", ".join(f"{x.covenant_type}: ({f(x.threshold)} vs {f(x.actual_value)}, {x.direction}) = {f(x.headroom_recomputed)}" for x in cv.itertuples()) + ")",
            [ctx.inp(f"{len(cv)} covenant tests", len(cv), csrc, column="headroom_pct")])
        put("covenant_breach_flag", int(cv["is_breach"].fillna(False).astype(bool).any()), "Any covenant test in breach", f"max(is_breach) over {len(cv)} tests", I["min_covenant_headroom"])
        put("covenant_waiver_flag", int(cv["waiver_granted"].fillna(False).astype(bool).any()), "Any waiver granted", f"max(waiver_granted) over {len(cv)} tests", I["min_covenant_headroom"])
    else:
        for k in ("min_covenant_headroom", "covenant_breach_flag", "covenant_waiver_flag"):
            put(k, None, "No covenant test dated this quarter", "NULL", [ctx.inp("covenant tests", 0, ctx.derived(f"no covenant test on {as_of.date()}"), column=k)])
    # --- PD / LGD / EAD / EL
    sen = lf.get("seniority")
    lgd = M.SENIORITY_LGD.get(sen, M.DEFAULT_LGD)
    put("lgd", lgd, "Loss given default by seniority (pm_analytics.credit.SENIORITY_LGD; 45% if unmapped)", f"LGD[{sen}] = {f(lgd)}", [ctx.inp("seniority", sen, lsrc, column="seniority")])
    unf = coalesce(C["unfunded_commitment"], 0.0)
    ead = (par + M.UNDRAWN_CCF * unf) if open_ and par is not None else (None if open_ else 0.0)
    ccf = M.UNDRAWN_CCF
    put("ead", ead, f"Exposure at default: drawn + {ccf:.0%} credit conversion factor on undrawn (client parameter undrawn_ccf; open loans; 0 when closed)",
        f"principal_outstanding + {ccf:g} x coalesce(unfunded_commitment, 0) = {f(par)} + {ccf:g} x {f(unf)}" if open_ else "closed loan: 0",
        [I["principal_outstanding"][0], I["unfunded_commitment"][0], I["is_open"][0]])
    rating = C["internal_risk_rating"]
    pd1 = 1.0 if status == "NON_ACCRUAL" else M.RATING_PD.get(int(rating), M.DEFAULT_PD) if rating is not None else M.DEFAULT_PD
    put("pd_1y", pd1, "1-year PD: 100% on non-accrual, else through-the-cycle PD of the internal rating (pm_analytics.credit.RATING_PD; 4% if unrated)",
        f"status {status}; PD[rating {f(rating)}] = {f(pd1)}", [I["internal_risk_rating"][0], I["loan_status"][0]])
    el = mul(pd1, lgd, ead)
    put("expected_loss_1y", el, "1-year expected loss", f"PD x LGD x EAD = {f(pd1)} x {f(lgd)} x {f(ead)}", I["pd_1y"] + I["lgd"] + I["ead"])
    put("expected_loss_pct", div(el, ead), "Expected loss as % of EAD", f"{f(el)} / {f(ead)}", I["expected_loss_1y"])
    S["expected_loss_1y"] = S["pd_1y"] + S["lgd"] + S["ead"] + S["expected_loss_1y"]


def rc_covenant(ctx):
    r = ctx.row
    tests = ctx.rows("covenant_tests", "silver", "fact_covenant_test", "loan_id = :l AND covenant_type = :c", {"l": r["loan_id"], "c": r["covenant_type"]}, order="test_date")
    tests = tests.reset_index(drop=True)
    cur = tests.iloc[-1]
    src = ctx.single_source("silver", "fact_covenant_test", tests.tail(1))
    hsrc = ctx.agg_source("silver", "fact_covenant_test", tests.tail(4))
    C, S, I = ctx.calc, ctx.steps, ctx.inputs

    def hr(row):
        t, a, dirn = nz(row["threshold"]), nz(row["actual_value"]), row["direction"]
        if t is None or a is None or t == 0:
            return None
        return (t - a) / t if dirn == "MAX" else (a - t) / t

    t, a, dirn = nz(cur["threshold"]), nz(cur["actual_value"]), cur["direction"]
    for k in ("threshold", "actual_value", "direction", "test_result", "waiver_granted"):
        C[k] = nz(cur[k])
        S[k] = [step(f"{k} on the latest test ({d10(cur['test_date'])})", f"{k} = {f(C[k])}", C[k])]
        I[k] = [ctx.inp(k, C[k], src, column=k)]
    C["headroom_pct"] = hr(cur)
    S["headroom_pct"] = [step(f"Headroom for a {dirn} covenant ({'actual must stay below the threshold' if dirn == 'MAX' else 'actual must stay above the threshold'})",
                              f"({f(t)} - {f(a)}) / {f(t)}" if dirn == "MAX" else f"({f(a)} - {f(t)}) / {f(t)}", C["headroom_pct"])]
    I["headroom_pct"] = [I["threshold"][0], I["actual_value"][0], I["direction"][0]]
    C["is_breach"] = cur["test_result"] == "BREACH"
    S["is_breach"] = [step("Breach = test_result BREACH", f"test_result = {cur['test_result']}", C["is_breach"])]
    I["is_breach"] = [I["test_result"][0]]
    prev = tests.iloc[-2] if len(tests) >= 2 else None
    C["prev_headroom"] = hr(prev) if prev is not None else None
    S["prev_headroom"] = [step(f"Headroom on the previous test ({d10(prev['test_date']) if prev is not None else 'none'})",
                               (f"({f(prev['threshold'])} - {f(prev['actual_value'])}) / {f(prev['threshold'])}" if prev is not None and prev["direction"] == "MAX" else
                                f"({f(prev['actual_value'])} - {f(prev['threshold'])}) / {f(prev['threshold'])}") if prev is not None else "no previous test", C["prev_headroom"])]
    I["prev_headroom"] = [ctx.inp("previous test", C["prev_headroom"], ctx.single_source("silver", "fact_covenant_test", tests.iloc[-2:-1]) if prev is not None else ctx.derived("no previous test"), column="actual_value")]
    C["headroom_change"] = sub(C["headroom_pct"], C["prev_headroom"])
    S["headroom_change"] = S["headroom_pct"] + S["prev_headroom"] + [step("Change in headroom", f"{f(C['headroom_pct'])} - {f(C['prev_headroom'])}", C["headroom_change"])]
    I["headroom_change"] = I["headroom_pct"] + I["prev_headroom"]
    last4 = tests.tail(4)
    C["breaches_last_4"] = int(last4["is_breach"].fillna(False).astype(bool).sum())
    C["waivers_last_4"] = int(last4["waiver_granted"].fillna(False).astype(bool).sum())
    S["breaches_last_4"] = [step("Breaches in the last 4 tests", " + ".join(str(int(bool(v))) for v in last4["is_breach"].fillna(False)), C["breaches_last_4"])]
    S["waivers_last_4"] = [step("Waivers in the last 4 tests", " + ".join(str(int(bool(v))) for v in last4["waiver_granted"].fillna(False)), C["waivers_last_4"])]
    I["breaches_last_4"] = I["waivers_last_4"] = [ctx.inp("last 4 tests", len(last4), hsrc, column="test_result")]
    C["early_warning"] = None if C["headroom_pct"] is None else (C["headroom_pct"] < 0.10 and not C["is_breach"])
    S["early_warning"] = S["headroom_pct"] + [step("Early warning: headroom below 10% but not (yet) in breach", f"{f(C['headroom_pct'])} < 0.10 AND NOT {C['is_breach']}", C["early_warning"])]
    I["early_warning"] = I["headroom_pct"] + I["is_breach"]
    C["deteriorating"] = None if C["headroom_change"] is None else C["headroom_change"] < -0.05
    S["deteriorating"] = S["headroom_change"] + [step("Deteriorating: headroom fell by more than 5 points", f"{f(C['headroom_change'])} < -0.05", C["deteriorating"])]
    I["deteriorating"] = I["headroom_change"]
    ctx.add_rows("covenant_tests", tests.tail(8), "silver", "fact_covenant_test", note="Latest covenant tests for this loan and covenant (newest last)")


def rc_credit_portfolio(ctx):
    r = ctx.row
    fid, as_of = r["fund_id"], ts(r["as_of_date"])
    o = ctx.rows("loans", "gold", "loan_metrics_quarterly", "fund_id = :f AND as_of_date = CAST(:d AS DATE) AND is_open", {"f": fid, "d": d10(as_of)}, order="principal_outstanding DESC, loan_id", keep=False)
    ctx.track_lineage("silver", "fact_loan_position", ctx.b.query("SELECT _source_feed, _source_file, _mapping_version FROM {silver}.fact_loan_position WHERE fund_id = :f AND as_of_date = CAST(:d AS DATE)",
                                                                   {"f": fid, "d": d10(as_of)}))
    src = ctx.agg_source("gold", "loan_metrics_quarterly", o)
    par = pd.to_numeric(o["principal_outstanding"], errors="coerce")
    fv = pd.to_numeric(o["fair_value"], errors="coerce")
    tot = ssum(par)
    C, S, I = ctx.calc, ctx.steps, ctx.inputs
    o = o.copy()
    o["par_weight"] = par / tot if tot else None
    fvt = ssum(fv)
    o["fv_weight"] = fv / fvt if fvt else None

    def wavg(col, w):
        x = pd.to_numeric(o[col], errors="coerce")
        m = x.notna() & w.notna()
        den = float(w[m].sum()) if m.any() else None
        return (div(float((x[m] * w[m]).sum()), den), int(m.sum()))

    def b(col):
        return o[col].map(lambda v: bool(nz(v)) if nz(v) is not None else False)

    C["open_loan_count"] = int(len(o))
    C["borrower_count"] = int(o["borrower_id"].nunique())
    C["par_outstanding"] = tot
    C["amortized_cost"] = ssum(o["amortized_cost"])
    C["fair_value"] = fvt
    C["unfunded_commitments"] = ssum(o["unfunded_commitment"])
    C["fair_value_usd"] = ssum(o["fair_value_usd"])
    C["wa_price"] = None if div(fvt, tot) is None else div(fvt, tot) * 100
    for col, base, w in (("wa_spread_bps", "spread_bps", par), ("wa_cash_coupon", "cash_coupon", par), ("wa_total_coupon", "total_coupon", par),
                         ("wa_all_in_yield_at_par", "all_in_yield_at_par", par), ("wa_ytm", "ytm", fv), ("wa_ytw", "ytw", fv), ("wa_yield_to_3yr", "yield_to_3yr", fv),
                         ("wa_spread_duration", "modified_duration", fv), ("wa_wal_years", "wal_years", par), ("wa_remaining_life_years", "years_to_maturity", par),
                         ("wa_net_leverage", "net_leverage", par), ("wa_senior_leverage", "senior_leverage", par), ("wa_interest_coverage", "interest_coverage", par),
                         ("wa_fixed_charge_coverage", "fixed_charge_coverage", par), ("wa_ltv", "loan_to_value", par), ("wa_risk_rating", "internal_risk_rating", par)):
        v, n = wavg(base, w)
        C[col] = v
        wn = "principal_outstanding" if w is par else "fair_value"
        x = pd.to_numeric(o[base], errors="coerce")
        terms = [f"{f(a)} x {f(b_)}" for a, b_ in zip(x[x.notna()].head(4), w[x.notna()].head(4))]
        S[col] = [step(f"{wn}-weighted average of {base} over the {n} open loans where it is known",
                       f"sum({base} x {wn}) / sum({wn}) = ({' + '.join(terms)}{' + ...' if n > 4 else ''}) / {f(float(w[x.notna()].sum()) if n else None)}", v)]
        I[col] = [ctx.inp(f"{base} of {n} open loans", n, src, column=base), ctx.inp(f"{wn} weights", float(w[x.notna()].sum()) if n else None, src, column=wn)]

    def share(col, mask, denom_mask=None, weight=par):
        num = float(weight[mask].fillna(0).sum())
        den = float(weight[denom_mask].sum()) if denom_mask is not None else ssum(weight)
        C[col] = div(num, den)
        return num, den

    rules = {"pct_first_lien": (o["seniority"].isin(["FIRST_LIEN", "UNITRANCHE", "REVOLVER"]), "seniority in FIRST_LIEN, UNITRANCHE, REVOLVER"),
             "pct_floating_rate": (b("is_floating"), "is_floating"), "pct_covenant_lite": (b("covenant_lite"), "covenant_lite"),
             "pct_sponsor_backed": (b("sponsor_backed"), "sponsor_backed"), "pct_par_with_pik": (pd.to_numeric(o["pik_coupon"], errors="coerce") > 0, "pik_coupon > 0"),
             "watchlist_rate": (o["loan_status"] == "WATCHLIST", "loan_status = WATCHLIST"), "pct_rated_4_or_5": (pd.to_numeric(o["internal_risk_rating"], errors="coerce") >= 4, "internal_risk_rating >= 4"),
             "pct_in_covenant_breach": (pd.to_numeric(o["covenant_breach_flag"], errors="coerce") == 1, "covenant_breach_flag = 1"), "pct_downgraded_qoq": (b("is_downgrade"), "is_downgrade")}
    for col, (mask, desc) in rules.items():
        num, den = share(col, mask)
        S[col] = [step(f"Share of par with {desc}", f"{f(num)} / {f(den)} ({int(mask.sum())} of {len(o)} loans)", C[col])]
        I[col] = [ctx.inp(f"open loans ({desc})", int(mask.sum()), src, column="principal_outstanding")]
    num, den = share("pct_floors_in_the_money", b("floor_in_the_money"), b("is_floating"))
    S["pct_floors_in_the_money"] = [step("Par of floating loans whose floor binds / par of floating loans", f"{f(num)} / {f(den)}", C["pct_floors_in_the_money"])]
    I["pct_floors_in_the_money"] = [ctx.inp("floating-rate open loans", int(b("is_floating").sum()), src, column="floor_in_the_money")]
    ac = pd.to_numeric(o["amortized_cost"], errors="coerce")
    na = o["loan_status"] == "NON_ACCRUAL"
    C["non_accrual_rate_cost"] = div(float(ac[na].fillna(0).sum()), ssum(ac))
    C["non_accrual_rate_fv"] = div(float(fv[na].fillna(0).sum()), fvt)
    S["non_accrual_rate_cost"] = [step("Amortised cost of non-accrual loans / total amortised cost", f"{f(float(ac[na].sum()))} / {f(ssum(ac))}", C["non_accrual_rate_cost"])]
    S["non_accrual_rate_fv"] = [step("Fair value of non-accrual loans / total fair value", f"{f(float(fv[na].sum()))} / {f(fvt)}", C["non_accrual_rate_fv"])]
    I["non_accrual_rate_cost"] = I["non_accrual_rate_fv"] = [ctx.inp(f"non-accrual loans ({int(na.sum())})", int(na.sum()), src, column="loan_status")]
    pk = pd.to_numeric(o["pik_coupon"], errors="coerce")
    tc = pd.to_numeric(o["total_coupon"], errors="coerce")
    C["pik_income_share"] = div(ssum(par * pk), ssum(par * tc))
    S["pik_income_share"] = [step("PIK coupon income share", f"sum(par x pik_coupon) / sum(par x total_coupon) = {f(ssum(par * pk))} / {f(ssum(par * tc))}", C["pik_income_share"])]
    I["pik_income_share"] = [ctx.inp("open loans", len(o), src, column="pik_coupon")]
    dq = b("defaulted_this_quarter")
    C["defaulted_par_in_quarter"] = float(par[dq].fillna(0).sum())
    S["defaulted_par_in_quarter"] = [step("Par of loans that went on non-accrual this quarter", f"{listing(par[dq]) or '0'}", C["defaulted_par_in_quarter"])]
    I["defaulted_par_in_quarter"] = [ctx.inp(f"newly defaulted loans ({int(dq.sum())})", int(dq.sum()), src, column="principal_outstanding")]
    el = pd.to_numeric(o["expected_loss_1y"], errors="coerce")
    C["expected_loss_1y"] = ssum(el)
    C["expected_loss_rate"] = div(ssum(el), ssum(o["ead"]))
    S["expected_loss_1y"] = [step("Sum of loan 1-year expected losses (PD x LGD x EAD)", f"{listing(el)}", C["expected_loss_1y"])]
    S["expected_loss_rate"] = [step("Expected loss / exposure at default", f"{f(ssum(el))} / {f(ssum(o['ead']))}", C["expected_loss_rate"])]
    I["expected_loss_1y"] = I["expected_loss_rate"] = [ctx.inp("open loans", len(o), src, column="expected_loss_1y")]
    obl = o.groupby("borrower_id")["principal_outstanding"].sum().sort_values(ascending=False)
    obl = obl.reindex(sorted(obl.index, key=lambda k: (-obl[k], k)))
    C["top10_obligor_concentration"] = div(float(obl.head(10).sum()), tot)
    C["obligor_hhi"] = float(((obl / tot) ** 2).sum()) if tot else None
    S["top10_obligor_concentration"] = [step("Par of the 10 largest borrowers / total par (a borrower's facilities counted together)", f"({listing(obl.head(10))}) / {f(tot)}", C["top10_obligor_concentration"])]
    S["obligor_hhi"] = [step(f"Herfindahl index over {len(obl)} borrowers", "sum((borrower par / total par)^2) = " + " + ".join(f"{f(v / tot)}^2" for v in obl.head(5)) + (" + ..." if len(obl) > 5 else ""), C["obligor_hhi"])]
    I["top10_obligor_concentration"] = I["obligor_hhi"] = [ctx.inp(f"{len(obl)} borrowers", len(obl), src, column="principal_outstanding")]
    sect = o.groupby(o["sector"].astype(str))["principal_outstanding"].sum()
    w = sect / sect.sum() if sect.sum() else sect
    C["sector_hhi"] = float((w ** 2).sum()) if len(w) else None
    C["largest_sector_weight"] = float(w.max()) if len(w) else None
    S["sector_hhi"] = [step(f"Herfindahl index over {len(w)} sectors", " + ".join(f"{k} {f(v)}^2" for k, v in w.sort_values(ascending=False).items()), C["sector_hhi"])]
    S["largest_sector_weight"] = [step("Largest sector share of par", f"max sector weight = {f(C['largest_sector_weight'])} ({w.idxmax() if len(w) else '-'})", C["largest_sector_weight"])]
    I["sector_hhi"] = I["largest_sector_weight"] = [ctx.inp(f"{len(w)} sectors", len(w), src, column="sector")]
    for col, base in (("par_outstanding", "principal_outstanding"), ("amortized_cost", "amortized_cost"), ("fair_value", "fair_value"), ("unfunded_commitments", "unfunded_commitment"),
                      ("fair_value_usd", "fair_value_usd")):
        S[col] = [step(f"Sum of {base} over {len(o)} open loans", f"{listing(o[base])}", C[col])]
        I[col] = [ctx.inp(f"{base} of open loans", C[col], src, column=base)]
    S["wa_price"] = [step("Portfolio price = fair value / par x 100", f"{f(fvt)} / {f(tot)} x 100", C["wa_price"])]
    I["wa_price"] = I["fair_value"] + I["par_outstanding"]
    S["open_loan_count"] = [step("Open loans (PERFORMING, WATCHLIST, NON_ACCRUAL)", f"count = {len(o)}", len(o))]
    S["borrower_count"] = [step("Distinct borrowers", f"count(distinct borrower_id) = {C['borrower_count']}", C["borrower_count"])]
    I["open_loan_count"] = I["borrower_count"] = [ctx.inp("open loans", len(o), src, column="loan_id")]
    C["unrealized_gain_loss"] = sub(C["fair_value"], C["amortized_cost"])
    S["unrealized_gain_loss"] = [step("Fair value - amortised cost", f"{f(C['fair_value'])} - {f(C['amortized_cost'])}", C["unrealized_gain_loss"])]
    I["unrealized_gain_loss"] = I["fair_value"] + I["amortized_cost"]
    keep = ["loan_id", "borrower_id", "borrower_name", "sector", "seniority", "loan_status", "internal_risk_rating", "principal_outstanding", "par_weight", "fair_value", "fv_weight",
            "spread_bps", "total_coupon", "ytm", "net_leverage", "interest_coverage", "expected_loss_1y"]
    ctx.add_rows("loans", o[[c for c in keep if c in o.columns]], "gold", "loan_metrics_quarterly", note=f"Open loans of the fund at {as_of.date()} with their par and fair-value weights")
    # transactions in quarter
    tx = ctx.rows("transactions_in_quarter", "silver", "fact_loan_transaction", "fund_id = :f AND quarter_end = CAST(:d AS DATE)", {"f": fid, "d": d10(as_of)}, order="flow_date, transaction_id")
    tsrc = ctx.agg_source("silver", "fact_loan_transaction", tx)
    amt = pd.to_numeric(tx["amount"], errors="coerce").fillna(0)
    for col, mask, desc in (("realized_losses_in_quarter", tx["transaction_type"] == "WRITE_OFF", "WRITE_OFF"), ("recoveries_in_quarter", tx["transaction_type"] == "RECOVERY", "RECOVERY"),
                            ("income_received_in_quarter", tx["cash_flow_class"] == "INCOME", "cash_flow_class INCOME"), ("new_fundings_in_quarter", tx["cash_flow_class"] == "FUNDING", "cash_flow_class FUNDING"),
                            ("prepayments_in_quarter", tx["transaction_type"] == "PREPAYMENT", "PREPAYMENT")):
        C[col] = float(amt[mask].sum())
        S[col] = [step(f"Sum of {desc} amounts in the quarter", f"{listing(amt[mask]) or '0'}", C[col])]
        I[col] = [ctx.inp(f"{desc} transactions ({int(mask.sum())})", C[col], tsrc, column="amount")]
    # LTM: this quarter + the 3 previous rows of the fund's credit portfolio history
    # four calendar quarters ending at the as-of quarter (a missing quarter does not stretch the window)
    hist = ctx.rows("portfolio_history", "gold", "credit_portfolio_quarterly", "fund_id = :f AND as_of_date < CAST(:d AS DATE) AND as_of_date > CAST(:lo AS DATE)",
                    {"f": fid, "d": d10(as_of), "lo": d10(_ltm_start(as_of))}, order="as_of_date DESC", limit=3, cols="fund_id, as_of_date, par_outstanding, defaulted_par_in_quarter, realized_losses_in_quarter, prepayments_in_quarter")
    hist = hist.iloc[::-1]
    hsrc = ctx.agg_source("gold", "credit_portfolio_quarterly", hist)
    w4 = pd.concat([hist, pd.DataFrame([{"fund_id": fid, "as_of_date": as_of, "par_outstanding": tot, "defaulted_par_in_quarter": C["defaulted_par_in_quarter"],
                                         "realized_losses_in_quarter": C["realized_losses_in_quarter"], "prepayments_in_quarter": C["prepayments_in_quarter"]}])], ignore_index=True)
    avg_par = float(pd.to_numeric(w4["par_outstanding"], errors="coerce").mean())
    C["avg_par_ltm"] = avg_par
    S["avg_par_ltm"] = [step(f"Average par over the last {len(w4)} quarters", f"({listing(w4['par_outstanding'])}) / {len(w4)}", avg_par)]
    I["avg_par_ltm"] = [ctx.inp("par outstanding, prior quarters", None, hsrc, column="par_outstanding"), I["par_outstanding"][0]]
    for col, base in (("default_rate_ltm", "defaulted_par_in_quarter"), ("net_loss_rate_ltm", "realized_losses_in_quarter"), ("prepayment_rate_ltm", "prepayments_in_quarter")):
        s4 = ssum(w4[base])
        C[col] = div(s4, avg_par)
        S[col] = S["avg_par_ltm"] + [step(f"LTM {base} / average par", f"({listing(w4[base])}) / {f(avg_par)}", C[col])]
        I[col] = [ctx.inp(f"{base}, last {len(w4)} quarters", s4, hsrc, column=base)] + I["avg_par_ltm"]
    ctx.add_table("ltm_window", w4, "The 4-quarter window (3 prior quarters from credit_portfolio_quarterly + this quarter recomputed)")


def _ltm_start(as_of):
    """Exclusive lower bound of the four-calendar-quarter LTM window ending at as_of: the quarter end a year earlier."""
    return quarter_end(as_of - pd.DateOffset(months=12))


def rc_credit_attribution(ctx):
    r = ctx.row
    fid, as_of = r["fund_id"], ts(r["as_of_date"])
    pos = ctx.b.query("""SELECT as_of_date, sum(fair_value) AS fv, sum(amortized_cost) AS cost, count(*) AS loans FROM {silver}.fact_loan_position
                         WHERE fund_id = :f AND as_of_date <= CAST(:d AS DATE) GROUP BY as_of_date ORDER BY as_of_date DESC LIMIT 2""", {"f": fid, "d": d10(as_of)})
    lin = ctx.b.query("SELECT _source_feed, _source_file, _mapping_version FROM {silver}.fact_loan_position WHERE fund_id = :f AND as_of_date = CAST(:d AS DATE)", {"f": fid, "d": d10(as_of)})
    ctx.track_lineage("silver", "fact_loan_position", lin)
    psrc = ctx.agg_source("silver", "fact_loan_position", lin)
    tx = ctx.rows("transactions_in_quarter", "silver", "fact_loan_transaction", "fund_id = :f AND quarter_end = CAST(:d AS DATE)", {"f": fid, "d": d10(as_of)}, order="flow_date, transaction_id")
    tsrc = ctx.agg_source("silver", "fact_loan_transaction", tx)
    amt = pd.to_numeric(tx["amount"], errors="coerce").fillna(0)
    C, S, I = ctx.calc, ctx.steps, ctx.inputs
    C["fv"] = coalesce(fin(pos["fv"].iloc[0]), 0.0)
    C["cost"] = coalesce(fin(pos["cost"].iloc[0]), 0.0)
    C["begin_fv"] = coalesce(fin(pos["fv"].iloc[1]), 0.0) if len(pos) > 1 else None
    C["income"] = float(amt[tx["cash_flow_class"] == "INCOME"].sum())
    C["fundings"] = float(amt[tx["cash_flow_class"] == "FUNDING"].sum())
    C["principal_back"] = float(amt[tx["cash_flow_class"] == "PRINCIPAL"].sum())
    C["pik_income"] = float(amt[tx["transaction_type"] == "PIK_CAPITALIZATION"].sum())
    # GIPS day weights (as the fund NAV bridge): W = days from the flow to the quarter end / days in the quarter
    q_days = (as_of - prev_quarter_end(as_of)).days
    sign = np.where(tx["cash_flow_class"] == "FUNDING", 1.0, np.where(tx["cash_flow_class"] == "PRINCIPAL", -1.0, 0.0))
    wts = (as_of - pd.to_datetime(tx["flow_date"])).dt.days / q_days if len(tx) else pd.Series(dtype=float)
    wnf = float(np.sum(amt.values * sign * wts.values)) if len(tx) else 0.0
    C["avg_capital"] = add(C["begin_fv"], wnf)
    C["capital_gain_loss"] = add(C["fv"], -C["begin_fv"] if C["begin_fv"] is not None else None, -C["fundings"], C["principal_back"], -C["pik_income"])
    C["income_return"] = div(C["income"] + C["pik_income"], C["avg_capital"])
    C["capital_return"] = div(C["capital_gain_loss"], C["avg_capital"])
    C["total_gross_return"] = add(C["income_return"], C["capital_return"])
    pd_ = d10(pos["as_of_date"].iloc[1]) if len(pos) > 1 else "none"
    S.update({
        "fv": [step(f"Sum of loan fair values at {as_of.date()} ({int(pos['loans'].iloc[0])} positions)", f"{f(C['fv'])}", C["fv"])],
        "cost": [step("Sum of amortised cost", f"{f(C['cost'])}", C["cost"])],
        "begin_fv": [step(f"Fair value at the previous position date ({pd_})", f"{f(C['begin_fv'])}", C["begin_fv"])],
        "income": [step("Interest and fees received (cash_flow_class INCOME)", f"{listing(amt[tx['cash_flow_class'] == 'INCOME']) or '0'}", C["income"])],
        "fundings": [step("New fundings (FUNDING)", f"{listing(amt[tx['cash_flow_class'] == 'FUNDING']) or '0'}", C["fundings"])],
        "principal_back": [step("Principal repaid (PRINCIPAL)", f"{listing(amt[tx['cash_flow_class'] == 'PRINCIPAL']) or '0'}", C["principal_back"])],
        "avg_capital": [step("Modified Dietz average capital, GIPS day weights W = days to quarter end / days in quarter",
                             f"begin_fv + sum(W x (funding - principal)) = {f(C['begin_fv'])} + {f(wnf)} ({q_days}-day quarter)", C["avg_capital"])],
        "pik_income": [step("PIK interest capitalised (non-cash income, GAAP / ILPA)", f"{listing(amt[tx['transaction_type'] == 'PIK_CAPITALIZATION']) or '0'}", C["pik_income"])],
        "capital_gain_loss": [step("Capital gain / loss (capitalised PIK is income, so it is taken out)", f"fv - begin_fv - fundings + principal_back - pik_income = {f(C['fv'])} - {f(C['begin_fv'])} - {f(C['fundings'])} + {f(C['principal_back'])} - {f(C['pik_income'])}", C["capital_gain_loss"])],
        "income_return": [step("Income return (cash income + capitalised PIK)", f"(income + pik_income) / avg_capital = ({f(C['income'])} + {f(C['pik_income'])}) / {f(C['avg_capital'])}", C["income_return"])],
        "capital_return": [step("Capital return", f"capital_gain_loss / avg_capital = {f(C['capital_gain_loss'])} / {f(C['avg_capital'])}", C["capital_return"])],
        "total_gross_return": [step("Total gross return", f"{f(C['income_return'])} + {f(C['capital_return'])}", C["total_gross_return"])],
    })
    for k in ("fv", "cost", "begin_fv"):
        I[k] = [ctx.inp("loan positions", C[k], psrc, column="fair_value" if k != "cost" else "amortized_cost")]
    for k in ("income", "fundings", "principal_back", "pik_income"):
        I[k] = [ctx.inp(f"{k} transactions", C[k], tsrc, column="amount")]
    for k in ("avg_capital", "capital_gain_loss", "income_return", "capital_return", "total_gross_return"):
        I[k] = I["begin_fv"] + I["fundings"] + I["principal_back"] + I["income"] + I["pik_income"] + I["fv"]
    hist = ctx.rows("return_history", "gold", "credit_return_attribution_quarterly", "fund_id = :f AND as_of_date < CAST(:d AS DATE) AND as_of_date > CAST(:lo AS DATE)",
                    {"f": fid, "d": d10(as_of), "lo": d10(_ltm_start(as_of))}, order="as_of_date DESC", limit=3, cols="fund_id, as_of_date, income_return, capital_return, total_gross_return").iloc[::-1]
    hsrc = ctx.agg_source("gold", "credit_return_attribution_quarterly", hist)
    for k in ("income_return", "capital_return", "total_gross_return"):
        series = list(pd.to_numeric(hist[k], errors="coerce").dropna()) + ([C[k]] if C[k] is not None else [])
        C[f"{k}_ltm"] = float(np.exp(np.sum(np.log1p(series))) - 1) if series else None
        S[f"{k}_ltm"] = [step(f"Geometric link of {k} over the last {len(series)} quarters", " x ".join(f"(1 + {f(v)})" for v in series) + " - 1", C[f"{k}_ltm"])]
        I[f"{k}_ltm"] = [ctx.inp(f"{k}, prior quarters", None, hsrc, column=k)] + I[k][:2]


def rc_default_events(ctx):
    r = ctx.row
    lid = r["loan_id"]
    m = ctx.rows("loan_quarters", "gold", "loan_metrics_quarterly", "loan_id = :l AND defaulted_this_quarter", {"l": lid}, order="as_of_date", limit=1,
                 cols="loan_id, as_of_date, loan_status, principal_outstanding, net_leverage, interest_coverage, prev_rating, lgd, origination_date")
    at = ctx.one(m)
    msrc = ctx.single_source("gold", "loan_metrics_quarterly", m)
    ctx.track_lineage("silver", "fact_loan_position", ctx.b.query("SELECT _source_feed, _source_file, _mapping_version FROM {silver}.fact_loan_position WHERE loan_id = :l AND as_of_date = CAST(:d AS DATE)",
                                                                   {"l": lid, "d": d10(at.get("as_of_date"))}))
    tx = ctx.rows("resolution", "silver", "fact_loan_transaction", "loan_id = :l AND transaction_type IN ('RECOVERY', 'WRITE_OFF')", {"l": lid}, order="flow_date")
    tsrc = ctx.agg_source("silver", "fact_loan_transaction", tx)
    C, S, I = ctx.calc, ctx.steps, ctx.inputs
    C["default_date"] = d10(at.get("as_of_date"))
    for col, base in (("par_at_default", "principal_outstanding"), ("leverage_at_default", "net_leverage"), ("icr_at_default", "interest_coverage"),
                      ("rating_before_default", "prev_rating"), ("modelled_lgd", "lgd")):
        C[col] = fin(at.get(base))
        S[col] = [step(f"{base} in the first non-accrual quarter ({C['default_date']})", f"{col} = {f(C[col])}", C[col])]
        I[col] = [ctx.inp(f"{base} at default", C[col], msrc, column=base)]
    amt = pd.to_numeric(tx["amount"], errors="coerce")
    resolved = len(tx) > 0
    C["recovery_amount"] = float(amt[tx["transaction_type"] == "RECOVERY"].fillna(0).sum()) if resolved else None
    C["write_off_amount"] = float(amt[tx["transaction_type"] == "WRITE_OFF"].fillna(0).sum()) if resolved else None
    res_date = pd.to_datetime(tx["flow_date"]).max() if resolved else None
    C["resolution_date"] = d10(res_date)
    C["is_resolved"] = resolved
    C["recovery_rate"] = div(C["recovery_amount"], C["par_at_default"]) if resolved else None
    C["realized_lgd"] = None if C["recovery_rate"] is None else 1 - C["recovery_rate"]
    mtr = M.months_between(res_date, at.get("as_of_date")) if resolved else None
    C["months_to_resolution"] = mtr
    C["months_from_origination_to_default"] = M.months_between(at.get("as_of_date"), at.get("origination_date"))
    S["recovery_amount"] = [step("Recovery cash received", f"{listing(amt[tx['transaction_type'] == 'RECOVERY']) or '0'}", C["recovery_amount"])]
    S["write_off_amount"] = [step("Par written off", f"{listing(amt[tx['transaction_type'] == 'WRITE_OFF']) or '0'}", C["write_off_amount"])]
    S["is_resolved"] = [step("Resolved = a RECOVERY or WRITE_OFF transaction exists", f"{len(tx)} resolution transaction(s)", resolved)]
    S["recovery_rate"] = [step("Recovery rate", f"recovery_amount / par_at_default = {f(C['recovery_amount'])} / {f(C['par_at_default'])}", C["recovery_rate"])]
    S["realized_lgd"] = S["recovery_rate"] + [step("Realised LGD", f"1 - {f(C['recovery_rate'])}", C["realized_lgd"])]
    S["months_to_resolution"] = [step("Months from default to the last resolution transaction", f"months_between({d10(res_date)}, {C['default_date']})", mtr)]
    S["months_from_origination_to_default"] = [step("Months from origination to default", f"months_between({C['default_date']}, {d10(at.get('origination_date'))})", C["months_from_origination_to_default"])]
    for k in ("recovery_amount", "write_off_amount", "is_resolved", "months_to_resolution"):
        I[k] = [ctx.inp("resolution transactions", len(tx), tsrc, column="amount")]
    I["recovery_rate"] = I["realized_lgd"] = I["recovery_amount"] + I["par_at_default"]
    I["months_from_origination_to_default"] = [ctx.inp("origination_date", d10(at.get("origination_date")), msrc, column="origination_date")]


def rc_vintage_curve(ctx):
    r = ctx.row
    sub_s, vint, q = r["sub_strategy"], int(r["origination_vintage"]), int(r["quarters_since_origination"])
    lf = ctx.b.query("""SELECT lf.loan_id, lf.commitment_amount, lf.origination_date, lf._source_feed, lf._source_file, lf._mapping_version
                        FROM {silver}.dim_loan_facility lf JOIN {silver}.dim_fund f ON f.fund_id = lf.fund_id AND f.__END_AT IS NULL
                        WHERE f.sub_strategy = :s AND lf.origination_vintage = :v""", {"s": sub_s, "v": vint})
    ctx.track_lineage("silver", "dim_loan_facility", lf)
    from pmapp.backends import in_clause

    clause, params = in_clause("l", list(lf["loan_id"]))
    ev = ctx.b.query(f"SELECT loan_id, default_date, par_at_default, write_off_amount, months_from_origination_to_default FROM {{gold}}.credit_default_events WHERE loan_id IN {clause}", params)
    ev["q_since"] = np.ceil(pd.to_numeric(ev["months_from_origination_to_default"]) / 3).astype("Int64") if len(ev) else []
    upto = ev[(ev["q_since"] <= q) & (ev["q_since"] >= 1)] if len(ev) else ev
    C, S, I = ctx.calc, ctx.steps, ctx.inputs
    C["originated_commitment"] = ssum(lf["commitment_amount"])
    C["loans_originated"] = int(len(lf))
    inq = ev[ev["q_since"] == q] if len(ev) else ev
    C["defaulted_par"] = float(pd.to_numeric(inq["par_at_default"]).sum()) if len(inq) else 0.0
    C["net_loss"] = float(pd.to_numeric(inq["write_off_amount"]).fillna(0).sum()) if len(inq) else 0.0
    C["defaults"] = int(len(inq))
    C["cumulative_defaults"] = int(len(upto))
    C["cumulative_default_rate"] = div(float(pd.to_numeric(upto["par_at_default"]).sum()) if len(upto) else 0.0, C["originated_commitment"])
    C["cumulative_net_loss_rate"] = div(float(pd.to_numeric(upto["write_off_amount"]).fillna(0).sum()) if len(upto) else 0.0, C["originated_commitment"])
    ctx.add_table("defaults_in_vintage", ev, f"Defaults of {sub_s} loans originated in {vint}, with quarters since origination (ceil(months / 3))")
    lsrc = ctx.agg_source("silver", "dim_loan_facility", lf)
    esrc = ctx.agg_source("gold", "credit_default_events", ev)
    S.update({
        "originated_commitment": [step(f"Commitments of the {len(lf)} {sub_s} loans originated in {vint}", f"{listing(lf['commitment_amount'])}", C["originated_commitment"])],
        "loans_originated": [step("Loans originated in the vintage", f"count = {len(lf)}", len(lf))],
        "defaulted_par": [step(f"Par at default of loans defaulting in quarter {q} since origination", f"{listing(inq['par_at_default']) if len(inq) else '0'}", C["defaulted_par"])],
        "net_loss": [step(f"Write-offs of loans defaulting in quarter {q}", f"{listing(inq['write_off_amount']) if len(inq) else '0'}", C["net_loss"])],
        "defaults": [step(f"Defaults in quarter {q}", f"count = {len(inq)}", len(inq))],
        "cumulative_defaults": [step(f"Defaults up to quarter {q}", f"count = {len(upto)}", len(upto))],
        "cumulative_default_rate": [step(f"Cumulative defaulted par up to quarter {q} / originated commitment", f"{f(float(pd.to_numeric(upto['par_at_default']).sum()) if len(upto) else 0.0)} / {f(C['originated_commitment'])}", C["cumulative_default_rate"])],
        "cumulative_net_loss_rate": [step(f"Cumulative write-offs up to quarter {q} / originated commitment", f"{f(float(pd.to_numeric(upto['write_off_amount']).fillna(0).sum()) if len(upto) else 0.0)} / {f(C['originated_commitment'])}", C["cumulative_net_loss_rate"])],
    })
    for k in C:
        I[k] = [ctx.inp(f"{len(lf)} loans originated", C["originated_commitment"], lsrc, column="commitment_amount"), ctx.inp(f"{len(ev)} defaults", len(ev), esrc, column="par_at_default")]


def rc_rating_migration(ctx):
    r = ctx.row
    p = ctx.b.query("SELECT loan_id, as_of_date, internal_risk_rating, loan_status, principal_outstanding FROM {silver}.fact_loan_position ORDER BY loan_id, as_of_date")
    ctx.track_lineage("silver", "fact_loan_position", ctx.b.query("SELECT _source_feed, _source_file, _mapping_version FROM {silver}.fact_loan_position LIMIT 200"))
    p["as_of_date"] = pd.to_datetime(p["as_of_date"])
    st = np.where(p["loan_status"].isin(["NON_ACCRUAL", "RESOLVED_LOSS", "RESOLVED_RESTRUCTURED"]), "DEFAULT",
                  np.where(p["loan_status"] == "REPAID", "REPAID", p["internal_risk_rating"].map(lambda v: None if nz(v) is None else str(int(v)))))
    p["state"] = st
    g = p.groupby("loan_id")["state"]
    p["state_4q_later"] = g.shift(-4).where(g.shift(-4).notna(), g.transform(lambda x: x.iloc[-1]))
    s = p[p["state"].isin(["1", "2", "3", "4", "5"]) & (p["as_of_date"].dt.month == 12)].copy()
    s["from_year"] = s["as_of_date"].dt.year
    fy = nz(r.get("from_year"))
    pool = s if fy is None else s[s["from_year"] == int(fy)]
    grp = pool[pool["state"] == str(r["from_rating"])]
    hit = grp[grp["state_4q_later"].astype(str) == str(r["to_state"])]
    C, S, I = ctx.calc, ctx.steps, ctx.inputs
    C["loan_count"] = int(len(hit))
    C["par"] = ssum(hit["principal_outstanding"])
    C["transition_probability"] = div(len(hit), len(grp))
    C["is_pooled_all_years"] = fy is None
    span = "all years pooled" if fy is None else f"December {int(fy)}"
    S["loan_count"] = [step(f"Loans rated {r['from_rating']} at {span} whose state 4 quarters later is {r['to_state']}", f"count = {len(hit)}", len(hit))]
    S["par"] = [step("Their par at the start", f"{listing(hit['principal_outstanding'])}", C["par"])]
    S["transition_probability"] = [step(f"Share of the {len(grp)} loans rated {r['from_rating']} ({span}) that moved to {r['to_state']}", f"{len(hit)} / {len(grp)}", C["transition_probability"])]
    S["is_pooled_all_years"] = [step("Pooled row (from_year NULL) covers every year", f"from_year = {fy}", fy is None)]
    ctx.add_table("transitions", grp.groupby("state_4q_later").size().rename("loans").reset_index(), f"All transitions from rating {r['from_rating']} ({span}); state = rating, DEFAULT or REPAID 4 quarters later")
    src = ctx.agg_source("silver", "fact_loan_position", hit)
    for k in C:
        I[k] = [ctx.inp(f"loan positions rated {r['from_rating']} ({span})", len(grp), src, column="internal_risk_rating")]


def rc_lp_forecast(ctx):
    r = ctx.row
    fc = ctx.one(ctx.rows("fund_forecast", "gold", "fund_cash_flow_forecast", "fund_id = :f AND forecast_quarter_end = CAST(:d AS DATE)", {"f": r["fund_id"], "d": d10(r["forecast_quarter_end"])}))
    fsrc = ctx.single_source("gold", "fund_cash_flow_forecast", ctx.rows_df("fund_forecast"))
    cm_df = ctx.rows("commitment", "silver", "fact_commitment", "investor_id = :i AND fund_id = :f", {"i": r["investor_id"], "f": r["fund_id"]})
    cm = ctx.one(cm_df)
    fund = _fund(ctx, r["fund_id"])
    fx = ctx.rows("fx", "silver", "market_fx_rate_monthly", "currency = :c", {"c": fund.get("fund_currency")}, order="month_end DESC", limit=1)
    spot = nz(fx["spot_rate"].iloc[0]) if len(fx) else None
    share = mul(div(nz(cm.get("commitment_amount")), nz(fund.get("fund_size"))), spot)
    C, S, I = ctx.calc, ctx.steps, ctx.inputs
    base = [step("LP share of the fund forecast in USD", f"commitment_amount / fund_size x latest spot = {f(cm.get('commitment_amount'))} / {f(fund.get('fund_size'))} x {f(spot)}", share)]
    ins = [ctx.inp("commitment_amount", cm.get("commitment_amount"), ctx.single_source("silver", "fact_commitment", cm_df), column="commitment_amount"),
           ctx.inp("fund_size", fund.get("fund_size"), ctx.single_source("silver", "dim_fund", ctx.rows_df("fund")), column="fund_size"),
           ctx.inp(f"latest {fund.get('fund_currency')}/USD spot", spot, ctx.single_source("silver", "market_fx_rate_monthly", fx), column="spot_rate")]
    for col, src_col in (("projected_call_usd", "contribution"), ("projected_distribution_usd", "distribution"), ("projected_nav_usd", "nav"), ("projected_unfunded_usd", "unfunded")):
        C[col] = mul(nz(fc.get(src_col)), share)
        S[col] = base + [step(f"Fund-level forecast {src_col} x LP share", f"{f(fc.get(src_col))} x {f(share)}", C[col])]
        I[col] = [ctx.inp(f"fund forecast {src_col}", fc.get(src_col), fsrc, column=src_col)] + ins


def rc_fund_forecast(ctx):
    r = ctx.row
    fid, h = r["fund_id"], int(r["horizon_q"])
    fund = _fund(ctx, fid)
    prev = ctx.rows("previous_forecast_quarter", "gold", "fund_cash_flow_forecast", "fund_id = :f AND horizon_q = :h", {"f": fid, "h": h - 1}) if h > 1 else None
    C, S, I = ctx.calc, ctx.steps, ctx.inputs
    fsrc = ctx.single_source("silver", "dim_fund", ctx.rows_df("fund"))
    if prev is not None and len(prev):
        p = ctx.one(prev)
        psrc = ctx.single_source("gold", "fund_cash_flow_forecast", prev)
        pi_prev, age_prev = nz(p.get("paid_in")), nz(p.get("age_quarters"))
        lab = f"previous forecast quarter (horizon {h - 1})"
    else:
        st = ctx.one(ctx.rows("state", "gold", "fund_performance_quarterly", "fund_id = :f AND as_of_date = CAST(:d AS DATE) AND currency_basis = 'LOCAL' AND benchmark_code = primary_benchmark",
                              {"f": fid, "d": d10(r["as_of_date"])}))
        psrc = ctx.single_source("gold", "fund_performance_quarterly", ctx.rows_df("state"))
        pi_prev = nz(st.get("paid_in"))
        age_m = M.months_between(r["as_of_date"], fund.get("first_close_date"))
        age_prev = int((pd.Timestamp(r["as_of_date"]) - pd.Timestamp(fund.get("first_close_date"))).days // 91 + 1)
        lab = f"actual state at {d10(r['as_of_date'])} (age = days since first close // 91 + 1 = {age_prev}; months {f(age_m)})"
    contrib = nz(r.get("contribution"))
    C["paid_in"] = add(pi_prev, contrib)
    C["unfunded"] = None if C["paid_in"] is None else max(float(fund.get("fund_size")) - C["paid_in"], 0.0)
    C["age_quarters"] = None if age_prev is None else int(age_prev) + 1
    S["paid_in"] = [step(f"Paid-in = {lab} paid-in + projected contribution", f"{f(pi_prev)} + {f(contrib)}", C["paid_in"])]
    S["unfunded"] = S["paid_in"] + [step("Unfunded = max(fund size - paid-in, 0)", f"max({f(fund.get('fund_size'))} - {f(C['paid_in'])}, 0)", C["unfunded"])]
    S["age_quarters"] = [step("Fund age one quarter later", f"{f(age_prev)} + 1", C["age_quarters"])]
    I["paid_in"] = [ctx.inp(f"paid_in, {lab}", pi_prev, psrc, column="paid_in"), ctx.inp("projected contribution", contrib, ctx.derived("contribution"), column="contribution")]
    I["unfunded"] = I["paid_in"] + [ctx.inp("fund_size", fund.get("fund_size"), fsrc, column="fund_size")]
    I["age_quarters"] = [ctx.inp(f"age, {lab}", age_prev, psrc, column="age_quarters")]
    ctx.notes.append("contribution, distribution and nav come from the Takahashi-Alexander model calibrated per sub-strategy (notebook 30 / tools/build_local_app_data.py): "
                     "C_t = RC_t x (commitment - paid_in_{t-1}); D_t = RD_t x NAV_{t-1} x (1 + G); NAV_t = NAV_{t-1} x (1 + G) + C_t - D_t. "
                     "The calibrated parameters are not stored in gold, so those three columns are explained from the model, not re-derived here.")


def rc_pd_predictions(ctx):
    r = ctx.row
    lm = ctx.one(ctx.rows("loan_quarter", "gold", "loan_metrics_quarterly", "loan_id = :l AND as_of_date = CAST(:d AS DATE)", {"l": r["loan_id"], "d": d10(r["as_of_date"])},
                          cols="loan_id, as_of_date, loan_status, internal_risk_rating, seniority, principal_outstanding, unfunded_commitment, is_open, pd_1y, lgd, ead"))
    msrc = ctx.single_source("gold", "loan_metrics_quarterly", ctx.rows_df("loan_quarter"))
    C, S, I = ctx.calc, ctx.steps, ctx.inputs
    for col, base in (("lgd", "lgd"), ("ead", "ead"), ("rating_based_pd_1y", "pd_1y")):
        C[col] = fin(lm.get(base))
        S[col] = [step(f"{base} of the loan quarter (loan_metrics_quarterly)", f"{col} = {f(C[col])}", C[col])]
        I[col] = [ctx.inp(base, C[col], msrc, column=base)]
    mp = nz(r.get("model_pd_4q"))
    C["model_expected_loss"] = mul(mp, C["lgd"], C["ead"])
    S["model_expected_loss"] = [step("Model expected loss", f"model_pd_4q x lgd x ead = {f(mp)} x {f(C['lgd'])} x {f(C['ead'])}", C["model_expected_loss"])]
    I["model_expected_loss"] = [ctx.inp("model_pd_4q", mp, ctx.derived("model_pd_4q (MLflow champion model score)"), column="model_pd_4q"), I["lgd"][0], I["ead"][0]]
    hist = ctx.rows("positions", "silver", "fact_loan_position", "loan_id = :l", {"l": r["loan_id"]}, order="as_of_date",
                    cols="loan_id, as_of_date, loan_status, internal_risk_rating, principal_outstanding, _source_feed, _source_file, _mapping_version")
    end = pd.to_datetime(ctx.b.query("SELECT max(as_of_date) AS d FROM {gold}.loan_metrics_quarterly")["d"].iloc[0])
    hist["as_of_date"] = pd.to_datetime(hist["as_of_date"])
    dd = hist.loc[hist["loan_status"] == "NON_ACCRUAL", "as_of_date"]
    ddate = dd.min() if len(dd) else None
    a = pd.Timestamp(r["as_of_date"])
    horizon = a + pd.offsets.QuarterEnd(4)
    lab = int(ddate is not None and a < ddate <= horizon)
    C["default_next_4q"] = lab
    C["is_labelled"] = bool(horizon <= end or lab == 1)
    hsrc = ctx.agg_source("silver", "fact_loan_position", hist)
    S["default_next_4q"] = [step("Label: first non-accrual date within the next 4 quarter ends", f"first NON_ACCRUAL = {d10(ddate)}; window ({a.date()}, {horizon.date()}]", lab)]
    S["is_labelled"] = [step("Labelled when the 4-quarter window ends on or before the last data date, or a default was observed", f"{horizon.date()} <= {end.date()} or label = 1", C["is_labelled"])]
    I["default_next_4q"] = I["is_labelled"] = [ctx.inp("loan position history", len(hist), hsrc, column="loan_status")]
    ctx.notes.append("model_pd_4q is the score of the gradient-boosted default model (time-split validated, notebook 31 / tools/build_local_app_data.py) on the loan's features "
                     "at the as-of date; it is not re-derived here.")


RECOMPUTERS = {
    "fund_performance_quarterly": rc_fund_performance,
    "fund_gross_performance_quarterly": rc_fund_gross,
    "fund_gross_to_net": rc_fund_gross_to_net,
    "investment_performance_quarterly": rc_investment_quarterly,
    "investment_performance_current": rc_investment_current,
    "loan_performance_quarterly": rc_loan_performance,
    "lp_fund_performance_quarterly": rc_lp_fund,
    "lp_portfolio_performance_quarterly": rc_lp_portfolio,
    "fund_nav_bridge_quarterly": rc_nav_bridge,
    "fund_peer_ranking": rc_peer_ranking,
    "fund_cash_flow_jcurve": rc_jcurve,
    "firm_aum_quarterly": rc_firm_aum,
    "nav_restatement_analysis": rc_restatement,
    "portfolio_company_kpis_quarterly": rc_company_kpis,
    "fund_portfolio_risk": rc_portfolio_risk,
    "fund_exposure_quarterly": rc_fund_exposure,
    "lp_look_through_exposure": rc_lp_look_through,
    "lp_liquidity_quarterly": rc_lp_liquidity,
    "loan_metrics_quarterly": rc_loan_metrics,
    "covenant_monitoring": rc_covenant,
    "credit_portfolio_quarterly": rc_credit_portfolio,
    "credit_return_attribution_quarterly": rc_credit_attribution,
    "credit_default_events": rc_default_events,
    "credit_vintage_loss_curve": rc_vintage_curve,
    "credit_rating_migration": rc_rating_migration,
    "lp_cash_flow_forecast": rc_lp_forecast,
    "fund_cash_flow_forecast": rc_fund_forecast,
    "loan_pd_predictions": rc_pd_predictions,
}

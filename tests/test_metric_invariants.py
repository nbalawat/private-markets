"""Gold-layer invariants over a built warehouse.

Every gold column listed in model/metrics.yaml is named explicitly in at least one
check below (see ``test_registry_coverage``). Check types:

* identity / ratio   - column equals its formula recomputed from the same row
* aggregate          - column equals a sum / count / weighted average recomputed
                       from loan-, deal-, LP- or fund-level gold or silver rows
* flag               - boolean / 0-1 column equals its defining condition row-wise
* input              - column equals the silver (conformed source) value, with
                       FX / units / sign as documented in model/glossary.yaml
* recompute          - IRR / PME / yield family recomputed from silver cash flows
                       with the independent reference implementation in
                       tests/metric_reference.py

Warehouse: env PM_WAREHOUSE (default <repo>/.local_warehouse), layout
<schema>.db/<table>/**/*.parquet. The module is skipped when the warehouse is
absent. Checks for confirmed engine bugs are xfail(strict=True, reason="BUG: ...");
documented convention differences are xfail(strict=True, reason="CONVENTION: ...").
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

import metric_reference as R

REPO = Path(__file__).resolve().parents[1]
WAREHOUSE = Path(os.environ.get("PM_WAREHOUSE", REPO / ".local_warehouse"))

duckdb = pytest.importorskip("duckdb")
if not (WAREHOUSE / "gold.db").exists():
    pytest.skip(f"no warehouse at {WAREHOUSE}", allow_module_level=True)

REL = 1e-9  # default relative tolerance (relative to max(1, |expected|))
# EAD credit conversion factor on undrawn commitments: client parameter (clients/<client>/client.yaml undrawn_ccf, default 40%)
_CLIENT_PARAMS = yaml.safe_load((REPO / "clients" / os.environ.get("PM_CLIENT", "halcyon_crest") / "client.yaml").read_text()).get("parameters", {})
UNDRAWN_CCF = float(_CLIENT_PARAMS.get("undrawn_ccf", _CLIENT_PARAMS.get("revolver_ccf", 0.4)))
# fund transaction subtypes that move capital between LPs: LP-level only, excluded from fund-level flows (glossary)
EQ_SQL = ", ".join(f"'{x}'" for x in ("EQUALIZATION", "EQUALIZATION_RETURN", "EQUALIZATION_INTEREST", "TRANSFER_IN", "TRANSFER_OUT"))


# =========================================================================== connection
@pytest.fixture(scope="module")
def con():
    c = duckdb.connect()
    for sdir in sorted(WAREHOUSE.glob("*.db")):
        schema = sdir.name[:-3]
        c.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
        for tdir in sorted(p for p in sdir.iterdir() if p.is_dir()):
            if not any(tdir.rglob("*.parquet")):
                continue
            c.execute(
                f'CREATE VIEW "{schema}"."{tdir.name}" AS SELECT * FROM read_parquet('
                f"'{tdir}/**/*.parquet', hive_partitioning=true, union_by_name=true)"
            )
    # numeric equality treating NULL and NaN as the same "missing" value
    c.execute(
        """CREATE MACRO feq(a, b, t) AS (
             ((a IS NULL OR isnan(a::DOUBLE)) AND (b IS NULL OR isnan(b::DOUBLE)))
             OR coalesce(a::DOUBLE = b::DOUBLE, false)
             OR coalesce(abs(a::DOUBLE - b::DOUBLE) <= t * greatest(1.0, abs(b::DOUBLE)), false))"""
    )
    # Spark months_between(d1, d2) on dates
    c.execute(
        """CREATE MACRO mb(d1, d2) AS (
             (year(d1::DATE) - year(d2::DATE)) * 12 + month(d1::DATE) - month(d2::DATE)
             + CASE WHEN day(d1::DATE) = day(d2::DATE)
                      OR (d1::DATE = last_day(d1::DATE) AND d2::DATE = last_day(d2::DATE)) THEN 0
                    ELSE (day(d1::DATE) - day(d2::DATE)) / 31.0 END)"""
    )
    c.execute("CREATE MACRO nz(x) AS CASE WHEN x IS NULL OR isnan(x::DOUBLE) THEN NULL ELSE x END")
    c.execute("CREATE MACRO sdiv(a, b) AS CASE WHEN b IS NULL OR b = 0 THEN NULL ELSE a / b END")
    # month-end spot FX (USD per unit), USD rows present in silver
    c.execute("CREATE VIEW fx AS SELECT currency, month_end, spot_rate, average_rate FROM silver.market_fx_rate_monthly")
    # fund-level cash flows: equalisation legs are LP-to-LP reallocations and are excluded from fund metrics (glossary)
    c.execute(f"""CREATE VIEW fcf AS SELECT * FROM silver.fact_fund_cash_flow
                  WHERE coalesce(transaction_subtype NOT IN ({EQ_SQL}), true)""")
    # LP rows that are not fund cash flows: equalisation legs and LP-to-LP secondary transfers
    c.execute(f"""CREATE VIEW lp_nonfund AS SELECT * FROM silver.fact_investor_cash_flow
                  WHERE transaction_subtype IN ({EQ_SQL})""")
    # LP cash flows used for LP returns: equalisation interest (paid outside the commitment) is excluded (ILPA template FAQ)
    c.execute("""CREATE VIEW lp_ret AS SELECT * FROM silver.fact_investor_cash_flow
                  WHERE coalesce(transaction_subtype <> 'EQUALIZATION_INTEREST', true)""")
    # economic liquidation date of wound-up funds (current status LIQUIDATED or term ended within the data): quarter end of the
    # last fund-level cash flow or, if later, the first quarter end after the last positive NAV. The SCD2 __START_AT of the
    # LIQUIDATED version is the snapshot load date, not the economic date. Uncalled commitments are released from then on.
    c.execute("""CREATE VIEW liq AS
                 WITH cur AS (SELECT fund_id, fund_status, term_end_date FROM silver.dim_fund WHERE "__END_AT" IS NULL),
                      lf AS (SELECT fund_id, max(flow_date) AS f FROM fcf GROUP BY ALL),
                      lp AS (SELECT fund_id, max(period_end_date) p FROM silver.fact_fund_nav WHERE net_asset_value > 0 GROUP BY ALL)
                 SELECT cur.fund_id,
                        greatest(last_day(make_date(year(lf.f), quarter(lf.f) * 3, 1)),
                                 coalesce(last_day(make_date(year(lp.p + 1), quarter(lp.p + 1) * 3, 1)), last_day(make_date(year(lf.f), quarter(lf.f) * 3, 1))))
                          AS liquidated_from
                 FROM cur JOIN lf USING (fund_id) LEFT JOIN lp USING (fund_id)
                 WHERE cur.fund_status = 'LIQUIDATED' OR cur.term_end_date <= (SELECT max(period_end_date) FROM silver.fact_fund_nav)""")
    yield c
    c.close()


def rows(con, sql: str) -> pd.DataFrame:
    return con.sql(sql).df()


# =========================================================================== check table
@dataclass
class Check:
    id: str
    table: str  # gold table the checked columns live in
    columns: tuple[str, ...]  # gold columns verified by this check (named explicitly)
    sql: str  # SELECT returning the *violating* rows
    mark: object = None
    note: str = ""


CHECKS: list[Check] = []


def add(id, table, columns, sql, mark=None, note=""):
    CHECKS.append(Check(id, table, tuple(columns.split()) if isinstance(columns, str) else tuple(columns), sql, mark, note))


def formulas(table: str, exprs: dict[str, str], where: str = "TRUE", tol: float = REL, src: str | None = None, prefix="f"):
    """One check per column: gold column == expression evaluated on the same row."""
    src = src or f"gold.{table}"
    for col, expr in exprs.items():
        add(f"{prefix}:{table}.{col}", table, (col,), f"SELECT * FROM {src} WHERE ({where}) AND NOT feq({col}, ({expr}), {tol})")


def exact(table: str, exprs: dict[str, str], where: str = "TRUE", src: str | None = None, prefix="x"):
    """One check per column: gold column IS NOT DISTINCT FROM expression (flags, ints, strings, dates)."""
    src = src or f"gold.{table}"
    for col, expr in exprs.items():
        add(f"{prefix}:{table}.{col}", table, (col,), f"SELECT * FROM {src} WHERE ({where}) AND {col} IS DISTINCT FROM ({expr})")


def bug(reason):
    return pytest.mark.xfail(strict=True, reason="BUG: " + reason)


def convention(reason):
    return pytest.mark.xfail(strict=True, reason="CONVENTION: " + reason)


# --------------------------------------------------------------------------- since-inception families
SI_TABLES_NET = ["fund_performance_quarterly", "lp_fund_performance_quarterly", "lp_portfolio_performance_quarterly"]
for t in SI_TABLES_NET:
    formulas(t, {
        "total_value": "distributed + nav",
        "net_gain": "total_value - paid_in",
        "tvpi": "sdiv(total_value, paid_in)",
        "dpi": "sdiv(distributed, paid_in)",
        "rvpi": "sdiv(nav, paid_in)",
        "pic": "sdiv(paid_in, commitment)",
        "exposure": "nav + coalesce(nz(unfunded), 0)",
        "irr_excess_vs_ln_pme": "irr - ln_pme_irr",
        "direct_alpha_continuous": "ln(1 + direct_alpha)",
        "years_since_first_flow": "date_diff('day', first_cash_flow_date, as_of_date) / 365.0",
        "years_to_breakeven": "date_diff('day', first_cash_flow_date, breakeven_date) / 365.0",
    })
    add(f"i:{t}.tvpi=dpi+rvpi", t, "tvpi dpi rvpi", f"SELECT * FROM gold.{t} WHERE paid_in > 0 AND NOT feq(tvpi, dpi + rvpi, 1e-12)")
    add(f"i:{t}.ks_pme~direct_alpha", t, "ks_pme direct_alpha",
        f"SELECT * FROM gold.{t} WHERE nz(direct_alpha) IS NOT NULL AND nz(ks_pme) IS NOT NULL AND abs(ks_pme - 1) > 1e-9 AND (direct_alpha > 0) <> (ks_pme > 1)")
    add(f"i:{t}.trough", t, "trough_net_cash_flow trough_date breakeven_date",
        f"SELECT * FROM gold.{t} WHERE trough_net_cash_flow > 1e-6 OR breakeven_date < trough_date OR trough_date > as_of_date OR breakeven_date > as_of_date")
    add(f"i:{t}.capital_duration_years", t, "capital_duration_years",
        f"SELECT * FROM gold.{t} WHERE capital_duration_years < 0 OR capital_duration_years > years_since_first_flow + 1e-9")
    add(f"i:{t}.pme_plus_lambda", t, "pme_plus_lambda ln_pme_nav",
        # lambda = (FV(C) - NAV)/FV(D) and LN NAV = FV(C) - FV(D)  =>  lambda*FV(D) = LN_NAV + FV(D) - NAV  (no index needed)
        f"SELECT * FROM gold.{t} WHERE distributed > 0 AND nz(pme_plus_lambda) IS NULL AND nz(ks_pme) IS NOT NULL")
    # reliable only with a defined lambda in [0, 10] (no distributions: lambda undefined -> not reliable)
    exact(t, {"pme_plus_reliable": "coalesce(nz(pme_plus_lambda) BETWEEN 0 AND 10, false)"})
    add(f"i:{t}.pme_plus_irr_null_when_unreliable", t, "pme_plus_irr pme_plus_reliable",
        f"SELECT * FROM gold.{t} WHERE pme_plus_reliable = false AND nz(pme_plus_irr) IS NOT NULL")

IP_TABLES = ["investment_performance_quarterly", "investment_performance_current"]
for t in IP_TABLES:
    formulas(t, {
        "total_value": "realized_proceeds + unrealized_value",
        "net_gain": "total_value - invested_capital",
        "gross_moic": "sdiv(total_value, invested_capital)",
        "dpi": "sdiv(realized_proceeds, invested_capital)",
        "rvpi": "sdiv(unrealized_value, invested_capital)",
        "exposure": "unrealized_value",  # no commitment at deal level -> exposure = residual value
        "irr_excess_vs_ln_pme": "gross_irr - ln_pme_irr",
        "direct_alpha_continuous": "ln(1 + direct_alpha)",
        "years_since_first_flow": "date_diff('day', first_cash_flow_date, as_of_date) / 365.0",
        "years_to_breakeven": "date_diff('day', first_cash_flow_date, breakeven_date) / 365.0",
    })
    add(f"i:{t}.trough", t, "trough_net_cash_flow trough_date breakeven_date capital_duration_years",
        f"SELECT * FROM gold.{t} WHERE trough_net_cash_flow > 1e-6 OR breakeven_date < trough_date OR capital_duration_years < 0")
    add(f"i:{t}.ks_pme~direct_alpha", t, "ks_pme direct_alpha",
        f"SELECT * FROM gold.{t} WHERE nz(direct_alpha) IS NOT NULL AND nz(ks_pme) IS NOT NULL AND abs(ks_pme - 1) > 1e-9 AND (direct_alpha > 0) <> (ks_pme > 1)")

# --- fund performance: inputs / aggregates from silver
FP_SRC = """
WITH f AS (SELECT * FROM gold.fund_performance_quarterly),
cf AS (SELECT f.fund_id, f.as_of_date, f.currency_basis, f.benchmark_code,
              sum(CASE WHEN f.currency_basis = 'USD' THEN c.contribution_usd ELSE c.contribution END) pi,
              sum(CASE WHEN f.currency_basis = 'USD' THEN c.distribution_usd ELSE c.distribution END) di,
              sum(CASE WHEN NOT c.recallable THEN 0 WHEN f.currency_basis = 'USD' THEN c.distribution_usd ELSE c.distribution END) rc,
              count(c.fund_id) n, min(c.flow_date) first_flow
       FROM f LEFT JOIN fcf c ON c.fund_id = f.fund_id AND c.flow_date <= f.as_of_date
       GROUP BY ALL),
nv AS (SELECT f.fund_id, f.as_of_date, arg_max(n.net_asset_value, n.period_end_date) nav
       FROM (SELECT DISTINCT fund_id, as_of_date FROM f) f JOIN silver.fact_fund_nav n
         ON n.fund_id = f.fund_id AND n.period_end_date <= f.as_of_date GROUP BY ALL),
s AS (SELECT f.*, cf.pi, cf.di, cf.rc, cf.n, cf.first_flow, nv.nav AS nav_local, d.fund_size AS fs, d.first_close_date AS fcd,
             CASE WHEN f.currency_basis = 'USD' THEN x.spot_rate ELSE 1.0 END AS spot,
             coalesce(f.as_of_date >= liq.liquidated_from, false) AS released
      FROM f JOIN cf USING (fund_id, as_of_date, currency_basis, benchmark_code)
      LEFT JOIN nv USING (fund_id, as_of_date) LEFT JOIN liq USING (fund_id)
      JOIN silver.dim_fund d ON d.fund_id = f.fund_id AND d."__END_AT" IS NULL
      LEFT JOIN fx x ON x.currency = d.fund_currency AND x.month_end = last_day(f.as_of_date))
SELECT * FROM s"""
formulas("fund_performance_quarterly", {
    "paid_in": "pi", "distributed": "di", "nav": "coalesce(nav_local, 0) * spot", "commitment": "fs * spot",
    "fund_size": "fs", "fund_age_years": "mb(as_of_date, fcd) / 12",
    # ILPA: unfunded = commitment - contributions + recallable distributions (fund flows excl. equalisation); 0 once liquidated
    "unfunded": "CASE WHEN released THEN 0 ELSE greatest(fs * spot - pi + coalesce(rc, 0), 0) END",
}, src=f"({FP_SRC})", tol=1e-9, prefix="src")
exact("fund_performance_quarterly", {"cash_flow_count": "n", "first_cash_flow_date": "first_flow"}, src=f"({FP_SRC})", prefix="src")

# --- LP x fund performance from silver investor flows / capital accounts / commitments
LPF_SRC = """
WITH l AS (SELECT * FROM gold.lp_fund_performance_quarterly),
cf AS (SELECT l.investor_id, l.fund_id, l.as_of_date, sum(c.contribution) pi, sum(c.distribution) di, count(*) n, min(c.flow_date) ff,
              sum(c.distribution) FILTER (WHERE c.recallable) rc
       FROM (SELECT DISTINCT investor_id, fund_id, as_of_date FROM l) l JOIN lp_ret c
         ON c.investor_id = l.investor_id AND c.fund_id = l.fund_id AND c.flow_date <= l.as_of_date GROUP BY ALL),
ca AS (SELECT investor_id, fund_id, period_end_date AS as_of_date, ending_balance, commitment_amount AS ca_cmt, cumulative_contributions AS ca_cum
       FROM silver.fact_capital_account),
cm AS (SELECT investor_id, fund_id, sum(commitment_amount) cmt FROM silver.fact_commitment GROUP BY ALL)
SELECT l.*, cf.pi, cf.di, cf.n, cf.ff, cf.rc, ca.ending_balance, ca.ca_cmt, ca.ca_cum, cm.cmt,
       coalesce(l.as_of_date >= liq.liquidated_from, false) AS released
FROM l LEFT JOIN cf USING (investor_id, fund_id, as_of_date) LEFT JOIN ca USING (investor_id, fund_id, as_of_date)
LEFT JOIN cm USING (investor_id, fund_id) LEFT JOIN liq USING (fund_id)"""
formulas("lp_fund_performance_quarterly", {"paid_in": "coalesce(pi, 0)", "distributed": "coalesce(di, 0)", "nav": "ending_balance", "commitment": "ca_cmt",
                                          # ILPA, LP view: statement commitment - statement cumulative contributions + recallable LP distributions;
                                          # 0 once the fund is liquidated
                                          "unfunded": "CASE WHEN released THEN 0 ELSE greatest(ca_cmt - ca_cum + coalesce(rc, 0), 0) END"},
         src=f"({LPF_SRC})", prefix="src")
exact("lp_fund_performance_quarterly", {"cash_flow_count": "n", "first_cash_flow_date": "ff"}, src=f"({LPF_SRC})", prefix="src")
add("i:silver.commitment_vs_capital_account", "lp_fund_performance_quarterly", "commitment",
    """SELECT * FROM silver.fact_capital_account a JOIN (SELECT investor_id, fund_id, sum(commitment_amount) c FROM silver.fact_commitment GROUP BY ALL) k
       USING (investor_id, fund_id) WHERE NOT feq(a.commitment_amount, k.c, 1e-9)""",
    mark=convention("DATA: the capital-account commitment (used by gold) disagrees with the commitment register for LP022/F002 "
                    "(51.27m vs 20.51m; a 2024 secondary transfer to LP008 is booked as a CALL/DISTRIBUTION pair) - gold picks the statement value"))
add("i:silver.investor_flows_allocate_valid_fund_transactions", "lp_fund_performance_quarterly", "paid_in distributed",
    """SELECT i.* FROM silver.fact_investor_cash_flow i LEFT JOIN silver.fact_fund_cash_flow f ON f.transaction_id = i.fund_transaction_id
       WHERE f.transaction_id IS NULL AND coalesce(i.transaction_subtype NOT IN ('TRANSFER_IN', 'TRANSFER_OUT'), true)""",
    note="LP allocations of quarantined / unknown fund transactions are dropped in silver; only LP-to-LP transfers have no fund transaction")
add("agg:lp_fund_performance_quarterly->fund_performance_quarterly", "lp_fund_performance_quarterly", "paid_in distributed nav",
    """WITH s AS (SELECT fund_id, as_of_date, sum(paid_in) pi, sum(distributed) di, sum(nav) nv FROM gold.lp_fund_performance_quarterly GROUP BY ALL),
            o AS (SELECT s.fund_id, s.as_of_date, sum(o.contribution) oc, sum(o.distribution) od FROM s JOIN lp_nonfund o
                  ON o.fund_id = s.fund_id AND o.flow_date <= s.as_of_date AND o.transaction_subtype <> 'EQUALIZATION_INTEREST' GROUP BY ALL)
       SELECT * FROM s LEFT JOIN o USING (fund_id, as_of_date) JOIN gold.fund_performance_quarterly f USING (fund_id, as_of_date)
       WHERE f.currency_basis = 'LOCAL' AND f.benchmark_code = f.primary_benchmark
         AND (abs(s.pi - coalesce(o.oc, 0) - f.paid_in) > 1.0 OR abs(s.di - coalesce(o.od, 0) - f.distributed) > 1.0 OR abs(s.nv - f.nav) > 1.0)""",
    note="sum over LPs = fund totals, excluding LP-only rows (equalisation legs between LPs and LP-to-LP secondary transfers)")

# --- LP portfolio performance (USD, pooled across funds in scope)
LPP_SRC = """
WITH p AS (SELECT * FROM gold.lp_portfolio_performance_quarterly),
fs AS (SELECT fund_id, strategy, fund_currency FROM silver.dim_fund WHERE "__END_AT" IS NULL),
cf AS (SELECT p.investor_id, p.portfolio_scope, p.as_of_date, sum(c.contribution_usd) pi, sum(c.distribution_usd) di, count(*) n, min(c.flow_date) ff
       FROM (SELECT DISTINCT investor_id, portfolio_scope, as_of_date FROM p) p
       JOIN lp_ret c ON c.investor_id = p.investor_id AND c.flow_date <= p.as_of_date
       JOIN fs ON fs.fund_id = c.fund_id AND (p.portfolio_scope = 'ALL' OR p.portfolio_scope = fs.strategy) GROUP BY ALL),
ca AS (SELECT p.investor_id, p.portfolio_scope, p.as_of_date, sum(a.ending_balance_usd) nav
       FROM (SELECT DISTINCT investor_id, portfolio_scope, as_of_date FROM p) p
       JOIN silver.fact_capital_account a ON a.investor_id = p.investor_id AND a.period_end_date = p.as_of_date
       JOIN fs ON fs.fund_id = a.fund_id AND (p.portfolio_scope = 'ALL' OR p.portfolio_scope = fs.strategy) GROUP BY ALL),
-- per fund held at the as-of date (first statement <= as_of): latest stated commitment at the commitment-month FX (blended over closes,
-- first-statement spot without a commitment record) and the latest LP ILPA unfunded at the as-of spot
pf AS (SELECT p.investor_id, p.portfolio_scope, p.as_of_date, a.fund_id,
              arg_max(a.commitment_amount, a.period_end_date) c_loc, min(a.period_end_date) first_stmt
       FROM (SELECT DISTINCT investor_id, portfolio_scope, as_of_date FROM p) p
       JOIN silver.fact_capital_account a ON a.investor_id = p.investor_id AND a.period_end_date <= p.as_of_date
       JOIN fs ON fs.fund_id = a.fund_id AND (p.portfolio_scope = 'ALL' OR p.portfolio_scope = fs.strategy) GROUP BY ALL),
lu AS (SELECT pf.investor_id, pf.portfolio_scope, pf.as_of_date, pf.fund_id, arg_max(l.unfunded, l.as_of_date) u_loc
       FROM pf JOIN gold.lp_fund_performance_quarterly l ON l.investor_id = pf.investor_id AND l.fund_id = pf.fund_id AND l.as_of_date <= pf.as_of_date
       GROUP BY ALL),
cfx AS (SELECT investor_id, fund_id, sum(commitment_amount_usd) / sum(commitment_amount) r FROM silver.fact_commitment GROUP BY ALL),
pc AS (SELECT pf.investor_id, pf.portfolio_scope, pf.as_of_date,
              sum(pf.c_loc * coalesce(cfx.r, x1.spot_rate)) cmt,
              sum(CASE WHEN pf.as_of_date >= liq.liquidated_from THEN 0 ELSE coalesce(lu.u_loc, 0) END * xa.spot_rate) unf
       FROM pf JOIN fs USING (fund_id) LEFT JOIN cfx USING (investor_id, fund_id) LEFT JOIN liq USING (fund_id)
       LEFT JOIN lu USING (investor_id, portfolio_scope, as_of_date, fund_id)
       LEFT JOIN fx x1 ON x1.currency = fs.fund_currency AND x1.month_end = pf.first_stmt
       LEFT JOIN fx xa ON xa.currency = fs.fund_currency AND xa.month_end = pf.as_of_date GROUP BY ALL)
SELECT p.*, cf.pi, cf.di, cf.n, cf.ff, ca.nav AS nav_src, pc.cmt, pc.unf FROM p LEFT JOIN cf USING (investor_id, portfolio_scope, as_of_date)
LEFT JOIN ca USING (investor_id, portfolio_scope, as_of_date) LEFT JOIN pc USING (investor_id, portfolio_scope, as_of_date)"""
formulas("lp_portfolio_performance_quarterly", {"paid_in": "coalesce(pi, 0)", "distributed": "coalesce(di, 0)", "nav": "coalesce(nav_src, 0)",
                                               "commitment": "cmt", "unfunded": "unf"},
         src=f"({LPP_SRC})", tol=1e-9, prefix="src")
exact("lp_portfolio_performance_quarterly", {"cash_flow_count": "n", "first_cash_flow_date": "ff"}, src=f"({LPP_SRC})", prefix="src")
add("agg:lp_portfolio_performance_quarterly.scopes", "lp_portfolio_performance_quarterly", "paid_in distributed nav commitment unfunded exposure",
    """WITH a AS (SELECT * FROM gold.lp_portfolio_performance_quarterly WHERE portfolio_scope = 'ALL'),
            s AS (SELECT investor_id, as_of_date, benchmark_code, sum(paid_in) pi, sum(distributed) di, sum(nav) nv, sum(commitment) cm,
                         sum(unfunded) uf, sum(exposure) ex
                  FROM gold.lp_portfolio_performance_quarterly WHERE portfolio_scope <> 'ALL' GROUP BY ALL)
       SELECT * FROM a JOIN s USING (investor_id, as_of_date, benchmark_code)
       WHERE NOT (feq(a.paid_in, s.pi, 1e-9) AND feq(a.distributed, s.di, 1e-9) AND feq(a.nav, s.nv, 1e-9) AND feq(a.commitment, s.cm, 1e-9)
                  AND feq(a.unfunded, s.uf, 1e-9) AND feq(a.exposure, s.ex, 1e-9))""",
    note="ALL scope = PRIVATE_EQUITY + PRIVATE_CREDIT scopes")
add("i:lp_portfolio_performance_quarterly.unfunded>=fund_rows", "lp_portfolio_performance_quarterly", "unfunded",
    """WITH l AS (SELECT investor_id, fund_id, arg_max(unfunded, as_of_date) u FROM gold.lp_fund_performance_quarterly GROUP BY ALL),
            u AS (SELECT l.investor_id, sum(l.u) usd_u, bool_or(l.u > 0) any_pos FROM l JOIN silver.dim_fund d ON d.fund_id = l.fund_id AND d."__END_AT" IS NULL
                  AND d.fund_currency = 'USD' GROUP BY ALL),
            p AS (SELECT investor_id, arg_max(unfunded, as_of_date) u FROM gold.lp_portfolio_performance_quarterly WHERE portfolio_scope = 'ALL' GROUP BY ALL)
       SELECT * FROM p JOIN u USING (investor_id) WHERE p.u < u.usd_u - 1.0 OR (u.any_pos AND NOT p.u > 0)""",
    note="programme unfunded is never netted across funds: >= the sum of the latest USD fund rows, and > 0 when any fund row is")

# --- investment (deal) performance inputs
IPQ_SRC = """
WITH q AS (SELECT * FROM gold.investment_performance_quarterly),
cf AS (SELECT q.investment_id, q.as_of_date, sum(t.contribution) ic, sum(t.distribution) rp, count(*) n, min(t.flow_date) ff
       FROM (SELECT DISTINCT investment_id, as_of_date FROM q) q JOIN silver.fact_investment_transaction t
         ON t.investment_id = q.investment_id AND t.flow_date <= q.as_of_date GROUP BY ALL)
SELECT q.*, cf.ic, cf.rp, cf.n, cf.ff FROM q LEFT JOIN cf USING (investment_id, as_of_date)"""
formulas("investment_performance_quarterly", {"invested_capital": "coalesce(ic, 0)", "realized_proceeds": "coalesce(rp, 0)"}, src=f"({IPQ_SRC})", prefix="src")
exact("investment_performance_quarterly", {"cash_flow_count": "n", "first_cash_flow_date": "ff"}, src=f"({IPQ_SRC})", prefix="src")
add("src:investment_performance_quarterly.unrealized_value", "investment_performance_quarterly", "unrealized_value",
    """WITH v AS (SELECT q.investment_id, q.as_of_date, q.unrealized_value, arg_max(v.fair_value, v.valuation_date) fv, max(v.valuation_date) vd
                  FROM gold.investment_performance_quarterly q LEFT JOIN silver.fact_valuation v
                    ON v.investment_id = q.investment_id AND v.valuation_date <= q.as_of_date GROUP BY ALL)
       SELECT * FROM v WHERE NOT feq(unrealized_value, coalesce(fv, 0), 1e-9) AND NOT (unrealized_value = 0)""",
    note="latest mark on/before as_of; 0 allowed in an exit quarter without a mark (registry definition)")

# --- investment_performance_current (latest deal row with deal attributes)
IPC_IN = """SELECT c.*, i.initial_ownership_pct AS s_iop, i.entry_enterprise_value AS s_eev, i.entry_equity_value AS s_eeq, i.entry_net_debt AS s_end,
       i.entry_revenue_ltm AS s_erl, i.entry_ebitda_ltm AS s_eel, i.entry_multiple AS s_em, i.investment_date AS s_idt,
       v.ownership_pct AS s_op, v.valuation_multiple AS s_vm, v.net_debt AS s_nd, v.enterprise_value AS s_ev, v.was_restated AS s_wr, v.fair_value AS s_fv
FROM gold.investment_performance_current c JOIN silver.fact_investment i USING (investment_id)
LEFT JOIN silver.fact_valuation v ON v.investment_id = c.investment_id AND v.valuation_date = c.valuation_date"""
formulas("investment_performance_current", {
    "initial_ownership_pct": "s_iop", "entry_enterprise_value": "s_eev", "entry_equity_value": "s_eeq", "entry_net_debt": "s_end",
    "entry_revenue_ltm": "s_erl", "entry_ebitda_ltm": "s_eel", "entry_multiple": "s_em", "ownership_pct": "s_op",
    "valuation_multiple": "s_vm", "net_debt": "s_nd", "enterprise_value": "s_ev",
}, src=f"({IPC_IN})", prefix="src")
exact("investment_performance_current", {"was_restated": "s_wr", "investment_date": "s_idt"}, src=f"({IPC_IN})", prefix="src")
formulas("investment_performance_current", {
    "value_gain": "total_value - invested_capital",
    "actual_value_change": "value_gain",
    "ownership": "coalesce(ownership_pct, initial_ownership_pct)",
    "holding_period_years": "mb(coalesce(exit_date, as_of_date), investment_date) / 12",
    "vc_total": "vc_revenue_growth + vc_margin_expansion + vc_multiple_expansion + vc_deleveraging + vc_other",
    "vc_other": "actual_value_change - (vc_revenue_growth + vc_margin_expansion + vc_multiple_expansion + vc_deleveraging)",
    "vc_deleveraging": "ownership * (entry_net_debt - net_debt)",
    "vc_revenue_growth": "CASE WHEN valuation_basis = 'REVENUE' THEN ownership * (revenue_ltm - entry_revenue_ltm) * entry_multiple "
                         "ELSE ownership * (revenue_ltm - entry_revenue_ltm) * (entry_ebitda_ltm / entry_revenue_ltm) * entry_multiple END",
    "vc_margin_expansion": "CASE WHEN valuation_basis = 'REVENUE' THEN 0 "
                           "ELSE ownership * revenue_ltm * (ebitda_ltm / revenue_ltm - entry_ebitda_ltm / entry_revenue_ltm) * entry_multiple END",
    "vc_multiple_expansion": "CASE WHEN valuation_basis = 'REVENUE' THEN ownership * revenue_ltm * (valuation_multiple - entry_multiple) "
                             "ELSE ownership * ebitda_ltm * (valuation_multiple - entry_multiple) END",
}, tol=1e-7)
exact("investment_performance_current", {"is_loss": "total_value < invested_capital"})
add("flag:investment_performance_current.had_follow_on", "investment_performance_current", "had_follow_on",
    """SELECT * FROM gold.investment_performance_current c WHERE had_follow_on IS DISTINCT FROM
         (SELECT count(*) > 0 FROM silver.fact_investment_transaction t WHERE t.investment_id = c.investment_id AND t.transaction_type = 'FOLLOW_ON_INVESTMENT')""")
add("agg:investment_performance_current=latest quarterly", "investment_performance_current",
    "invested_capital realized_proceeds unrealized_value gross_irr gross_moic ks_pme direct_alpha ln_pme_irr ln_pme_nav pme_plus_irr pme_plus_lambda "
    "index_irr_equivalent realized_irr capital_duration_years trough_net_cash_flow years_since_first_flow years_to_breakeven cash_flow_count "
    "gross_irr_has_multiple_roots pme_plus_reliable",
    """SELECT * FROM gold.investment_performance_current c JOIN gold.investment_performance_quarterly q
         USING (investment_id, as_of_date, benchmark_code)
       WHERE NOT (feq(c.invested_capital, q.invested_capital, 1e-12) AND feq(c.realized_proceeds, q.realized_proceeds, 1e-12)
          AND feq(c.unrealized_value, q.unrealized_value, 1e-12) AND feq(c.gross_irr, q.gross_irr, 1e-12)
          AND feq(c.gross_moic, q.gross_moic, 1e-12) AND feq(c.ks_pme, q.ks_pme, 1e-12) AND feq(c.direct_alpha, q.direct_alpha, 1e-12)
          AND feq(c.ln_pme_irr, q.ln_pme_irr, 1e-12) AND feq(c.ln_pme_nav, q.ln_pme_nav, 1e-12) AND feq(c.pme_plus_irr, q.pme_plus_irr, 1e-12)
          AND feq(c.pme_plus_lambda, q.pme_plus_lambda, 1e-12) AND feq(c.index_irr_equivalent, q.index_irr_equivalent, 1e-12)
          AND feq(c.realized_irr, q.realized_irr, 1e-12) AND feq(c.capital_duration_years, q.capital_duration_years, 1e-12)
          AND feq(c.trough_net_cash_flow, q.trough_net_cash_flow, 1e-12)
          AND c.cash_flow_count IS NOT DISTINCT FROM q.cash_flow_count
          AND c.gross_irr_has_multiple_roots IS NOT DISTINCT FROM q.gross_irr_has_multiple_roots
          AND c.pme_plus_reliable IS NOT DISTINCT FROM q.pme_plus_reliable)""")
add("src:investment_performance_current.revenue_ltm/ebitda_ltm", "investment_performance_current", "revenue_ltm ebitda_ltm",
    """SELECT * FROM gold.investment_performance_current c
       LEFT JOIN (SELECT company_id, period_end_date, revenue_ltm r, ebitda_ltm e FROM silver.fact_company_financials) f
         ON f.company_id = c.company_id AND f.period_end_date = (SELECT max(period_end_date) FROM silver.fact_company_financials x
                                                                 WHERE x.company_id = c.company_id AND x.period_end_date <= c.valuation_date)
       WHERE NOT (feq(c.revenue_ltm, f.r, 1e-9) AND feq(c.ebitda_ltm, f.e, 1e-9))""",
    note="KPIs of the latest reporting period on/before the valuation date")

# --- fund_portfolio_risk: aggregates over investment_performance_current
FPR = """WITH d AS (SELECT * FROM gold.investment_performance_current),
a AS (SELECT fund_id, count(*) dc, count(*) FILTER (WHERE realization_status IN ('REALIZED','WRITTEN_OFF')) rdc,
             sum(invested_capital) ti, sum(total_value) tv,
             sum(CASE WHEN is_loss THEN invested_capital - total_value ELSE 0 END) / sum(invested_capital) lr,
             sum(CASE WHEN is_loss THEN invested_capital ELSE 0 END) / sum(invested_capital) ics,
             count(*) FILTER (WHERE NOT is_loss) / count(is_loss) ba,
             count(*) FILTER (WHERE gross_moic >= 3) / count(*) hr,
             count(*) FILTER (WHERE realization_status = 'WRITTEN_OFF') wo,
             stddev_samp(gross_moic) sd, avg(holding_period_years) ahp,
             sum(unrealized_value) uv, sum(unrealized_value * unrealized_value) uv2,
             sum(vc_revenue_growth) rg, sum(vc_margin_expansion) me, sum(vc_multiple_expansion) mx, sum(vc_deleveraging) dl, sum(vc_other) ot,
             list(gross_moic ORDER BY gross_moic) FILTER (WHERE gross_moic IS NOT NULL) moics
      FROM d GROUP BY 1),
t5 AS (SELECT fund_id, sum(unrealized_value) top5 FROM (SELECT fund_id, unrealized_value, row_number() OVER (PARTITION BY fund_id ORDER BY unrealized_value DESC) rn FROM d) WHERE rn <= 5 GROUP BY 1)
SELECT r.*, a.*, t5.top5 FROM gold.fund_portfolio_risk r JOIN a USING (fund_id) JOIN t5 USING (fund_id)"""
formulas("fund_portfolio_risk", {
    "total_invested": "ti", "total_value": "tv", "loss_ratio": "lr", "impaired_capital_share": "ics", "batting_average": "ba",
    "home_run_rate": "hr", "deal_moic_stddev": "sd", "avg_holding_period_years": "ahp", "top5_nav_concentration": "sdiv(top5, uv)",
    "nav_hhi": "sdiv(uv2, uv * uv)", "vc_revenue_growth": "rg", "vc_margin_expansion": "me", "vc_multiple_expansion": "mx",
    "vc_deleveraging": "dl", "vc_other": "ot",
}, src=f"({FPR})", tol=1e-9, prefix="agg")
exact("fund_portfolio_risk", {"deal_count": "dc", "realized_deal_count": "rdc", "write_off_count": "wo"}, src=f"({FPR})", prefix="agg")
add("agg:fund_portfolio_risk.moic_percentiles", "fund_portfolio_risk", "median_deal_moic p90_deal_moic",
    f"""SELECT * FROM ({FPR}) WHERE median_deal_moic NOT IN (SELECT unnest(moics)) OR p90_deal_moic NOT IN (SELECT unnest(moics))
         OR median_deal_moic < list_extract(moics, CAST(ceil(0.5 * len(moics)) AS INT) - 1) - 1e-12
         OR median_deal_moic > list_extract(moics, CAST(ceil(0.5 * len(moics)) AS INT) + 1) + 1e-12
         OR p90_deal_moic < list_extract(moics, CAST(ceil(0.9 * len(moics)) AS INT) - 1) - 1e-12""",
    note="approximate percentile: must be an observed deal MOIC within one rank of the exact order statistic")

# --- NAV bridge
NB_SRC = """
WITH b AS (SELECT * FROM gold.fund_nav_bridge_quarterly),
n AS (SELECT fund_id, period_end_date AS as_of_date, net_asset_value nav, gross_asset_value gav, accrued_carried_interest aci,
             cumulative_carried_interest_paid ccp, cash_and_equivalents cash FROM silver.fact_fund_nav),
q AS (SELECT b.fund_id, b.as_of_date,
             sum(c.contribution) ctb, sum(c.distribution) dst,
             sum(c.contribution) FILTER (WHERE c.transaction_type = 'MANAGEMENT_FEE') mf,
             sum(c.contribution) FILTER (WHERE c.transaction_type = 'FUND_EXPENSES') fe,
             -- GIPS day weights within the calendar quarter: W = days(flow -> quarter end) / days in quarter
             sum((c.contribution - c.distribution) * date_diff('day', c.flow_date, b.as_of_date)
                 / date_diff('day', last_day(b.as_of_date - INTERVAL 3 MONTH), b.as_of_date)) wnf
      FROM b LEFT JOIN fcf c ON c.fund_id = b.fund_id AND c.flow_date <= b.as_of_date
           AND c.flow_date > coalesce(b.prev_as_of, DATE '1900-01-01') GROUP BY ALL),
g AS (SELECT b.fund_id, b.as_of_date, sum(t.contribution) gi, sum(t.distribution) gp FROM b JOIN (
        SELECT fund_id, flow_date, contribution, distribution FROM silver.fact_investment_transaction
        UNION ALL SELECT fund_id, flow_date, contribution, distribution FROM silver.fact_loan_transaction) t
        ON t.fund_id = b.fund_id AND t.flow_date <= b.as_of_date AND t.flow_date > coalesce(b.prev_as_of, DATE '1900-01-01') GROUP BY ALL)
SELECT b.*, n.nav s_nav, n.gav s_gav, n.aci s_aci, n.ccp s_ccp, n.cash s_cash, q.ctb, q.dst, q.mf, q.fe, q.wnf, g.gi, g.gp,
       lag(b.as_of_date) OVER w AS l_asof, lag(b.net_asset_value) OVER w AS l_nav, lag(b.investments_at_value) OVER w AS l_iav,
       lag(b.cash_and_equivalents) OVER w AS l_cash, lag(b.accrued_carried_interest) OVER w AS l_aci, lag(b.cumulative_carried_interest_paid) OVER w AS l_ccp
FROM b LEFT JOIN n USING (fund_id, as_of_date) LEFT JOIN q USING (fund_id, as_of_date) LEFT JOIN g USING (fund_id, as_of_date)
WINDOW w AS (PARTITION BY b.fund_id ORDER BY b.as_of_date)"""
formulas("fund_nav_bridge_quarterly", {
    "net_asset_value": "s_nav", "gross_asset_value": "s_gav", "accrued_carried_interest": "s_aci",
    "cumulative_carried_interest_paid": "s_ccp", "cash_and_equivalents": "s_cash",
    "contributions": "coalesce(ctb, 0)", "distributions": "coalesce(dst, 0)", "management_fees": "coalesce(mf, 0)",
    "fund_expenses": "coalesce(fe, 0)", "gross_investments": "coalesce(gi, 0)", "gross_proceeds": "coalesce(gp, 0)",
    "begin_nav": "coalesce(l_nav, 0)", "begin_investments_at_value": "coalesce(l_iav, 0)", "begin_cash": "coalesce(l_cash, 0)",
    "begin_accrued_carry": "coalesce(l_aci, 0)", "begin_carry_paid": "coalesce(l_ccp, 0)",
}, src=f"({NB_SRC})", tol=1e-9, prefix="src")
exact("fund_nav_bridge_quarterly", {"prev_as_of": "l_asof"}, src=f"({NB_SRC})", prefix="src")
formulas("fund_nav_bridge_quarterly", {
    "quarterly_net_return_modified_dietz":
        "CASE WHEN coalesce(l_nav, 0) + coalesce(wnf, 0) > 0 AND NOT (coalesce(l_nav, 0) = 0 AND s_nav = 0) "
        "THEN net_value_change / (coalesce(l_nav, 0) + coalesce(wnf, 0)) END",
}, src=f"({NB_SRC})", tol=1e-9, prefix="src")
formulas("fund_nav_bridge_quarterly", {
    "investments_at_value": "gross_asset_value - coalesce(cash_and_equivalents, 0)",
    "end_nav": "net_asset_value",
    "carry_paid_in_quarter": "cumulative_carried_interest_paid - begin_carry_paid",
    "carried_interest_change": "-((accrued_carried_interest - begin_accrued_carry) + carry_paid_in_quarter)",
    "fees_and_expenses": "-(management_fees + fund_expenses)",
    "gross_value_change": "(investments_at_value - begin_investments_at_value) - gross_investments + gross_proceeds",
    "net_value_change": "net_asset_value - begin_nav - contributions + distributions",
    "other": "net_value_change - gross_value_change - fees_and_expenses - carried_interest_change",
    "other_pct_of_begin_nav": "sdiv(other, begin_nav)",
}, tol=1e-9)
add("i:fund_nav_bridge_quarterly.closes", "fund_nav_bridge_quarterly",
    "begin_nav contributions distributions gross_value_change fees_and_expenses carried_interest_change other end_nav",
    """SELECT * FROM gold.fund_nav_bridge_quarterly WHERE abs(begin_nav + contributions - distributions + gross_value_change
         + fees_and_expenses + carried_interest_change + other - end_nav) > 1e-6 * greatest(1, abs(end_nav))""",
    note="opening + contributions - distributions + gains - fees - carry (+ residual) = closing; components are signed NAV effects")
add("i:fund_nav_bridge_quarterly.other_small", "fund_nav_bridge_quarterly", "other other_pct_of_begin_nav",
    "SELECT * FROM gold.fund_nav_bridge_quarterly WHERE begin_nav > 0 AND abs(other_pct_of_begin_nav) > 0.01")
add("i:fund_nav_bridge_quarterly.dietz_bounded", "fund_nav_bridge_quarterly", "quarterly_net_return_modified_dietz",
    "SELECT * FROM gold.fund_nav_bridge_quarterly WHERE quarterly_net_return_modified_dietz < -1",
    note="NULL (not < -100%) in fee-only quarters without NAV at either end")

# --- gross performance / gross-to-net
GP_SRC = """
WITH p AS (SELECT * FROM gold.fund_gross_performance_quarterly),
t AS (SELECT fund_id, flow_date, contribution, distribution FROM silver.fact_investment_transaction
      UNION ALL SELECT fund_id, flow_date, contribution, distribution FROM silver.fact_loan_transaction),
c AS (SELECT p.fund_id, p.as_of_date, sum(t.contribution) gi, sum(t.distribution) gr FROM (SELECT DISTINCT fund_id, as_of_date FROM p) p
      JOIN t ON t.fund_id = p.fund_id AND t.flow_date <= p.as_of_date GROUP BY ALL)
SELECT p.*, c.gi, c.gr FROM p LEFT JOIN c USING (fund_id, as_of_date)"""
formulas("fund_gross_performance_quarterly", {"gross_invested": "coalesce(gi, 0)", "gross_realized": "coalesce(gr, 0)"}, src=f"({GP_SRC})", prefix="src")
formulas("fund_gross_performance_quarterly", {
    "gross_moic": "sdiv(gross_realized + gross_unrealized_value, gross_invested)",
    "gross_dpi": "sdiv(gross_realized, gross_invested)",
})
add("agg:fund_gross_performance_quarterly.gross_unrealized_value", "fund_gross_performance_quarterly", "gross_unrealized_value",
    """WITH d AS (SELECT fund_id, as_of_date, sum(unrealized_value) v FROM gold.investment_performance_quarterly GROUP BY ALL),
            l AS (SELECT fund_id, as_of_date, sum(fair_value_incl_accrued) v FROM gold.loan_performance_quarterly GROUP BY ALL)
       SELECT * FROM gold.fund_gross_performance_quarterly g LEFT JOIN d USING (fund_id, as_of_date) LEFT JOIN l USING (fund_id, as_of_date)
       WHERE NOT feq(g.gross_unrealized_value, coalesce(d.v, 0) + coalesce(l.v, 0), 1e-9)""",
    note="deal fair values + loan fair value incl. accrued")
GTN = """SELECT t.*, f.irr f_irr, f.tvpi f_tvpi, f.paid_in f_pi, f.fund_size f_fs, p.gross_irr p_irr, p.gross_moic p_moic, p.gross_dpi p_dpi,
       p.gross_invested p_gi, p.gross_realized p_gr, p.gross_unrealized_value p_guv, p.gross_ks_pme p_ks, p.gross_direct_alpha p_da,
       p.gross_irr_has_multiple_roots p_mr,
       n.accrued_carried_interest n_aci, n.cumulative_carried_interest_paid n_ccp,
       (SELECT sum(contribution) FROM fcf c WHERE c.fund_id = t.fund_id AND c.flow_date <= t.as_of_date AND c.transaction_type = 'MANAGEMENT_FEE') s_mf,
       (SELECT sum(contribution) FROM fcf c WHERE c.fund_id = t.fund_id AND c.flow_date <= t.as_of_date AND c.transaction_type = 'FUND_EXPENSES') s_fe
FROM gold.fund_gross_to_net t
JOIN gold.fund_performance_quarterly f ON f.fund_id = t.fund_id AND f.as_of_date = t.as_of_date AND f.currency_basis = 'LOCAL' AND f.benchmark_code = f.primary_benchmark
LEFT JOIN gold.fund_gross_performance_quarterly p ON p.fund_id = t.fund_id AND p.as_of_date = t.as_of_date AND p.benchmark_code = t.benchmark_code
LEFT JOIN gold.fund_nav_bridge_quarterly n ON n.fund_id = t.fund_id AND n.as_of_date = t.as_of_date"""
formulas("fund_gross_to_net", {
    "net_irr": "f_irr", "net_tvpi": "f_tvpi", "net_paid_in": "f_pi", "fund_size": "f_fs",
    "gross_irr": "p_irr", "gross_moic": "p_moic", "gross_dpi": "p_dpi", "gross_invested": "p_gi", "gross_realized": "p_gr",
    "gross_unrealized_value": "p_guv", "gross_ks_pme": "p_ks", "gross_direct_alpha": "p_da",
    "accrued_carried_interest": "n_aci", "cumulative_carried_interest_paid": "n_ccp",
    "cumulative_management_fees": "coalesce(s_mf, 0)", "cumulative_fund_expenses": "coalesce(s_fe, 0)",
}, src=f"({GTN})", prefix="src")
exact("fund_gross_to_net", {"gross_irr_has_multiple_roots": "p_mr"}, src=f"({GTN})", prefix="src")
formulas("fund_gross_to_net", {
    "irr_gross_net_spread": "gross_irr - net_irr",
    "multiple_gross_net_spread": "gross_moic - net_tvpi",
    "total_carry": "coalesce(accrued_carried_interest, 0) + coalesce(cumulative_carried_interest_paid, 0)",
    "fees_pct_of_commitment": "cumulative_management_fees / fund_size",
    "total_cost_pct_of_paid_in": "(cumulative_management_fees + cumulative_fund_expenses + total_carry) / net_paid_in",
})
add("i:fund_gross_to_net.gross>=net", "fund_gross_to_net", "gross_moic net_tvpi gross_irr net_irr",
    """SELECT t.* FROM gold.fund_gross_to_net t
       JOIN gold.fund_performance_quarterly f ON f.fund_id = t.fund_id AND f.as_of_date = t.as_of_date AND f.currency_basis='LOCAL' AND f.benchmark_code = f.primary_benchmark
       WHERE t.cumulative_management_fees > 0 AND f.years_since_first_flow >= 2
         AND t.fund_id NOT IN (SELECT fund_id FROM bronze.fund_financing_facilities)          -- subscription lines lift net IRR legitimately
         AND abs(t.gross_realized - f.distributed) <= 1                                       -- recycling makes gross/net not like-for-like
         AND f.nav <= t.gross_unrealized_value + 1                                            -- uninvested cash in NAV
         AND (t.gross_moic < t.net_tvpi - 1e-9 OR t.gross_irr < t.net_irr - 1e-9)""",
    note="gross >= net where fees > 0, excluding funds with subscription lines, recycling or uninvested cash")

# --- peer ranking: one convention (glossary) - linear-interpolated boundaries, mid-rank percentile, quartile vs boundaries
PR_CTX = "p.as_of_date = r.as_of_date AND p.sub_strategy = r.sub_strategy AND p.vintage_year = r.vintage_year"
PR = f"""WITH p AS (SELECT * FROM silver.market_peer_benchmark),
r AS (SELECT * FROM gold.fund_peer_ranking)
SELECT r.*,
  (SELECT count(*) FROM p WHERE {PR_CTX}) n,
  (SELECT 100.0 * (avg(CASE WHEN p.net_irr < r.irr THEN 1 ELSE 0 END) + 0.5 * avg(CASE WHEN p.net_irr = r.irr THEN 1 ELSE 0 END)) FROM p WHERE {PR_CTX}) irr_pct,
  (SELECT 100.0 * (avg(CASE WHEN p.tvpi < r.tvpi THEN 1 ELSE 0 END) + 0.5 * avg(CASE WHEN p.tvpi = r.tvpi THEN 1 ELSE 0 END)) FROM p WHERE {PR_CTX}) tvpi_pct,
  (SELECT 100.0 * (avg(CASE WHEN p.dpi < r.dpi THEN 1 ELSE 0 END) + 0.5 * avg(CASE WHEN p.dpi = r.dpi THEN 1 ELSE 0 END)) FROM p WHERE {PR_CTX}) dpi_pct,
  (SELECT quantile_cont(p.net_irr, 0.75) FROM p WHERE {PR_CTX}) irr_uq,
  (SELECT quantile_cont(p.net_irr, 0.50) FROM p WHERE {PR_CTX}) irr_md,
  (SELECT quantile_cont(p.net_irr, 0.25) FROM p WHERE {PR_CTX}) irr_lq,
  (SELECT quantile_cont(p.tvpi, 0.75) FROM p WHERE {PR_CTX}) tvpi_uq,
  (SELECT quantile_cont(p.tvpi, 0.50) FROM p WHERE {PR_CTX}) tvpi_md,
  (SELECT quantile_cont(p.tvpi, 0.25) FROM p WHERE {PR_CTX}) tvpi_lq,
  (SELECT quantile_cont(p.dpi, 0.75) FROM p WHERE {PR_CTX}) dpi_uq,
  (SELECT quantile_cont(p.dpi, 0.50) FROM p WHERE {PR_CTX}) dpi_md,
  (SELECT quantile_cont(p.dpi, 0.25) FROM p WHERE {PR_CTX}) dpi_lq,
  f.irr f_irr, f.tvpi f_tvpi, f.dpi f_dpi
FROM r LEFT JOIN gold.fund_performance_quarterly f ON f.fund_id = r.fund_id AND f.as_of_date = r.as_of_date AND f.currency_basis = 'LOCAL' AND f.benchmark_code = f.primary_benchmark"""
formulas("fund_peer_ranking", {
    "irr": "f_irr", "tvpi": "f_tvpi", "dpi": "f_dpi",
    "peer_irr_upper_quartile": "irr_uq", "peer_irr_median": "irr_md", "peer_irr_lower_quartile": "irr_lq",
    "peer_tvpi_upper_quartile": "tvpi_uq", "peer_tvpi_median": "tvpi_md", "peer_tvpi_lower_quartile": "tvpi_lq",
    "peer_dpi_median": "dpi_md", "irr_vs_median": "irr - peer_irr_median", "tvpi_vs_median": "tvpi - peer_tvpi_median",
}, src=f"({PR})", prefix="agg")
for m in ("irr", "tvpi", "dpi"):
    formulas("fund_peer_ranking", {f"{m}_percentile": f"CASE WHEN nz({m}) IS NOT NULL THEN {m}_pct END"}, src=f"({PR})", prefix="agg")
    exact("fund_peer_ranking", {f"{m}_quartile": f"CASE WHEN nz({m}) IS NULL THEN NULL WHEN {m} >= {m}_uq THEN 1 WHEN {m} >= {m}_md THEN 2 "
                                                  f"WHEN {m} >= {m}_lq THEN 3 ELSE 4 END"}, src=f"({PR})", prefix="agg")
exact("fund_peer_ranking", {"peer_count": "n"}, src=f"({PR})", prefix="agg")
add("i:fund_peer_ranking.unrankable_is_null", "fund_peer_ranking", "irr_quartile irr_percentile",
    "SELECT * FROM gold.fund_peer_ranking WHERE nz(irr) IS NULL AND (irr_quartile IS NOT NULL OR nz(irr_percentile) IS NOT NULL)")
add("i:fund_peer_ranking.quartile_vs_percentile_band", "fund_peer_ranking", "irr_quartile irr_percentile",
    """SELECT * FROM gold.fund_peer_ranking WHERE irr_quartile = 1 AND irr_percentile < 50 OR irr_quartile = 4 AND irr_percentile > 50""",
    note="boundary-based quartile and mid-rank percentile may differ near a boundary but never by more than one band")

# --- J-curve
JC = """WITH j AS (SELECT * FROM gold.fund_cash_flow_jcurve),
q AS (SELECT fund_id, quarter_end, sum(contribution) c, sum(distribution) d FROM fcf GROUP BY ALL)
SELECT j.*, q.c, q.d, sum(j.contributions) OVER w cc, sum(j.distributions) OVER w cd
FROM j LEFT JOIN q USING (fund_id, quarter_end) WINDOW w AS (PARTITION BY j.fund_id ORDER BY j.quarter_end)"""
formulas("fund_cash_flow_jcurve", {"contributions": "coalesce(c, 0)", "distributions": "coalesce(d, 0)", "cum_contributions": "cc",
                                   "cum_distributions": "cd"}, src=f"({JC})", prefix="agg")
formulas("fund_cash_flow_jcurve", {
    "cum_net_cash_flow": "cum_distributions - cum_contributions",
    "cum_contributions_pct": "cum_contributions / fund_size",
    "cum_distributions_pct": "cum_distributions / fund_size",
    "cum_net_cash_flow_pct": "cum_net_cash_flow / fund_size",
})
exact("fund_cash_flow_jcurve", {"fund_age_quarters": "CAST(floor(mb(quarter_end, first_close_date) / 3) AS INT) + 1"})
add("i:fund_cash_flow_jcurve.vs_performance", "fund_cash_flow_jcurve", "cum_contributions cum_distributions",
    """SELECT * FROM gold.fund_cash_flow_jcurve j JOIN gold.fund_performance_quarterly f ON f.fund_id = j.fund_id AND f.as_of_date = j.quarter_end
       AND f.currency_basis = 'LOCAL' AND f.benchmark_code = f.primary_benchmark
       WHERE NOT (feq(j.cum_contributions, f.paid_in, 1e-9) AND feq(j.cum_distributions, f.distributed, 1e-9))""")

# --- exposures
add("agg:fund_exposure_quarterly.weight", "fund_exposure_quarterly", "weight fair_value_usd",
    """SELECT * FROM (SELECT *, fair_value_usd / sum(fair_value_usd) OVER (PARTITION BY fund_id, as_of_date, dimension) w
         FROM gold.fund_exposure_quarterly) WHERE NOT feq(weight, w, 1e-9)""")
add("agg:fund_exposure_quarterly.fair_value_usd", "fund_exposure_quarterly", "fair_value_usd",
    """WITH e AS (SELECT fund_id, as_of_date, dimension, sum(fair_value_usd) v FROM gold.fund_exposure_quarterly GROUP BY ALL),
            d AS (SELECT q.fund_id, q.as_of_date, sum(q.unrealized_value * x.spot_rate) v FROM gold.investment_performance_quarterly q
                  JOIN silver.dim_fund f ON f.fund_id = q.fund_id AND f."__END_AT" IS NULL
                  JOIN fx x ON x.currency = f.fund_currency AND x.month_end = last_day(q.as_of_date) GROUP BY ALL),
            l AS (SELECT fund_id, as_of_date, sum(fair_value_usd) v FROM gold.loan_metrics_quarterly WHERE is_open GROUP BY ALL)
       SELECT * FROM e LEFT JOIN d USING (fund_id, as_of_date) LEFT JOIN l USING (fund_id, as_of_date)
       WHERE NOT feq(e.v, coalesce(d.v, 0) + coalesce(l.v, 0), 1e-6)""",
    note="sum over a dimension = deal unrealized values (fund ccy x as-of spot) + open loan fair values (USD)")
add("agg:lp_look_through_exposure.weight", "lp_look_through_exposure", "weight",
    """SELECT * FROM (SELECT *, look_through_value_usd / sum(look_through_value_usd) OVER (PARTITION BY investor_id, as_of_date, dimension) w
         FROM gold.lp_look_through_exposure) WHERE NOT feq(weight, w, 1e-9)""")
add("agg:lp_look_through_exposure.look_through_value_usd", "lp_look_through_exposure", "look_through_value_usd",
    """WITH sh AS (SELECT a.investor_id, a.fund_id, a.period_end_date AS as_of_date, a.ending_balance / f.nav s
                   FROM silver.fact_capital_account a JOIN gold.fund_performance_quarterly f ON f.fund_id = a.fund_id AND f.as_of_date = a.period_end_date
                     AND f.currency_basis = 'LOCAL' AND f.benchmark_code = f.primary_benchmark
                   WHERE f.nav > 0),
            x AS (SELECT sh.investor_id, e.as_of_date, e.dimension, e.dimension_value, sum(e.fair_value_usd * sh.s) v
                  FROM sh JOIN gold.fund_exposure_quarterly e ON e.fund_id = sh.fund_id AND e.as_of_date = sh.as_of_date GROUP BY ALL)
       SELECT * FROM gold.lp_look_through_exposure l LEFT JOIN x USING (investor_id, as_of_date, dimension, dimension_value)
       WHERE NOT feq(l.look_through_value_usd, x.v, 1e-6)""",
    note="sum(fund fair_value_usd x LP economic share), share = LP capital-account ending balance / fund NAV (fund_performance, LOCAL) at the as-of date")
add("i:lp_look_through_exposure.only_when_invested", "lp_look_through_exposure", "look_through_value_usd",
    """SELECT l.* FROM gold.lp_look_through_exposure l WHERE NOT EXISTS (
         SELECT 1 FROM silver.fact_capital_account c JOIN gold.fund_exposure_quarterly e ON e.fund_id = c.fund_id AND e.as_of_date = l.as_of_date
         WHERE c.investor_id = l.investor_id AND c.period_end_date = l.as_of_date)""")
add("i:lp_look_through_exposure.sums_to_lp_nav", "lp_look_through_exposure", "look_through_value_usd",
    """WITH s AS (SELECT investor_id, as_of_date, sum(look_through_value_usd) v FROM gold.lp_look_through_exposure WHERE dimension = 'SECTOR' GROUP BY ALL)
       SELECT * FROM s JOIN gold.lp_liquidity_quarterly l USING (investor_id, as_of_date) WHERE abs(s.v / nullif(l.nav_usd, 0) - 1) > 0.01 OR (l.nav_usd = 0 AND s.v > 0)""",
    mark=convention("look-through = commitment share x fund *gross investments*; it does not reconcile to LP NAV "
                    "(median +7%, up to 47x when a subscription line funds investments, and >0 when LP NAV is 0). "
                    "NAV-share look-through (LP ending balance / fund NAV x fund exposure, scaled to NAV) is the usual LP reporting convention."))

# --- LP liquidity
LQ = """WITH l AS (SELECT * FROM gold.lp_liquidity_quarterly),
rc AS (SELECT a.statement_id, sum(c.distribution) r FROM silver.fact_capital_account a JOIN silver.fact_investor_cash_flow c
       ON c.investor_id = a.investor_id AND c.fund_id = a.fund_id AND c.flow_date <= a.period_end_date AND c.recallable GROUP BY ALL),
-- ILPA unfunded per fund statement: commitment - cumulative contributions + recallable LP distributions
st AS (SELECT a.investor_id, a.fund_id, a.period_end_date, greatest(a.commitment_amount - a.cumulative_contributions + coalesce(rc.r, 0), 0) u
       FROM silver.fact_capital_account a LEFT JOIN rc USING (statement_id)),
ca AS (SELECT investor_id, period_end_date AS as_of_date, sum(ending_balance_usd) nav, count(DISTINCT fund_id) nf
       FROM silver.fact_capital_account GROUP BY ALL),
-- programme unfunded = every fund held: its latest statement unfunded (0 once the fund is liquidated) at the as-of spot
un AS (SELECT l.investor_id, l.as_of_date,
              sum(CASE WHEN l.as_of_date >= liq.liquidated_from THEN 0 ELSE x.u END * fx.spot_rate) unf
       FROM (SELECT DISTINCT investor_id, as_of_date FROM l) l
       JOIN (SELECT l.investor_id, l.as_of_date, st.fund_id, arg_max(st.u, st.period_end_date) u FROM (SELECT DISTINCT investor_id, as_of_date FROM l) l
             JOIN st ON st.investor_id = l.investor_id AND st.period_end_date <= l.as_of_date GROUP BY ALL) x USING (investor_id, as_of_date)
       JOIN silver.dim_fund d ON d.fund_id = x.fund_id AND d."__END_AT" IS NULL
       LEFT JOIN fx ON fx.currency = d.fund_currency AND fx.month_end = l.as_of_date
       LEFT JOIN liq ON liq.fund_id = x.fund_id GROUP BY ALL),
cf AS (SELECT investor_id, last_day(make_date(year(flow_date), CAST(ceil(month(flow_date) / 3.0) * 3 AS INT), 1)) AS as_of_date,
              sum(contribution_usd) c, sum(distribution_usd) d FROM silver.fact_investor_cash_flow GROUP BY ALL)
SELECT l.*, ca.nav s_nav, un.unf s_unf, ca.nf s_nf, cf.c s_c, cf.d s_d,
       sum(l.calls_usd) OVER w4 c4, sum(l.distributions_usd) OVER w4 d4, sum(l.net_cash_flow_usd) OVER w4 n4
FROM l LEFT JOIN ca USING (investor_id, as_of_date) LEFT JOIN cf USING (investor_id, as_of_date) LEFT JOIN un USING (investor_id, as_of_date)
WINDOW w4 AS (PARTITION BY l.investor_id ORDER BY l.as_of_date ROWS BETWEEN 3 PRECEDING AND CURRENT ROW)"""
formulas("lp_liquidity_quarterly", {
    "nav_usd": "coalesce(s_nav, 0)", "unfunded_usd": "coalesce(s_unf, 0)", "calls_usd": "coalesce(s_c, 0)", "distributions_usd": "coalesce(s_d, 0)",
    "calls_ltm_usd": "c4", "distributions_ltm_usd": "d4", "net_cash_flow_ltm_usd": "n4",
}, src=f"({LQ})", tol=1e-9, prefix="agg")
exact("lp_liquidity_quarterly", {"active_funds": "coalesce(s_nf, 0)"}, src=f"({LQ})", prefix="agg")
formulas("lp_liquidity_quarterly", {
    "net_cash_flow_usd": "distributions_usd - calls_usd",
    "distribution_to_call_ratio_ltm": "sdiv(distributions_ltm_usd, calls_ltm_usd)",
    "total_exposure_usd": "nav_usd + unfunded_usd",
    "unfunded_to_nav_ratio": "sdiv(unfunded_usd, nav_usd)",
})

# --- firm AUM
AUM = """WITH f AS (SELECT * FROM gold.fund_performance_quarterly WHERE currency_basis = 'USD' AND benchmark_code = primary_benchmark),
a AS (SELECT as_of_date, strategy, sub_strategy, count(DISTINCT fund_id) n, sum(nav) nav, sum(unfunded) unf, sum(exposure) exp, sum(commitment) cmt,
             sum(paid_in) pi, sum(distributed) di FROM f GROUP BY ALL)
SELECT g.*, a.* FROM gold.firm_aum_quarterly g LEFT JOIN a USING (as_of_date, strategy, sub_strategy)"""
formulas("firm_aum_quarterly", {"nav_usd": "nav", "dry_powder_usd": "unf", "aum_usd": "exp", "commitments_usd": "cmt",
                                "paid_in_usd": "pi", "distributed_usd": "di"}, src=f"({AUM})", tol=1e-9, prefix="agg")
exact("firm_aum_quarterly", {"fund_count": "n"}, src=f"({AUM})", prefix="agg")
add("i:firm_aum_quarterly.aum=nav+dry_powder", "firm_aum_quarterly", "aum_usd nav_usd dry_powder_usd",
    "SELECT * FROM gold.firm_aum_quarterly WHERE NOT feq(aum_usd, nav_usd + dry_powder_usd, 1e-9)")
# --- NAV restatement
NR = """WITH h AS (SELECT * FROM silver.fund_nav_report_history),
a AS (SELECT fund_id, period_end_date, max(net_asset_value) FILTER (WHERE report_status = 'ESTIMATE') e,
             max(net_asset_value) FILTER (WHERE report_status = 'FINAL') f, max(net_asset_value) FILTER (WHERE report_status = 'RESTATED') r,
             min(reported_at) FILTER (WHERE report_status = 'FINAL') fr, count(*) n FROM h GROUP BY ALL)
SELECT g.*, a.e, a.f, a.r, a.fr, a.n FROM gold.nav_restatement_analysis g LEFT JOIN a USING (fund_id, period_end_date)"""
formulas("nav_restatement_analysis", {"estimate_nav": "e", "final_nav": "f", "restated_nav": "r"}, src=f"({NR})", prefix="agg")
exact("nav_restatement_analysis", {"report_versions": "n", "final_reported_at": "fr"}, src=f"({NR})", prefix="agg")
formulas("nav_restatement_analysis", {
    "authoritative_nav": "coalesce(restated_nav, final_nav, estimate_nav)",
    "estimate_vs_final_pct": "sdiv(estimate_nav, final_nav) - 1",
    "restatement_pct": "sdiv(restated_nav, final_nav) - 1",
})
exact("nav_restatement_analysis", {"was_restated": "restated_nav IS NOT NULL", "days_to_final": "date_diff('day', period_end_date, final_reported_at::DATE)"})
add("i:nav_restatement_analysis.authoritative=fact_fund_nav", "nav_restatement_analysis", "authoritative_nav",
    "SELECT * FROM gold.nav_restatement_analysis g JOIN silver.fact_fund_nav n USING (fund_id, period_end_date) WHERE NOT feq(g.authoritative_nav, n.net_asset_value, 1e-12)")

# =========================================================================== private credit
LM_IN = """SELECT g.*, p.principal_reported s_pr, p.unfunded_commitment s_uc, p.amortized_cost s_ac, p.accrued_interest s_ai,
       p.fair_value_price s_fvp, p.fair_value s_fv, p.internal_risk_rating s_irr, p.loan_status s_ls, p.non_accrual_flag s_naf,
       p.days_past_due s_dpd, p.fx_spot_to_usd s_fx, p.is_open s_open,
       d.commitment_amount s_cmt, d.spread_bps s_sp, d.floor_bps s_fl, d.fixed_coupon s_fc, d.pik_rate s_pik, d.oid_price s_oid,
       d.upfront_fee_pct s_fee, d.amortization_pct_annual s_am, d.covenant_lite s_cl, d.max_net_leverage_covenant s_mnl,
       d.min_interest_coverage_covenant s_mic, d.entry_senior_leverage s_esl, d.entry_total_leverage s_etl, d.entry_ltv s_eltv,
       d.entry_ev_multiple s_eev, d.internal_rating_at_close s_irc, d.origination_date s_od, d.maturity_date s_md,
       b.sponsor_backed s_spb, x.spot_rate s_spot
FROM gold.loan_metrics_quarterly g JOIN silver.fact_loan_position p USING (loan_id, as_of_date)
JOIN silver.dim_loan_facility_history d ON d.loan_id = g.loan_id AND g.as_of_date >= d.valid_from AND g.as_of_date < d.valid_to
JOIN silver.dim_borrower b ON b.borrower_id = d.borrower_id
LEFT JOIN fx x ON x.currency = g.currency AND x.month_end = last_day(g.as_of_date)"""
formulas("loan_metrics_quarterly", {
    "principal_reported": "s_pr", "unfunded_commitment": "s_uc", "amortized_cost": "s_ac", "accrued_interest": "s_ai",
    "fair_value_price": "s_fvp", "fair_value": "s_fv", "internal_risk_rating": "s_irr", "days_past_due": "s_dpd",
    "commitment_amount": "s_cmt", "spread_bps": "s_sp", "floor_bps": "s_fl", "fixed_coupon": "s_fc", "pik_rate": "s_pik",
    "oid_price": "s_oid", "upfront_fee_pct": "s_fee", "amortization_pct_annual": "s_am", "max_net_leverage_covenant": "s_mnl",
    "min_interest_coverage_covenant": "s_mic", "entry_senior_leverage": "s_esl", "entry_total_leverage": "s_etl",
    "entry_ltv": "s_eltv", "entry_ev_multiple": "s_eev", "internal_rating_at_close": "s_irc",
    "fx_spot_to_usd": "s_spot", "principal_outstanding": "abs(principal_reported)",
    "principal_outstanding_usd": "principal_outstanding * fx_spot_to_usd", "fair_value_usd": "fair_value * fx_spot_to_usd",
    "unfunded_commitment_usd": "unfunded_commitment * fx_spot_to_usd",
    "original_tenor_years": "mb(s_md, s_od) / 12",
}, src=f"({LM_IN})", tol=1e-9, prefix="src")
exact("loan_metrics_quarterly", {"loan_status": "s_ls", "non_accrual_flag": "s_naf", "covenant_lite": "s_cl", "sponsor_backed": "s_spb",
                                 "is_open": "loan_status IN ('PERFORMING','WATCHLIST','NON_ACCRUAL')",
                                 "dq_sign_corrected": "principal_reported < 0"}, src=f"({LM_IN})", prefix="src")
add("src:loan_metrics_quarterly.borrower_financials", "loan_metrics_quarterly",
    "ebitda_ltm net_leverage senior_leverage interest_coverage fixed_charge_coverage loan_to_value enterprise_value_estimate",
    """WITH g AS (SELECT * FROM gold.loan_metrics_quarterly),
            f AS (SELECT g.loan_id, g.as_of_date, arg_max(b.ebitda_ltm, b.period_end_date) e, arg_max(b.net_leverage, b.period_end_date) nl,
                         arg_max(b.senior_leverage, b.period_end_date) sl, arg_max(b.interest_coverage, b.period_end_date) ic,
                         arg_max(b.fixed_charge_coverage, b.period_end_date) fcc, arg_max(b.loan_to_value, b.period_end_date) ltv,
                         arg_max(b.enterprise_value_estimate, b.period_end_date) ev
                  FROM g JOIN silver.fact_borrower_financials b ON b.borrower_id = g.borrower_id AND b.period_end_date <= g.as_of_date GROUP BY ALL)
       SELECT * FROM g LEFT JOIN f USING (loan_id, as_of_date) WHERE NOT (feq(g.ebitda_ltm, f.e, 1e-9) AND feq(g.net_leverage, f.nl, 1e-9)
         AND feq(g.senior_leverage, f.sl, 1e-9) AND feq(g.interest_coverage, f.ic, 1e-9) AND feq(g.fixed_charge_coverage, f.fcc, 1e-9)
         AND feq(g.loan_to_value, f.ltv, 1e-9) AND feq(g.enterprise_value_estimate, f.ev, 1e-9))""",
    note="latest borrower financials on/before the as-of date")
add("i:silver.borrower_ratios", "loan_metrics_quarterly", "net_leverage senior_leverage interest_coverage fixed_charge_coverage loan_to_value",
    """SELECT * FROM silver.fact_borrower_financials WHERE NOT (
         feq(net_leverage, CASE WHEN ebitda_ltm > 0 THEN (total_debt - cash_balance) / ebitda_ltm END, 1e-9)
         AND feq(senior_leverage, CASE WHEN ebitda_ltm > 0 THEN senior_debt / ebitda_ltm END, 1e-9)
         AND feq(interest_coverage, sdiv(ebitda_ltm, interest_expense_ltm), 1e-9)
         AND feq(fixed_charge_coverage, sdiv(ebitda_ltm - capex_ltm, interest_expense_ltm), 1e-9)
         AND feq(loan_to_value, sdiv(total_debt, enterprise_value_estimate), 1e-9))""",
    note="ratio definitions applied where they are computed (silver), then carried to gold")
add("src:loan_metrics_quarterly.base_rate", "loan_metrics_quarterly", "base_rate",
    """SELECT * FROM gold.loan_metrics_quarterly g LEFT JOIN silver.market_reference_rate_monthly r
         ON r.rate_code = g.reference_rate AND r.month_end = last_day(g.as_of_date)
       WHERE NOT feq(g.base_rate, CASE WHEN g.rate_type = 'FIXED' THEN NULL ELSE r.rate END, 1e-12)""")
formulas("loan_metrics_quarterly", {
    "effective_base_rate": "CASE WHEN is_floating THEN greatest(coalesce(base_rate, 0), coalesce(floor_bps, 0) / 10000) END",
    "cash_coupon": "CASE WHEN is_floating THEN effective_base_rate + spread_bps / 10000 ELSE fixed_coupon END",
    "pik_coupon": "coalesce(pik_rate, 0)",
    "total_coupon": "cash_coupon + pik_coupon",
    "pik_share_of_coupon": "sdiv(pik_coupon, total_coupon)",
    "all_in_yield_at_par": "total_coupon + ((100 - coalesce(oid_price, 100)) / 100 + coalesce(upfront_fee_pct, 0)) / 3",
    "current_yield": "sdiv(cash_coupon * 100, fair_value_price)",  # cash coupon only: PIK is non-cash
    "amort_rate": "coalesce(amortization_pct_annual, 0)",
    "years_to_maturity": "mb(maturity_date, as_of_date) / 12",
    "years_since_origination": "mb(as_of_date, origination_date) / 12",
    "leverage_change_vs_entry": "net_leverage - entry_total_leverage",
    "ead": f"CASE WHEN is_open THEN principal_outstanding + {UNDRAWN_CCF} * coalesce(unfunded_commitment, 0) ELSE 0 END",
    "lgd": "CASE seniority WHEN 'FIRST_LIEN' THEN 0.35 WHEN 'UNITRANCHE' THEN 0.40 WHEN 'REVOLVER' THEN 0.30 WHEN 'SECOND_LIEN' THEN 0.60 "
           "WHEN 'MEZZANINE' THEN 0.75 WHEN 'SUBORDINATED' THEN 0.75 END",
    "pd_1y": "CASE WHEN loan_status = 'NON_ACCRUAL' THEN 1.0 ELSE CASE internal_risk_rating WHEN 1 THEN 0.005 WHEN 2 THEN 0.015 "
             "WHEN 3 THEN 0.04 WHEN 4 THEN 0.12 WHEN 5 THEN 0.35 ELSE 0.04 END END",
    "expected_loss_1y": "pd_1y * lgd * ead",
    "expected_loss_pct": "sdiv(expected_loss_1y, ead)",
    "rating_change_qoq": "internal_risk_rating - prev_rating",
}, tol=1e-9)
add("src:loan_metrics_quarterly.spread_to_maturity_bps", "loan_metrics_quarterly", "spread_to_maturity_bps",
    """WITH q AS (SELECT currency, month_end, CAST(regexp_extract(upper(tenor), '^([0-9.]+)[MY]$', 1) AS DOUBLE)
                         / CASE WHEN upper(tenor) LIKE '%M' THEN 12.0 ELSE 1.0 END AS t, avg(rate) r
                  FROM silver.market_reference_rate_monthly WHERE regexp_matches(upper(tenor), '^[0-9.]+[MY]$') GROUP BY ALL),
            b AS (SELECT g.loan_id, g.as_of_date, any_value(g.years_to_maturity) tm,
                         arg_max(q.r, q.t) FILTER (WHERE q.t <= g.years_to_maturity) r_lo, max(q.t) FILTER (WHERE q.t <= g.years_to_maturity) t_lo,
                         arg_min(q.r, q.t) FILTER (WHERE q.t >= g.years_to_maturity) r_hi, min(q.t) FILTER (WHERE q.t >= g.years_to_maturity) t_hi
                  FROM gold.loan_metrics_quarterly g JOIN q ON q.currency = g.currency AND q.month_end = g.as_of_date
                  WHERE NOT g.is_floating GROUP BY ALL),
            bm AS (SELECT loan_id, as_of_date, CASE WHEN t_lo IS NULL THEN r_hi WHEN t_hi IS NULL OR t_hi = t_lo THEN r_lo
                                                    ELSE r_lo + (r_hi - r_lo) * (tm - t_lo) / (t_hi - t_lo) END bench FROM b)
       SELECT g.*, bm.bench FROM gold.loan_metrics_quarterly g LEFT JOIN bm USING (loan_id, as_of_date)
       WHERE NOT feq(g.spread_to_maturity_bps,
                     (g.ytm - CASE WHEN g.is_floating THEN coalesce(g.base_rate, 0) ELSE bm.bench END) * 10000, 1e-9)""",
    note="over the floating base rate; fixed-rate loans over the same-tenor reference rate of the loan currency (linear in tenor, flat outside, "
         "same-tenor quotes averaged; NULL without quotes)")
exact("loan_metrics_quarterly", {
    "is_floating": "rate_type = 'FLOATING'",
    "floor_in_the_money": "is_floating AND floor_bps / 10000 > coalesce(base_rate, 0)",
    "is_downgrade": "rating_change_qoq > 0",
    "price_pct": "CASE WHEN is_open AND loan_status <> 'NON_ACCRUAL' AND fair_value_price > 0 THEN fair_value_price END",
})
LAG = """SELECT g.*, lag(internal_risk_rating) OVER w lr, lag(internal_risk_rating, 4) OVER w lr4, lag(loan_status) OVER w ls
FROM gold.loan_metrics_quarterly g WINDOW w AS (PARTITION BY loan_id ORDER BY as_of_date)"""
exact("loan_metrics_quarterly", {"prev_rating": "lr", "rating_4q_ago": "lr4", "prev_status": "ls",
                                 "defaulted_this_quarter": "loan_status = 'NON_ACCRUAL' AND coalesce(ls, '') <> 'NON_ACCRUAL'"},
      src=f"({LAG})", prefix="lag")
COV = """SELECT g.*, (SELECT min(c.headroom_pct) FROM silver.fact_covenant_test c WHERE c.loan_id = g.loan_id AND c.test_date = g.as_of_date) mh,
       (SELECT CASE WHEN count(*) = 0 THEN NULL WHEN bool_or(c.test_result = 'BREACH') THEN 1 ELSE 0 END FROM silver.fact_covenant_test c WHERE c.loan_id = g.loan_id AND c.test_date = g.as_of_date) bf,
       (SELECT CASE WHEN count(*) = 0 THEN NULL WHEN bool_or(c.waiver_granted) THEN 1 ELSE 0 END FROM silver.fact_covenant_test c WHERE c.loan_id = g.loan_id AND c.test_date = g.as_of_date) wf
FROM gold.loan_metrics_quarterly g"""
formulas("loan_metrics_quarterly", {"min_covenant_headroom": "mh"}, src=f"({COV})", prefix="agg")
exact("loan_metrics_quarterly", {"covenant_breach_flag": "bf", "covenant_waiver_flag": "wf"}, src=f"({COV})", prefix="agg")
add("i:loan_metrics_quarterly.ytw<=ytm", "loan_metrics_quarterly", "ytw ytm",
    "SELECT * FROM gold.loan_metrics_quarterly WHERE ytw > ytm + 1e-9")
add("i:loan_metrics_quarterly.wal<=remaining_term", "loan_metrics_quarterly", "wal_years years_to_maturity macaulay_duration",
    "SELECT * FROM gold.loan_metrics_quarterly WHERE wal_years > years_to_maturity + 1e-6 OR macaulay_duration > years_to_maturity + 1e-6",
    note="cash flows dated back from maturity: WAL and duration never exceed the remaining term")
formulas("loan_metrics_quarterly", {"modified_duration": "macaulay_duration / (1 + ytm / 4)"}, tol=1e-9)
add("i:loan_metrics_quarterly.ytw_past_call_protection", "loan_metrics_quarterly", "ytw call_protection",
    """SELECT * FROM gold.loan_metrics_quarterly WHERE price_pct > 100.0001
         AND (call_protection IS NULL OR years_since_origination >= len(string_split(call_protection, '/')))
         AND years_to_maturity > 0.5 AND abs(ytw - ytm) < 1e-12""",
    note="a premium loan prepayable at par now (protection expired or none) has YTW below YTM")
add("i:silver.dim_loan_facility=latest_version", "loan_metrics_quarterly", "spread_bps pik_rate maturity_date",
    """SELECT * FROM silver.dim_loan_facility d WHERE last_modified IS DISTINCT FROM (SELECT max(h.last_modified) FROM silver.dim_loan_facility_history h
         WHERE h.loan_id = d.loan_id)""", note="current terms = latest facility version by last_modified (SCD1)")
add("i:silver.dim_loan_facility_history.one_version_per_position", "loan_metrics_quarterly", "spread_bps",
    """SELECT p.loan_id, p.as_of_date, count(h.loan_id) n FROM silver.fact_loan_position p JOIN silver.dim_loan_facility d USING (loan_id)
       LEFT JOIN silver.dim_loan_facility_history h ON h.loan_id = p.loan_id AND p.as_of_date >= h.valid_from AND p.as_of_date < h.valid_to
       GROUP BY ALL HAVING count(h.loan_id) <> 1""", note="point-in-time terms: exactly one term version in force at each position date")
add("i:silver.dim_loan_facility_history.amendments_rolled_back", "loan_metrics_quarterly", "spread_bps",
    """WITH a AS (SELECT a.*, EXISTS (SELECT 1 FROM canonical.facility_amendment b WHERE b.loan_id = a.loan_id AND b.effective_date = a.effective_date
                                      AND b.new_spread_bps = a.old_spread_bps) AS chained
                  FROM canonical.facility_amendment a WHERE a.new_spread_bps IS NOT NULL AND a.old_spread_bps IS NOT NULL),
            g AS (SELECT g.loan_id, g.as_of_date, g.spread_bps,
                         (SELECT max(h.last_modified)::DATE FROM silver.dim_loan_facility_history h WHERE h.loan_id = g.loan_id
                            AND h.valid_from <= g.as_of_date AND h.valid_to > g.as_of_date) AS version_date
                  FROM gold.loan_metrics_quarterly g),
            nx AS (SELECT g.loan_id, g.as_of_date, g.spread_bps, arg_min(a.old_spread_bps, (a.effective_date, a.chained, a.amendment_id)) pre
                   FROM g JOIN a ON a.loan_id = g.loan_id AND a.effective_date > g.as_of_date AND a.effective_date <= g.version_date GROUP BY ALL)
       SELECT * FROM nx WHERE NOT feq(spread_bps, pre, 1e-12)""",
    note="before a repricing / benchmark transition that the facility record already reflects, the loan carries the pre-amendment spread "
         "(same-day amendments resolved by chain order, then booking order = amendment_id)")

# --- covenant monitoring
CM = """WITH s AS (SELECT *, lag(headroom_pct) OVER w ph,
       sum(CASE WHEN test_result = 'BREACH' THEN 1 ELSE 0 END) OVER w4 b4, sum(CASE WHEN waiver_granted THEN 1 ELSE 0 END) OVER w4 wv4
       FROM silver.fact_covenant_test
       WINDOW w AS (PARTITION BY loan_id, covenant_type ORDER BY test_date),
              w4 AS (PARTITION BY loan_id, covenant_type ORDER BY test_date ROWS BETWEEN 3 PRECEDING AND CURRENT ROW))
SELECT g.*, s.threshold s_t, s.actual_value s_a, s.direction s_d, s.test_result s_r, s.waiver_granted s_w, s.ph, s.b4, s.wv4
FROM gold.covenant_monitoring g JOIN s USING (test_id)"""
add("agg:covenant_monitoring.latest_test", "covenant_monitoring", "test_date",
    """SELECT * FROM gold.covenant_monitoring g WHERE test_date <> (SELECT max(test_date) FROM silver.fact_covenant_test s
         WHERE s.loan_id = g.loan_id AND s.covenant_type = g.covenant_type)""", note="gold keeps the latest test per loan and covenant")
formulas("covenant_monitoring", {"threshold": "s_t", "actual_value": "s_a", "prev_headroom": "ph"}, src=f"({CM})", prefix="src")
exact("covenant_monitoring", {"waiver_granted": "s_w", "direction": "s_d", "test_result": "s_r", "breaches_last_4": "b4", "waivers_last_4": "wv4"},
      src=f"({CM})", prefix="src")
formulas("covenant_monitoring", {
    "headroom_pct": "CASE WHEN direction = 'MAX' THEN (threshold - actual_value) / threshold ELSE (actual_value - threshold) / threshold END",
    "headroom_change": "headroom_pct - prev_headroom",
})
exact("covenant_monitoring", {
    "is_breach": "test_result = 'BREACH'",
    "early_warning": "headroom_pct < 0.10 AND NOT is_breach",
    "deteriorating": "headroom_change < -0.05",
})
add("i:covenant_monitoring.headroom_sign_vs_breach", "covenant_monitoring", "headroom_pct is_breach",
    "SELECT * FROM gold.covenant_monitoring WHERE (headroom_pct < -1e-12) <> is_breach")

# --- credit portfolio (fund x quarter) from loan_metrics_quarterly open loans
def wavg(x, w="principal_outstanding"):
    return f"sum({x} * {w}) FILTER (WHERE {x} IS NOT NULL AND NOT isnan({x})) / sum({w}) FILTER (WHERE {x} IS NOT NULL AND NOT isnan({x}))"


def share(cond, w="principal_outstanding", base="TRUE"):
    # 0.0 when nothing qualifies, NULL when the denominator is 0
    return f"sdiv(coalesce(sum({w}) FILTER (WHERE ({cond}) AND ({base})), 0), sum({w}) FILTER (WHERE {base}))"


CP_AGG = {
    "par_outstanding": "sum(principal_outstanding)", "amortized_cost": "sum(amortized_cost)", "fair_value": "sum(fair_value)",
    "unfunded_commitments": "sum(unfunded_commitment)", "fair_value_usd": "sum(fair_value_usd)",
    "wa_price": "sum(fair_value) / sum(principal_outstanding) * 100",
    "wa_spread_bps": wavg("spread_bps"), "wa_cash_coupon": wavg("cash_coupon"), "wa_total_coupon": wavg("total_coupon"),
    "wa_all_in_yield_at_par": wavg("all_in_yield_at_par"), "wa_ytm": wavg("ytm", "fair_value"), "wa_ytw": wavg("ytw", "fair_value"),
    "wa_yield_to_3yr": wavg("yield_to_3yr", "fair_value"), "wa_spread_duration": wavg("modified_duration", "fair_value"),
    "wa_wal_years": wavg("wal_years"), "wa_remaining_life_years": wavg("years_to_maturity"), "wa_net_leverage": wavg("net_leverage"),
    "wa_senior_leverage": wavg("senior_leverage"), "wa_interest_coverage": wavg("interest_coverage"),
    "wa_fixed_charge_coverage": wavg("fixed_charge_coverage"), "wa_ltv": wavg("loan_to_value"), "wa_risk_rating": wavg("internal_risk_rating"),
    "pct_first_lien": share("seniority IN ('FIRST_LIEN','UNITRANCHE','REVOLVER')"), "pct_floating_rate": share("is_floating"),
    "pct_covenant_lite": share("covenant_lite"), "pct_sponsor_backed": share("sponsor_backed"), "pct_par_with_pik": share("pik_coupon > 0"),
    "pik_income_share": "sum(principal_outstanding * pik_coupon) / sum(principal_outstanding * total_coupon)",
    "pct_floors_in_the_money": share("floor_in_the_money", base="is_floating"),
    "non_accrual_rate_cost": share("loan_status = 'NON_ACCRUAL'", "amortized_cost"), "non_accrual_rate_fv": share("loan_status = 'NON_ACCRUAL'", "fair_value"),
    "watchlist_rate": share("loan_status = 'WATCHLIST'"), "pct_rated_4_or_5": share("internal_risk_rating >= 4"),
    "pct_in_covenant_breach": share("covenant_breach_flag = 1"), "pct_downgraded_qoq": share("is_downgrade"),
    "defaulted_par_in_quarter": "coalesce(sum(principal_outstanding) FILTER (WHERE defaulted_this_quarter), 0)",
    "expected_loss_1y": "sum(expected_loss_1y)", "expected_loss_rate": "sum(expected_loss_1y) / sum(ead)",
    "unrealized_gain_loss": "sum(fair_value) - sum(amortized_cost)",
}
CP = f"""WITH l AS (SELECT * FROM gold.loan_metrics_quarterly WHERE is_open),
a AS (SELECT fund_id, as_of_date, count(*) a_open, count(DISTINCT borrower_id) a_borr, {", ".join(f"{v} AS a_{k}" for k, v in CP_AGG.items())} FROM l GROUP BY ALL),
ob AS (SELECT fund_id, as_of_date, borrower_id, sum(principal_outstanding) p FROM l GROUP BY ALL),
hh AS (SELECT fund_id, as_of_date, sum(p * p) / (sum(p) * sum(p)) hhi,
              sdiv(coalesce(sum(p) FILTER (WHERE rk <= 10), 0), sum(p)) top10 FROM (SELECT *, row_number() OVER (PARTITION BY fund_id, as_of_date ORDER BY p DESC) rk FROM ob) GROUP BY ALL),
se AS (SELECT fund_id, as_of_date, sector, sum(principal_outstanding) p FROM l GROUP BY ALL),
sh AS (SELECT fund_id, as_of_date, sum(p * p) / (sum(p) * sum(p)) shhi, max(p) / sum(p) lsw FROM se GROUP BY ALL),
tx AS (SELECT fund_id, quarter_end AS as_of_date,
              sum(amount) FILTER (WHERE transaction_type = 'WRITE_OFF') wo, sum(amount) FILTER (WHERE transaction_type = 'RECOVERY') rc,
              sum(amount) FILTER (WHERE cash_flow_class = 'INCOME') inc, sum(amount) FILTER (WHERE cash_flow_class = 'FUNDING') fnd,
              sum(amount) FILTER (WHERE transaction_type = 'PREPAYMENT') pp FROM silver.fact_loan_transaction GROUP BY ALL)
SELECT c.*, a.*, hh.hhi, hh.top10, sh.shhi, sh.lsw, tx.wo, tx.rc, tx.inc, tx.fnd, tx.pp,
       avg(c.par_outstanding) OVER w4 apl, sum(c.defaulted_par_in_quarter) OVER w4 dp4, sum(c.realized_losses_in_quarter) OVER w4 rl4,
       sum(c.prepayments_in_quarter) OVER w4 pp4
FROM gold.credit_portfolio_quarterly c LEFT JOIN a USING (fund_id, as_of_date) LEFT JOIN hh USING (fund_id, as_of_date)
LEFT JOIN sh USING (fund_id, as_of_date) LEFT JOIN tx USING (fund_id, as_of_date)
WINDOW w4 AS (PARTITION BY c.fund_id ORDER BY (year(c.as_of_date) * 4 + quarter(c.as_of_date) - 1) RANGE BETWEEN 3 PRECEDING AND CURRENT ROW)"""
formulas("credit_portfolio_quarterly", {k: f"a_{k}" for k in CP_AGG}, src=f"({CP})", tol=1e-9, prefix="agg")
formulas("credit_portfolio_quarterly", {
    "obligor_hhi": "hhi", "top10_obligor_concentration": "top10", "sector_hhi": "shhi", "largest_sector_weight": "lsw",
    "realized_losses_in_quarter": "coalesce(wo, 0)", "recoveries_in_quarter": "coalesce(rc, 0)", "income_received_in_quarter": "coalesce(inc, 0)",
    "new_fundings_in_quarter": "coalesce(fnd, 0)", "prepayments_in_quarter": "coalesce(pp, 0)", "avg_par_ltm": "apl",
    "default_rate_ltm": "sdiv(dp4, avg_par_ltm)", "net_loss_rate_ltm": "sdiv(rl4, avg_par_ltm)", "prepayment_rate_ltm": "sdiv(pp4, avg_par_ltm)",
}, src=f"({CP})", tol=1e-9, prefix="agg")
exact("credit_portfolio_quarterly", {"open_loan_count": "a_open", "borrower_count": "a_borr"}, src=f"({CP})", prefix="agg")
add("i:credit_portfolio_quarterly.ranges", "credit_portfolio_quarterly", "obligor_hhi sector_hhi top10_obligor_concentration",
    """SELECT * FROM gold.credit_portfolio_quarterly WHERE obligor_hhi < 1.0 / borrower_count - 1e-12 OR obligor_hhi > 1 + 1e-12
         OR top10_obligor_concentration > 1 + 1e-12 OR sector_hhi < obligor_hhi - 1e-12""")

# --- loan performance
LP = """WITH g AS (SELECT * FROM gold.loan_performance_quarterly),
t AS (SELECT g.loan_id, g.as_of_date, sum(t.amount) FILTER (WHERE t.cash_flow_class = 'FUNDING') f,
             sum(t.amount) FILTER (WHERE t.cash_flow_class IN ('INCOME','PRINCIPAL')) r
      FROM (SELECT DISTINCT loan_id, as_of_date FROM g) g JOIN silver.fact_loan_transaction t ON t.loan_id = g.loan_id AND t.flow_date <= g.as_of_date GROUP BY ALL)
SELECT g.*, t.f, t.r, m.fair_value m_fv, m.accrued_interest m_ai FROM g LEFT JOIN t USING (loan_id, as_of_date)
LEFT JOIN gold.loan_metrics_quarterly m USING (loan_id, as_of_date)"""
formulas("loan_performance_quarterly", {"funded_amount": "coalesce(f, 0)", "cash_received": "coalesce(r, 0)",
                                        "fair_value_incl_accrued": "m_fv + coalesce(m_ai, 0)"}, src=f"({LP})", prefix="agg")
formulas("loan_performance_quarterly", {"moic": "sdiv(cash_received + fair_value_incl_accrued, funded_amount)"})

# --- credit return attribution
CR = """WITH c AS (SELECT * FROM gold.credit_return_attribution_quarterly),
p AS (SELECT fund_id, as_of_date, sum(fair_value) fv, sum(amortized_cost) cost FROM gold.loan_metrics_quarterly GROUP BY ALL),
t AS (SELECT fund_id, quarter_end AS as_of_date, sum(amount) FILTER (WHERE cash_flow_class = 'INCOME') inc,
             sum(amount) FILTER (WHERE cash_flow_class = 'FUNDING') fnd, sum(amount) FILTER (WHERE cash_flow_class = 'PRINCIPAL') pb,
             sum(amount) FILTER (WHERE transaction_type = 'PIK_CAPITALIZATION') pik,
             -- GIPS day weights W = (CD - D_i) / CD over the calendar quarter
             sum(datediff('day', flow_date, quarter_end) / datediff('day', last_day(quarter_end - INTERVAL 3 MONTH), quarter_end)
                 * CASE cash_flow_class WHEN 'FUNDING' THEN amount WHEN 'PRINCIPAL' THEN -amount ELSE 0 END) wn
      FROM silver.fact_loan_transaction GROUP BY ALL)
SELECT c.*, p.fv s_fv, p.cost s_cost, t.inc, t.fnd, t.pb, t.pik, coalesce(t.wn, 0) wn,
       (SELECT p2.fv FROM p p2 WHERE p2.fund_id = c.fund_id AND p2.as_of_date < c.as_of_date ORDER BY p2.as_of_date DESC LIMIT 1) l_fv,
       exp(sum(ln(1 + c.income_return)) OVER w4) - 1 ir4, exp(sum(ln(1 + c.capital_return)) OVER w4) - 1 cr4,
       exp(sum(ln(1 + c.total_gross_return)) OVER w4) - 1 tr4
FROM c LEFT JOIN p USING (fund_id, as_of_date) LEFT JOIN t USING (fund_id, as_of_date)
WINDOW w AS (PARTITION BY c.fund_id ORDER BY c.as_of_date), w4 AS (PARTITION BY c.fund_id ORDER BY (year(c.as_of_date) * 4 + quarter(c.as_of_date) - 1) RANGE BETWEEN 3 PRECEDING AND CURRENT ROW)"""
formulas("credit_return_attribution_quarterly", {
    "fv": "s_fv", "cost": "s_cost", "income": "coalesce(inc, 0)", "fundings": "coalesce(fnd, 0)", "principal_back": "coalesce(pb, 0)",
    "pik_income": "coalesce(pik, 0)",
    "begin_fv": "l_fv", "avg_capital": "begin_fv + wn", "income_return_ltm": "ir4", "capital_return_ltm": "cr4", "total_gross_return_ltm": "tr4",
}, src=f"({CR})", tol=1e-9, prefix="agg")
formulas("credit_return_attribution_quarterly", {
    # GAAP / ILPA: capitalised PIK interest is (non-cash) income, not a capital gain
    "capital_gain_loss": "fv - begin_fv - fundings + principal_back - pik_income",
    "income_return": "sdiv(income + pik_income, avg_capital)",
    "capital_return": "sdiv(capital_gain_loss, avg_capital)",
    "total_gross_return": "income_return + capital_return",
})

# --- default events
DE = """WITH d AS (SELECT * FROM gold.credit_default_events),
m AS (SELECT * FROM gold.loan_metrics_quarterly),
first_na AS (SELECT loan_id, min(as_of_date) dd FROM m WHERE loan_status = 'NON_ACCRUAL' GROUP BY 1),
t AS (SELECT loan_id, sum(amount) FILTER (WHERE transaction_type = 'RECOVERY') rec, sum(amount) FILTER (WHERE transaction_type = 'WRITE_OFF') wo,
             min(flow_date) FILTER (WHERE transaction_type IN ('RECOVERY','WRITE_OFF')) rd FROM silver.fact_loan_transaction GROUP BY 1)
SELECT d.*, f.dd, m.principal_outstanding m_par, m.net_leverage m_nl, m.interest_coverage m_ic, m.prev_rating m_pr, m.lgd m_lgd,
       t.rec, t.wo, t.rd, m.origination_date m_od
FROM d LEFT JOIN first_na f USING (loan_id) LEFT JOIN m ON m.loan_id = d.loan_id AND m.as_of_date = d.default_date LEFT JOIN t USING (loan_id)"""
formulas("credit_default_events", {"par_at_default": "m_par", "leverage_at_default": "m_nl", "icr_at_default": "m_ic", "modelled_lgd": "m_lgd",
                                   "recovery_amount": "rec", "write_off_amount": "wo"}, src=f"({DE})", prefix="agg")
exact("credit_default_events", {"default_date": "dd", "rating_before_default": "m_pr", "resolution_date": "rd", "origination_date": "m_od"},
      src=f"({DE})", prefix="agg")
exact("credit_default_events", {"is_resolved": "resolution_date IS NOT NULL"})
formulas("credit_default_events", {
    "recovery_rate": "CASE WHEN is_resolved THEN recovery_amount / par_at_default END",
    "realized_lgd": "1 - recovery_rate",
    "months_to_resolution": "mb(resolution_date, default_date)",
    "months_from_origination_to_default": "mb(default_date, origination_date)",
})
add("i:credit_default_events=defaulted_this_quarter", "credit_default_events", "default_date",
    """SELECT loan_id FROM gold.loan_metrics_quarterly WHERE defaulted_this_quarter
       EXCEPT SELECT loan_id FROM gold.credit_default_events""")

# --- vintage loss curve
VL = """SELECT v.*, sum(defaults) OVER w cd, sum(defaulted_par) OVER w cdp, sum(net_loss) OVER w cnl
FROM gold.credit_vintage_loss_curve v WINDOW w AS (PARTITION BY sub_strategy, origination_vintage ORDER BY quarters_since_origination)"""
exact("credit_vintage_loss_curve", {"cumulative_defaults": "cd"}, src=f"({VL})", prefix="agg")
formulas("credit_vintage_loss_curve", {"cumulative_default_rate": "cdp / originated_commitment", "cumulative_net_loss_rate": "cnl / originated_commitment"},
         src=f"({VL})", tol=1e-9, prefix="agg")
VO = """WITH o AS (SELECT f.sub_strategy, l.origination_vintage, sum(l.commitment_amount) oc, count(*) n
           FROM silver.dim_loan_facility l JOIN silver.dim_fund f ON f.fund_id = l.fund_id AND f."__END_AT" IS NULL GROUP BY ALL),
dd AS (SELECT e.sub_strategy, l.origination_vintage, count(*) nd, sum(e.par_at_default) dp, sum(e.write_off_amount) wo
       FROM gold.credit_default_events e JOIN silver.dim_loan_facility l USING (loan_id) GROUP BY ALL),
v AS (SELECT sub_strategy, origination_vintage, any_value(originated_commitment) oc_g, any_value(loans_originated) n_g,
             sum(defaults) nd_g, sum(defaulted_par) dp_g, sum(net_loss) wo_g FROM gold.credit_vintage_loss_curve GROUP BY ALL)
SELECT * FROM v LEFT JOIN o USING (sub_strategy, origination_vintage) LEFT JOIN dd USING (sub_strategy, origination_vintage)"""
add("agg:credit_vintage_loss_curve.originated", "credit_vintage_loss_curve", "originated_commitment loans_originated",
    f"SELECT * FROM ({VO}) WHERE NOT feq(oc_g, oc, 1e-9) OR n_g IS DISTINCT FROM n")
add("agg:credit_vintage_loss_curve.defaults", "credit_vintage_loss_curve", "defaults defaulted_par net_loss quarters_since_origination",
    f"SELECT * FROM ({VO}) WHERE coalesce(nd_g, 0) <> coalesce(nd, 0) OR NOT feq(coalesce(dp_g, 0), coalesce(dp, 0), 1e-9) OR NOT feq(coalesce(wo_g, 0), coalesce(wo, 0), 1e-9)",
    note="vintage totals reconcile to credit_default_events")

# --- rating migration
add("agg:credit_rating_migration.transition_probability", "credit_rating_migration", "transition_probability loan_count",
    """SELECT * FROM (SELECT *, loan_count / sum(loan_count) OVER (PARTITION BY from_year, from_rating, is_pooled_all_years) p
         FROM gold.credit_rating_migration) WHERE NOT feq(transition_probability, p, 1e-9)""")
exact("credit_rating_migration", {"is_pooled_all_years": "from_year IS NULL"})
add("agg:credit_rating_migration.pooled=sum_of_years", "credit_rating_migration", "loan_count par",
    """WITH y AS (SELECT from_rating, to_state, sum(loan_count) n, sum(par) p FROM gold.credit_rating_migration WHERE from_year IS NOT NULL GROUP BY ALL)
       SELECT * FROM gold.credit_rating_migration m JOIN y USING (from_rating, to_state) WHERE m.from_year IS NULL AND (m.loan_count <> y.n OR NOT feq(m.par, y.p, 1e-9))""")
add("agg:credit_rating_migration.vs_positions", "credit_rating_migration", "loan_count par transition_probability",
    """WITH p AS (SELECT loan_id, as_of_date, principal_outstanding,
                   CASE WHEN loan_status IN ('NON_ACCRUAL','RESOLVED_LOSS','RESOLVED_RESTRUCTURED') THEN 'DEFAULT'
                        WHEN loan_status = 'REPAID' THEN 'REPAID' ELSE CAST(internal_risk_rating AS VARCHAR) END st
                 FROM silver.fact_loan_position),
            f AS (SELECT a.loan_id, year(a.as_of_date) y, a.st fr, a.principal_outstanding par,
                    coalesce((SELECT b.st FROM p b WHERE b.loan_id = a.loan_id AND b.as_of_date = last_day(a.as_of_date + INTERVAL 12 MONTH)),
                             (SELECT arg_max(b.st, b.as_of_date) FROM p b WHERE b.loan_id = a.loan_id)) ts
                  FROM p a WHERE month(a.as_of_date) = 12 AND a.st IN ('1','2','3','4','5')),
            x AS (SELECT y from_year, fr from_rating, ts to_state, count(*) n, sum(par) par FROM f GROUP BY ALL)
       SELECT * FROM x FULL JOIN (SELECT * FROM gold.credit_rating_migration WHERE from_year IS NOT NULL) m USING (from_year, from_rating, to_state)
       WHERE m.loan_count IS DISTINCT FROM x.n OR NOT feq(m.par, x.par, 1e-9)""",
    note="year-end rated loans -> state at the next year-end (terminal state carried forward), recomputed from silver positions")

# --- PD predictions
PDP = """SELECT p.*, m.lgd m_lgd, m.ead m_ead, m.pd_1y m_pd, m.loan_status m_ls FROM gold.loan_pd_predictions p
LEFT JOIN gold.loan_metrics_quarterly m ON m.loan_id = p.loan_id AND m.as_of_date = p.as_of_date::DATE"""
formulas("loan_pd_predictions", {"lgd": "m_lgd", "ead": "m_ead", "rating_based_pd_1y": "m_pd"}, src=f"({PDP})", prefix="src")
exact("loan_pd_predictions", {"loan_status": "m_ls"}, src=f"({PDP})", prefix="src")
formulas("loan_pd_predictions", {"model_expected_loss": "model_pd_4q * lgd * ead"})
add("i:loan_pd_predictions.model_pd_4q_range", "loan_pd_predictions", "model_pd_4q", "SELECT * FROM gold.loan_pd_predictions WHERE NOT (model_pd_4q BETWEEN 0 AND 1)")
LBL = """WITH na AS (SELECT loan_id, min(as_of_date) d FROM gold.loan_metrics_quarterly WHERE loan_status = 'NON_ACCRUAL' GROUP BY 1),
mx AS (SELECT max(as_of_date) mx FROM gold.loan_metrics_quarterly)
SELECT p.*, na.d na_d, mx.mx FROM gold.loan_pd_predictions p LEFT JOIN na USING (loan_id) CROSS JOIN mx"""
exact("loan_pd_predictions", {
    "default_next_4q": "CASE WHEN na_d > as_of_date::DATE AND na_d <= last_day(as_of_date::DATE + INTERVAL 12 MONTH) THEN 1 ELSE 0 END",
    "is_labelled": "last_day(as_of_date::DATE + INTERVAL 12 MONTH) <= mx OR coalesce(na_d > as_of_date::DATE AND na_d <= last_day(as_of_date::DATE + INTERVAL 12 MONTH), false)",
}, src=f"({LBL})", prefix="lbl")

# --- forecasts
FCF = """SELECT f.*, lag(f.paid_in) OVER w lpi, lag(f.nav) OVER w lnav,
       p.paid_in p_pi, p.nav p_nav, p.commitment p_cmt, j.fund_age_quarters j_age
FROM gold.fund_cash_flow_forecast f
LEFT JOIN gold.fund_performance_quarterly p ON p.fund_id = f.fund_id AND p.as_of_date = f.as_of_date::DATE AND p.currency_basis = 'LOCAL' AND p.benchmark_code = p.primary_benchmark
LEFT JOIN gold.fund_cash_flow_jcurve j ON j.fund_id = f.fund_id AND j.quarter_end = f.as_of_date::DATE
WINDOW w AS (PARTITION BY f.fund_id, f.as_of_date ORDER BY f.horizon_q)"""
formulas("fund_cash_flow_forecast", {
    "paid_in": "coalesce(lpi, p_pi) + contribution",
    "unfunded": "greatest(p_cmt - paid_in, 0)",
}, src=f"({FCF})", tol=1e-9, prefix="fc")
add("fc:fund_cash_flow_forecast.age_quarters", "fund_cash_flow_forecast", "age_quarters",
    f"SELECT * FROM ({FCF}) WHERE age_quarters IS DISTINCT FROM j_age + horizon_q")
add("i:fund_cash_flow_forecast.nonneg", "fund_cash_flow_forecast", "contribution distribution nav",
    "SELECT * FROM gold.fund_cash_flow_forecast WHERE contribution < -1e-9 OR distribution < -1e-9 OR nav < -1e-6")
LCF = """SELECT l.*, f.contribution, f.distribution, f.nav, f.unfunded, c.ca / d.fund_size * x.spot_rate k, f.fund_id AS f_fund
FROM gold.lp_cash_flow_forecast l
JOIN gold.fund_cash_flow_forecast f ON f.fund_id = l.fund_id AND f.horizon_q = l.horizon_q
JOIN (SELECT investor_id, fund_id, sum(commitment_amount) ca FROM silver.fact_commitment GROUP BY ALL) c ON c.investor_id = l.investor_id AND c.fund_id = l.fund_id
JOIN silver.dim_fund d ON d.fund_id = l.fund_id AND d."__END_AT" IS NULL
JOIN fx x ON x.currency = d.fund_currency AND x.month_end = (SELECT max(month_end) FROM fx WHERE currency = d.fund_currency)"""
formulas("lp_cash_flow_forecast", {"projected_call_usd": "contribution * k", "projected_distribution_usd": "distribution * k",
                                   "projected_nav_usd": "nav * k", "projected_unfunded_usd": "unfunded * k"}, src=f"({LCF})", tol=1e-9, prefix="fc")

# --- portfolio company KPIs
PCK = """SELECT k.*, s.revenue_ltm_reported s_rr, s.ebitda_ltm s_e, s.net_debt s_nd, s.cash_balance s_cb, s.capex_ltm s_cx, s.employees s_emp,
       s.revenue_ltm s_r, s.dq_units_error_corrected s_dq, x.spot_rate s_spot,
       s.l_r, s.l_e
FROM gold.portfolio_company_kpis_quarterly k
LEFT JOIN (SELECT *, lag(revenue_ltm, 4) OVER w l_r, lag(ebitda_ltm, 4) OVER w l_e FROM silver.fact_company_financials
           WINDOW w AS (PARTITION BY company_id ORDER BY period_end_date)) s USING (company_id, period_end_date)
LEFT JOIN fx x ON x.currency = k.currency AND x.month_end = last_day(k.period_end_date)"""
formulas("portfolio_company_kpis_quarterly", {
    "revenue_ltm_reported": "s_rr", "ebitda_ltm": "s_e", "net_debt": "s_nd", "cash_balance": "s_cb", "capex_ltm": "s_cx",
    "employees": "s_emp", "revenue_ltm": "s_r", "fx_spot_to_usd": "s_spot", "revenue_ltm_prior_year": "l_r", "ebitda_ltm_prior_year": "l_e",
}, src=f"({PCK})", tol=1e-9, prefix="src")
exact("portfolio_company_kpis_quarterly", {"dq_units_error_corrected": "s_dq"}, src=f"({PCK})", prefix="src")
formulas("portfolio_company_kpis_quarterly", {
    "revenue_ltm_usd": "revenue_ltm * fx_spot_to_usd", "ebitda_ltm_usd": "ebitda_ltm * fx_spot_to_usd", "net_debt_usd": "net_debt * fx_spot_to_usd",
    "revenue_growth_yoy": "sdiv(revenue_ltm, revenue_ltm_prior_year) - 1",
    "ebitda_growth_yoy": "CASE WHEN ebitda_ltm_prior_year > 0 THEN ebitda_ltm / ebitda_ltm_prior_year - 1 END",
    "ebitda_margin": "sdiv(ebitda_ltm, revenue_ltm)",
    "ebitda_margin_change_yoy_bps": "(ebitda_margin - sdiv(ebitda_ltm_prior_year, revenue_ltm_prior_year)) * 10000",
    "net_leverage": "CASE WHEN ebitda_ltm > 0 THEN net_debt / ebitda_ltm END",
    "capex_intensity": "sdiv(capex_ltm, revenue_ltm)",
    "rule_of_40": "(revenue_growth_yoy + ebitda_margin) * 100",
    "revenue_per_employee": "sdiv(revenue_ltm, employees)",
    "ev_to_ebitda": "CASE WHEN ebitda_ltm > 0 THEN enterprise_value / ebitda_ltm END",
    "ev_to_revenue": "sdiv(enterprise_value, revenue_ltm)",
    "multiple_change_since_entry": "valuation_multiple - entry_multiple",
    "revenue_cagr_since_entry": "CASE WHEN mb(period_end_date, investment_date) / 12 >= 1 AND revenue_ltm > 0 AND entry_revenue_ltm > 0 "
                                "THEN pow(revenue_ltm / entry_revenue_ltm, 12 / mb(period_end_date, investment_date)) - 1 END",
    "ebitda_cagr_since_entry": "CASE WHEN mb(period_end_date, investment_date) / 12 >= 1 AND ebitda_ltm > 0 AND entry_ebitda_ltm > 0 "
                               "THEN pow(ebitda_ltm / entry_ebitda_ltm, 12 / mb(period_end_date, investment_date)) - 1 END",
}, tol=1e-9)
exact("portfolio_company_kpis_quarterly", {"is_held": "fair_value IS NOT NULL"})
add("src:portfolio_company_kpis_quarterly.valuation", "portfolio_company_kpis_quarterly", "enterprise_value valuation_multiple fair_value",
    """SELECT * FROM gold.portfolio_company_kpis_quarterly k JOIN silver.fact_valuation v ON v.investment_id = k.investment_id AND v.valuation_date = k.period_end_date
       WHERE NOT (feq(k.enterprise_value, v.enterprise_value, 1e-9) AND feq(k.valuation_multiple, v.valuation_multiple, 1e-9) AND feq(k.fair_value, v.fair_value, 1e-9))""")
add("src:portfolio_company_kpis_quarterly.valuation_single_holder", "portfolio_company_kpis_quarterly", "enterprise_value valuation_multiple fair_value",
    """SELECT * FROM gold.portfolio_company_kpis_quarterly k JOIN silver.fact_valuation v ON v.investment_id = k.investment_id AND v.valuation_date = k.period_end_date
       WHERE k.company_id NOT IN (SELECT company_id FROM silver.fact_investment GROUP BY 1 HAVING count(*) > 1)
         AND NOT (feq(k.enterprise_value, v.enterprise_value, 1e-9) AND feq(k.valuation_multiple, v.valuation_multiple, 1e-9) AND feq(k.fair_value, v.fair_value, 1e-9))""",
    note="for companies held by a single investment the valuation inputs equal silver")
add("src:portfolio_company_kpis_quarterly.entry", "portfolio_company_kpis_quarterly", "entry_revenue_ltm entry_ebitda_ltm entry_multiple",
    """SELECT * FROM gold.portfolio_company_kpis_quarterly k JOIN silver.fact_investment i USING (investment_id)
       WHERE NOT (feq(k.entry_revenue_ltm, i.entry_revenue_ltm, 1e-9) AND feq(k.entry_ebitda_ltm, i.entry_ebitda_ltm, 1e-9) AND feq(k.entry_multiple, i.entry_multiple, 1e-9))""")
add("i:silver.units_error", "portfolio_company_kpis_quarterly", "dq_units_error_corrected revenue_ltm revenue_ltm_reported",
    """WITH s AS (SELECT *, lag(revenue_ltm_reported) OVER w p, lead(revenue_ltm_reported) OVER w n FROM silver.fact_company_financials
                  WINDOW w AS (PARTITION BY company_id ORDER BY period_end_date))
       SELECT * FROM s WHERE dq_units_error_corrected IS DISTINCT FROM coalesce(revenue_ltm_reported / coalesce(p, n) >= 100, false)
          OR NOT feq(revenue_ltm, CASE WHEN dq_units_error_corrected THEN revenue_ltm_reported / 1000 ELSE revenue_ltm_reported END, 1e-9)""")

# --- DQ scorecard
add("i:dq_scorecard.status", "dq_scorecard", "metric threshold",
    "SELECT * FROM gold.dq_scorecard WHERE status NOT IN ('PASS','FAIL','WARN') OR metric IS NULL OR threshold IS NULL")


# --- grain uniqueness (a duplicated grain silently double counts every aggregate built on it)
GRAINS = {
    "fund_performance_quarterly": "fund_id, as_of_date, currency_basis, benchmark_code",
    "lp_fund_performance_quarterly": "investor_id, fund_id, as_of_date, benchmark_code",
    "lp_portfolio_performance_quarterly": "investor_id, portfolio_scope, as_of_date, benchmark_code",
    "investment_performance_quarterly": "investment_id, as_of_date, benchmark_code",
    "investment_performance_current": "investment_id",
    "fund_nav_bridge_quarterly": "fund_id, as_of_date", "fund_gross_to_net": "fund_id, as_of_date",
    "fund_gross_performance_quarterly": "fund_id, as_of_date, benchmark_code", "fund_peer_ranking": "fund_id, as_of_date",
    "fund_cash_flow_jcurve": "fund_id, quarter_end", "fund_exposure_quarterly": "fund_id, as_of_date, dimension, dimension_value",
    "lp_look_through_exposure": "investor_id, as_of_date, dimension, dimension_value", "lp_liquidity_quarterly": "investor_id, as_of_date",
    "firm_aum_quarterly": "as_of_date, strategy, sub_strategy", "nav_restatement_analysis": "fund_id, period_end_date",
    "loan_metrics_quarterly": "loan_id, as_of_date", "credit_portfolio_quarterly": "fund_id, as_of_date",
    "covenant_monitoring": "test_id", "loan_performance_quarterly": "loan_id, as_of_date, benchmark_code",
    "credit_return_attribution_quarterly": "fund_id, as_of_date", "credit_default_events": "loan_id",
    "credit_vintage_loss_curve": "sub_strategy, origination_vintage, quarters_since_origination",
    "credit_rating_migration": "from_year, from_rating, to_state", "loan_pd_predictions": "loan_id, as_of_date",
    "fund_cash_flow_forecast": "fund_id, as_of_date, horizon_q", "lp_cash_flow_forecast": "investor_id, fund_id, horizon_q",
    "fund_portfolio_risk": "fund_id",
}
for t, k in GRAINS.items():
    add(f"grain:{t}", t, (), f"SELECT {k}, count(*) n FROM gold.{t} GROUP BY ALL HAVING count(*) > 1")
add("grain:portfolio_company_kpis_quarterly", "portfolio_company_kpis_quarterly", "fair_value enterprise_value valuation_multiple",
    "SELECT company_id, investment_id, period_end_date, count(*) n FROM gold.portfolio_company_kpis_quarterly GROUP BY ALL HAVING count(*) > 1")


# =========================================================================== SQL test
def _param(c: Check):
    return pytest.param(c, id=c.id, marks=[c.mark] if c.mark else [])


@pytest.mark.parametrize("check", [_param(c) for c in CHECKS])
def test_gold_invariant(con, check: Check):
    try:
        n = con.sql(f"SELECT count(*) FROM ({check.sql})").fetchall()[0][0]
    except duckdb.CatalogException as e:  # table absent in this warehouse build
        pytest.skip(str(e).splitlines()[0])
    if n:
        sample = con.sql(f"SELECT * FROM ({check.sql}) LIMIT 3").df()
        cols = [c for c in check.columns if c in sample.columns][:6]
        keys = [k for k in ("fund_id", "investor_id", "loan_id", "investment_id", "company_id", "as_of_date", "period_end_date") if k in sample.columns]
        pytest.fail(f"{n} violating rows for {check.table}.{','.join(check.columns)}\n{sample[keys + cols].to_string()}")


# =========================================================================== recompute from silver (reference maths)
N_SAMPLE = int(os.environ.get("PM_RECOMPUTE_SAMPLE", "60"))
IRR_TOL = 1e-6


@pytest.fixture(scope="module")
def index_levels(con):
    df = rows(con, "SELECT index_code, calendar_date, index_level FROM silver.market_index_level_daily ORDER BY 1, 2")
    df["calendar_date"] = pd.to_datetime(df["calendar_date"])
    return {k: v.set_index("calendar_date")["index_level"] for k, v in df.groupby("index_code")}


def _isnan(x):
    return x is None or (isinstance(x, float) and math.isnan(x)) or (x is pd.NA) or (isinstance(x, (np.floating,)) and np.isnan(x))


def ref_bundle(dates, c, d, nav, as_of, idx):
    """All since-inception metrics for one cash-flow stream, from the independent reference."""
    dates = [pd.Timestamp(x) for x in dates]
    as_of = pd.Timestamp(as_of)
    c = [float(x) for x in c]
    d = [float(x) for x in d]
    net = [x - y for x, y in zip(d, c)]
    roots = R.ref_xirr_all_roots(net + [nav], dates + [as_of])
    out = {
        "irr": R.ref_irr_with_terminal_value(net, dates, nav, as_of),  # root closest to 10% (glossary rule)
        "irr_roots": roots,
        "irr_has_multiple_roots": len(roots) > 1,
        "realized_irr": R.ref_xirr(net, dates),
        "realized_irr_roots": R.ref_xirr_all_roots(net, dates),
        "capital_duration_years": max(R.ref_capital_weighted_duration(dates, c, d, as_of), 0.0) if sum(c) > 0 else float("nan"),
    }
    if dates:
        j = R.ref_j_curve(dates, c, d)
        out.update(trough_net_cash_flow=j["trough_net_cash_flow"], trough_date=j["trough_date"],
                   breakeven_date=j["breakeven_date"] if j["trough_net_cash_flow"] < 0 else None)
    if idx is not None and sum(c) > 0:
        il = [float(idx.asof(x)) for x in dates]
        iT = float(idx.asof(as_of))
        p = R.ref_pme(dates, c, d, il, iT, nav, as_of)
        fvc = sum(ci * iT / i for ci, i in zip(c, il))
        p["index_irr_equivalent"] = R.ref_xirr([-x for x in c] + [fvc], dates + [as_of])
        # glossary: PME+ NULL and not reliable outside 0 <= lambda <= 10 and without distributions (lambda undefined);
        # LN-PME IRR NULL only when ln_pme_nav < 0 (both in R.ref_pme)
        lam = p["pme_plus_lambda"]
        p["pme_plus_reliable"] = bool(lam == lam and 0 <= lam <= 10)
        out.update(p)
    # GIPS 2020 (FND-020): no annualised rate for a stream under one year old (ACT/365 from the first cash flow)
    if not dates or (as_of - min(dates)).days / 365.0 < 1.0:
        for k in ("irr", "realized_irr", "direct_alpha", "direct_alpha_continuous", "ln_pme_irr", "pme_plus_irr", "index_irr_equivalent"):
            if k in out:
                out[k] = float("nan")
    return out


KNOWN_XIRR_NAN = []  # (key, column) where gold is NaN but an IRR exists - engine bug, asserted in test_xirr_nan_with_existing_root


def compare(gold_row, ref: dict, mapping: dict[str, str], key) -> list[str]:
    errs = []
    for gcol, rkey in mapping.items():
        if rkey not in ref:
            continue
        g, r = gold_row[gcol], ref[rkey]
        if gcol in ("trough_date", "breakeven_date"):
            gn, rn = _isnan(g) or pd.isna(g), r is None or pd.isna(r)
            if gn != rn or (not gn and pd.Timestamp(g) != pd.Timestamp(r)):
                errs.append(f"{key} {gcol}: gold={g} ref={r}")
            continue
        if isinstance(r, bool):
            if g is None or pd.isna(g) or bool(g) != r:
                errs.append(f"{key} {gcol}: gold={g} ref={r}")
            continue
        if _isnan(g) and _isnan(r):
            continue
        if _isnan(g) != _isnan(r):
            if _isnan(g) and gcol == "realized_irr":
                KNOWN_XIRR_NAN.append((key, gcol, r))
                continue
            errs.append(f"{key} {gcol}: gold={g} ref={r}")
            continue
        is_rate = gcol in ("irr", "gross_irr", "loan_irr", "realized_irr", "direct_alpha", "gross_direct_alpha", "direct_alpha_continuous",
                           "ln_pme_irr", "pme_plus_irr", "index_irr_equivalent")
        if is_rate:
            # several IRRs: the glossary rule reports the root closest to 10% (R.ref_xirr applies the same rule)
            ok = abs(g - r) <= IRR_TOL
        else:
            ok = abs(g - r) <= 1e-7 * max(1.0, abs(r))
        if not ok:
            errs.append(f"{key} {gcol}: gold={g} ref={r}")
    return errs


SI_MAP = {k: k for k in ("irr", "irr_has_multiple_roots", "pme_plus_reliable", "realized_irr", "capital_duration_years", "trough_net_cash_flow", "trough_date", "breakeven_date", "ks_pme",
                         "direct_alpha", "direct_alpha_continuous", "ln_pme_irr", "ln_pme_nav", "pme_plus_irr", "pme_plus_lambda", "index_irr_equivalent")}


def _flows_by(df, keys):
    return {k: g.sort_values("flow_date") for k, g in df.groupby(keys)}


def test_recompute_fund_performance(con, index_levels):
    """fund_performance_quarterly since-inception IRR/PME family vs reference on silver fund flows (LOCAL and USD)."""
    fp = rows(con, f"SELECT * FROM gold.fund_performance_quarterly USING SAMPLE {N_SAMPLE} ROWS (reservoir, 42)")
    cf = rows(con, "SELECT fund_id, flow_date, contribution, distribution, contribution_usd, distribution_usd FROM fcf")
    cf["flow_date"] = pd.to_datetime(cf["flow_date"])
    F = _flows_by(cf, "fund_id")
    errs = []
    for _, r in fp.iterrows():
        f = F.get(r.fund_id, cf.iloc[:0])
        f = f[f.flow_date <= pd.Timestamp(r.as_of_date)]
        usd = r.currency_basis == "USD"
        ref = ref_bundle(f.flow_date, f.contribution_usd if usd else f.contribution, f.distribution_usd if usd else f.distribution,
                         float(r.nav), r.as_of_date, index_levels[r.benchmark_code])
        errs += compare(r, ref, SI_MAP, (r.fund_id, str(r.as_of_date), r.currency_basis, r.benchmark_code))
    assert not errs, "\n".join(errs[:20])


def test_recompute_lp_fund_performance(con, index_levels):
    lp = rows(con, f"SELECT * FROM gold.lp_fund_performance_quarterly USING SAMPLE {N_SAMPLE} ROWS (reservoir, 42)")
    cf = rows(con, "SELECT investor_id, fund_id, flow_date, contribution, distribution FROM lp_ret")
    cf["flow_date"] = pd.to_datetime(cf["flow_date"])
    F = _flows_by(cf, ["investor_id", "fund_id"])
    errs = []
    for _, r in lp.iterrows():
        f = F.get((r.investor_id, r.fund_id), cf.iloc[:0])
        f = f[f.flow_date <= pd.Timestamp(r.as_of_date)]
        ref = ref_bundle(f.flow_date, f.contribution, f.distribution, float(r.nav), r.as_of_date, index_levels[r.benchmark_code])
        errs += compare(r, ref, SI_MAP, (r.investor_id, r.fund_id, str(r.as_of_date)))
    assert not errs, "\n".join(errs[:20])


def test_recompute_lp_portfolio_performance(con, index_levels):
    lp = rows(con, f"SELECT * FROM gold.lp_portfolio_performance_quarterly USING SAMPLE {N_SAMPLE} ROWS (reservoir, 42)")
    cf = rows(con, """SELECT i.investor_id, d.strategy, i.flow_date, i.contribution_usd, i.distribution_usd FROM lp_ret i
                      JOIN silver.dim_fund d ON d.fund_id = i.fund_id AND d."__END_AT" IS NULL""")
    cf["flow_date"] = pd.to_datetime(cf["flow_date"])
    errs = []
    for _, r in lp.iterrows():
        f = cf[(cf.investor_id == r.investor_id) & (cf.flow_date <= pd.Timestamp(r.as_of_date))]
        if r.portfolio_scope != "ALL":
            f = f[f.strategy == r.portfolio_scope]
        f = f.groupby("flow_date", as_index=False)[["contribution_usd", "distribution_usd"]].sum()
        ref = ref_bundle(f.flow_date, f.contribution_usd, f.distribution_usd, float(r.nav), r.as_of_date, index_levels[r.benchmark_code])
        errs += compare(r, ref, SI_MAP, (r.investor_id, r.portfolio_scope, str(r.as_of_date)))
    assert not errs, "\n".join(errs[:20])


def test_recompute_investment_performance(con, index_levels):
    ip = rows(con, f"SELECT * FROM gold.investment_performance_quarterly USING SAMPLE {N_SAMPLE} ROWS (reservoir, 42)")
    cf = rows(con, "SELECT investment_id, flow_date, contribution, distribution FROM silver.fact_investment_transaction")
    cf["flow_date"] = pd.to_datetime(cf["flow_date"])
    F = _flows_by(cf, "investment_id")
    m = dict(SI_MAP)
    m.pop("irr")
    m.pop("irr_has_multiple_roots")
    m["gross_irr"] = "irr"
    m["gross_irr_has_multiple_roots"] = "irr_has_multiple_roots"
    errs = []
    for _, r in ip.iterrows():
        f = F.get(r.investment_id, cf.iloc[:0])
        f = f[f.flow_date <= pd.Timestamp(r.as_of_date)]
        ref = ref_bundle(f.flow_date, f.contribution, f.distribution, float(r.unrealized_value), r.as_of_date, index_levels[r.benchmark_code])
        errs += compare(r, ref, m, (r.investment_id, str(r.as_of_date)))
    assert not errs, "\n".join(errs[:20])


def test_recompute_loan_performance(con, index_levels):
    lp = rows(con, f"SELECT * FROM gold.loan_performance_quarterly USING SAMPLE {N_SAMPLE} ROWS (reservoir, 42)")
    cf = rows(con, "SELECT loan_id, flow_date, contribution, distribution FROM silver.fact_loan_transaction")
    cf["flow_date"] = pd.to_datetime(cf["flow_date"])
    F = _flows_by(cf, "loan_id")
    errs = []
    for _, r in lp.iterrows():
        f = F.get(r.loan_id, cf.iloc[:0])
        f = f[f.flow_date <= pd.Timestamp(r.as_of_date)]
        ref = ref_bundle(f.flow_date, f.contribution, f.distribution, float(r.fair_value_incl_accrued), r.as_of_date, index_levels[r.benchmark_code])
        errs += compare(r, ref, {"loan_irr": "irr", "loan_irr_has_multiple_roots": "irr_has_multiple_roots", "ks_pme": "ks_pme",
                                 "direct_alpha": "direct_alpha"}, (r.loan_id, str(r.as_of_date)))
    assert not errs, "\n".join(errs[:20])


def test_recompute_fund_gross_performance(con, index_levels):
    gp = rows(con, f"SELECT * FROM gold.fund_gross_performance_quarterly USING SAMPLE {N_SAMPLE} ROWS (reservoir, 42)")
    cf = rows(con, """SELECT fund_id, flow_date, contribution, distribution FROM silver.fact_investment_transaction
                      UNION ALL SELECT fund_id, flow_date, contribution, distribution FROM silver.fact_loan_transaction""")
    cf["flow_date"] = pd.to_datetime(cf["flow_date"])
    F = _flows_by(cf, "fund_id")
    errs = []
    for _, r in gp.iterrows():
        f = F.get(r.fund_id, cf.iloc[:0])
        f = f[f.flow_date <= pd.Timestamp(r.as_of_date)].groupby("flow_date", as_index=False)[["contribution", "distribution"]].sum()
        ref = ref_bundle(f.flow_date, f.contribution, f.distribution, float(r.gross_unrealized_value), r.as_of_date, index_levels[r.benchmark_code])
        errs += compare(r, ref, {"gross_irr": "irr", "gross_irr_has_multiple_roots": "irr_has_multiple_roots", "gross_ks_pme": "ks_pme",
                                 "gross_direct_alpha": "direct_alpha"}, (r.fund_id, str(r.as_of_date)))
    assert not errs, "\n".join(errs[:20])


def test_xirr_nan_with_existing_root(con):
    cf = rows(con, "SELECT flow_date, contribution, distribution FROM fcf WHERE fund_id = 'F015' AND flow_date <= DATE '2019-09-30'")
    g = rows(con, "SELECT realized_irr FROM gold.fund_performance_quarterly WHERE fund_id = 'F015' AND as_of_date = DATE '2019-09-30' AND currency_basis = 'LOCAL'")
    roots = R.ref_xirr_all_roots(list(cf.distribution - cf.contribution), list(cf.flow_date))
    assert roots, "precondition: an IRR exists"
    assert not g.realized_irr.isna().any(), f"gold realized_irr NaN, reference roots {roots}; other sampled cases: {KNOWN_XIRR_NAN[:5]}"


# --------------------------------------------------------------------------- credit yields vs standard fixed-income reference
YIELD_SQL = """SELECT loan_id, as_of_date, price_pct, total_coupon, years_to_maturity, amort_rate, call_protection, years_since_origination,
       ytm, ytw, yield_to_3yr, macaulay_duration, modified_duration, wal_years
FROM gold.loan_metrics_quarterly WHERE price_pct IS NOT NULL AND years_to_maturity > 0"""


def _yield_errors(df, cols):
    """Standard loan maths (tests/metric_reference.py): flows dated back from maturity, clean marks + accrued interest,
    yield_to_3yr on the loan's own coupon grid, YTW over every coupon date >= 1 month away at the call price in force."""
    errs = []
    for _, r in df.iterrows():
        T, c, a, px = float(r.years_to_maturity), float(r.total_coupon), float(r.amort_rate), float(r.price_pct)
        ref = {"ytm": R.ref_yield_clean(px, c, T, T, a), "yield_to_3yr": R.ref_yield_clean(px, c, min(3.0, T), T, a),
               "ytw": R.ref_ytw_clean(px, c, T, a, r.call_protection, float(r.years_since_origination or 0.0))}
        ref.update(R.ref_durations(r.ytm, c, T, a))
        for col in cols:
            if col in ref and not abs(r[col] - ref[col]) <= 1e-7:
                errs.append(f"{r.loan_id} {r.as_of_date} {col}: gold={r[col]:.8f} ref={ref[col]:.8f} (T={T:.4f})")
    return errs


def test_recompute_loan_yields_whole_quarters(con):
    """ytm / yield_to_3yr / ytw / durations / WAL equal the reference when maturity is a whole number of quarters."""
    df = rows(con, YIELD_SQL + " AND abs(years_to_maturity * 4 - round(years_to_maturity * 4)) < 1e-9")
    assert len(df) > 20
    errs = _yield_errors(df, ["ytm", "yield_to_3yr", "ytw", "macaulay_duration", "modified_duration", "wal_years"])
    assert not errs, "\n".join(errs[:20])


def test_recompute_loan_yields_broken_periods(con):
    """Same with a broken first period (accrued interest, flows dated back from maturity)."""
    df = rows(con, YIELD_SQL + f" AND abs(years_to_maturity * 4 - round(years_to_maturity * 4)) >= 1e-9 USING SAMPLE {max(N_SAMPLE, 200)} ROWS (reservoir, 42)")
    errs = _yield_errors(df, ["ytm", "yield_to_3yr", "ytw", "macaulay_duration", "modified_duration", "wal_years"])
    assert not errs, f"{len(errs)} mismatches\n" + "\n".join(errs[:10])


# =========================================================================== registry coverage
COVERED_BY_PYTHON = {
    "fund_performance_quarterly": set(SI_MAP), "lp_fund_performance_quarterly": set(SI_MAP), "lp_portfolio_performance_quarterly": set(SI_MAP),
    "investment_performance_quarterly": set(SI_MAP) - {"irr", "irr_has_multiple_roots"} | {"gross_irr", "gross_irr_has_multiple_roots"},
    "loan_performance_quarterly": {"loan_irr", "loan_irr_has_multiple_roots", "ks_pme", "direct_alpha"},
    "fund_gross_performance_quarterly": {"gross_irr", "gross_irr_has_multiple_roots", "gross_ks_pme", "gross_direct_alpha"},
    "loan_metrics_quarterly": {"ytm", "ytw", "yield_to_3yr", "macaulay_duration", "modified_duration", "wal_years"},
}

# Registry columns that cannot be checked from data alone, with the reason.
NOT_VERIFIABLE = {
    ("loan_pd_predictions", "model_pd_4q"): "ML model output (MLflow champion); only range [0,1] and model_expected_loss = pd*lgd*ead are checked",
    ("fund_cash_flow_forecast", "contribution"): "Takahashi-Alexander projection depends on calibrated parameters not persisted in gold; checked non-negative and paid_in roll-forward",
    ("fund_cash_flow_forecast", "distribution"): "TA projection (parameters not persisted); checked non-negative",
    ("fund_cash_flow_forecast", "nav"): "TA projection (parameters not persisted); checked non-negative",
    ("dq_scorecard", "metric"): "data-quality control measurements are defined per control in code; only status / threshold domain checked",
    ("dq_scorecard", "threshold"): "per-control configuration value",
}


def test_registry_coverage():
    """Every (gold table, column) in model/metrics.yaml is named by a check here (or listed in NOT_VERIFIABLE)."""
    reg = yaml.safe_load((REPO / "model" / "metrics.yaml").read_text())["metrics"]
    covered: dict[str, set] = {}
    for c in CHECKS:
        covered.setdefault(c.table, set()).update(c.columns)
    for t, cols in COVERED_BY_PYTHON.items():
        covered.setdefault(t, set()).update(cols)
    missing = []
    for m in reg:
        for t in m.get("gold_tables") or []:
            if m["metric"] not in covered.get(t, set()) and (t, m["metric"]) not in NOT_VERIFIABLE:
                missing.append(f"{t}.{m['metric']} ({m['kind']})")
    assert not missing, f"{len(missing)} registry columns without an invariant:\n" + "\n".join(sorted(missing))



def test_liquidated_funds_have_no_unfunded_commitment(con):
    """Uncalled commitments are released when a fund is liquidated: unfunded is 0 at fund and LP level (and therefore contributes no dry
    powder / AUM) from the fund's economic liquidation date. The SCD2 __START_AT of the LIQUIDATED dim_fund version is the snapshot load
    date, so the economic date is used (view ``liq``: wound-up funds only - current status LIQUIDATED or term ended - from the quarter of
    the last fund cash flow / first quarter after the last positive NAV). Every currently LIQUIDATED fund must have one."""
    missing = rows(con, """SELECT d.fund_id FROM silver.dim_fund d LEFT JOIN liq USING (fund_id)
                           WHERE d."__END_AT" IS NULL AND d.fund_status = 'LIQUIDATED' AND liq.liquidated_from IS NULL""")
    assert missing.empty, f"LIQUIDATED funds without an economic liquidation date: {missing.fund_id.tolist()}"
    liq = "liq"
    for t in ("fund_performance_quarterly", "lp_fund_performance_quarterly"):
        bad = rows(con, f"""SELECT g.fund_id, g.as_of_date, g.unfunded FROM gold.{t} g JOIN {liq} l USING (fund_id)
                            WHERE g.as_of_date >= l.liquidated_from AND abs(coalesce(g.unfunded, 0)) > 0.01 LIMIT 5""")
        assert bad.empty, f"{t}: unfunded after liquidation, e.g. {bad.to_dict('records')}"
    bad = rows(con, """SELECT p.investor_id, p.as_of_date, p.unfunded, l.unfunded_usd FROM gold.lp_portfolio_performance_quarterly p
                       JOIN gold.lp_liquidity_quarterly l USING (investor_id, as_of_date)
                       WHERE p.portfolio_scope = 'ALL' AND abs(p.unfunded - l.unfunded_usd) > greatest(1.0, 1e-6 * abs(l.unfunded_usd)) LIMIT 5""")
    assert bad.empty, f"LP programme unfunded differs between portfolio and liquidity views, e.g. {bad.to_dict('records')}"

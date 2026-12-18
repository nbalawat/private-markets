"""Independent reference calculator for the golden dataset.

Reads ONLY tests/golden/raw (the files a client would deliver) plus the documented client parameters, applies the
data-quality rules and metric definitions of model/glossary.yaml and industry standards, and writes
tests/golden/expected.yaml: one expected value per (gold table, key, column) with the arithmetic that produced it.

It deliberately does not import src/pm_analytics or src/pipelines: the point is a second, independent implementation.
Conventions (all from model/glossary.yaml unless noted):
* XIRR: ACT/365, Excel semantics, cash flows on the same date netted, NULL when flows do not change sign.
* GIPS 2020: annualised rates (IRR, PME rates, direct alpha) are NULL until a year after the first cash flow.
* PME: Kaplan-Schoar (2005) KS-PME, Gredil-Griffiths-Stucke Direct Alpha, Long-Nickels (1996) ICM, Rouvinez (2003) PME+,
  index level on a date = last observation on or before that date (forward fill on a calendar grid).
* months_between: Spark semantics (whole months when both dates are month-ends or the same day of month).
* Credit yields: nominal annual, quarterly compounding, quarterly cash flows to maturity on the current par of 100.
* Basel-style expected loss EL = PD x LGD x EAD, EAD = drawn + CCF x undrawn (client parameter undrawn_ccf, 40%).
* Percentiles of peer groups: nearest-rank (Spark percentile_approx) - golden peer groups have 5 members so the
  nearest-rank and linear-interpolation conventions coincide; fund percentile = share of peers STRICTLY below.

Run:  python tests/golden/reference.py      (rewrites tests/golden/expected.yaml)
"""

from __future__ import annotations

import csv
import glob
import json
import math
import os
from collections import defaultdict
from datetime import date, datetime, timedelta

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "raw")
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
PARAMS = yaml.safe_load(open(os.path.join(ROOT, "clients", "golden", "client.yaml")))["parameters"]

# ============================================================================== helpers
def D(s):
    if s is None or s == "":
        return None
    if isinstance(s, date):
        return s
    s = s.strip()
    if "/" in s:  # US format MM/dd/yyyy
        m, d, y = s.split("/")
        return date(int(y), int(m), int(d))
    return date.fromisoformat(s[:10])


def F(s):
    if s is None or s == "":
        return None
    return float(s)


def B(s):
    return str(s).strip().lower() == "true"


def read_csv(folder):
    rows = []
    for f in sorted(glob.glob(os.path.join(RAW, folder, "*.csv"))):
        rows += list(csv.DictReader(open(f)))
    return rows


def read_json(folder):
    rows = []
    for f in sorted(glob.glob(os.path.join(RAW, folder, "*.json"))):
        rows += [json.loads(l) for l in open(f) if l.strip()]
    return rows


def month_end(d):
    nm = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return date.fromordinal(nm.toordinal() - 1)


def quarter_end(d):
    m = ((d.month - 1) // 3 + 1) * 3
    return month_end(date(d.year, m, 1))


def is_me(d):
    return month_end(d) == d


def months_between(d1, d2):
    """Spark months_between(d1, d2) (roundOff=true, 8 digits)."""
    if d1.day == d2.day or (is_me(d1) and is_me(d2)):
        return float((d1.year - d2.year) * 12 + d1.month - d2.month)
    v = (d1.year - d2.year) * 12 + d1.month - d2.month + (d1.day - d2.day) / 31.0
    return round(v, 8)


def yf(d0, d1):
    return (d1 - d0).days / 365.0


def m(x):
    return f"{x / 1e6:,.6g}m" if x is not None else "NULL"


def r6(x):
    return None if x is None else float(x)


def xnpv(rate, flows):
    t0 = flows[0][0]
    return sum(a / (1 + rate) ** yf(t0, t) for t, a in flows)


def _netted(flows):
    agg = defaultdict(float)
    for t, a in flows:
        agg[t] += a
    return sorted((t, a) for t, a in agg.items() if abs(a) > 0)


def xirr_roots(flows):
    """Every IRR in (-100%, +1e4) of the (date-netted) flows: scan a rate grid for NPV sign changes, bisect each."""
    fl = _netted(flows)
    if not fl or not (any(a > 0 for _, a in fl) and any(a < 0 for _, a in fl)) or len({t for t, _ in fl}) < 2:
        return []
    grid = [-0.990001 + k * 0.0005 for k in range(int((3.0 + 0.990001) / 0.0005) + 1)]  # IRRs below -99%: not meaningful -> NULL + [3.0 * 1.05 ** k for k in range(1, 170)]
    roots, prev_r, prev_f = [], None, None
    for r in grid:
        try:
            f = xnpv(r, fl)
        except OverflowError:
            prev_r, prev_f = None, None
            continue
        if f == 0:
            roots.append(r)
        elif prev_f is not None and (f > 0) != (prev_f > 0):
            roots.append(solve(lambda y: xnpv(y, fl), prev_r, r, 200))
        prev_r, prev_f = r, f
    return [r for r in roots if r >= -0.99 - 1e-9]


def xirr(flows):
    """flows: list of (date, amount). Same-date flows netted. NULL if no sign change. With several IRRs the glossary rule
    applies: the root closest to 10% (ties to the lower rate)."""
    roots = xirr_roots(flows)
    return min(roots, key=lambda r: (abs(r - 0.10), r)) if roots else None


def flows_txt(flows, scale=1e6):
    agg = defaultdict(float)
    for t, a in flows:
        agg[t] += a
    return "[" + ", ".join(f"{t.isoformat()}: {a / scale:+.6g}" for t, a in sorted(agg.items()) if abs(a) > 0) + "] (m)"


def solve(f, lo, hi, it=300):
    flo = f(lo)
    for _ in range(it):
        mid = (lo + hi) / 2
        fm = f(mid)
        if (fm > 0) == (flo > 0):
            lo, flo = mid, fm
        else:
            hi = mid
    return (lo + hi) / 2


def pct_rank_nearest(vals, p):
    s = sorted(vals)
    k = max(1, math.ceil(p * len(s)))
    return s[k - 1]


# ============================================================================== load + silver rules
class Data:
    def __init__(self):
        # ---- market
        lv = {}
        for r in read_csv("market_data/index_levels"):
            lv[(r["index_code"], D(r["price_date"]))] = float(r["index_level"])  # duplicates collapse
        self.index = defaultdict(list)
        for (c, d), v in lv.items():
            self.index[c].append((d, v))
        for c in self.index:
            self.index[c].sort()
        self.sofr = {}
        self.rates = read_csv("market_data/reference_rates")
        for r in read_csv("market_data/reference_rates"):
            if r["rate_code"] == "USD_TERM_SOFR_3M":
                self.sofr[month_end(D(r["rate_date"]))] = float(r["rate"])
        self.fx = {}
        for r in read_csv("market_data/fx_rates"):
            self.fx[(r["from_currency"], month_end(D(r["rate_date"])))] = (float(r["spot_rate"]), float(r["average_rate"]))
        self.peers = read_csv("market_data/peer_benchmarks")
        self.countries = {r["country_code"]: r for r in read_csv("reference/countries")}
        # ---- funds (SCD2: current = latest updated_at)
        fr = read_csv("fund_admin/funds")
        self.fund_versions = defaultdict(list)
        for r in fr:
            self.fund_versions[r["fund_id"]].append(r)
        self.funds = {k: max(v, key=lambda r: r["updated_at"]) for k, v in self.fund_versions.items()}
        self.investors = {}
        for r in read_json("fund_admin/investors"):
            if r["investor_id"] not in self.investors or r["updated_at"] > self.investors[r["investor_id"]]["updated_at"]:
                self.investors[r["investor_id"]] = r
        self.commit = {(r["investor_id"], r["fund_id"]): r for r in read_csv("fund_admin/commitments")}
        # ---- fund cash flows: parse dates, quarantine (amount_present, amount_positive, date_parseable, known_fund,
        #      valid_direction), de-duplicate on transaction_id
        self.quarantine = []
        seen, self.fcf = set(), []
        for r in read_csv("fund_admin/fund_cash_flows"):
            amt = F(r["amount"])
            bad = []
            if amt is None:
                bad.append("amount_present")
            elif amt <= 0:
                bad.append("amount_positive")
            if r["fund_id"] not in self.funds:
                bad.append("known_fund")
            if r["direction"] not in ("CALL", "DISTRIBUTION"):
                bad.append("valid_direction")
            if bad:
                self.quarantine.append((r["transaction_id"], bad))
                continue
            if r["transaction_id"] in seen:
                continue
            seen.add(r["transaction_id"])
            self.fcf.append(dict(r, date=D(r["transaction_date"]), amount=amt))
        seen, self.icf = set(), []
        for r in read_csv("fund_admin/investor_cash_flows"):
            if r["investor_transaction_id"] in seen:
                continue
            seen.add(r["investor_transaction_id"])
            self.icf.append(dict(r, date=D(r["transaction_date"]), amount=float(r["amount"])))
        # ---- NAV reports: authoritative = RESTATED > FINAL > ESTIMATE, then latest reported_at
        rank = {"ESTIMATE": 1, "FINAL": 2, "RESTATED": 3}
        self.nav_reports = defaultdict(list)
        for r in read_csv("fund_admin/fund_nav_reports"):
            self.nav_reports[(r["fund_id"], D(r["period_end_date"]))].append(r)
        self.nav = {}
        for k, v in self.nav_reports.items():
            best = max(v, key=lambda r: (rank.get(r["report_status"], 0), r["reported_at"]))
            self.nav[k] = {c: (F(best[c]) if c not in ("report_status", "reported_at", "currency", "fund_id", "period_end_date") else best[c]) for c in best}
        self.carry = [dict(r, date=D(r["payment_date"]), amount=float(r["carried_interest_paid"])) for r in read_csv("fund_admin/carried_interest")]
        self.cas = {}
        for r in read_json("fund_admin/capital_account_statements"):
            self.cas[(r["investor_id"], r["fund_id"], D(r["period_end_date"]))] = r
        # ---- PE
        self.companies = {r["company_id"]: r for r in read_json("portfolio_monitoring/companies")}
        self.investments = {r["investment_id"]: r for r in read_csv("portfolio_monitoring/investments")}
        self.itx = [dict(r, date=D(r["transaction_date"]), amount=float(r["amount"])) for r in read_csv("portfolio_monitoring/investment_transactions")]
        vals = defaultdict(list)
        for r in read_csv("portfolio_monitoring/valuations"):
            vals[(r["investment_id"], D(r["valuation_date"]))].append(r)
        self.val = {k: max(v, key=lambda r: int(r["version"])) for k, v in vals.items()}
        self.val_versions = {k: len(v) for k, v in vals.items()}
        self.fin = {}
        for r in read_csv("portfolio_monitoring/company_financials"):
            self.fin[(r["company_id"], D(r["period_end_date"]))] = r
        # ---- credit
        self.borrowers = {r["borrower_id"]: r for r in read_json("loan_servicing/borrowers")}
        lf = {}
        self.loan_versions = defaultdict(list)
        for r in read_csv("loan_servicing/loan_facilities"):
            self.loan_versions[r["loan_id"]].append(r)
            if r["loan_id"] not in lf or r["last_modified"] > lf[r["loan_id"]]["last_modified"]:
                lf[r["loan_id"]] = r  # dim_loan_facility (current): latest terms
        self.loans = lf
        self.amend = read_csv("loan_servicing/facility_amendments") if glob.glob(os.path.join(RAW, "loan_servicing/facility_amendments/*")) else []
        self.pos = {}
        for r in read_csv("loan_servicing/loan_positions"):
            self.pos[(r["loan_id"], D(r["as_of_date"]))] = r
        self.ltx = [dict(r, date=D(r["transaction_date"]), amount=float(r["amount"])) for r in read_csv("loan_servicing/loan_transactions")]
        self.bfin = {(r["borrower_id"], D(r["period_end_date"])): r for r in read_csv("loan_servicing/borrower_financials")}
        self.cov = [dict(r, date=D(r["test_date"])) for r in read_csv("loan_servicing/covenant_tests")]

    # ---- market accessors
    def level(self, code, d):
        lv = None
        for t, v in self.index[code]:
            if t <= d:
                lv = v
            else:
                break
        return lv

    def spot(self, ccy, d):
        return 1.0 if ccy == "USD" else self.fx[(ccy, month_end(d))][0]

    def avg(self, ccy, d):
        return 1.0 if ccy == "USD" else self.fx[(ccy, month_end(d))][1]


G = None
LOAN_CLASS = {"FUNDING": "FUNDING", "PURCHASE": "FUNDING", "REVOLVER_DRAW": "FUNDING", "INTEREST": "INCOME", "UPFRONT_FEE_AND_OID": "INCOME",
              "COMMITMENT_FEE": "INCOME", "AMENDMENT_FEE": "INCOME", "PREPAYMENT_PREMIUM": "INCOME", "SCHEDULED_AMORTIZATION": "PRINCIPAL",
              "PREPAYMENT": "PRINCIPAL", "REPAYMENT_AT_MATURITY": "PRINCIPAL", "REVOLVER_REPAYMENT": "PRINCIPAL", "RECOVERY": "PRINCIPAL",
              "PIK_CAPITALIZATION": "NON_CASH", "WRITE_OFF": "NON_CASH"}


# ============================================================================== expectation store
class Store:
    def __init__(self):
        self.tables = {}

    def add(self, table, key: dict, col, value, why, tol=None):
        t = self.tables.setdefault(table, {"key": list(key), "rows": {}})
        k = tuple((c, str(key[c])) for c in key)
        row = t["rows"].setdefault(k, {})
        if isinstance(value, float) and math.isnan(value):
            value = None
        e = {"value": value if not isinstance(value, date) else value.isoformat(), "why": why}
        if tol is not None:
            e["tol"] = tol
        row[col] = e

    def dump(self, path):
        out = {"version": 1, "description": "Golden expected values, generated by tests/golden/reference.py from tests/golden/raw. "
               "Each entry: value (null = SQL NULL), why (derivation), optional tol (absolute tolerance).", "tables": {}}
        for t, spec in sorted(self.tables.items()):
            rows = []
            for k, cols in spec["rows"].items():
                rows.append({"key": {c: v for c, v in k}, "expect": dict(sorted(cols.items()))})
            out["tables"][t] = {"key": spec["key"], "rows": rows}
        with open(path, "w") as f:
            f.write("# GENERATED by tests/golden/reference.py - do not edit by hand; edit the design or the reference and regenerate.\n")
            yaml.safe_dump(out, f, sort_keys=False, width=200, allow_unicode=True)


S = Store()


# ============================================================================== since-inception engine
def engine(flows, nav, T, index_code, commitment, label="", recallable=0.0, called=None, released=None):
    """flows: list of (date, contribution, distribution) with date <= T. Returns {metric: (value, why)}.
    ILPA unfunded = commitment - contributions against commitment (``called``, default paid_in) + recallable distributions;
    0 when ``released`` (the fund's liquidation date, see liquidated_from) is on/before T."""
    fl = sorted(f for f in flows if f[0] <= T)
    C = sum(f[1] for f in fl)
    Dd = sum(f[2] for f in fl)
    nav = nav or 0.0
    o = {}
    o["paid_in"] = (C, f"sum of contributions <= {T} = {m(C)}")
    o["distributed"] = (Dd, f"sum of distributions <= {T} = {m(Dd)}")
    o["nav"] = (nav, f"residual value at {T} = {m(nav)}")
    tv = Dd + nav
    o["total_value"] = (tv, f"distributed + nav = {m(Dd)} + {m(nav)}")
    o["net_gain"] = (tv - C, f"total_value - paid_in = {m(tv)} - {m(C)}")
    o["tvpi"] = (tv / C if C else None, f"{m(tv)} / {m(C)}")
    o["dpi"] = (Dd / C if C else None, f"{m(Dd)} / {m(C)}")
    o["rvpi"] = (nav / C if C else None, f"{m(nav)} / {m(C)}")
    o["commitment"] = (commitment, f"commitment = {m(commitment)}" if commitment is not None else "no commitment applies -> NULL")
    if commitment is not None:
        o["pic"] = (C / commitment, f"paid_in / commitment = {m(C)} / {m(commitment)}")
        cc = C if called is None else called
        uf = max(commitment - cc + (recallable or 0.0), 0.0)
        o["unfunded"] = (uf, f"ILPA max(commitment - contributions + recallable distributions, 0) = max({m(commitment)} - {m(cc)} + {m(recallable or 0.0)}, 0)")
        if released is not None and released <= T:
            uf = 0.0
            o["unfunded"] = (0.0, f"fund liquidated from {released}: uncalled commitment released -> 0")
    else:
        o["pic"] = (None, "commitment NULL -> NULL")
        o["unfunded"] = (None, "commitment NULL -> NULL")
        uf = None
    o["exposure"] = (nav + (uf or 0.0), f"nav + coalesce(unfunded,0) = {m(nav)} + {m(uf or 0.0)}")
    cfs = [(t, d - c) for t, c, d in fl]
    irr = xirr(cfs + [(T, nav)])
    o["irr"] = (irr, f"XIRR {flows_txt(cfs + [(T, nav)])}")
    nroots = len(xirr_roots(cfs + [(T, nav)]))
    o["irr_has_multiple_roots"] = (nroots > 1, f"{nroots} IRR root(s) of the since-inception stream")
    rirr = xirr(cfs)
    o["realized_irr"] = (rirr, f"XIRR of cash flows only {flows_txt(cfs)}" + ("" if rirr is not None else " -> no sign change -> NULL"))
    first = fl[0][0] if fl else None
    o["first_cash_flow_date"] = (first, "earliest flow date")
    o["years_since_first_flow"] = (yf(first, T) if first else None, f"ACT/365 ({first} -> {T})")
    o["cash_flow_count"] = (len(fl), f"{len(fl)} cash-flow records dated <= {T}")
    # J-curve
    cum, trough, tdate, run = 0.0, 0.0, None, []
    byd = defaultdict(float)
    for t, c, d in fl:
        byd[t] += d - c
    for t in sorted(byd):
        cum += byd[t]
        run.append((t, cum))
        if cum < trough - 1e-9:
            trough, tdate = cum, t
    o["trough_net_cash_flow"] = (trough, f"min cumulative (D - C) by date = {m(trough)} on {tdate}")
    o["trough_date"] = (tdate, "date of the minimum cumulative net cash flow")
    be = None
    if tdate is not None:
        for t, c in run:
            if t >= tdate and c >= 0:
                be = t
                break
    o["breakeven_date"] = (be, "first date >= trough with cumulative net cash flow >= 0" + ("" if be else " -> not reached -> NULL"))
    o["years_to_breakeven"] = (yf(first, be) if be else None, f"ACT/365 ({first} -> {be})" if be else "breakeven not reached -> NULL")
    # capital duration
    if C > 0:
        tc = sum(c * yf(first, t) for t, c, d in fl) / C
        td = sum(d * yf(first, t) for t, c, d in fl) / Dd if Dd > 0 else 0.0
        s = min(Dd, C) / C
        dur = max(s * td + (1 - s) * yf(first, T) - tc, 0.0)
        o["capital_duration_years"] = (dur, f"s=min(D,C)/C={s:.6f}; D-weighted t={td:.6f}y, T={yf(first, T):.6f}y, C-weighted t={tc:.6f}y; "
                                            f"max(s*{td:.4f} + (1-s)*{yf(first, T):.4f} - {tc:.4f}, 0)")
    # PME
    IT = G.level(index_code, T)
    g = lambda t: IT / G.level(index_code, t)
    Cg = sum(c * g(t) for t, c, d in fl)
    Dg = sum(d * g(t) for t, c, d in fl)
    idx_txt = f"{index_code} I_T={IT:g}; growth factors " + ", ".join(sorted({f"{t}:{g(t):.6g}" for t, c, d in fl}))
    o["ks_pme"] = ((Dg + nav) / Cg if Cg else None, f"(sum D*I_T/I_t + nav)/sum C*I_T/I_t = ({m(Dg)} + {m(nav)})/{m(Cg)}; {idx_txt}")
    da = xirr([(t, (d - c) * g(t)) for t, c, d in fl] + [(T, nav)])
    o["direct_alpha"] = (da, f"XIRR of index-FV'd flows {flows_txt([(t, (d - c) * g(t)) for t, c, d in fl] + [(T, nav)])}")
    o["direct_alpha_continuous"] = (math.log(1 + da) if da is not None and da > -1 else None, f"ln(1 + {da})")
    lnnav = Cg - Dg
    o["ln_pme_nav"] = (lnnav, f"sum C*I_T/I_t - sum D*I_T/I_t = {m(Cg)} - {m(Dg)}")
    if abs(lnnav) <= 1e-9 * Cg:
        lnnav = 0.0
    lnirr = xirr(cfs + [(T, lnnav)]) if lnnav >= 0 else None
    o["ln_pme_irr"] = (lnirr, f"XIRR {flows_txt(cfs + [(T, lnnav)])}" if lnnav >= 0 else "ln_pme_nav < 0 -> NULL")
    o["irr_excess_vs_ln_pme"] = (irr - lnirr if irr is not None and lnirr is not None else None, f"irr - ln_pme_irr = {irr} - {lnirr}")
    if Dg > 0:
        lam = (Cg - nav) / Dg
        o["pme_plus_lambda"] = (lam, f"(sum C*g - nav)/sum D*g = ({m(Cg)} - {m(nav)})/{m(Dg)}")
        ok = 0.0 <= lam <= 10.0
        pp = xirr([(t, lam * d - c) for t, c, d in fl] + [(T, nav)]) if ok else None
        o["pme_plus_irr"] = (pp, f"XIRR {flows_txt([(t, lam * d - c) for t, c, d in fl] + [(T, nav)])}" if ok else f"lambda {lam:.4g} outside [0, 10] -> unreliable -> NULL")
        o["pme_plus_reliable"] = (ok, f"0 <= lambda {lam:.4g} <= 10")
    else:
        o["pme_plus_lambda"] = (None, "no distributions -> NULL")
        o["pme_plus_irr"] = (None, "no distributions: lambda undefined -> NULL (not reliable)")
        o["pme_plus_reliable"] = (False, "no distributions: lambda undefined")
    ie = xirr([(t, -c) for t, c, d in fl] + [(T, Cg)])
    o["index_irr_equivalent"] = (ie, f"XIRR {flows_txt([(t, -c) for t, c, d in fl] + [(T, Cg)])}")
    # GIPS 2020: no annualised return for a period under one year (FND-020). Applied to every rate below.
    first = fl[0][0] if fl else None
    if first is None or yf(first, T) < 1.0:
        held = f"{yf(first, T):.3f} years" if first else "no cash flows"
        for k in ("irr", "realized_irr", "direct_alpha", "direct_alpha_continuous", "ln_pme_irr", "pme_plus_irr", "index_irr_equivalent",
                  "irr_excess_vs_ln_pme"):
            if k in o:
                o[k] = (None, f"GIPS: {held} since the first cash flow (< 1 year) -> not annualised -> NULL")
    return o


IRR_LIKE = {"irr", "realized_irr", "direct_alpha", "direct_alpha_continuous", "ln_pme_irr", "pme_plus_irr", "index_irr_equivalent",
            "irr_excess_vs_ln_pme", "gross_irr", "gross_direct_alpha", "net_irr", "irr_gross_net_spread", "loan_irr"}


def emit(table, key, res, cols=None, rename=None, tol_irr=1e-6):
    rename = rename or {}
    for c, (v, why) in res.items():
        if cols is not None and c not in cols:
            continue
        name = rename.get(c, c)
        S.add(table, key, name, v, why, tol=tol_irr if name in IRR_LIKE else None)


QE = [date(2021, 3, 31), date(2021, 6, 30), date(2021, 9, 30), date(2021, 12, 31), date(2022, 3, 31), date(2022, 6, 30), date(2022, 9, 30),
      date(2022, 12, 31), date(2023, 3, 31), date(2023, 6, 30), date(2023, 9, 30), date(2023, 12, 31)]
LAST = QE[-1]


# ============================================================================== fund level
EQUALIZATION = ("EQUALIZATION", "EQUALIZATION_RETURN", "EQUALIZATION_INTEREST", "TRANSFER_IN", "TRANSFER_OUT")  # LP-to-LP subtypes


def fund_level_fcf():
    """Fund-level gold excludes the LP-to-LP subtypes (equalisation, LP transfers): cash between LPs, not fund flows."""
    return [r for r in G.fcf if r.get("transaction_subtype") not in EQUALIZATION]


def liquidated_from(fid):
    """Economic liquidation date of a wound-up fund (current status LIQUIDATED, or term_end_date on/before the last NAV
    period in the data): the quarter end of its last fund-level cash flow or, if later, the first quarter end after its
    last positive NAV. The SCD2 load date of the LIQUIDATED version is NOT used. None for funds still running."""
    f = G.funds[fid]
    data_end = max(p for (_f, p) in G.nav)
    if not (f["fund_status"] == "LIQUIDATED" or (f.get("term_end_date") and D(f["term_end_date"]) <= data_end)):
        return None
    fl = [r["date"] for r in fund_level_fcf() if r["fund_id"] == fid]
    if not fl:
        return None
    out = quarter_end(max(fl))
    pos = [p for (ff, p), n in G.nav.items() if ff == fid and (n["net_asset_value"] or 0) > 0]
    if pos:
        out = max(out, quarter_end(max(pos) + timedelta(days=1)))
    return out


def fund_recallable(fid, T, ccy_basis="LOCAL"):
    ccy = G.funds[fid]["fund_currency"]
    return sum(r["amount"] * (G.avg(ccy, r["date"]) if ccy_basis == "USD" else 1.0) for r in fund_level_fcf()
               if r["fund_id"] == fid and r["direction"] == "DISTRIBUTION" and B(r["recallable"]) and r["date"] <= T)


def fund_flows(fid, ccy_basis="LOCAL"):
    out = []
    ccy = G.funds[fid]["fund_currency"]
    for r in fund_level_fcf():
        if r["fund_id"] != fid:
            continue
        fx = G.avg(ccy, r["date"]) if ccy_basis == "USD" else 1.0
        c = r["amount"] * fx if r["direction"] == "CALL" else 0.0
        d = r["amount"] * fx if r["direction"] == "DISTRIBUTION" else 0.0
        out.append((r["date"], c, d))
    return out


def fund_nav_at(fid, T):
    ks = [p for (f, p) in G.nav if f == fid and p <= T]
    return G.nav[(fid, max(ks))]["net_asset_value"] if ks else None


def fund_perf(fid, T, basis, bench):
    f = G.funds[fid]
    ccy = f["fund_currency"]
    fx_nav = G.spot(ccy, T) if basis == "USD" else 1.0
    nav = fund_nav_at(fid, T) * fx_nav
    comm = float(f["fund_size"]) * fx_nav
    res = engine(fund_flows(fid, basis), nav, T, bench, comm, recallable=fund_recallable(fid, T, basis), released=liquidated_from(fid))
    if basis == "USD" and ccy != "USD":
        res["nav"] = (nav, f"NAV {m(fund_nav_at(fid, T))} EUR x spot {fx_nav} ({month_end(T)})")
        res["commitment"] = (comm, f"fund_size {m(float(f['fund_size']))} x as-of spot {fx_nav}")
    else:
        res["commitment"] = (comm, f"fund_size of the CURRENT dim_fund row = {m(comm)}")
    res["fund_age_years"] = (months_between(T, D(f["first_close_date"])) / 12, f"months_between({T}, {f['first_close_date']}) / 12")
    return res


def do_fund_performance():
    picks = {"GB01": [QE[0], QE[3], QE[7], QE[8], LAST], "GC01": [QE[3], QE[7], LAST], "GE01": [QE[4], QE[7], LAST],
             # GL01 liquidated: unfunded 11.8m up to 2023-03-31, released (0) from the final-distribution quarter 2023-06-30
             "GL01": [QE[7], QE[8], QE[9], LAST]}
    for fid, dates in picks.items():
        f = G.funds[fid]
        for T in dates:
            for basis in ("LOCAL", "USD"):
                for bench in sorted({f["primary_benchmark"], "GLOBAL_EQUITY_TR"}):
                    key = dict(fund_id=fid, as_of_date=T, currency_basis=basis, benchmark_code=bench)
                    emit("fund_performance_quarterly", key, fund_perf(fid, T, basis, bench))


# ---------------------------------------------------------------------------- gross (deal / loan flows)
def deal_flows(iid):
    return [(r["date"], r["amount"] if r["transaction_type"] in ("INITIAL_INVESTMENT", "FOLLOW_ON_INVESTMENT") else 0.0,
             0.0 if r["transaction_type"] in ("INITIAL_INVESTMENT", "FOLLOW_ON_INVESTMENT") else r["amount"]) for r in G.itx if r["investment_id"] == iid]


def deal_fv(iid, T):
    v = G.val.get((iid, T))
    return float(v["fair_value"]) if v else 0.0


def loan_flows(lid):
    out = []
    for r in G.ltx:
        if r["loan_id"] != lid:
            continue
        cl = LOAN_CLASS[r["transaction_type"]]
        if cl == "FUNDING":
            out.append((r["date"], r["amount"], 0.0))
        elif cl in ("INCOME", "PRINCIPAL"):
            out.append((r["date"], 0.0, r["amount"]))
    return out


def loan_tv(lid, T):
    p = G.pos.get((lid, T))
    if not p:
        return 0.0
    return abs(F(p["fair_value"]) or 0.0) + (F(p["accrued_interest"]) or 0.0)


def gross(fid, T):
    if G.funds[fid]["strategy"] == "PRIVATE_EQUITY":
        ids = [i for i, r in G.investments.items() if r["fund_id"] == fid]
        fl = sum((deal_flows(i) for i in ids), [])
        uv = sum(deal_fv(i, T) for i in ids)
        uvwhy = "sum of deal fair values at " + str(T) + ": " + ", ".join(f"{i}={m(deal_fv(i, T))}" for i in ids)
    else:
        ids = [l for l, r in G.loans.items() if r["fund_id"] == fid]
        fl = sum((loan_flows(l) for l in ids), [])
        uv = sum(loan_tv(l, T) for l in ids)
        uvwhy = "sum of loan fair value + accrued at " + str(T) + ": " + ", ".join(f"{l}={m(loan_tv(l, T))}" for l in ids)
    res = engine(fl, uv, T, G.funds[fid]["primary_benchmark"], None)
    out = {"gross_invested": (res["paid_in"][0], "deal/loan contributions " + res["paid_in"][1]),
           "gross_realized": (res["distributed"][0], "deal/loan distributions " + res["distributed"][1]),
           "gross_unrealized_value": (uv, uvwhy),
           "gross_moic": (res["tvpi"][0], "(gross_realized + gross_unrealized_value)/gross_invested = " + res["tvpi"][1]),
           "gross_dpi": (res["dpi"][0], "gross_realized/gross_invested = " + res["dpi"][1]),
           "gross_irr": (res["irr"][0], res["irr"][1]), "gross_irr_has_multiple_roots": res["irr_has_multiple_roots"],
           "gross_ks_pme": res["ks_pme"], "gross_direct_alpha": res["direct_alpha"]}
    return out


def do_gross():
    for fid, dates in {"GB01": [QE[3], QE[7], LAST], "GC01": [QE[7], LAST], "GE01": [LAST]}.items():
        bench = G.funds[fid]["primary_benchmark"]
        for T in dates:
            g = gross(fid, T)
            key = dict(fund_id=fid, as_of_date=T, benchmark_code=bench)
            emit("fund_gross_performance_quarterly", key, g)
            # gross to net
            f = G.funds[fid]
            net = fund_perf(fid, T, "LOCAL", bench)
            emit("fund_gross_to_net", key, g)
            S.add("fund_gross_to_net", key, "net_irr", net["irr"][0], "fund irr, LOCAL, primary benchmark: " + net["irr"][1], tol=1e-6)
            S.add("fund_gross_to_net", key, "net_tvpi", net["tvpi"][0], "fund tvpi LOCAL = " + net["tvpi"][1])
            S.add("fund_gross_to_net", key, "net_paid_in", net["paid_in"][0], "fund paid_in LOCAL = " + net["paid_in"][1])
            fees = sum(r["amount"] for r in G.fcf if r["fund_id"] == fid and r["transaction_type"] == "MANAGEMENT_FEE" and r["date"] <= T)
            exps = sum(r["amount"] for r in G.fcf if r["fund_id"] == fid and r["transaction_type"] == "FUND_EXPENSES" and r["date"] <= T)
            nv = G.nav[(fid, max(p for (ff, p) in G.nav if ff == fid and p <= T))]
            acc, paid = nv["accrued_carried_interest"] or 0.0, nv["cumulative_carried_interest_paid"] or 0.0
            S.add("fund_gross_to_net", key, "cumulative_management_fees", fees, f"sum MANAGEMENT_FEE calls <= {T} = {m(fees)}")
            S.add("fund_gross_to_net", key, "cumulative_fund_expenses", exps, f"sum FUND_EXPENSES calls <= {T} = {m(exps)}")
            S.add("fund_gross_to_net", key, "accrued_carried_interest", acc, "NAV report (authoritative) accrued carry")
            S.add("fund_gross_to_net", key, "cumulative_carried_interest_paid", paid, "NAV report (authoritative) cumulative carry paid")
            S.add("fund_gross_to_net", key, "total_carry", acc + paid, f"{m(acc)} + {m(paid)}")
            S.add("fund_gross_to_net", key, "fund_size", float(f["fund_size"]), "current dim_fund row")
            S.add("fund_gross_to_net", key, "fees_pct_of_commitment", fees / float(f["fund_size"]), f"{m(fees)} / {m(float(f['fund_size']))}")
            S.add("fund_gross_to_net", key, "total_cost_pct_of_paid_in", (fees + exps + acc + paid) / net["paid_in"][0],
                  f"({m(fees)} + {m(exps)} + {m(acc + paid)}) / {m(net['paid_in'][0])}")
            gi, ni = g["gross_irr"][0], net["irr"][0]
            S.add("fund_gross_to_net", key, "irr_gross_net_spread", gi - ni if gi is not None and ni is not None else None, f"{gi} - {ni}" if gi is not None and ni is not None else "gross or net IRR NULL (GIPS, < 1 year) -> NULL", tol=1e-6)
            S.add("fund_gross_to_net", key, "multiple_gross_net_spread", g["gross_moic"][0] - net["tvpi"][0], f"{g['gross_moic'][0]} - {net['tvpi'][0]}")


# ---------------------------------------------------------------------------- NAV bridge
def gross_q(fid, a, b):
    """gross investments / proceeds with a < date <= b"""
    if G.funds[fid]["strategy"] == "PRIVATE_EQUITY":
        fl = sum((deal_flows(i) for i, r in G.investments.items() if r["fund_id"] == fid), [])
    else:
        fl = sum((loan_flows(l) for l, r in G.loans.items() if r["fund_id"] == fid), [])
    return sum(c for t, c, d in fl if a < t <= b), sum(d for t, c, d in fl if a < t <= b)


BRIDGE = {}


def dietz(nvc, bnav, enav, fl, T):
    """GIPS day-weighted Modified Dietz over the calendar quarter ending T: W_i = (CD - D_i)/CD with CD the days in the
    quarter and D_i the days from the previous quarter end to the flow; NULL when the denominator <= 0 or there is no
    NAV at either end."""
    y0, m0 = (T.year, T.month - 3) if T.month > 3 else (T.year - 1, T.month + 9)
    q0 = month_end(date(y0, m0, 1))  # last_day(add_months(T, -3))
    cd = (T - q0).days
    wn = sum(((T - r["date"]).days / cd) * (r["amount"] if r["direction"] == "CALL" else -r["amount"]) for r in fl)
    den = bnav + wn
    if not den > 0 or (bnav == 0 and enav == 0):
        return (None, f"denominator {m(den)} <= 0 or no NAV at either end -> NULL")
    return (nvc / den, f"{m(nvc)} / ({m(bnav)} + day-weighted net flows {m(wn)}), CD={cd}")


def do_nav_bridge():
    for fid in G.funds:
        periods = sorted(p for (f, p) in G.nav if f == fid)
        for i, T in enumerate(periods):
            n = G.nav[(fid, T)]
            prev = periods[i - 1] if i else None
            b = G.nav[(fid, prev)] if prev else None
            key = dict(fund_id=fid, as_of_date=T)
            a = prev or date(1900, 1, 1)
            cash = n["cash_and_equivalents"] or 0.0
            iav = n["gross_asset_value"] - cash
            biav = (b["gross_asset_value"] - (b["cash_and_equivalents"] or 0.0)) if b else 0.0
            bnav = b["net_asset_value"] if b else 0.0
            bacc = (b["accrued_carried_interest"] or 0.0) if b else 0.0
            bpaid = (b["cumulative_carried_interest_paid"] or 0.0) if b else 0.0
            fl = [r for r in fund_level_fcf() if r["fund_id"] == fid and a < r["date"] <= T]
            contrib = sum(r["amount"] for r in fl if r["direction"] == "CALL")
            dist = sum(r["amount"] for r in fl if r["direction"] == "DISTRIBUTION")
            mf = sum(r["amount"] for r in fl if r["transaction_type"] == "MANAGEMENT_FEE")
            fe = sum(r["amount"] for r in fl if r["transaction_type"] == "FUND_EXPENSES")
            gi, gp = gross_q(fid, a, T)
            paid = n["cumulative_carried_interest_paid"] or 0.0
            acc = n["accrued_carried_interest"] or 0.0
            cpq = paid - bpaid
            gvc = (iav - biav) - gi + gp
            fae = -(mf + fe)
            cic = -((acc - bacc) + cpq)
            nvc = n["net_asset_value"] - bnav - contrib + dist
            other = nvc - gvc - fae - cic
            w = {
                "net_asset_value": (n["net_asset_value"], f"authoritative NAV report ({n['report_status']})"),
                "end_nav": (n["net_asset_value"], "net_asset_value"),
                "gross_asset_value": (n["gross_asset_value"], "NAV report"),
                "accrued_carried_interest": (acc, "NAV report"), "cumulative_carried_interest_paid": (paid, "NAV report"),
                "cash_and_equivalents": (cash, "NAV report"),
                "investments_at_value": (iav, f"GAV - cash = {m(n['gross_asset_value'])} - {m(cash)}"),
                "prev_as_of": (prev, "previous NAV period"),
                "begin_nav": (bnav, f"NAV at {prev}" if prev else "first period -> 0"),
                "begin_investments_at_value": (biav, f"investments_at_value at {prev}" if prev else "0"),
                "begin_cash": ((b["cash_and_equivalents"] or 0.0) if b else 0.0, f"cash at {prev}" if prev else "0"),
                "begin_accrued_carry": (bacc, f"accrued carry at {prev}" if prev else "0"),
                "begin_carry_paid": (bpaid, f"cumulative carry paid at {prev}" if prev else "0"),
                "contributions": (contrib, f"fund calls in ({prev}, {T}] = {m(contrib)}"),
                "distributions": (dist, f"fund distributions in ({prev}, {T}] = {m(dist)}"),
                "management_fees": (mf, f"MANAGEMENT_FEE calls in quarter = {m(mf)}"),
                "fund_expenses": (fe, f"FUND_EXPENSES calls in quarter = {m(fe)}"),
                "gross_investments": (gi, f"deal/loan contributions in quarter = {m(gi)}"),
                "gross_proceeds": (gp, f"deal/loan distributions in quarter = {m(gp)}"),
                "carry_paid_in_quarter": (cpq, f"{m(paid)} - {m(bpaid)}"),
                "gross_value_change": (gvc, f"({m(iav)} - {m(biav)}) - {m(gi)} + {m(gp)}"),
                "fees_and_expenses": (fae, f"-({m(mf)} + {m(fe)})"),
                "carried_interest_change": (cic, f"-(({m(acc)} - {m(bacc)}) + {m(cpq)})"),
                "net_value_change": (nvc, f"{m(n['net_asset_value'])} - {m(bnav)} - {m(contrib)} + {m(dist)}"),
                "other": (other, f"{m(nvc)} - {m(gvc)} - ({m(fae)}) - ({m(cic)})"),
                "other_pct_of_begin_nav": (other / bnav if bnav else None, f"{m(other)} / {m(bnav)}" if bnav else "begin_nav = 0 -> NULL"),
                "quarterly_net_return_modified_dietz": dietz(nvc, bnav, n["net_asset_value"], fl, T),
            }
            BRIDGE[(fid, T)] = w
            if fid == "GB01" or T in (periods[0], QE[7], LAST):
                emit("fund_nav_bridge_quarterly", key, w)


# ---------------------------------------------------------------------------- J-curve
def do_jcurve():
    for fid in G.funds:
        f = G.funds[fid]
        size = float(f["fund_size"])
        qs = sorted({quarter_end(r["date"]) for r in fund_level_fcf() if r["fund_id"] == fid})
        cc = cd = 0.0
        for q in qs:
            fl = [r for r in fund_level_fcf() if r["fund_id"] == fid and quarter_end(r["date"]) == q]
            c = sum(r["amount"] for r in fl if r["direction"] == "CALL")
            d = sum(r["amount"] for r in fl if r["direction"] == "DISTRIBUTION")
            cc += c
            cd += d
            if not (q in (qs[0], QE[7], LAST) or (fid == "GB01" and q == QE[8])):
                continue
            key = dict(fund_id=fid, quarter_end=q)
            age = math.floor(months_between(q, D(f["first_close_date"])) / 3) + 1
            emit("fund_cash_flow_jcurve", key, {
                "contributions": (c, f"calls in quarter = {m(c)}"), "distributions": (d, f"distributions in quarter = {m(d)}"),
                "cum_contributions": (cc, f"running calls = {m(cc)}"), "cum_distributions": (cd, f"running distributions = {m(cd)}"),
                "cum_net_cash_flow": (cd - cc, f"{m(cd)} - {m(cc)}"),
                "cum_contributions_pct": (cc / size, f"{m(cc)} / fund_size {m(size)}"),
                "cum_distributions_pct": (cd / size, f"{m(cd)} / {m(size)}"),
                "cum_net_cash_flow_pct": ((cd - cc) / size, f"{m(cd - cc)} / {m(size)}"),
                "fund_age_quarters": (age, f"floor(months_between({q}, {f['first_close_date']})/3) + 1"),
                "fund_size": (size, "current dim_fund row"),
            })


# ---------------------------------------------------------------------------- peers
def pct_linear(vals, p):
    """numpy 'linear' percentile (= Spark percentile / duckdb quantile_cont)."""
    v = sorted(vals)
    h = (len(v) - 1) * p
    lo = math.floor(h)
    return v[lo] + (h - lo) * (v[min(lo + 1, len(v) - 1)] - v[lo])


def do_peers():
    for fid, T in (("GB01", QE[7]), ("GB01", LAST), ("GC01", QE[7])):
        f = G.funds[fid]
        peers = [p for p in G.peers if p["sub_strategy"] == f["sub_strategy"] and int(p["vintage_year"]) == int(f["vintage_year"]) and D(p["as_of_date"]) == T]
        perf = fund_perf(fid, T, "LOCAL", f["primary_benchmark"])
        key = dict(fund_id=fid, as_of_date=T)
        S.add("fund_peer_ranking", key, "peer_count", len(peers), f"{len(peers)} peers with sub_strategy {f['sub_strategy']}, vintage {f['vintage_year']}, as_of {T}")
        for base, pcol in (("irr", "net_irr"), ("tvpi", "tvpi"), ("dpi", "dpi")):
            fv = perf[base][0]
            pv = [float(p[pcol]) for p in peers]
            S.add("fund_peer_ranking", key, base, fv, f"fund {base} (LOCAL, primary benchmark row) = " + perf[base][1], tol=1e-6 if base == "irr" else None)
            below = sum(1 for v in pv if v < fv)
            ties = sum(1 for v in pv if v == fv)
            pct = (below + 0.5 * ties) / len(pv) * 100
            S.add("fund_peer_ranking", key, f"{base}_percentile", pct, f"peers {sorted(pv)}; mid-rank: (below {below} + 0.5 x ties {ties})/{len(pv)} x 100")
            uq, med, lq = pct_linear(pv, 0.75), pct_linear(pv, 0.5), pct_linear(pv, 0.25)
            qt = 1 if fv >= uq else 2 if fv >= med else 3 if fv >= lq else 4
            S.add("fund_peer_ranking", key, f"{base}_quartile", qt, f"fund {fv:.6g} vs linear boundaries upper {uq:.6g} / median {med:.6g} / lower {lq:.6g} (>= -> better quartile)")
            S.add("fund_peer_ranking", key, f"peer_{base}_median", med, f"linear 50th percentile of {sorted(pv)}")
            if base != "dpi":
                S.add("fund_peer_ranking", key, f"peer_{base}_upper_quartile", uq, f"linear 75th percentile of {sorted(pv)}")
                S.add("fund_peer_ranking", key, f"peer_{base}_lower_quartile", lq, f"linear 25th percentile of {sorted(pv)}")
                S.add("fund_peer_ranking", key, f"{base}_vs_median", fv - med, f"{fv} - {med}", tol=1e-6 if base == "irr" else None)


# ---------------------------------------------------------------------------- deals
def deal_spine(iid):
    """documented grain of investment_performance_quarterly: quarter ends with a mark, plus the quarter of each realisation event"""
    sp = {d for (i, d) in G.val if i == iid}
    sp |= {quarter_end(x["date"]) for x in G.itx if x["investment_id"] == iid and x["transaction_type"] in ("PARTIAL_REALIZATION", "FULL_REALIZATION", "WRITE_OFF", "DIVIDEND")}
    return sp


def deal_status(iid, T):
    tx = [r for r in G.itx if r["investment_id"] == iid and r["date"] <= T]
    types = {r["transaction_type"] for r in tx}
    if "WRITE_OFF" in types:
        return "WRITTEN_OFF"
    if "FULL_REALIZATION" in types:
        return "REALIZED"
    if "PARTIAL_REALIZATION" in types:
        return "PARTIALLY_REALIZED"
    return "UNREALIZED"


def latest_val(iid, T):
    ks = [d for (i, d) in G.val if i == iid and d <= T]
    return (max(ks), G.val[(iid, max(ks))]) if ks else (None, None)


def latest_fin(cid, T):
    ks = [d for (c, d) in G.fin if c == cid and d <= T]
    return (max(ks), G.fin[(cid, max(ks))]) if ks else (None, None)


def corrected_revenue(cid):
    """units-error correction: reported revenue >= 100x the previous period (or next if none) -> /1000"""
    ps = sorted(d for (c, d) in G.fin if c == cid)
    rep = [float(G.fin[(cid, d)]["revenue_ltm"]) for d in ps]
    out = {}
    for i, d in enumerate(ps):
        ref = rep[i - 1] if i > 0 else (rep[i + 1] if len(rep) > 1 else None)
        err = ref is not None and ref > 0 and rep[i] / ref >= 100
        out[d] = (rep[i] / 1000 if err else rep[i], err, rep[i])
    return out


def deal_perf(iid, T):
    inv = G.investments[iid]
    fund = G.funds[inv["fund_id"]]
    res = engine(deal_flows(iid), deal_fv(iid, T), T, fund["primary_benchmark"], None)
    ren = {"paid_in": "invested_capital", "distributed": "realized_proceeds", "nav": "unrealized_value", "tvpi": "gross_moic", "irr": "gross_irr",
           "irr_has_multiple_roots": "gross_irr_has_multiple_roots"}
    out = {ren.get(k, k): v for k, v in res.items() if k not in ("commitment", "pic", "unfunded")}
    out["unrealized_value"] = (out["unrealized_value"][0], f"fair value mark at {T}" + ("" if (iid, T) in G.val else " (no mark at the as-of date -> 0)"))
    return out


def do_deals():
    for iid, inv in G.investments.items():
        spine = deal_spine(iid)
        dates = [d for d in (QE[3], QE[7], QE[8], LAST) if d in spine]
        for T in dates:
            key = dict(investment_id=iid, as_of_date=T)
            emit("investment_performance_quarterly", key, deal_perf(iid, T))
        # current snapshot = the latest row of the quarterly grain (exit quarter for realised / written-off deals)
        T = max(deal_spine(iid))
        key = dict(investment_id=iid)
        r = deal_perf(iid, T)
        emit("investment_performance_current", key, r)
        S.add("investment_performance_current", key, "as_of_date", T, "latest row of investment_performance_quarterly (grain: quarters with a mark, plus the exit quarter)")
        for c in ("initial_ownership_pct", "entry_enterprise_value", "entry_equity_value", "entry_net_debt", "entry_revenue_ltm", "entry_ebitda_ltm", "entry_multiple"):
            S.add("investment_performance_current", key, c, float(inv[c]), "investments feed (pass-through)")
        vd, v = latest_val(iid, T)
        S.add("investment_performance_current", key, "valuation_date", vd, "latest mark date")
        for c in ("ownership_pct", "valuation_multiple", "net_debt", "enterprise_value"):
            S.add("investment_performance_current", key, c, float(v[c]), f"latest mark ({vd}, version {v['version']})")
        S.add("investment_performance_current", key, "was_restated", G.val_versions[(iid, vd)] > 1, f"{G.val_versions[(iid, vd)]} version(s) of the {vd} mark")
        fd, fr = vd, G.fin.get((inv["company_id"], vd))
        rev = corrected_revenue(inv["company_id"])[fd][0]
        e = F(fr["ebitda_ltm"])
        S.add("investment_performance_current", key, "revenue_ltm", rev, f"company financials at the latest mark date ({fd})")
        S.add("investment_performance_current", key, "ebitda_ltm", e, f"latest company financials ({fd})")
        st = deal_status(iid, T)
        S.add("investment_performance_current", key, "realization_status", st, "WRITE_OFF > FULL_REALIZATION > PARTIAL_REALIZATION > UNREALIZED")
        tx = [x for x in G.itx if x["investment_id"] == iid]
        S.add("investment_performance_current", key, "had_follow_on", any(x["transaction_type"] == "FOLLOW_ON_INVESTMENT" for x in tx), "any FOLLOW_ON_INVESTMENT")
        ex = [x["date"] for x in tx if x["transaction_type"] in ("FULL_REALIZATION", "WRITE_OFF")]
        exit_d = max(ex) if ex else None
        S.add("investment_performance_current", key, "exit_date", exit_d, "latest FULL_REALIZATION / WRITE_OFF")
        hp = months_between(exit_d or T, D(inv["investment_date"])) / 12
        S.add("investment_performance_current", key, "holding_period_years", hp, f"months_between({exit_d or T}, {inv['investment_date']})/12")
        tv, ic = r["total_value"][0], r["invested_capital"][0]
        S.add("investment_performance_current", key, "value_gain", tv - ic, f"{m(tv)} - {m(ic)}")
        S.add("investment_performance_current", key, "is_loss", tv < ic, f"{m(tv)} < {m(ic)}")
        mo = tv / ic
        bucket = "<0.5x" if mo < 0.5 else "0.5-1.0x" if mo < 1 else "1.0-2.0x" if mo < 2 else "2.0-3.0x" if mo < 3 else "3.0-5.0x" if mo < 5 else ">5.0x"
        S.add("investment_performance_current", key, "moic_bucket", bucket, f"gross_moic {mo:.4f}")
        own = float(v["ownership_pct"]) if v["ownership_pct"] else float(inv["initial_ownership_pct"])
        S.add("investment_performance_current", key, "ownership", own, "coalesce(latest ownership_pct, initial_ownership_pct)")
        vc = vc_bridge(inv, own, rev, e, float(v["valuation_multiple"]), float(v["net_debt"]), tv - ic)
        for k, (val, why) in vc.items():
            S.add("investment_performance_current", key, k, val, why)


def vc_bridge(inv, w, R1, E1, x1, ND1, gain):
    R0, E0, x0, ND0 = float(inv["entry_revenue_ltm"]), float(inv["entry_ebitda_ltm"]), float(inv["entry_multiple"]), float(inv["entry_net_debt"])
    if inv["valuation_basis"] == "EBITDA":
        m0, m1 = E0 / R0, E1 / R1
        rg = w * (R1 - R0) * m0 * x0
        me = w * R1 * (m1 - m0) * x0
        mx = w * E1 * (x1 - x0)
        why = (f"EBITDA basis w={w}: rev {w}*({m(R1)}-{m(R0)})*{m0:.6g}*{x0}", f"margin {w}*{m(R1)}*({m1:.6g}-{m0:.6g})*{x0}", f"multiple {w}*{m(E1)}*({x1}-{x0})")
    else:
        rg = w * (R1 - R0) * x0
        me = 0.0
        mx = w * R1 * (x1 - x0)
        why = (f"REVENUE basis w={w}: {w}*({m(R1)}-{m(R0)})*{x0}", "revenue-valued deal -> 0", f"{w}*{m(R1)}*({x1}-{x0})")
    dl = w * (ND0 - ND1)
    oth = gain - (rg + me + mx + dl)
    return {"vc_revenue_growth": (rg, why[0]), "vc_margin_expansion": (me, why[1]), "vc_multiple_expansion": (mx, why[2]),
            "vc_deleveraging": (dl, f"{w}*({m(ND0)}-{m(ND1)})"), "vc_other": (oth, f"value_gain {m(gain)} - explained {m(rg + me + mx + dl)}"),
            "actual_value_change": (gain, "= value_gain"), "vc_total": (gain, "sum of the five components = actual_value_change")}


def do_portfolio_risk():
    T = LAST
    for fid in ("GB01", "GE01"):
        ids = [i for i, r in G.investments.items() if r["fund_id"] == fid]
        rows = []
        for i in ids:
            Ti = max(deal_spine(i))
            r = deal_perf(i, Ti)
            inv = G.investments[i]
            vd, v = latest_val(i, Ti)
            fd, fr = vd, G.fin.get((inv["company_id"], vd))
            rev = corrected_revenue(inv["company_id"])[fd][0]
            own = float(v["ownership_pct"])
            vc = vc_bridge(inv, own, rev, F(fr["ebitda_ltm"]), float(v["valuation_multiple"]), float(v["net_debt"]), r["total_value"][0] - r["invested_capital"][0])
            ex = [x["date"] for x in G.itx if x["investment_id"] == i and x["transaction_type"] in ("FULL_REALIZATION", "WRITE_OFF")]
            hp = months_between(max(ex) if ex else Ti, D(inv["investment_date"])) / 12
            rows.append(dict(id=i, ic=r["invested_capital"][0], tv=r["total_value"][0], uv=r["unrealized_value"][0], moic=r["gross_moic"][0],
                             st=deal_status(i, Ti), vc=vc, hp=hp))
        key = dict(fund_id=fid)
        tic = sum(x["ic"] for x in rows)
        ttv = sum(x["tv"] for x in rows)
        loss = [x for x in rows if x["tv"] < x["ic"]]
        lst = ", ".join(f"{x['id']}: ic {m(x['ic'])} tv {m(x['tv'])} moic {x['moic']:.4f} uv {m(x['uv'])}" for x in rows)
        S.add("fund_portfolio_risk", key, "deal_count", len(rows), lst)
        S.add("fund_portfolio_risk", key, "realized_deal_count", sum(x["st"] in ("REALIZED", "WRITTEN_OFF") for x in rows), "status REALIZED or WRITTEN_OFF: " + ", ".join(x["st"] for x in rows))
        S.add("fund_portfolio_risk", key, "write_off_count", sum(x["st"] == "WRITTEN_OFF" for x in rows), "status WRITTEN_OFF")
        S.add("fund_portfolio_risk", key, "total_invested", tic, "sum invested_capital: " + lst)
        S.add("fund_portfolio_risk", key, "total_value", ttv, "sum total_value")
        S.add("fund_portfolio_risk", key, "loss_ratio", sum(x["ic"] - x["tv"] for x in loss) / tic, f"sum(ic - tv | tv < ic) / {m(tic)}; loss deals {[x['id'] for x in loss]}")
        S.add("fund_portfolio_risk", key, "impaired_capital_share", sum(x["ic"] for x in loss) / tic, f"sum(ic | loss) / {m(tic)}")
        S.add("fund_portfolio_risk", key, "batting_average", sum(1 for x in rows if x["tv"] >= x["ic"]) / len(rows), "count(tv >= ic)/count")
        S.add("fund_portfolio_risk", key, "home_run_rate", sum(1 for x in rows if x["moic"] >= 3) / len(rows), "count(moic >= 3)/deal_count")
        mo = [x["moic"] for x in rows]
        S.add("fund_portfolio_risk", key, "median_deal_moic", pct_rank_nearest(mo, 0.5), f"nearest-rank median of {sorted(round(v, 6) for v in mo)} (approximate percentile)")
        S.add("fund_portfolio_risk", key, "p90_deal_moic", pct_rank_nearest(mo, 0.9), "nearest-rank 90th percentile")
        if len(mo) > 1:
            mu = sum(mo) / len(mo)
            S.add("fund_portfolio_risk", key, "deal_moic_stddev", math.sqrt(sum((v - mu) ** 2 for v in mo) / (len(mo) - 1)), "sample standard deviation")
        else:
            S.add("fund_portfolio_risk", key, "deal_moic_stddev", None, "single deal -> sample stddev NULL")
        S.add("fund_portfolio_risk", key, "avg_holding_period_years", sum(x["hp"] for x in rows) / len(rows), "mean of " + str([round(x["hp"], 4) for x in rows]))
        uv = [x["uv"] for x in rows]
        su = sum(uv)
        S.add("fund_portfolio_risk", key, "top5_nav_concentration", sum(sorted(uv, reverse=True)[:5]) / su, f"top-5 unrealized / total = {m(su)} (<= 5 deals)")
        S.add("fund_portfolio_risk", key, "nav_hhi", sum((u / su) ** 2 for u in uv), "sum (uv_i/sum uv)^2 over " + str([m(u) for u in uv]))
        for c in ("vc_revenue_growth", "vc_margin_expansion", "vc_multiple_expansion", "vc_deleveraging", "vc_other"):
            S.add("fund_portfolio_risk", key, c, sum(x["vc"][c][0] for x in rows), "sum over deals " + str([m(x["vc"][c][0]) for x in rows]))


def do_company_kpis():
    for iid, inv in G.investments.items():
        cid = inv["company_id"]
        ccy = G.companies[cid]["currency"]
        rc = corrected_revenue(cid)
        ps = sorted(d for (c, d) in G.fin if c == cid)
        for i, P in enumerate(ps):
            if not (i >= 4 or (cid == "GC-BIR" and P == date(2022, 9, 30)) or i == 0):
                continue
            fr = G.fin[(cid, P)]
            rev, err, rep = rc[P]
            e = F(fr["ebitda_ltm"])
            key = dict(company_id=cid, period_end_date=P)
            add = lambda c, v, w: S.add("portfolio_company_kpis_quarterly", key, c, v, w)
            add("revenue_ltm_reported", rep, "as reported")
            add("dq_units_error_corrected", err, f"reported {m(rep)} vs adjacent period ratio >= 100 -> {err}")
            add("revenue_ltm", rev, "after units correction" if err else "as reported")
            add("ebitda_ltm", e, "as reported")
            for c in ("net_debt", "cash_balance", "capex_ltm"):
                add(c, float(fr[c]), "as reported")
            add("employees", int(fr["employees"]), "as reported")
            sp = G.spot(ccy, P)
            add("fx_spot_to_usd", sp, f"{ccy} month-end spot {month_end(P)}")
            add("revenue_ltm_usd", rev * sp, f"{m(rev)} x {sp}")
            add("ebitda_ltm_usd", e * sp if e is not None else None, f"{m(e)} x {sp}")
            add("net_debt_usd", float(fr["net_debt"]) * sp, f"x {sp}")
            add("ebitda_margin", e / rev if e is not None else None, f"{m(e)} / {m(rev)}")
            add("net_leverage", float(fr["net_debt"]) / e if e and e > 0 else None, "net_debt / ebitda (NULL if EBITDA <= 0)")
            add("capex_intensity", float(fr["capex_ltm"]) / rev, f"{m(float(fr['capex_ltm']))} / {m(rev)}")
            add("revenue_per_employee", rev / int(fr["employees"]), f"{m(rev)} / {fr['employees']}")
            if i >= 4:
                P0 = ps[i - 4]
                r0 = rc[P0][0]
                e0 = F(G.fin[(cid, P0)]["ebitda_ltm"])
                add("revenue_ltm_prior_year", r0, f"corrected revenue 4 periods earlier ({P0})")
                add("ebitda_ltm_prior_year", e0, f"EBITDA 4 periods earlier ({P0})")
                g = rev / r0 - 1
                add("revenue_growth_yoy", g, f"{m(rev)} / {m(r0)} - 1")
                add("ebitda_growth_yoy", e / e0 - 1 if e is not None and e0 and e0 > 0 else None, f"{m(e)} / {m(e0)} - 1 (NULL if prior <= 0)")
                add("ebitda_margin_change_yoy_bps", (e / rev - e0 / r0) * 1e4 if e is not None and e0 is not None else None, f"({m(e)}/{m(rev)} - {m(e0)}/{m(r0)}) x 10000")
                add("rule_of_40", (g + e / rev) * 100 if e is not None else None, f"({g:.6f} + {(e / rev) if e is not None else None}) x 100")
            v = G.val.get((iid, P))
            add("is_held", v is not None, f"fair value mark at {P} exists: {v is not None}")
            if v:
                ev = float(v["enterprise_value"])
                add("enterprise_value", ev, "mark at period")
                add("valuation_multiple", float(v["valuation_multiple"]), "mark at period")
                add("fair_value", float(v["fair_value"]), "mark at period")
                add("ev_to_ebitda", ev / e if e and e > 0 else None, f"{m(ev)} / {m(e)} (NULL if EBITDA <= 0)")
                add("ev_to_revenue", ev / rev, f"{m(ev)} / {m(rev)}")
                add("multiple_change_since_entry", float(v["valuation_multiple"]) - float(inv["entry_multiple"]), f"{v['valuation_multiple']} - {inv['entry_multiple']}")
            ys = months_between(P, D(inv["investment_date"])) / 12
            R0, E0 = float(inv["entry_revenue_ltm"]), float(inv["entry_ebitda_ltm"])
            add("entry_revenue_ltm", R0, "investments feed")
            add("entry_ebitda_ltm", E0, "investments feed")
            add("entry_multiple", float(inv["entry_multiple"]), "investments feed")
            add("revenue_cagr_since_entry", (rev / R0) ** (1 / ys) - 1 if ys >= 1 else None, f"({m(rev)}/{m(R0)})^(1/{ys}) - 1" if ys >= 1 else f"years since investment {ys} < 1 -> NULL")
            add("ebitda_cagr_since_entry", (e / E0) ** (1 / ys) - 1 if ys >= 1 and e and e > 0 and E0 > 0 else None,
                f"({m(e)}/{m(E0)})^(1/{ys}) - 1" if ys >= 1 and e and e > 0 and E0 > 0 else "first year or non-positive EBITDA -> NULL")


# ---------------------------------------------------------------------------- NAV restatement
def do_restatement():
    for (fid, P), reps in sorted(G.nav_reports.items()):
        if not (fid == "GB01" and P == QE[7] or (fid == "GE01" and P == LAST) or (fid == "GC01" and P == QE[0])):
            continue
        byst = defaultdict(list)
        for r in reps:
            byst[r["report_status"]].append(r)
        mx = lambda s: max(float(r["net_asset_value"]) for r in byst[s]) if byst[s] else None
        e, fn, rs = mx("ESTIMATE"), mx("FINAL"), mx("RESTATED")
        key = dict(fund_id=fid, period_end_date=P)
        add = lambda c, v, w: S.add("nav_restatement_analysis", key, c, v, w)
        add("estimate_nav", e, "ESTIMATE report" if e is not None else "no ESTIMATE -> NULL")
        add("final_nav", fn, "FINAL report" if fn is not None else "no FINAL -> NULL")
        add("restated_nav", rs, "RESTATED report" if rs is not None else "never restated -> NULL")
        add("report_versions", len(reps), f"{len(reps)} versions")
        auth = rs if rs is not None else fn if fn is not None else e
        add("authoritative_nav", auth, "coalesce(restated, final, estimate)")
        add("estimate_vs_final_pct", e / fn - 1 if e is not None and fn else None, f"{m(e)}/{m(fn)} - 1")
        add("restatement_pct", rs / fn - 1 if rs is not None and fn else None, f"{m(rs)}/{m(fn)} - 1")
        add("was_restated", rs is not None, "RESTATED report exists")
        fr = min((r["reported_at"] for r in byst["FINAL"]), default=None)
        add("days_to_final", (D(fr) - P).days if fr else None, f"datediff({fr}, {P})" if fr else "no FINAL -> NULL")


# ---------------------------------------------------------------------------- firm AUM
def do_firm_aum():
    for T in (QE[3], QE[7], LAST):
        groups = defaultdict(list)
        for fid, f in G.funds.items():
            if any(r["fund_id"] == fid and r["date"] <= T for r in G.fcf):
                groups[(f["strategy"], f["sub_strategy"])].append(fid)
        for (st, sub), fids in groups.items():
            key = dict(as_of_date=T, strategy=st, sub_strategy=sub)
            res = [fund_perf(f, T, "USD", G.funds[f]["primary_benchmark"]) for f in fids]
            sm = lambda c: sum(r[c][0] or 0.0 for r in res)
            S.add("firm_aum_quarterly", key, "fund_count", len(fids), str(fids))
            S.add("firm_aum_quarterly", key, "nav_usd", sm("nav"), "; ".join(r["nav"][1] for r in res))
            S.add("firm_aum_quarterly", key, "dry_powder_usd", sm("unfunded"), "; ".join(r["unfunded"][1] for r in res))
            S.add("firm_aum_quarterly", key, "aum_usd", sm("exposure"), "sum (nav + unfunded) USD: " + "; ".join(r["exposure"][1] for r in res))
            S.add("firm_aum_quarterly", key, "commitments_usd", sm("commitment"), "; ".join(r["commitment"][1] for r in res))
            S.add("firm_aum_quarterly", key, "paid_in_usd", sm("paid_in"), "flows at monthly average FX: " + "; ".join(r["paid_in"][1] for r in res))
            S.add("firm_aum_quarterly", key, "distributed_usd", sm("distributed"), "; ".join(r["distributed"][1] for r in res))


# ---------------------------------------------------------------------------- LPs
def lp_flows(inv, fid, usd=False):
    ccy = G.funds[fid]["fund_currency"]
    out = []
    for r in G.icf:
        if r["investor_id"] == inv and r["fund_id"] == fid:
            fx = G.avg(ccy, r["date"]) if usd else 1.0
            a = r["amount"] * fx
            out.append((r["date"], a if r["direction"] == "CALL" else 0.0, a if r["direction"] == "DISTRIBUTION" else 0.0))
    return out


def lp_recallable(inv, fid, T, usd=False):
    """LP distributions that are recallable: the fund transaction is recallable, or EQUALIZATION_RETURN."""
    rec = {r["transaction_id"]: B(r["recallable"]) for r in G.fcf}
    ccy = G.funds[fid]["fund_currency"]
    return sum(r["amount"] * (G.avg(ccy, r["date"]) if usd else 1.0) for r in G.icf
               if r["investor_id"] == inv and r["fund_id"] == fid and r["direction"] == "DISTRIBUTION" and r["date"] <= T
               and (rec.get(r["fund_transaction_id"], False) or r.get("transaction_subtype") == "EQUALIZATION_RETURN"))


def lp_unfunded(inv, fid, T):
    """ILPA unfunded (local) at the latest statement <= T: statement commitment - statement cumulative contributions +
    recallable LP distributions to that statement date; 0 once the fund is liquidated. (None, why) without a statement."""
    ks = [p for (i, f, p) in G.cas if i == inv and f == fid and p <= T]
    if not ks:
        return None, "no statement"
    lq = liquidated_from(fid)
    if lq is not None and lq <= T:
        return 0.0, f"fund liquidated from {lq}: uncalled commitment released -> 0"
    S_ = max(ks)
    c = G.cas[(inv, fid, S_)]["commitment"]
    rc = lp_recallable(inv, fid, S_)
    v = max(float(c["commitment_amount"]) - float(c["cumulative_contributions"]) + rc, 0.0)
    return v, f"statement {S_}: max(commitment {m(float(c['commitment_amount']))} - cumulative contributions {m(float(c['cumulative_contributions']))} + recallable {m(rc)}, 0)"


def lp_nav(inv, fid, T):
    ks = [p for (i, f, p) in G.cas if i == inv and f == fid and p <= T]
    if not ks:
        return None, None
    c = G.cas[(inv, fid, max(ks))]
    return float(c["balances"]["ending_balance"]), c


def do_lp():
    for (inv, fid), cm in G.commit.items():
        bench = G.funds[fid]["primary_benchmark"]
        for T in (QE[7], LAST):
            nav, cas = lp_nav(inv, fid, T)
            res = engine(lp_flows(inv, fid), nav, T, bench, float(cm["commitment_amount"]), recallable=lp_recallable(inv, fid, T),
                         called=float(cas["commitment"]["cumulative_contributions"]), released=liquidated_from(fid))
            res["nav"] = (nav, f"capital account ending_balance at {T} = {m(nav)}")
            res["commitment"] = (float(cm["commitment_amount"]), "LP commitment_amount")
            emit("lp_fund_performance_quarterly", dict(investor_id=inv, fund_id=fid, as_of_date=T, benchmark_code=bench), res)
    # portfolio (USD, GLOBAL_EQUITY_TR)
    for inv in G.investors:
        funds = [f for (i, f) in G.commit if i == inv]
        for T in (QE[7], LAST):
            for scope in ("ALL", "PRIVATE_EQUITY", "PRIVATE_CREDIT"):
                fs = [f for f in funds if scope == "ALL" or G.funds[f]["strategy"] == scope]
                fs = [f for f in fs if any(r["investor_id"] == inv and r["fund_id"] == f and r["date"] <= T for r in G.icf)]
                if not fs:
                    continue
                fl, nav, comm, unf, nwhy, cwhy, uwhy = [], 0.0, 0.0, 0.0, [], [], []
                for f in fs:
                    ccy = G.funds[f]["fund_currency"]
                    fl += lp_flows(inv, f, usd=True)
                    n, _ = lp_nav(inv, f, T)
                    sp = G.spot(ccy, T)
                    nav += (n or 0.0) * sp
                    nwhy.append(f"{f} {m(n)} x spot {sp}")
                    cm = G.commit[(inv, f)]
                    csp = G.spot(ccy, D(cm["commitment_date"]))
                    comm += float(cm["commitment_amount"]) * csp
                    cwhy.append(f"{f} {m(float(cm['commitment_amount']))} x commitment-month spot {csp}")
                    u, _ = lp_unfunded(inv, f, T)
                    unf += (u or 0.0) * sp
                    uwhy.append(f"{f} {m(u)} x as-of spot {sp}")
                res = engine(fl, nav, T, "GLOBAL_EQUITY_TR", comm)
                res["nav"] = (nav, "sum USD ending balances: " + "; ".join(nwhy))
                res["commitment"] = (comm, "sum USD commitments (FX rule: commitments convert at the spot of the commitment month): " + "; ".join(cwhy))
                res["unfunded"] = (unf, "sum of per-fund ILPA unfunded at the as-of spot (never netted across funds): " + "; ".join(uwhy))
                res["exposure"] = (nav + unf, f"nav + unfunded = {m(nav)} + {m(unf)}")
                emit("lp_portfolio_performance_quarterly", dict(investor_id=inv, portfolio_scope=scope, as_of_date=T, benchmark_code="GLOBAL_EQUITY_TR"), res)
    # liquidity
    for inv in G.investors:
        funds = [f for (i, f) in G.commit if i == inv]
        rows = []
        qs = sorted({p for (i, f, p) in G.cas if i == inv})
        for q in qs:
            calls = dist = 0.0
            for f in funds:
                ccy = G.funds[f]["fund_currency"]
                for r in G.icf:
                    if r["investor_id"] == inv and r["fund_id"] == f and quarter_end(r["date"]) == q:
                        a = r["amount"] * G.avg(ccy, r["date"])
                        if r["direction"] == "CALL":
                            calls += a
                        else:
                            dist += a
            navu = sum(float(G.cas[(inv, f, q)]["balances"]["ending_balance"]) * G.spot(G.funds[f]["fund_currency"], q) for f in funds if (inv, f, q) in G.cas)
            # programme unfunded, defined once (= lp_portfolio_performance_quarterly ALL): every fund held (a statement on/before q),
            # its latest statement unfunded carried forward (0 once liquidated) at the as-of spot
            unf = sum((lp_unfunded(inv, f, q)[0] or 0.0) * G.spot(G.funds[f]["fund_currency"], q) for f in funds
                      if any(i == inv and ff == f and p <= q for (i, ff, p) in G.cas))
            act = sum(1 for f in funds if (inv, f, q) in G.cas)
            rows.append((q, calls, dist, navu, unf, act))
        for k, (q, calls, dist, navu, unf, act) in enumerate(rows):
            if q not in (QE[3], QE[7], LAST):
                continue
            w = rows[max(0, k - 3):k + 1]
            cl, dl = sum(x[1] for x in w), sum(x[2] for x in w)
            key = dict(investor_id=inv, as_of_date=q)
            add = lambda c, v, why: S.add("lp_liquidity_quarterly", key, c, v, why)
            add("nav_usd", navu, "sum ending_balance x month-end spot")
            add("unfunded_usd", unf, "sum per-fund ILPA unfunded (commitment - cumulative contributions + recallable; 0 once liquidated) at the latest statement x as-of spot")
            add("active_funds", act, "funds with a statement in the period")
            add("calls_usd", calls, "LP calls in quarter at monthly average FX")
            add("distributions_usd", dist, "LP distributions in quarter at monthly average FX")
            add("net_cash_flow_usd", dist - calls, f"{m(dist)} - {m(calls)}")
            add("calls_ltm_usd", cl, f"sum calls over rows {[str(x[0]) for x in w]}")
            add("distributions_ltm_usd", dl, "sum distributions over the same rows")
            add("net_cash_flow_ltm_usd", dl - cl, f"{m(dl)} - {m(cl)}")
            add("distribution_to_call_ratio_ltm", dl / cl if cl else None, f"{m(dl)} / {m(cl)}" if cl else "no LTM calls -> NULL")
            add("total_exposure_usd", navu + unf, f"{m(navu)} + {m(unf)}")
            add("unfunded_to_nav_ratio", unf / navu if navu else None, f"{m(unf)} / {m(navu)}")


# ---------------------------------------------------------------------------- exposure
def fund_exposure(fid, T):
    f = G.funds[fid]
    items = []  # (fv_usd, {dim: value})
    if f["strategy"] == "PRIVATE_EQUITY":
        for i, inv in G.investments.items():
            if inv["fund_id"] != fid or (i, T) not in G.val:
                continue
            v = G.val[(i, T)]
            c = G.companies[inv["company_id"]]
            sp = G.spot(v["currency"], T)
            items.append((float(v["fair_value"]) * sp, {"SECTOR": c["sector"], "REGION": c["region"], "COUNTRY": c["country_code"], "INSTRUMENT_OR_METHOD": v["valuation_method"]}, i))
    else:
        for l, lf in G.loans.items():
            p = G.pos.get((l, T))
            if lf["fund_id"] != fid or not p or p["loan_status"] not in ("PERFORMING", "WATCHLIST", "NON_ACCRUAL"):
                continue
            b = G.borrowers[lf["borrower_id"]]
            items.append((abs(float(p["fair_value"])), {"SECTOR": b["sector"], "REGION": G.countries[b["country_code"]]["region"], "COUNTRY": b["country_code"],
                                                       "INSTRUMENT_OR_METHOD": lf["seniority"]}, l))
    return items


def do_exposure():
    for fid, T in (("GB01", QE[7]), ("GB01", LAST), ("GC01", QE[7]), ("GE01", LAST)):
        items = fund_exposure(fid, T)
        for dim in ("SECTOR", "REGION", "COUNTRY", "INSTRUMENT_OR_METHOD"):
            agg = defaultdict(float)
            for fv, dims, _ in items:
                agg[dims[dim]] += fv
            tot = sum(agg.values())
            for val, fv in agg.items():
                key = dict(fund_id=fid, as_of_date=T, dimension=dim, dimension_value=val)
                parts = [f"{n}={m(x)}" for x, d, n in items if d[dim] == val]
                S.add("fund_exposure_quarterly", key, "fair_value_usd", fv, "sum fair value (USD at month-end spot) of " + ", ".join(parts))
                S.add("fund_exposure_quarterly", key, "weight", fv / tot, f"{m(fv)} / {m(tot)}")
    for inv in G.investors:
        T = LAST
        agg = defaultdict(float)
        why = defaultdict(list)
        for (i, fid), cm in G.commit.items():
            if i != inv:
                continue
            ln, _ = lp_nav(inv, fid, T)
            fn = fund_nav_at(fid, T)
            if not (inv, fid, T) in G.cas or not fn or fn <= 0:
                continue
            share = ln / fn  # economic share: LP capital-account NAV / fund NAV at the as-of (KG HAS_STAKE_IN)
            for fv, dims, n in fund_exposure(fid, T):
                for dim, val in dims.items():
                    agg[(dim, val)] += fv * share
                    why[(dim, val)].append(f"{n} {m(fv)} x {share:g}")
        for dim in ("SECTOR", "REGION", "COUNTRY", "INSTRUMENT_OR_METHOD"):
            tot = sum(v for (d, _), v in agg.items() if d == dim)
            for (d, val), v in agg.items():
                if d != dim:
                    continue
                key = dict(investor_id=inv, as_of_date=T, dimension=dim, dimension_value=val)
                S.add("lp_look_through_exposure", key, "look_through_value_usd", v, " + ".join(why[(d, val)]))
                S.add("lp_look_through_exposure", key, "weight", v / tot, f"{m(v)} / {m(tot)}")


# ============================================================================== credit
OPEN = ("PERFORMING", "WATCHLIST", "NON_ACCRUAL")
RATING_PD = {int(k): float(v) for k, v in PARAMS["rating_pd"].items()}
LGD = {k: float(v) for k, v in PARAMS["seniority_lgd"].items()}
CCF = float(PARAMS["undrawn_ccf"])


def call_schedule(cp):
    return [float(x) for x in cp.split("/")] if isinstance(cp, str) and cp.strip() else []


def facility_at(lid, T):
    """Point-in-time terms: the facility version in force at T (latest last_modified date <= T, else the earliest version),
    with amendments effective after T that this version already reflects rolled back (earliest pending old spread /
    maturity; a same-day chain resolves to the value no other amendment of that day produced; a pending PIK toggle -> no PIK)."""
    vs = sorted(G.loan_versions[lid], key=lambda r: r["last_modified"])
    past = [v for v in vs if D(v["last_modified"][:10]) <= T]
    v = dict(past[-1] if past else vs[0])
    eff = D(v["last_modified"][:10])
    am = [a for a in G.amend if a["loan_id"] == lid]
    pend = [a for a in am if T < D(a["effective_date"]) <= eff]
    for old, new, col in (("old_spread_bps", "new_spread_bps", "spread_bps"), ("old_maturity_date", "new_maturity_date", "maturity_date")):
        c = [a for a in pend if a[old] and a[new]]
        if c:
            chained = lambda a: any(b[new] and b[new] == a[old] for b in am if b["effective_date"] == a["effective_date"])
            v[col] = min(c, key=lambda a: (a["effective_date"], chained(a), a["amendment_id"]))[old]
    if any(B(a["pik_toggle"]) for a in pend):
        v["pik_rate"] = "0.0"
    return v


def fixed_benchmark(ccy, T, Tm):
    """Same-tenor reference rate: the currency's reference rates of the month (quotes at one tenor averaged), linear in
    tenor at the remaining maturity Tm, flat outside the quoted tenors."""
    pts = defaultdict(list)
    for r in G.rates:
        t = r["tenor"].strip().upper()
        if r["currency"] == ccy and month_end(D(r["rate_date"])) == month_end(T) and t[:-1].replace(".", "").isdigit() and t[-1] in "MY":
            pts[float(t[:-1]) / (12.0 if t[-1] == "M" else 1.0)].append(float(r["rate"]))
    if not pts:
        return None, "no quotes"
    curve = sorted((k, sum(v) / len(v)) for k, v in pts.items())
    lo = [p for p in curve if p[0] <= Tm]
    hi = [p for p in curve if p[0] >= Tm]
    if not lo:
        return hi[0][1], f"flat below shortest tenor {curve}"
    if not hi or hi[0][0] == lo[-1][0]:
        return lo[-1][1], f"curve {curve} at {Tm:.4f}y"
    (t0, r0), (t1, r1) = lo[-1], hi[0]
    return r0 + (r1 - r0) * (Tm - t0) / (t1 - t0), f"linear between {t0}y and {t1}y"


def flows_to(c, amort, Tm, h=None, redemption=100.0):
    """Cash flows per 100 of current par on the loan's coupon grid dated back from maturity t_k = Tm - (n-k)/4: coupon on
    the opening balance + amortisation 100*amort/4 on each date before the horizon h (default maturity); at h the interest
    accrued since the previous coupon date plus the balance at `redemption`. Returns [(t, cf, principal)]."""
    h = Tm if h is None else h
    n = max(math.ceil(Tm * 4 - 1e-9), 1)
    grid = [Tm - (n - k) / 4 for k in range(1, n + 1)]
    bal, prev, out = 100.0, grid[0] - 0.25, []
    for t in grid:
        if t >= h - 1e-9:
            break
        am = min(100.0 * amort / 4, bal)
        out.append((t, bal * c / 4 + am, am))
        bal -= am
        prev = t
    out.append((h, bal * c * (h - prev) + bal * redemption / 100.0, bal))
    return out


def accrued(c, Tm):
    n = max(math.ceil(Tm * 4 - 1e-9), 1)
    return 100.0 * c * (0.25 - (Tm - (n - 1) / 4))


def yld(price, cfs):
    f = lambda y: sum(cf / (1 + y / 4) ** (4 * t) for t, cf, _ in cfs) - price
    return solve(f, -0.9, 3.0)


def loan_row(lid, T):
    """all loan_metrics_quarterly columns for loan at T: {col: (value, why)}"""
    lf = facility_at(lid, T)
    p = G.pos[(lid, T)]
    b = G.borrowers[lf["borrower_id"]]
    o = {}
    rep = float(p["principal_outstanding"])
    par = abs(rep)
    st = p["loan_status"]
    is_open = st in OPEN
    o["principal_reported"] = (rep, "as reported")
    o["dq_sign_corrected"] = (rep < 0, f"principal_reported {rep} < 0")
    o["principal_outstanding"] = (par, f"abs({rep})")
    unf = F(p["unfunded_commitment"]) or 0.0
    o["unfunded_commitment"] = (unf, "position")
    for c in ("amortized_cost", "accrued_interest", "fair_value_price", "fair_value"):
        o[c] = (F(p[c]), "position (pass-through)")
    o["internal_risk_rating"] = (int(float(p["internal_risk_rating"])) if p["internal_risk_rating"] else None, "position")
    o["loan_status"] = (st, "position")
    o["non_accrual_flag"] = (B(p["non_accrual_flag"]), "position")
    o["days_past_due"] = (int(p["days_past_due"]), "position")
    o["is_open"] = (is_open, f"status {st} in PERFORMING/WATCHLIST/NON_ACCRUAL")
    o["lifecycle_bucket"] = ({"PERFORMING": "PERFORMING", "WATCHLIST": "WATCHLIST", "NON_ACCRUAL": "NON_PERFORMING"}.get(st, "RESOLVED" if st.startswith("RESOLVED") else "REALIZED"), st)
    o["fx_spot_to_usd"] = (1.0, "USD")
    o["principal_outstanding_usd"] = (par, "x 1.0")
    o["fair_value_usd"] = (F(p["fair_value"]), "x 1.0")
    o["unfunded_commitment_usd"] = (unf, "x 1.0")
    for c in ("commitment_amount", "spread_bps", "floor_bps", "fixed_coupon", "pik_rate", "oid_price", "upfront_fee_pct", "amortization_pct_annual",
              "max_net_leverage_covenant", "min_interest_coverage_covenant", "entry_senior_leverage", "entry_total_leverage", "entry_ltv", "entry_ev_multiple"):
        o[c] = (F(lf[c]), f"facility terms in force at {T} (version last_modified {lf['last_modified']})")
    o["covenant_lite"] = (B(lf["covenant_lite"]), "facility")
    o["internal_rating_at_close"] = (int(lf["internal_rating_at_close"]), "facility")
    o["sponsor_backed"] = (bool(b["sponsor_backed"]), "borrower")
    orig, mat = D(lf["origination_date"]), D(lf["maturity_date"])
    o["origination_vintage"] = (orig.year, "year(origination_date)")
    o["original_tenor_years"] = (months_between(mat, orig) / 12, f"months_between({mat}, {orig})/12")
    o["years_to_maturity"] = (months_between(mat, T) / 12, f"months_between({mat}, {T})/12")
    o["years_since_origination"] = (months_between(T, orig) / 12, f"months_between({T}, {orig})/12")
    fl = lf["rate_type"] == "FLOATING"
    base = G.sofr.get(month_end(T)) if fl else None
    o["is_floating"] = (fl, lf["rate_type"])
    o["base_rate"] = (base, f"USD_TERM_SOFR_3M for {month_end(T)}" if fl else "fixed-rate -> NULL")
    floor = F(lf["floor_bps"])
    if fl:
        ebr = max(base or 0.0, (floor or 0.0) / 1e4)
        o["effective_base_rate"] = (ebr, f"max({base}, {floor}/10000)")
        o["floor_in_the_money"] = ((floor or 0.0) / 1e4 > (base or 0.0), f"{floor}/10000 > {base}")
        cash = ebr + F(lf["spread_bps"]) / 1e4
        o["cash_coupon"] = (cash, f"{ebr} + {lf['spread_bps']}/10000")
    else:
        o["effective_base_rate"] = (None, "fixed -> NULL")
        o["floor_in_the_money"] = (False, "not floating")
        cash = F(lf["fixed_coupon"])
        o["cash_coupon"] = (cash, "fixed_coupon")
    pik = F(lf["pik_rate"]) or 0.0
    tot = cash + pik
    o["pik_coupon"] = (pik, "coalesce(pik_rate, 0)")
    o["total_coupon"] = (tot, f"{cash} + {pik}")
    o["pik_share_of_coupon"] = (pik / tot, f"{pik}/{tot}")
    oid, fee = F(lf["oid_price"]), F(lf["upfront_fee_pct"]) or 0.0
    o["all_in_yield_at_par"] = (tot + ((100 - oid) / 100 + fee) / 3, f"{tot} + ((100-{oid})/100 + {fee})/3")
    price = F(p["fair_value_price"])
    o["current_yield"] = (cash * 100 / price if price else None, f"cash coupon {cash}*100/{price} (PIK excluded)")
    amort = F(lf["amortization_pct_annual"]) or 0.0
    o["amort_rate"] = (amort, "coalesce(amortization_pct_annual, 0)")
    pp = price if (is_open and st != "NON_ACCRUAL" and price and price > 0) else None
    o["price_pct"] = (pp, "price for open accruing loans" if pp else "closed or non-accrual -> NULL")
    Tm = months_between(mat, T) / 12
    if pp:
        ai = accrued(tot, Tm)
        dirty = pp + ai
        cfs = flows_to(tot, amort, Tm)
        y = yld(dirty, cfs)
        o["ytm"] = (y, f"solve clean {pp} + accrued {ai:.6f} = sum CF/(1+y/4)^(4t), flows dated back from maturity {Tm:.6f}y, coupon {tot:.6f}, amort {amort}/yr")
        pv = [(t, cf / (1 + y / 4) ** (4 * t)) for t, cf, _ in cfs]
        mac = sum(t * v for t, v in pv) / sum(v for t, v in pv)
        o["macaulay_duration"] = (mac, "sum t*PV / sum PV at ytm")
        o["modified_duration"] = (mac / (1 + y / 4), f"{mac:.6f}/(1+{y:.6f}/4)")
        o["wal_years"] = (sum(t * pr for t, _, pr in cfs) / sum(pr for _, _, pr in cfs), "principal-weighted average time of the projected schedule")
        sched = call_schedule(lf["call_protection"])
        age = months_between(T, orig) / 12
        n = max(math.ceil(Tm * 4 - 1e-9), 1)
        cands = []
        for k in range(1, n):
            t = Tm - (n - k) / 4
            if t < 1 / 12:
                continue
            idx = math.floor(age + t + 1e-9)
            cp = sched[idx] if idx < len(sched) else 100.0
            cands.append((t, cp, yld(dirty, flows_to(tot, amort, Tm, t, cp))))
        wk = min(cands, key=lambda x: x[2]) if cands else None
        ytw = min(y, wk[2]) if wk else y
        o["ytw"] = (ytw, (f"min(ytm {y:.6f}, worst yield-to-call {wk[2]:.6f} at t={wk[0]:.4f}y price {wk[1]})" if wk else "no call date -> ytm")
                    + " [every coupon date >= 1 month away, call price of the contract year in force (par after protection / without protection)]")
        h = min(3.0, Tm)
        o["yield_to_3yr"] = (yld(dirty, flows_to(tot, amort, Tm, h)), f"repaid at par after {h:.4f}y on the loan's coupon grid")
        if fl:
            o["spread_to_maturity_bps"] = ((y - (base or 0.0)) * 1e4, f"({y:.6f} - base {base or 0.0}) x 10000")
        else:
            bm, bwhy = fixed_benchmark(lf["currency"], T, Tm)
            o["spread_to_maturity_bps"] = ((y - bm) * 1e4 if bm is not None else None, f"({y:.6f} - same-tenor reference {bm}: {bwhy}) x 10000")
    else:
        for c in ("ytm", "ytw", "yield_to_3yr", "macaulay_duration", "modified_duration", "wal_years", "spread_to_maturity_bps"):
            o[c] = (None, "price_pct NULL -> NULL")
    # borrower
    bf = G.bfin.get((lf["borrower_id"], T))
    if bf:
        e, td, sd, cs, ie, cx, ev = (float(bf[c]) for c in ("ebitda_ltm", "total_debt", "senior_debt", "cash_balance", "interest_expense_ltm", "capex_ltm", "enterprise_value_estimate"))
        o["ebitda_ltm"] = (e, "borrower financials at as-of")
        o["enterprise_value_estimate"] = (ev, "borrower financials")
        nl = (td - cs) / e
        o["net_leverage"] = (nl, f"({m(td)} - {m(cs)})/{m(e)}")
        o["senior_leverage"] = (sd / e, f"{m(sd)}/{m(e)}")
        o["interest_coverage"] = (e / ie, f"{m(e)}/{m(ie)}")
        o["fixed_charge_coverage"] = ((e - cx) / ie, f"({m(e)} - {m(cx)})/{m(ie)}")
        o["loan_to_value"] = (td / ev, f"{m(td)}/{m(ev)}")
        o["leverage_change_vs_entry"] = (nl - float(lf["entry_total_leverage"]), f"{nl:.6f} - {lf['entry_total_leverage']}")
    else:
        for c in ("ebitda_ltm", "enterprise_value_estimate", "net_leverage", "senior_leverage", "interest_coverage", "fixed_charge_coverage", "loan_to_value", "leverage_change_vs_entry"):
            o[c] = (None, "no borrower financials at the as-of date -> NULL")
    tests = [c for c in G.cov if c["loan_id"] == lid and c["date"] == T]
    if tests:
        hs = [headroom(c) for c in tests]
        o["min_covenant_headroom"] = (min(hs), f"min headroom of {[round(h, 6) for h in hs]}")
        o["covenant_breach_flag"] = (int(any(c["test_result"] == "BREACH" for c in tests)), "any BREACH among tests at as-of")
        o["covenant_waiver_flag"] = (int(any(B(c["waiver_granted"]) for c in tests)), "any waiver at as-of")
    else:
        o["min_covenant_headroom"] = (None, "no test -> NULL")
        o["covenant_breach_flag"] = (None, "no test -> NULL")
        o["covenant_waiver_flag"] = (None, "no test -> NULL")
    # history
    hist = sorted(d for (l, d) in G.pos if l == lid and d <= T)
    i = hist.index(T)
    prev = G.pos[(lid, hist[i - 1])] if i else None
    pr = int(float(prev["internal_risk_rating"])) if prev and prev["internal_risk_rating"] else None
    o["prev_rating"] = (pr, f"rating at {hist[i - 1]}" if prev else "first position -> NULL")
    r4 = G.pos[(lid, hist[i - 4])] if i >= 4 else None
    o["rating_4q_ago"] = (int(float(r4["internal_risk_rating"])) if r4 and r4["internal_risk_rating"] else None, f"rating at {hist[i - 4]}" if r4 else "fewer than 4 prior positions -> NULL")
    rr = o["internal_risk_rating"][0]
    o["rating_change_qoq"] = (rr - pr if rr is not None and pr is not None else None, f"{rr} - {pr}")
    o["is_downgrade"] = ((rr - pr) > 0 if rr is not None and pr is not None else None,
                         "rating_change_qoq > 0" + ("" if rr is not None and pr is not None else " -> NULL (a rating is unknown; glossary formula, SQL semantics)"))
    o["prev_status"] = (prev["loan_status"] if prev else None, "status at previous position")
    o["defaulted_this_quarter"] = (st == "NON_ACCRUAL" and (prev is None or prev["loan_status"] != "NON_ACCRUAL"), "NON_ACCRUAL now and not before")
    # risk
    lgd = LGD.get(lf["seniority"], 0.45)
    o["lgd"] = (lgd, f"seniority {lf['seniority']}")
    ead = par + CCF * unf if is_open else 0.0
    o["ead"] = (ead, f"{m(par)} + {CCF} x {m(unf)}" if is_open else "closed -> 0")
    pd = 1.0 if st == "NON_ACCRUAL" else RATING_PD.get(rr, 0.04)
    o["pd_1y"] = (pd, "NON_ACCRUAL -> 1.0" if st == "NON_ACCRUAL" else f"rating {rr} PD")
    o["expected_loss_1y"] = (pd * lgd * ead, f"{pd} x {lgd} x {m(ead)}")
    o["expected_loss_pct"] = (pd * lgd if ead else None, "EL/EAD" if ead else "EAD 0 -> NULL")
    return o


def headroom(c):
    thr, act = float(c["threshold"]), float(c["actual_value"])
    return (thr - act) / thr if c["direction"] == "MAX" else (act - thr) / thr


LOAN_PICKS = [("GC01-L1", QE[0]), ("GC01-L1", QE[4]), ("GC01-L1", QE[7]), ("GC01-L1", LAST), ("GC01-L2", QE[6]), ("GC01-L2", QE[7]), ("GC01-L2", LAST),
              ("GC01-L3", QE[7]), ("GC01-L3", LAST), ("GC01-L4", QE[4]), ("GC01-L4", QE[5]), ("GC01-L4", QE[7]), ("GC01-L4", QE[8]),
              ("GC01-L5", QE[7]), ("GC01-L5", LAST), ("GC01-L6", QE[4]), ("GC01-L6", QE[6])]


def do_loans():
    for lid, T in LOAN_PICKS:
        o = loan_row(lid, T)
        tol = {c: 1e-6 for c in ("ytm", "ytw", "yield_to_3yr", "macaulay_duration", "modified_duration", "wal_years")}
        for c, (v, w) in o.items():
            S.add("loan_metrics_quarterly", dict(loan_id=lid, as_of_date=T), c, v, w, tol=tol.get(c))
    # loan performance
    for lid, T in LOAN_PICKS:
        lf = G.loans[lid]
        bench = G.funds[lf["fund_id"]]["primary_benchmark"]
        res = engine(loan_flows(lid), loan_tv(lid, T), T, bench, None)
        key = dict(loan_id=lid, as_of_date=T, benchmark_code=bench)
        S.add("loan_performance_quarterly", key, "funded_amount", res["paid_in"][0], "FUNDING-class transactions " + res["paid_in"][1])
        S.add("loan_performance_quarterly", key, "cash_received", res["distributed"][0], "INCOME + PRINCIPAL classes " + res["distributed"][1])
        S.add("loan_performance_quarterly", key, "fair_value_incl_accrued", loan_tv(lid, T), "fair_value + accrued_interest")
        S.add("loan_performance_quarterly", key, "moic", res["tvpi"][0], "(cash_received + fv incl accrued)/funded = " + res["tvpi"][1])
        S.add("loan_performance_quarterly", key, "loan_irr", res["irr"][0], res["irr"][1], tol=1e-6)
        S.add("loan_performance_quarterly", key, "loan_irr_has_multiple_roots", *res["irr_has_multiple_roots"])
        S.add("loan_performance_quarterly", key, "ks_pme", res["ks_pme"][0], res["ks_pme"][1])
        S.add("loan_performance_quarterly", key, "direct_alpha", res["direct_alpha"][0], res["direct_alpha"][1], tol=1e-6)


def do_credit_portfolio():
    fid = "GC01"
    qs = sorted({d for (l, d) in G.pos})
    rows = {}
    for T in qs:
        lrs = {l: loan_row(l, T) for (l, d) in G.pos if d == T}
        op = {l: r for l, r in lrs.items() if r["is_open"][0]}
        par = {l: r["principal_outstanding"][0] for l, r in op.items()}
        P = sum(par.values())
        fv = {l: r["fair_value"][0] for l, r in op.items()}
        q0 = date(T.year, T.month - 2, 1)
        txq = [t for t in G.ltx if q0 <= t["date"] <= T]
        dpar = sum(r["principal_outstanding"][0] for r in lrs.values() if r["defaulted_this_quarter"][0])
        rows[T] = dict(P=P, dpar=dpar, wo=sum(t["amount"] for t in txq if t["transaction_type"] == "WRITE_OFF"),
                       pre=sum(t["amount"] for t in txq if t["transaction_type"] == "PREPAYMENT"),
                       rec=sum(t["amount"] for t in txq if t["transaction_type"] == "RECOVERY"),
                       inc=sum(t["amount"] for t in txq if LOAN_CLASS[t["transaction_type"]] == "INCOME"),
                       fund=sum(t["amount"] for t in txq if LOAN_CLASS[t["transaction_type"]] == "FUNDING"), op=op, par=par, fv=fv)
    for k, T in enumerate(qs):
        if T not in (QE[4], QE[6], QE[7], QE[8], LAST):
            continue
        r = rows[T]
        op, par, P, fv = r["op"], r["par"], r["P"], r["fv"]
        key = dict(fund_id=fid, as_of_date=T)
        add = lambda c, v, why: S.add("credit_portfolio_quarterly", key, c, v, why)
        lst = ", ".join(f"{l} par {m(p)}" for l, p in sorted(par.items()))
        add("open_loan_count", len(op), lst)
        bor = defaultdict(float)
        sec = defaultdict(float)
        for l, p in par.items():
            bor[G.loans[l]["borrower_id"]] += p
            sec[G.borrowers[G.loans[l]["borrower_id"]]["sector"]] += p
        add("borrower_count", len(bor), str(sorted(bor)))
        add("par_outstanding", P, lst)
        add("amortized_cost", sum(x["amortized_cost"][0] for x in op.values()), "sum amortized cost of open loans")
        F_ = sum(fv.values())
        add("fair_value", F_, "sum fair value of open loans")
        add("fair_value_usd", F_, "USD")
        add("unfunded_commitments", sum(x["unfunded_commitment"][0] for x in op.values()), "sum undrawn of open loans")
        add("wa_price", F_ / P * 100, f"{m(F_)}/{m(P)} x 100")

        def wa(col, w="par"):
            num = den = 0.0
            parts = []
            for l, x in op.items():
                v = x[col][0]
                if v is None:
                    continue
                wt = par[l] if w == "par" else fv[l]
                num += float(v) * wt
                den += wt
                parts.append(f"{l}:{float(v):.6g}")
            return (num / den if den else None), f"{w}-weighted over open loans with non-NULL {col}: " + ", ".join(parts)
        for c, col, w in (("wa_spread_bps", "spread_bps", "par"), ("wa_cash_coupon", "cash_coupon", "par"), ("wa_total_coupon", "total_coupon", "par"),
                          ("wa_all_in_yield_at_par", "all_in_yield_at_par", "par"), ("wa_ytm", "ytm", "fv"), ("wa_ytw", "ytw", "fv"),
                          ("wa_yield_to_3yr", "yield_to_3yr", "fv"), ("wa_spread_duration", "modified_duration", "fv"), ("wa_wal_years", "wal_years", "par"),
                          ("wa_remaining_life_years", "years_to_maturity", "par"), ("wa_net_leverage", "net_leverage", "par"), ("wa_senior_leverage", "senior_leverage", "par"),
                          ("wa_interest_coverage", "interest_coverage", "par"), ("wa_fixed_charge_coverage", "fixed_charge_coverage", "par"),
                          ("wa_ltv", "loan_to_value", "par"), ("wa_risk_rating", "internal_risk_rating", "par")):
            v, why = wa(col, w)
            S.add("credit_portfolio_quarterly", key, c, v, why, tol=1e-6 if col in ("ytm", "ytw", "yield_to_3yr", "modified_duration", "wal_years") else None)

        def share(pred, name, den=None):
            sel = [l for l, x in op.items() if pred(l, x)]
            d = den if den is not None else P
            return (sum(par[l] for l in sel) / d if d else None), f"{name}: {sel} par {m(sum(par[l] for l in sel))} / {m(d)}"
        lf = lambda l: G.loans[l]
        for c, pred in (("pct_first_lien", lambda l, x: lf(l)["seniority"] in ("FIRST_LIEN", "UNITRANCHE", "REVOLVER")),
                        ("pct_floating_rate", lambda l, x: x["is_floating"][0]), ("pct_covenant_lite", lambda l, x: x["covenant_lite"][0]),
                        ("pct_sponsor_backed", lambda l, x: x["sponsor_backed"][0]), ("pct_par_with_pik", lambda l, x: x["pik_coupon"][0] > 0),
                        ("watchlist_rate", lambda l, x: x["loan_status"][0] == "WATCHLIST"),
                        ("pct_rated_4_or_5", lambda l, x: (x["internal_risk_rating"][0] or 0) >= 4),
                        ("pct_in_covenant_breach", lambda l, x: x["covenant_breach_flag"][0] == 1), ("pct_downgraded_qoq", lambda l, x: x["is_downgrade"][0])):
            v, why = share(pred, c)
            add(c, v, why)
        flp = sum(par[l] for l, x in op.items() if x["is_floating"][0])
        v, why = share(lambda l, x: x["floor_in_the_money"][0], "floors binding", flp)
        add("pct_floors_in_the_money", v, why + " (floating par)")
        add("pik_income_share", sum(par[l] * x["pik_coupon"][0] for l, x in op.items()) / sum(par[l] * x["total_coupon"][0] for l, x in op.items()),
            "sum(par*pik)/sum(par*total_coupon)")
        ac = sum(x["amortized_cost"][0] for x in op.values())
        add("non_accrual_rate_cost", sum(x["amortized_cost"][0] for x in op.values() if x["loan_status"][0] == "NON_ACCRUAL") / ac, "NON_ACCRUAL amortized cost / open amortized cost")
        add("non_accrual_rate_fv", sum(fv[l] for l, x in op.items() if x["loan_status"][0] == "NON_ACCRUAL") / F_, "NON_ACCRUAL fair value / open fair value")
        add("defaulted_par_in_quarter", r["dpar"], "par of loans with defaulted_this_quarter")
        el = sum(x["expected_loss_1y"][0] for x in op.values())
        ead = sum(x["ead"][0] for x in op.values())
        add("expected_loss_1y", el, "sum PD x LGD x EAD: " + ", ".join(f"{l}:{x['expected_loss_1y'][1]}" for l, x in op.items()))
        add("expected_loss_rate", el / ead, f"{m(el)}/{m(ead)}")
        top = sorted(bor.values(), reverse=True)
        add("top10_obligor_concentration", sum(top[:10]) / P, f"<= 10 obligors -> {m(sum(top[:10]))}/{m(P)}")
        add("obligor_hhi", sum((v / P) ** 2 for v in bor.values()), "obligor par " + str({k: m(v) for k, v in bor.items()}))
        add("sector_hhi", sum((v / P) ** 2 for v in sec.values()), "sector par " + str({k: m(v) for k, v in sec.items()}))
        add("largest_sector_weight", max(sec.values()) / P, "largest sector par / total")
        add("realized_losses_in_quarter", r["wo"], "WRITE_OFF in quarter")
        add("recoveries_in_quarter", r["rec"], "RECOVERY in quarter")
        add("income_received_in_quarter", r["inc"], "INCOME class in quarter")
        add("new_fundings_in_quarter", r["fund"], "FUNDING class in quarter")
        add("prepayments_in_quarter", r["pre"], "PREPAYMENT in quarter")
        w = [rows[t] for t in qs[:k + 1] if (T.year * 4 + (T.month - 1) // 3) - (t.year * 4 + (t.month - 1) // 3) <= 3]  # four calendar quarters
        avg = sum(x["P"] for x in w) / len(w)
        add("avg_par_ltm", avg, "mean par over rows " + str([m(x["P"]) for x in w]))
        add("default_rate_ltm", sum(x["dpar"] for x in w) / avg, f"{m(sum(x['dpar'] for x in w))}/{m(avg)}")
        add("net_loss_rate_ltm", sum(x["wo"] for x in w) / avg, f"{m(sum(x['wo'] for x in w))}/{m(avg)}")
        add("prepayment_rate_ltm", sum(x["pre"] for x in w) / avg, f"{m(sum(x['pre'] for x in w))}/{m(avg)}")
        add("unrealized_gain_loss", F_ - ac, f"{m(F_)} - {m(ac)}")
    # return attribution
    prev_fv = 0.0
    att = []
    for T in qs:
        q0 = date(T.year, T.month - 2, 1)
        txq = [t for t in G.ltx if q0 <= t["date"] <= T]
        fvv = sum(abs(float(p["fair_value"])) for (l, d), p in G.pos.items() if d == T)
        cost = sum(abs(float(p["amortized_cost"])) for (l, d), p in G.pos.items() if d == T)
        inc = sum(t["amount"] for t in txq if LOAN_CLASS[t["transaction_type"]] == "INCOME")
        pik = sum(t["amount"] for t in txq if t["transaction_type"] == "PIK_CAPITALIZATION")
        fu = sum(t["amount"] for t in txq if LOAN_CLASS[t["transaction_type"]] == "FUNDING")
        pb = sum(t["amount"] for t in txq if LOAN_CLASS[t["transaction_type"]] == "PRINCIPAL")
        y0, m0 = (T.year, T.month - 3) if T.month > 3 else (T.year - 1, T.month + 9)
        cd = (T - month_end(date(y0, m0, 1))).days
        wn = sum((T - t["date"]).days / cd * (t["amount"] if LOAN_CLASS[t["transaction_type"]] == "FUNDING" else -t["amount"])
                 for t in txq if LOAN_CLASS[t["transaction_type"]] in ("FUNDING", "PRINCIPAL"))
        avgc = prev_fv + wn
        cg = fvv - prev_fv - fu + pb - pik
        ir, cr = ((inc + pik) / avgc, cg / avgc) if prev_fv else (None, None)
        if prev_fv == 0:  # inception quarter: no opening fair value -> no return row
            prev_fv = fvv
            continue
        att.append((T, ir, cr, ir + cr))
        if T in (QE[1], QE[6], QE[7], QE[8], LAST):
            key = dict(fund_id=fid, as_of_date=T)
            add = lambda c, v, why: S.add("credit_return_attribution_quarterly", key, c, v, why)
            add("fv", fvv, "sum loan fair value (all positions at the quarter end)")
            add("cost", cost, "sum amortized cost")
            add("income", inc, "INCOME class in quarter")
            add("fundings", fu, "FUNDING class in quarter")
            add("principal_back", pb, "PRINCIPAL class in quarter")
            add("begin_fv", prev_fv, "previous quarter fv")
            add("avg_capital", avgc, f"{m(prev_fv)} + day-weighted (fundings - principal) {m(wn)} (GIPS W=(CD-D)/CD, CD={cd})")
            add("pik_income", pik, "PIK_CAPITALIZATION in quarter (non-cash income)")
            add("capital_gain_loss", cg, f"{m(fvv)} - {m(prev_fv)} - {m(fu)} + {m(pb)} - PIK {m(pik)}")
            add("income_return", ir, f"({m(inc)} + PIK {m(pik)})/{m(avgc)}")
            add("capital_return", cr, f"{m(cg)}/{m(avgc)}")
            add("total_gross_return", ir + cr, "income + capital")
            qi = lambda d: d.year * 4 + (d.month - 1) // 3
            w = [x for x in att if qi(T) - 3 <= qi(x[0]) <= qi(T)]  # four calendar quarters
            for c, j in (("income_return_ltm", 1), ("capital_return_ltm", 2), ("total_gross_return_ltm", 3)):
                v = math.prod(1 + x[j] for x in w) - 1
                add(c, v, "prod(1+r) - 1 over " + str([round(x[j], 6) for x in w]))
        prev_fv = fvv


def do_credit_other():
    # covenant monitoring: every test
    for lid in sorted({c["loan_id"] for c in G.cov}):
        for typ in ("MAX_NET_LEVERAGE", "MIN_INTEREST_COVERAGE"):
            ts = sorted([c for c in G.cov if c["loan_id"] == lid and c["covenant_type"] == typ], key=lambda c: c["date"])
            for i, c in enumerate(ts):
                if i != len(ts) - 1:  # documented grain: latest test per loan x covenant type
                    continue
                key = dict(test_id=c["test_id"])
                h = headroom(c)
                ph = headroom(ts[i - 1]) if i else None
                add = lambda col, v, why: S.add("covenant_monitoring", key, col, v, why)
                add("threshold", float(c["threshold"]), "test")
                add("actual_value", float(c["actual_value"]), "test")
                add("waiver_granted", B(c["waiver_granted"]), "test")
                add("headroom_pct", h, f"{c['direction']}: ({c['threshold']} vs {c['actual_value']}) / {c['threshold']}")
                add("is_breach", c["test_result"] == "BREACH", "test_result = BREACH")
                add("prev_headroom", ph, f"headroom of {ts[i - 1]['test_id']}" if i else "first test -> NULL")
                add("headroom_change", h - ph if ph is not None else None, f"{h} - {ph}")
                w = ts[max(0, i - 3):i + 1]
                add("breaches_last_4", sum(x["test_result"] == "BREACH" for x in w), f"breaches in {[x['test_id'] for x in w]}")
                add("waivers_last_4", sum(B(x["waiver_granted"]) for x in w), "waivers in the same window")
                add("early_warning", h < 0.10 and c["test_result"] != "BREACH", f"headroom {h:.6f} < 0.10 and not breach")
                add("deteriorating", ph is not None and (h - ph) < -0.05, f"headroom_change {(h - ph) if ph is not None else None} < -0.05")
    # default events
    for lid, lf in G.loans.items():
        hist = sorted(d for (l, d) in G.pos if l == lid)
        dd = next((d for d in hist if G.pos[(lid, d)]["loan_status"] == "NON_ACCRUAL"), None)
        if not dd:
            continue
        key = dict(loan_id=lid)
        add = lambda col, v, why: S.add("credit_default_events", key, col, v, why)
        p = G.pos[(lid, dd)]
        par = abs(float(p["principal_outstanding"]))
        i = hist.index(dd)
        add("default_date", dd, "first NON_ACCRUAL position")
        add("par_at_default", par, "principal at default quarter")
        bf = G.bfin[(lf["borrower_id"], dd)]
        e = float(bf["ebitda_ltm"])
        add("leverage_at_default", (float(bf["total_debt"]) - float(bf["cash_balance"])) / e, f"(total_debt - cash)/ebitda at {dd}")
        add("icr_at_default", e / float(bf["interest_expense_ltm"]), "ebitda / interest at default quarter")
        add("rating_before_default", int(float(G.pos[(lid, hist[i - 1])]["internal_risk_rating"])), f"rating at {hist[i - 1]}")
        add("modelled_lgd", LGD[lf["seniority"]], lf["seniority"])
        rec = sum(t["amount"] for t in G.ltx if t["loan_id"] == lid and t["transaction_type"] == "RECOVERY")
        wo = sum(t["amount"] for t in G.ltx if t["loan_id"] == lid and t["transaction_type"] == "WRITE_OFF")
        rd = max((t["date"] for t in G.ltx if t["loan_id"] == lid and t["transaction_type"] in ("RECOVERY", "WRITE_OFF")), default=None)
        add("recovery_amount", rec, "sum RECOVERY")
        add("write_off_amount", wo, "sum WRITE_OFF")
        add("resolution_date", rd, "latest RECOVERY/WRITE_OFF")
        add("is_resolved", rd is not None, "resolution_date not NULL")
        add("recovery_rate", rec / par, f"{m(rec)}/{m(par)}")
        add("realized_lgd", 1 - rec / par, f"1 - {rec / par}")
        add("months_to_resolution", months_between(rd, dd), f"months_between({rd}, {dd})")
        orig = D(lf["origination_date"])
        add("months_from_origination_to_default", months_between(dd, orig), f"months_between({dd}, {orig})")
    # rating migration (industry standard: start from non-defaulted rated loans at December; 1-year horizon must be observable
    # or the loan must have reached an absorbing state (default / repaid) within it)
    trans = defaultdict(list)
    last_date = max(d for (l, d) in G.pos)
    for lid in G.loans:
        hist = sorted(d for (l, d) in G.pos if l == lid)
        for i, d in enumerate(hist):
            if d.month != 12:
                continue
            p = G.pos[(lid, d)]
            if p["loan_status"] not in ("PERFORMING", "WATCHLIST") or not p["internal_risk_rating"]:
                continue
            nxt = hist[i + 1:i + 5]
            if not nxt:
                continue
            e = G.pos[(lid, nxt[-1])]
            s = e["loan_status"]
            state = "DEFAULT" if s in ("NON_ACCRUAL", "RESOLVED_LOSS", "RESOLVED_RESTRUCTURED") else "REPAID" if s == "REPAID" else str(int(float(e["internal_risk_rating"])))
            trans[(d.year, int(float(p["internal_risk_rating"])))].append((lid, state, abs(float(p["principal_outstanding"]))))
    for (y, fr), lst in sorted(trans.items()):
        n = len(lst)
        for st in sorted({s for _, s, _ in lst}):
            sel = [x for x in lst if x[1] == st]
            key = dict(from_year=y, from_rating=str(fr), to_state=st)
            S.add("credit_rating_migration", key, "loan_count", len(sel), f"loans {[x[0] for x in sel]}")
            S.add("credit_rating_migration", key, "par", sum(x[2] for x in sel), "par at the December start")
            S.add("credit_rating_migration", key, "transition_probability", len(sel) / n, f"{len(sel)}/{n} loans starting in rating {fr} in {y}: {[(x[0], x[1]) for x in lst]}")
            S.add("credit_rating_migration", key, "is_pooled_all_years", False, "per-year row")
    # vintage loss curve
    lf = G.loans
    orig = {l: D(r["origination_date"]) for l, r in lf.items()}
    vint = 2021
    ls = [l for l in lf if orig[l].year == vint]
    oc = sum(float(lf[l]["commitment_amount"]) for l in ls)
    defs = []
    for l in ls:
        hist = sorted(d for (x, d) in G.pos if x == l)
        dd = next((d for d in hist if G.pos[(l, d)]["loan_status"] == "NON_ACCRUAL"), None)
        if dd:
            mo = months_between(dd, orig[l])
            par = abs(float(G.pos[(l, dd)]["principal_outstanding"]))
            wo = sum(t["amount"] for t in G.ltx if t["loan_id"] == l and t["transaction_type"] == "WRITE_OFF")
            defs.append((math.ceil(mo / 3), par, wo, l, mo))
    for q in (1, 4, 5, 6, 9):
        key = dict(sub_strategy="DIRECT_LENDING", origination_vintage=vint, quarters_since_origination=q)
        add = lambda c, v, why: S.add("credit_vintage_loss_curve", key, c, v, why)
        at = [d for d in defs if d[0] == q]
        cum = [d for d in defs if d[0] <= q]
        add("originated_commitment", oc, "sum commitments of 2021 loans: " + ", ".join(f"{l} {m(float(lf[l]['commitment_amount']))}" for l in ls))
        add("loans_originated", len(ls), str(ls))
        add("defaults", len(at), f"defaults bucketed at ceil(months/3) = {q}: {[d[3] for d in at]}")
        add("defaulted_par", sum(d[1] for d in at), "par at default in bucket")
        add("net_loss", sum(d[2] for d in at), "write-offs of loans defaulting in bucket")
        add("cumulative_defaults", len(cum), f"defaults with bucket <= {q}")
        add("cumulative_default_rate", sum(d[1] for d in cum) / oc, f"{m(sum(d[1] for d in cum))}/{m(oc)}")
        add("cumulative_net_loss_rate", sum(d[2] for d in cum) / oc, f"{m(sum(d[2] for d in cum))}/{m(oc)}")
        add("data_as_of", last_date, "latest position date")
        add("quarters_since_origination", q, "bucket ceil(months_between(default_date, origination_date)/3); L4 defaulted 2022-06-30, originated 2021-03-31 -> 15 months -> bucket 5")


# ---------------------------------------------------------------------------- data quality scorecard
def do_dq():
    def ctl(name, metric, threshold, why):
        key = dict(control=name)
        S.add("dq_scorecard", key, "metric", metric, why)
        S.add("dq_scorecard", key, "threshold", threshold, "control threshold (notebook 50)")
        S.add("dq_scorecard", key, "status", None if metric is None else ("PASS" if metric <= threshold else "FAIL"), f"metric {metric} <= {threshold}")
    q = G.quarantine
    ctl("fund_cash_flow_quarantined_rows", float(len(q)), 10.0, f"quarantined fund cash flows: {q}")
    lp = defaultdict(float)
    for r in G.icf:
        lp[r["fund_transaction_id"]] += r["amount"]
    brk = [r["transaction_id"] for r in G.fcf if r["transaction_id"] in lp and abs(r["amount"] - lp[r["transaction_id"]]) > 1.0]
    orphan_fund = [r["transaction_id"] for r in G.fcf if r["transaction_id"] not in lp]
    orphan_lp = [t for t in lp if t not in {r["transaction_id"] for r in G.fcf}]
    assert not orphan_fund and not orphan_lp, (orphan_fund, orphan_lp)  # design: every fund transaction is fully allocated
    ctl("lp_allocation_reconciliation_breaks", float(len(brk)), 0.0, f"fund transactions whose LP notices (deduplicated on investor_transaction_id) differ by > 1: {brk}; "
        f"the re-delivered LP notice line in the 2023Q1 file must not create a break")
    fp = sorted(G.nav_reports)
    rest = [k for k in fp if any(r["report_status"] == "RESTATED" for r in G.nav_reports[k])]
    ctl("nav_restatement_rate", len(rest) / len(fp), 0.10, f"{len(rest)} restated fund-periods {rest} / {len(fp)} fund-periods with NAV reports")
    devs = []
    for k in fp:
        e = [float(r["net_asset_value"]) for r in G.nav_reports[k] if r["report_status"] == "ESTIMATE"]
        f = [float(r["net_asset_value"]) for r in G.nav_reports[k] if r["report_status"] == "FINAL"]
        if e and f:
            devs.append((k, max(e) / max(f) - 1))
    ctl("max_abs_estimate_vs_final_nav_pct", max(abs(d) for _, d in devs), 0.05, f"fund-periods with both ESTIMATE and FINAL: {devs}")
    nunits = sum(v[1] for cid in G.companies for v in corrected_revenue(cid).values())
    ctl("company_financials_units_corrected", float(nunits), 5.0, "GC-BIR 2022-09-30 revenue reported x1000 -> 1 correction")
    nsign = sum(1 for p in G.pos.values() if float(p["principal_outstanding"]) < 0)
    ctl("loan_position_sign_corrected", float(nsign), 5.0, "GC01-L1 2022-03-31 principal delivered negative -> 1 correction")
    cand = [(k, w["other_pct_of_begin_nav"][0]) for k, w in BRIDGE.items() if w["begin_nav"][0] > 1e6 and w["other_pct_of_begin_nav"][0] is not None]
    mx = max(cand, key=lambda x: abs(x[1]))
    ctl("nav_bridge_unexplained_pct_max", abs(mx[1]), 0.05, f"max |other / begin_nav| over {len(cand)} fund-quarters with begin_nav > 1m: {mx[0]} {mx[1]:.6f}")


def main():
    global G
    G = Data()
    for fn in (do_fund_performance, do_gross, do_nav_bridge, do_jcurve, do_peers, do_deals, do_portfolio_risk, do_company_kpis, do_restatement,
               do_firm_aum, do_lp, do_exposure, do_loans, do_credit_portfolio, do_credit_other, do_dq):
        fn()
    S.dump(os.path.join(HERE, "expected.yaml"))
    n = sum(len(c) for t in S.tables.values() for c in t["rows"].values())
    print(f"wrote {n} expectations over {len(S.tables)} tables")


if __name__ == "__main__":
    main()

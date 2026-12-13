"""Generate the golden raw dataset (tests/golden/raw) in the exact feed formats of data/raw.

A tiny, hand-designed, fictional private markets book ("Larkspur Ridge Partners") built so every gold metric
has a hand-checkable case. All design numbers are round; derived amounts (interest, carry) are rounded to
cents / whole dollars and written to the raw files, so tests/golden/reference.py recomputes every expected
value from the raw files alone (it never imports this module).

Book
* GB01  Larkspur Buyout Fund I        USD  PE/BUYOUT        size 100m (master snapshot 1 says 90m -> SCD2)
        deals D1 realised 3.0x, D2 unrealised (follow-on, dividend, restated mark), D3 written off,
        D4 partially realised (revenue-valued, home run). European waterfall with 8% pref, full catch-up,
        20% carry: carry paid at the D1 exit and accrued carry on unrealised gains. NAV 2022-12-31 has an
        ESTIMATE -> FINAL -> RESTATED sequence. LP-B has a 50% management fee discount.
* GC01  Larkspur Direct Lending Fund I USD  PC/DIRECT_LENDING size 200m
        L1 amortising first lien whose SOFR floor binds in 2021-22, L2 unitranche with a PIK toggle,
        covenant breach + waiver and a downgrade, L3 fixed second lien with call protection 102/101,
        L4 defaults 2022-06-30 and recovers 60%, L5 revolver (same obligor as L1), L6 prepaid with premium.
* GE01  Larkspur Europe Growth Fund I  EUR  PE/GROWTH         size 50m EUR, one revenue-valued deal D5.
* GL01  Larkspur Legacy Growth Fund    USD  PE/GROWTH         size 20m, only 8.2m ever called; fully realised by
        2023-06-30 (final distribution, NAV 0 from then on), term ended 2023-09-30, LIQUIDATED in the 2023-12-31
        master snapshot (SCD2 load date != economic date): its 11.8m uncalled commitment is released from the
        2023-06-30 quarter (unfunded 0, no dry powder / AUM). No deals (fund-level book only).
LPs: LPA (all four funds), LPB (GB01 and GL01, fee discount 50% on GB01), LPC (GC01 and GE01).

Deliberate DQ defects (must not leak into metrics): exact duplicate fund cash flow rows (same file and
re-delivered in a later file), a null-amount call, a negative-amount call, an orphan fund id, a US-format
date, a duplicate LP notice, a restated valuation version, a x1000 revenue units error, a sign-flipped loan
principal, a duplicate index level, non-daily (sparse) index levels.
"""

from __future__ import annotations

import csv
import json
import os
import shutil
from datetime import date, timedelta

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "raw")

QE = [date(2021, 3, 31), date(2021, 6, 30), date(2021, 9, 30), date(2021, 12, 31),
      date(2022, 3, 31), date(2022, 6, 30), date(2022, 9, 30), date(2022, 12, 31),
      date(2023, 3, 31), date(2023, 6, 30), date(2023, 9, 30), date(2023, 12, 31)]


def ql(d: date) -> str:
    return f"{d.year}Q{(d.month - 1) // 3 + 1}"


def iso(d):
    return d.isoformat() if d else ""


def month_ends(start: date, end: date):
    out, y, m = [], start.year, start.month
    while (y, m) <= (end.year, end.month):
        nm = date(y + (m == 12), m % 12 + 1, 1)
        out.append(nm - timedelta(days=1))
        y, m = nm.year, nm.month
    return out


def write_csv(rel, header, rows):
    path = os.path.join(OUT, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        for r in rows:
            w.writerow(["" if v is None else v for v in r])


def write_jsonl(rel, rows):
    path = os.path.join(OUT, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def fmt(x):
    """Plain decimal text for amounts (no exponent)."""
    if x is None:
        return ""
    if isinstance(x, bool):
        return str(x)
    if isinstance(x, int):
        return f"{x}.0"
    r = round(x, 6)
    s = repr(float(r))
    return s


def by_quarter(rows, date_idx):
    out = {}
    for r in rows:
        d = r[date_idx]
        d = d if isinstance(d, date) else date.fromisoformat(d) if "-" in d else None
        out.setdefault(ql(d), []).append(r)
    return out


# ----------------------------------------------------------------------------------- market data
IDX = {  # quarter-end levels from 2020-12-31 to 2023-12-31 (sparse: only these days are observed)
    "US_LARGE_CAP_TR": [100, 100, 105, 110, 120, 110, 100, 95, 100, 105, 110, 115, 125],
    "GLOBAL_EQUITY_TR": [100, 100, 104, 106, 112, 108, 98, 96, 100, 104, 108, 110, 116],
    "LEV_LOAN_TR": [100, 101, 102, 103, 104, 103, 101, 102, 104, 106, 108, 110, 112],
    "EUROPE_EQUITY_TR": [100, 102, 104, 103, 110, 100, 92, 90, 95, 100, 104, 106, 112],
}
IDX_CCY = {"US_LARGE_CAP_TR": "USD", "GLOBAL_EQUITY_TR": "USD", "LEV_LOAN_TR": "USD", "EUROPE_EQUITY_TR": "EUR"}
IDX_DATES = [date(2020, 12, 31)] + QE

SOFR = {  # USD_TERM_SOFR_3M month-end observations
    date(2020, 12, 31): 0.0022,
}
_sofr = [0.0020, 0.0019, 0.0018, 0.0017, 0.0016, 0.0015, 0.0012, 0.0011, 0.0010, 0.0015, 0.0020, 0.0025,
         0.0030, 0.0040, 0.0060, 0.0090, 0.0120, 0.0160, 0.0230, 0.0280, 0.0340, 0.0400, 0.0440, 0.0460,
         0.0465, 0.0480, 0.0490, 0.0500, 0.0510, 0.0520, 0.0530, 0.0535, 0.0540, 0.0535, 0.0533, 0.0530]
for _d, _r in zip(month_ends(date(2021, 1, 1), date(2023, 12, 31)), _sofr):
    SOFR[_d] = _r

FX = {}  # EUR->USD (spot, average) by month end
_fx_default = (1.20, 1.20)
_fx_special = {
    (2022, 3): (1.11, 1.10), (2022, 6): (1.05, 1.06), (2022, 9): (0.98, 1.00), (2022, 12): (1.07, 1.04),
    (2023, 3): (1.09, 1.07), (2023, 6): (1.09, 1.08), (2023, 9): (1.06, 1.09), (2023, 12): (1.10, 1.09),
}
for _d in month_ends(date(2020, 12, 1), date(2023, 12, 31)):
    if _d.year == 2020 or _d.year == 2021:
        FX[_d] = (1.20, 1.19)
    else:
        FX[_d] = _fx_special.get((_d.year, _d.month), (round(1.0 + 0.01 * (_d.month % 7), 4), round(1.0 + 0.01 * (_d.month % 5), 4)))


def market_data():
    rows = []
    for code, levels in IDX.items():
        for d, lv in zip(IDX_DATES, levels):
            rows.append([iso(d), code, f"{lv:.1f}", IDX_CCY[code]])
    rows.sort(key=lambda r: (r[0], r[1]))
    for y in (2020, 2021, 2022, 2023):
        yr = [r for r in rows if r[0].startswith(str(y))]
        if y == 2022:  # DQ: a duplicate observation (same key, same value)
            yr.append(["2022-06-30", "US_LARGE_CAP_TR", "100.0", "USD"])
        write_csv(f"market_data/index_levels/index_levels_{y}.csv", ["price_date", "index_code", "index_level", "currency"], yr)
    write_csv("market_data/index_metadata/index_metadata.csv", ["index_code", "index_name", "currency", "asset_class", "return_type", "provider"], [
        ["GLOBAL_EQUITY_TR", "Golden Global Equity Total Return", "USD", "Public Equity", "TOTAL_RETURN", "SYNTHETIC"],
        ["US_LARGE_CAP_TR", "Golden US Large Cap Total Return", "USD", "Public Equity", "TOTAL_RETURN", "SYNTHETIC"],
        ["EUROPE_EQUITY_TR", "Golden Europe Equity Total Return", "EUR", "Public Equity", "TOTAL_RETURN", "SYNTHETIC"],
        ["LEV_LOAN_TR", "Golden Leveraged Loan Total Return", "USD", "Credit", "TOTAL_RETURN", "SYNTHETIC"],
    ])
    rr = [[iso(d), "USD_TERM_SOFR_3M", "USD", "3M", fmt(r)] for d, r in sorted(SOFR.items())]
    rr += [[iso(d), "EUR_3M_INTERBANK", "EUR", "3M", "0.02"] for d in month_ends(date(2021, 1, 1), date(2023, 12, 31))]
    write_csv("market_data/reference_rates/reference_rates.csv", ["rate_date", "rate_code", "currency", "tenor", "rate"], rr)
    write_csv("market_data/fx_rates/fx_rates.csv", ["rate_date", "from_currency", "to_currency", "spot_rate", "average_rate"],
              [[iso(d), "EUR", "USD", fmt(s), fmt(a)] for d, (s, a) in sorted(FX.items())])


# ----------------------------------------------------------------------------------- reference
def reference():
    write_csv("reference/sectors/sectors.csv", ["sector", "sector_code", "sector_group"], [
        ["Technology", "TEC", "Cyclical"], ["Healthcare", "HCR", "Defensive"], ["Industrials", "IND", "Cyclical"],
        ["Consumer", "CON", "Cyclical"], ["Media & Telecom", "MTL", "Defensive"]])
    write_csv("reference/countries/countries.csv", ["country_code", "country_name", "region"], [
        ["US", "United States", "North America"], ["CA", "Canada", "North America"], ["DE", "Germany", "Europe"],
        ["GB", "United Kingdom", "Europe"]])


# ----------------------------------------------------------------------------------- waterfall (design only)
class Waterfall:
    """European whole-of-fund waterfall: ROC -> 8% compounding pref (ACT/365) -> 100% GP catch-up -> 80/20."""

    def __init__(self, pref=0.08, carry=0.20):
        self.pref, self.carry = pref, carry
        self.contrib, self.lp_dist, self.gp = [], [], 0.0

    def hurdle(self, d):
        f = lambda t: (1 + self.pref) ** ((d - t).days / 365.0)
        return sum(a * f(t) for t, a in self.contrib) - sum(a * f(t) for t, a in self.lp_dist)

    def split(self, d, amount):
        lp = min(amount, max(self.hurdle(d), 0.0))
        rest = amount - lp
        lpd = sum(a for _, a in self.lp_dist) + lp
        c = sum(a for _, a in self.contrib)
        target = self.carry / (1 - self.carry) * max(lpd - c, 0.0)
        cu = min(rest, max(target - self.gp, 0.0))
        rest -= cu
        gp = cu + rest * self.carry
        lp += rest * (1 - self.carry)
        return lp, gp

    def distribute(self, d, amount):
        lp, gp = self.split(d, amount)
        gp = round(gp)
        lp = amount - gp
        self.lp_dist.append((d, lp))
        self.gp += gp
        return lp, gp

    def accrued(self, d, gav):
        """Hypothetical liquidation of gav at d: carry the GP would receive."""
        return round(self.split(d, gav)[1]) if gav > 0 else 0


# ----------------------------------------------------------------------------------- private equity
FUND_HDR = ["fund_id", "fund_name", "general_partner", "strategy", "sub_strategy", "vintage_year", "fund_currency", "target_size",
            "fund_size", "first_close_date", "final_close_date", "investment_period_end_date", "term_end_date", "management_fee_rate",
            "post_ip_management_fee_rate", "fee_basis_investment_period", "carried_interest_rate", "preferred_return_rate",
            "catch_up_rate", "waterfall_type", "recycling_allowed", "primary_region", "primary_benchmark", "domicile",
            "legal_structure", "fund_status", "updated_at"]
GP = "Larkspur Ridge Partners"


def fund_row(fid, name, strat, sub, vint, ccy, target, size, fc, final, ip, term, fee, post, carry, pref, region, bench, dom, legal, status, upd):
    return [fid, name, GP, strat, sub, vint, ccy, fmt(target), fmt(size), fc, final, ip, term, fee, post, "COMMITMENT", carry, pref, "1.0",
            "EUROPEAN", "True", region, bench, dom, legal, status, upd]


# companies / deals ----------------------------------------------------------------
COMPANIES = [
    dict(company_id="GC-ALD", company_name="Alder Robotics", sector="Industrials", sector_code="IND", country_code="US", region="North America", currency="USD", founded_year=2005, business_description="Alder Robotics builds warehouse automation robots (fictional).", website="https://www.alder.example"),
    dict(company_id="GC-BIR", company_name="Birch Analytics", sector="Technology", sector_code="TEC", country_code="US", region="North America", currency="USD", founded_year=2010, business_description="Birch Analytics is a vertical analytics software company (fictional).", website="https://www.birch.example"),
    dict(company_id="GC-CED", company_name="Cedar Foods", sector="Consumer", sector_code="CON", country_code="CA", region="North America", currency="USD", founded_year=1998, business_description="Cedar Foods makes packaged snacks (fictional).", website="https://www.cedar.example"),
    dict(company_id="GC-DOG", company_name="Dogwood Health", sector="Healthcare", sector_code="HCR", country_code="US", region="North America", currency="USD", founded_year=2016, business_description="Dogwood Health runs virtual clinics (fictional).", website="https://www.dogwood.example"),
    dict(company_id="GC-MIS", company_name="Mistral Data", sector="Technology", sector_code="TEC", country_code="DE", region="Europe", currency="EUR", founded_year=2018, business_description="Mistral Data provides data infrastructure software (fictional).", website="https://www.mistral.example"),
]

# deal design: entry terms + quarterly (revenue, ebitda, net_debt, multiple, ownership) path in millions
M = 1_000_000
DEALS = {
    "GB01-D1": dict(fund="GB01", company="GC-ALD", date=date(2021, 3, 31), basis="EBITDA", own=0.8, ev=100, eq=50, nd=50, rev=80, ebitda=10, mult=10.0,
                    deal_type="CONTROL", sec="COMMON_EQUITY", lead="A. Fenwick", ccy="USD",
                    path={QE[0]: (80, 10, 50, 10.0), QE[1]: (82, 10.5, 49, 10.0), QE[2]: (84, 11, 48, 10.5), QE[3]: (86, 12, 46, 10.5),
                          QE[4]: (88, 12.5, 44, 11.0), QE[5]: (90, 13, 42, 11.5), QE[6]: (92, 14, 40, 12.0), QE[7]: (95, 15, 38, 12.5)},
                    emp=(400, 10)),
    "GB01-D2": dict(fund="GB01", company="GC-BIR", date=date(2021, 6, 30), basis="EBITDA", own=0.5, ev=100, eq=40, nd=60, rev=50, ebitda=10, mult=10.0,
                    deal_type="CONTROL", sec="COMMON_EQUITY", lead="B. Okafor", ccy="USD",
                    path={QE[1]: (50, 10, 60, 10.0), QE[2]: (51, 10.3, 59, 10.0), QE[3]: (52, 10.6, 58, 10.2), QE[4]: (53, 11.0, 57, 10.0),
                          QE[5]: (54, 11.5, 40, 10.0), QE[6]: (55, 12.0, 40, 9.5), QE[7]: (56, 12.5, 39, 9.8), QE[8]: (57, 13.0, 38, 10.0),
                          QE[9]: (58, 13.6, 37, 10.5), QE[10]: (59, 14.2, 36, 10.8), QE[11]: (60, 15.0, 35, 11.0)},
                    emp=(500, 10)),
    "GB01-D3": dict(fund="GB01", company="GC-CED", date=date(2021, 9, 30), basis="EBITDA", own=1.0, ev=35, eq=10, nd=25, rev=40, ebitda=5, mult=7.0,
                    deal_type="CONTROL", sec="COMMON_EQUITY", lead="A. Fenwick", ccy="USD",
                    path={QE[2]: (40, 5, 25, 7.0), QE[3]: (38, 4.5, 26, 7.0), QE[4]: (36, 4, 27, 6.75), QE[5]: (34, None, 28, 6.5),
                          QE[6]: (33, 3, 29, 6.5), QE[7]: (32, 2.5, 30, 6.0), QE[8]: (30, 2, 31, 6.0)},
                    marks={QE[2]: 10, QE[3]: 8, QE[4]: 6, QE[5]: 4, QE[6]: 3, QE[7]: 2, QE[8]: 1},
                    emp=(300, -10)),
    "GB01-D4": dict(fund="GB01", company="GC-DOG", date=date(2021, 12, 31), basis="REVENUE", own=0.2, ev=25, eq=25, nd=0, rev=10, ebitda=-1, mult=2.5,
                    deal_type="MINORITY", sec="PREFERRED_EQUITY", lead="C. Lindqvist", ccy="USD",
                    path={QE[3]: (10, -1, 0, 2.5), QE[4]: (11, -0.8, 0, 2.5), QE[5]: (12, -0.5, 0, 2.5), QE[6]: (13, -0.2, 0, 2.75),
                          QE[7]: (14, 0.5, 0, 3.0), QE[8]: (16, 1.0, 0, 3.5), QE[9]: (18, 1.5, 0, 4.0), QE[10]: (19, 2.0, 0, 4.0),
                          QE[11]: (20, 2.5, -5, 4.0)},
                    own_path={QE[9]: 0.1, QE[10]: 0.1, QE[11]: 0.1},
                    emp=(80, 5)),
    "GE01-D5": dict(fund="GE01", company="GC-MIS", date=date(2022, 3, 31), basis="REVENUE", own=0.25, ev=80, eq=80, nd=0, rev=10, ebitda=-2, mult=8.0,
                    deal_type="MINORITY", sec="PREFERRED_EQUITY", lead="D. Moreau", ccy="EUR",
                    path={QE[4]: (10, -2, 0, 8.0), QE[5]: (11, -1.5, 2, 7.0), QE[6]: (12, -1, 4, 6.0), QE[7]: (13, -0.5, 4, 6.5),
                          QE[8]: (14, 0, 4, 7.0), QE[9]: (15, 0.5, 4, 7.0), QE[10]: (16, 1.0, 8, 6.5), QE[11]: (17, 1.5, 8, 7.0)},
                    emp=(50, 5)),
}
# deal transactions (millions): (date, type, amount)
DEAL_TX = {
    "GB01-D1": [(date(2021, 3, 31), "INITIAL_INVESTMENT", 40), (date(2023, 3, 31), "FULL_REALIZATION", 120)],
    "GB01-D2": [(date(2021, 6, 30), "INITIAL_INVESTMENT", 20), (date(2022, 6, 30), "FOLLOW_ON_INVESTMENT", 10), (date(2022, 9, 30), "DIVIDEND", 4)],
    "GB01-D3": [(date(2021, 9, 30), "INITIAL_INVESTMENT", 10), (date(2023, 6, 30), "WRITE_OFF", 0.5)],
    "GB01-D4": [(date(2021, 12, 31), "INITIAL_INVESTMENT", 5), (date(2023, 6, 30), "PARTIAL_REALIZATION", 10)],
    "GE01-D5": [(date(2022, 3, 31), "INITIAL_INVESTMENT", 20), (date(2023, 9, 30), "DIVIDEND", 3)],
}
EXIT = {"GB01-D1": date(2023, 3, 31), "GB01-D3": date(2023, 6, 30)}


def deal_fv(did, q):
    d = DEALS[did]
    if "marks" in d:
        return d["marks"].get(q)
    if q not in d["path"]:
        return None
    rev, e, nd, x = d["path"][q]
    own = d.get("own_path", {}).get(q, d["own"])
    ev = (e if d["basis"] == "EBITDA" else rev) * x
    return round(own * (ev - nd), 6)


def deal_marks(did):
    """valuation dates with a mark: every path quarter, except the exit quarter of a fully exited deal"""
    d = DEALS[did]
    qs = sorted(d["marks"]) if "marks" in d else sorted(d["path"])
    return [q for q in qs if not (did in EXIT and q >= EXIT[did])]


def portfolio_monitoring():
    write_jsonl("portfolio_monitoring/companies/companies.json", COMPANIES)
    inv_hdr = ["investment_id", "fund_id", "company_id", "investment_date", "security_type", "deal_type", "initial_ownership_pct", "entry_enterprise_value",
               "entry_equity_value", "entry_net_debt", "entry_revenue_ltm", "entry_ebitda_ltm", "entry_multiple", "valuation_basis", "deal_lead", "currency"]
    write_csv("portfolio_monitoring/investments/investments.csv", inv_hdr, [
        [k, d["fund"], d["company"], iso(d["date"]), d["sec"], d["deal_type"], d["own"], fmt(d["ev"] * M), fmt(d["eq"] * M), fmt(d["nd"] * M),
         fmt(d["rev"] * M), fmt(d["ebitda"] * M), d["mult"], d["basis"], d["lead"], d["ccy"]] for k, d in DEALS.items()])
    # transactions
    tx = []
    for did, lst in DEAL_TX.items():
        for i, (dt, typ, amt) in enumerate(lst, 1):
            note = {"INITIAL_INVESTMENT": "Initial investment", "FOLLOW_ON_INVESTMENT": "Follow-on to fund add-on acquisition",
                    "DIVIDEND": "Dividend recapitalisation", "FULL_REALIZATION": "Sale to strategic acquirer (fictional)",
                    "PARTIAL_REALIZATION": "Secondary sale of half the stake", "WRITE_OFF": "Written off: lenders took control, salvage proceeds"}[typ]
            tx.append([f"{did}-T{i:03d}", did, DEALS[did]["fund"], iso(dt), typ, fmt(amt * M), DEALS[did]["ccy"], note])
    for q, rows in by_quarter(tx, 3).items():
        write_csv(f"portfolio_monitoring/investment_transactions/investment_transactions_{q}.csv",
                  ["transaction_id", "investment_id", "fund_id", "transaction_date", "transaction_type", "amount", "currency", "note"], rows)
    # valuations
    val = []
    for did, d in DEALS.items():
        cost_open = 0.0
        for q in deal_marks(did):
            rev, e, nd, x = d["path"][q]
            own = d.get("own_path", {}).get(q, d["own"])
            ev = (e if d["basis"] == "EBITDA" else rev) * x if "marks" not in d else d["marks"][q] / own + nd
            cost = sum(a for t, typ, a in DEAL_TX[did] if t <= q and typ.endswith("INVESTMENT"))
            if did == "GB01-D4" and q >= date(2023, 6, 30):
                cost = 2.5
            fv = deal_fv(did, q)
            method = "RECENT_TRANSACTION" if q == d["date"] else ("DCF" if did == "GB01-D3" else "MARKET_COMPARABLES")
            metric = "EV/EBITDA" if d["basis"] == "EBITDA" else "EV/REVENUE"
            rep = q + timedelta(days=40)
            if did == "GB01-D2" and q == date(2022, 12, 31):  # DQ: restated mark, version 2 supersedes version 1
                val.append([did, iso(q), fmt(40.0 * M), fmt(cost * M), own, fmt(ev * M), fmt(nd * M), fmt(80.0 * M), x, metric, method, d["ccy"], 1, f"{iso(q + timedelta(days=20))} 00:00:00"])
                rep = q + timedelta(days=51)
                val.append([did, iso(q), fmt(fv * M), fmt(cost * M), own, fmt(ev * M), fmt(nd * M), fmt((ev - nd) * M), x, metric, method, d["ccy"], 2, f"{iso(rep)} 00:00:00"])
                continue
            ver = 1
            if did == "GB01-D3" and q == date(2023, 3, 31):  # DQ: latest mark of the written-off deal restated down (v1 1.5m -> v2 1.0m)
                val.append([did, iso(q), fmt(1.5 * M), fmt(cost * M), own, fmt((1.5 / own + nd) * M), fmt(nd * M), fmt(1.5 * M), x, metric, method, d["ccy"], 1, f"{iso(q + timedelta(days=20))} 00:00:00"])
                ver = 2
            val.append([did, iso(q), fmt(fv * M), fmt(cost * M), own, fmt(ev * M), fmt(nd * M), fmt((ev - nd) * M), x, metric, method, d["ccy"], ver, f"{iso(rep)} 00:00:00"])
    for q, rows in by_quarter(val, 1).items():
        write_csv(f"portfolio_monitoring/valuations/valuations_{q}.csv",
                  ["investment_id", "valuation_date", "fair_value", "cost_basis", "ownership_pct", "enterprise_value", "net_debt", "equity_value",
                   "valuation_multiple", "valuation_metric", "valuation_method", "currency", "version", "reported_at"], rows)
    # company financials (LTM)
    fin = []
    for did, d in DEALS.items():
        emp0, demp = d["emp"]
        for i, q in enumerate(sorted(d["path"])):
            rev, e, nd, x = d["path"][q]
            revenue = rev * M
            if did == "GB01-D2" and q == date(2022, 9, 30):  # DQ: revenue delivered in units instead of thousands... x1000
                revenue = rev * M * 1000
            capex = round(rev * 0.04, 6) * M
            fin.append([d["company"], iso(q), iso(q + timedelta(days=30)), fmt(revenue), fmt(e * M) if e is not None else "", fmt(nd * M),
                        fmt(5 * M), fmt(capex), emp0 + demp * i, d["ccy"], "LTM"])
    for q, rows in by_quarter(fin, 1).items():
        write_csv(f"portfolio_monitoring/company_financials/company_financials_{q}.csv",
                  ["company_id", "period_end_date", "reported_date", "revenue_ltm", "ebitda_ltm", "net_debt", "cash_balance", "capex_ltm", "employees",
                   "currency", "reporting_basis"], rows)
    docs = []
    for did, d in DEALS.items():
        for y in sorted({q.year for q in d["path"]}):
            docs.append(dict(document_id=f"DOC-{did}-{y}", company_id=d["company"], investment_id=did, document_type="BOARD_UPDATE",
                             period_end_date=f"{y}-12-31", author="Portfolio Operations", title=f"{d['company']} - FY{y} board update",
                             body=f"Fictional board update for {d['company']} in {y}. Trading in line with plan; no covenant concerns."))
    for y in (2021, 2022, 2023):
        write_jsonl(f"portfolio_monitoring/board_commentary/board_commentary_{y}.json", [x for x in docs if x["period_end_date"].startswith(str(y))])


# ----------------------------------------------------------------------------------- private credit
LOANS = {
    "GC01-L1": dict(borrower="GB-B1", ftype="FIRST_LIEN_TERM_LOAN", sen="FIRST_LIEN", commit=40 * M, orig=date(2021, 3, 31), mat=date(2026, 3, 31), rt="FLOATING",
                    spread=500, floor=100, fixed=None, pik=0.0, oid=98.0, fee=0.01, amort=0.04, call="", covlite=False, mnl=6.0, mic=2.0,
                    es=4.0, et=4.5, eltv=0.5, eev=9.0, rating0=2),
    "GC01-L2": dict(borrower="GB-B2", ftype="UNITRANCHE", sen="UNITRANCHE", commit=30 * M, orig=date(2021, 6, 30), mat=date(2027, 6, 30), rt="FLOATING",
                    spread=600, floor=75, fixed=None, pik=0.0, oid=99.0, fee=0.01, amort=0.0, call="101", covlite=False, mnl=6.5, mic=1.75,
                    es=5.0, et=5.0, eltv=0.55, eev=10.0, rating0=3),
    "GC01-L3": dict(borrower="GB-B3", ftype="SECOND_LIEN_TERM_LOAN", sen="SECOND_LIEN", commit=20 * M, orig=date(2021, 3, 31), mat=date(2028, 3, 31), rt="FIXED",
                    spread=None, floor=None, fixed=0.09, pik=0.0, oid=98.0, fee=0.0, amort=0.0, call="102/101", covlite=True, mnl=None, mic=None,
                    es=3.0, et=5.5, eltv=0.6, eev=9.5, rating0=2),
    "GC01-L4": dict(borrower="GB-B4", ftype="FIRST_LIEN_TERM_LOAN", sen="FIRST_LIEN", commit=25 * M, orig=date(2021, 3, 31), mat=date(2026, 3, 31), rt="FLOATING",
                    spread=550, floor=100, fixed=None, pik=0.0, oid=99.0, fee=0.01, amort=0.0, call="", covlite=False, mnl=6.0, mic=2.0,
                    es=4.5, et=5.0, eltv=0.55, eev=9.0, rating0=3),
    "GC01-L5": dict(borrower="GB-B1", ftype="REVOLVER", sen="REVOLVER", commit=10 * M, orig=date(2021, 3, 31), mat=date(2025, 3, 31), rt="FLOATING",
                    spread=450, floor=0, fixed=None, pik=0.0, oid=100.0, fee=0.005, amort=0.0, call="", covlite=False, mnl=6.0, mic=2.0,
                    es=4.0, et=4.5, eltv=0.5, eev=9.0, rating0=2),
    "GC01-L6": dict(borrower="GB-B5", ftype="FIRST_LIEN_TERM_LOAN", sen="FIRST_LIEN", commit=15 * M, orig=date(2021, 3, 31), mat=date(2026, 3, 31), rt="FLOATING",
                    spread=525, floor=50, fixed=None, pik=0.0, oid=99.5, fee=0.005, amort=0.0, call="102/101", covlite=False, mnl=5.5, mic=2.25,
                    es=3.5, et=4.0, eltv=0.45, eev=10.0, rating0=2),
}
PIK_TOGGLE = date(2022, 7, 1)  # L2: cash spread 600 -> 350, PIK 300 bps from Q3 2022
PRICES = {
    "GC01-L1": [98.0, 99.0, 99.5, 100.0, 100.0, 99.0, 98.0, 98.5, 99.0, 99.5, 100.0, 100.5],
    "GC01-L2": [None, 99.0, 99.5, 100.0, 100.0, 99.0, 94.0, 95.0, 96.0, 96.5, 97.0, 97.5],
    "GC01-L3": [98.0, 99.0, 100.0, 100.5, 100.5, 99.0, 99.5, 101.5, 101.5, 102.0, 102.0, 102.5],
    "GC01-L4": [99.0, 99.5, 99.0, 97.0, 90.0, 60.0, 58.0, 60.0],
    "GC01-L5": [100.0] * 12,
    "GC01-L6": [99.5, 100.0, 100.5, 100.5, 100.5, 100.5],
}
RATINGS = {
    "GC01-L1": [2] * 12,
    "GC01-L2": [None, 3, 3, 3, 3, 3, 4, 4, 4, 4, 4, 4],
    "GC01-L3": [2] * 9 + [1, 1, 1],
    "GC01-L4": [3, 3, 3, 3, 4, 5, 5, 5],
    "GC01-L5": [2] * 12,
    "GC01-L6": [2] * 6,
}
BORROWERS = [
    dict(borrower_id="GB-B1", borrower_name="Granite Peak Logistics", sector="Industrials", sector_code="IND", country_code="US", sponsor_name="Northwind Partners", sponsor_backed=True, ebitda_at_close=30000000.0, currency="USD", company_id=None),
    dict(borrower_id="GB-B2", borrower_name="Harbor Lane Software", sector="Technology", sector_code="TEC", country_code="US", sponsor_name="Eastgate Capital", sponsor_backed=True, ebitda_at_close=20000000.0, currency="USD", company_id=None),
    dict(borrower_id="GB-B3", borrower_name="Juniper Health Partners", sector="Healthcare", sector_code="HCR", country_code="US", sponsor_name=None, sponsor_backed=False, ebitda_at_close=25000000.0, currency="USD", company_id=None),
    dict(borrower_id="GB-B4", borrower_name="Kestrel Retail Group", sector="Consumer", sector_code="CON", country_code="GB", sponsor_name="Northwind Partners", sponsor_backed=True, ebitda_at_close=8000000.0, currency="USD", company_id=None),
    dict(borrower_id="GB-B5", borrower_name="Lumen Fiber Networks", sector="Media & Telecom", sector_code="MTL", country_code="US", sponsor_name="Eastgate Capital", sponsor_backed=True, ebitda_at_close=12000000.0, currency="USD", company_id=None),
]
# borrower financials (millions): rev, ebitda, total_debt, senior_debt, cash, interest, capex, ev   per quarter-end index
def bfin(bid, i):
    if bid == "GB-B1":
        y = QE[i].year
        e = {2021: 30, 2022: 32, 2023: 34}[y]
        return ({2021: 200, 2022: 210, 2023: 220}[y], e, 140, 130, 10, {2021: 9, 2022: 10, 2023: 12}[y], 6, {2021: 300, 2022: 280, 2023: 310}[y])
    if bid == "GB-B2":
        e = 20 if i <= 5 else 16
        return (100, e, 110, 110, 5, 8 if i <= 5 else (10 if i <= 7 else 12), 2, 180 if i <= 5 else 150)
    if bid == "GB-B3":
        return (150, 25, 140, 80, 15, 11, 5, 250)
    if bid == "GB-B4":
        e = 8 if i <= 3 else (6 if i == 4 else (5 if i == 5 else 4))
        return (90, e, 40, 38, 2, 3 if i <= 3 else 3.2, 2, 72 if i <= 3 else 50)
    if bid == "GB-B5":
        return (60, 12, 45, 45, 3, 3, 4, 130)


COV = {  # loan -> list of (quarter index, net leverage actual, icr actual, waiver)
    "GC01-L1": [(i, nl, 3.0, False) for i, nl in zip(range(1, 12), [4.5, 4.4, 4.3, 4.2, 4.1, 4.0, 4.0, 3.9, 3.8, 3.8, 3.7])],
    "GC01-L2": [(i, nl, ic, i == 6) for i, nl, ic in zip(range(2, 12), [5.2, 5.3, 5.5, 5.9, 6.8, 6.6, 6.4, 6.2, 6.0, 5.8],
                                                          [2.5, 2.5, 2.4, 2.2, 1.6, 1.8, 1.9, 2.0, 2.1, 2.2])],
    "GC01-L4": [(i, nl, ic, False) for i, nl, ic in zip(range(1, 6), [4.8, 4.9, 5.0, 6.3, 7.6], [2.6, 2.5, 2.4, 1.9, 1.5625])],
    "GC01-L6": [(i, 3.8, 4.0, False) for i in range(1, 6)],
}


def base_rate(d):
    me = date(d.year + (d.month == 12), d.month % 12 + 1, 1) - timedelta(days=1)
    return SOFR[me]


def loan_servicing():
    write_jsonl("loan_servicing/borrowers/borrowers.json", BORROWERS)
    fac_hdr = ["loan_id", "fund_id", "borrower_id", "facility_type", "seniority", "currency", "commitment_amount", "origination_date", "maturity_date", "rate_type",
               "reference_rate", "spread_bps", "floor_bps", "fixed_coupon", "pik_rate", "oid_price", "upfront_fee_pct", "amortization_pct_annual", "call_protection",
               "covenant_lite", "max_net_leverage_covenant", "min_interest_coverage_covenant", "entry_senior_leverage", "entry_total_leverage", "entry_ltv",
               "entry_ev_multiple", "internal_rating_at_close", "last_modified"]
    fac = []
    for lid, l in LOANS.items():
        def row(spread, pik, mod):
            return [lid, "GC01", l["borrower"], l["ftype"], l["sen"], "USD", fmt(l["commit"]), iso(l["orig"]), iso(l["mat"]), l["rt"],
                    "USD_TERM_SOFR_3M" if l["rt"] == "FLOATING" else "", fmt(spread) if spread is not None else "", fmt(l["floor"]) if l["floor"] is not None else "",
                    l["fixed"] if l["fixed"] is not None else "", pik, l["oid"], l["fee"], l["amort"], l["call"], str(l["covlite"]),
                    l["mnl"] if l["mnl"] is not None else "", l["mic"] if l["mic"] is not None else "", l["es"], l["et"], l["eltv"], l["eev"], l["rating0"], mod]
        fac.append(row(l["spread"], l["pik"], f"{iso(l['orig'])} 00:00:00"))
        if lid == "GC01-L2":  # PIK toggle: latest terms (SCD1 on last_modified)
            fac.append(row(350, 0.03, "2022-07-01 00:00:00"))
    write_csv("loan_servicing/loan_facilities/loan_facilities.csv", fac_hdr, fac)

    tx, pos = [], []
    n_tx = {}

    def add_tx(lid, d, typ, amt):
        n_tx[lid] = n_tx.get(lid, 0) + 1
        tx.append([f"{lid}-T{n_tx[lid]:04d}", lid, "GC01", iso(d), typ, fmt(round(amt, 2)), "USD"])

    for lid, l in LOANS.items():
        oi = QE.index(l["orig"])
        par = 0.0 if lid == "GC01-L5" else l["commit"]
        if lid != "GC01-L5":
            add_tx(lid, l["orig"], "FUNDING", par)
        add_tx(lid, l["orig"], "UPFRONT_FEE_AND_OID", l["commit"] * ((100 - l["oid"]) / 100 + l["fee"]))
        status = "PERFORMING"
        last_cost = None
        for i in range(oi, 12):
            q = QE[i]
            if i > oi:
                # quarterly coupon on the opening balance, paid on the quarter end
                if lid == "GC01-L4" and i >= 5:
                    pass  # non-accrual from 2022Q2: no interest
                elif l["rt"] == "FIXED":
                    add_tx(lid, q, "INTEREST", par * l["fixed"] / 4)
                else:
                    spread = l["spread"]
                    if lid == "GC01-L2" and q >= PIK_TOGGLE:
                        spread = 350
                    cpn = max(base_rate(q), l["floor"] / 10000) + spread / 10000
                    if par > 0:
                        add_tx(lid, q, "INTEREST", par * cpn / 4)
                    if lid == "GC01-L2" and q >= PIK_TOGGLE:
                        pik = round(par * 0.03 / 4, 2)
                        add_tx(lid, q, "PIK_CAPITALIZATION", pik)
                        par = round(par + pik, 2)
                if lid == "GC01-L5":
                    if i == 1:
                        add_tx(lid, q, "REVOLVER_DRAW", 4 * M)
                        par = 4 * M
                    add_tx(lid, q, "COMMITMENT_FEE", (l["commit"] - par) * 0.005 / 4)
                if lid == "GC01-L1":
                    add_tx(lid, q, "SCHEDULED_AMORTIZATION", 400_000)
                    par -= 400_000
                if lid == "GC01-L2" and q == date(2022, 9, 30):
                    add_tx(lid, date(2022, 7, 1), "AMENDMENT_FEE", 150_000)
                if lid == "GC01-L2" and q == date(2022, 12, 31):
                    add_tx(lid, date(2022, 11, 10), "AMENDMENT_FEE", 75_000)
                if lid == "GC01-L6" and q == date(2022, 9, 30):
                    add_tx(lid, q, "PREPAYMENT", par)
                    add_tx(lid, q, "PREPAYMENT_PREMIUM", par * 0.01)
                    par = 0.0
                    pos.append([lid, "GC01", iso(q), "0.0", "0.0", "0.0", "0.0", "0.0", "0.0", "", "REPAID", "False", "0", "USD"])
                    break
                if lid == "GC01-L4" and q == date(2023, 3, 31):
                    add_tx(lid, q, "RECOVERY", 15 * M)
                    add_tx(lid, q, "WRITE_OFF", 10 * M)
                    par = 0.0
                    pos.append([lid, "GC01", iso(q), "0.0", "0.0", "0.0", "0.0", "0.0", "0.0", "", "RESOLVED_LOSS", "False", "0", "USD"])
                    break
            price = PRICES[lid][i]
            rating = RATINGS[lid][i]
            tenor_q = (l["mat"].year - l["orig"].year) * 4 + (l["mat"].month - l["orig"].month) // 3
            k = i - oi
            if lid == "GC01-L4" and i >= 5:
                cost = last_cost
            else:
                cost = round(par * (l["oid"] + (100 - l["oid"]) * k / tenor_q) / 100, 2)
            last_cost = cost
            accrued = 150_000.0 if (lid == "GC01-L3" and i > oi) else 0.0
            status = "PERFORMING"
            if lid == "GC01-L2" and i >= 6:
                status = "WATCHLIST"
            if lid == "GC01-L4":
                status = "WATCHLIST" if i == 4 else ("NON_ACCRUAL" if i >= 5 else "PERFORMING")
            na = status == "NON_ACCRUAL"
            dpd = {5: 90, 6: 182, 7: 273}.get(i, 0) if lid == "GC01-L4" else 0
            unfunded = l["commit"] - par if lid == "GC01-L5" else 0.0
            fv = round(par * price / 100, 2)
            reported = -par if (lid == "GC01-L1" and q == date(2022, 3, 31)) else par  # DQ: sign error
            pos.append([lid, "GC01", iso(q), fmt(reported), fmt(unfunded), fmt(cost), fmt(accrued), price, fmt(fv), f"{rating}.0", status, str(na), str(dpd), "USD"])
    for q, rows in by_quarter(tx, 3).items():
        write_csv(f"loan_servicing/loan_transactions/loan_transactions_{q}.csv", ["transaction_id", "loan_id", "fund_id", "transaction_date", "transaction_type", "amount", "currency"], rows)
    for q, rows in by_quarter(pos, 2).items():
        write_csv(f"loan_servicing/loan_positions/loan_positions_{q}.csv",
                  ["loan_id", "fund_id", "as_of_date", "principal_outstanding", "unfunded_commitment", "amortized_cost", "accrued_interest", "fair_value_price",
                   "fair_value", "internal_risk_rating", "loan_status", "non_accrual_flag", "days_past_due", "currency"], rows)
    # borrower financials: from the first origination quarter of the borrower while any loan of it is open
    open_until = {"GB-B1": 11, "GB-B2": 11, "GB-B3": 11, "GB-B4": 7, "GB-B5": 5}
    start = {"GB-B1": 0, "GB-B2": 1, "GB-B3": 0, "GB-B4": 0, "GB-B5": 0}
    bf = []
    for b in BORROWERS:
        bid = b["borrower_id"]
        for i in range(start[bid], open_until[bid] + 1):
            rev, e, td, sd, cash, ie, capex, ev = bfin(bid, i)
            bf.append([bid, iso(QE[i]), iso(QE[i] + timedelta(days=45)), fmt(rev * M), fmt(e * M), fmt(td * M), fmt(sd * M), fmt(cash * M), fmt(ie * M),
                       fmt(capex * M), fmt(ev * M), "USD"])
    for q, rows in by_quarter(bf, 1).items():
        write_csv(f"loan_servicing/borrower_financials/borrower_financials_{q}.csv",
                  ["borrower_id", "period_end_date", "reported_date", "revenue_ltm", "ebitda_ltm", "total_debt", "senior_debt", "cash_balance",
                   "interest_expense_ltm", "capex_ltm", "enterprise_value_estimate", "currency"], bf if False else rows)
    ct = []
    for lid, tests in COV.items():
        l = LOANS[lid]
        for i, nl, ic, waiver in tests:
            q = QE[i]
            for typ, thr, act, dirn in (("MAX_NET_LEVERAGE", l["mnl"], nl, "MAX"), ("MIN_INTEREST_COVERAGE", l["mic"], ic, "MIN")):
                breach = act > thr if dirn == "MAX" else act < thr
                ct.append([f"{lid}-{ql(q)}-{typ[:7]}", lid, iso(q), typ, thr, act, dirn, "BREACH" if breach else "PASS", str(waiver and breach), iso(q + timedelta(days=45))])
    for q, rows in by_quarter(ct, 2).items():
        write_csv(f"loan_servicing/covenant_tests/covenant_tests_{q}.csv",
                  ["test_id", "loan_id", "test_date", "covenant_type", "threshold", "actual_value", "direction", "test_result", "waiver_granted", "reported_date"], rows)
    write_csv("loan_servicing/facility_amendments/facility_amendments.csv",
              ["amendment_id", "loan_id", "effective_date", "amendment_type", "old_spread_bps", "new_spread_bps", "old_maturity_date", "new_maturity_date",
               "pik_toggle", "incremental_commitment", "amendment_fee", "description"], [
                  ["AMD-GC01-L2-01", "GC01-L2", "2022-07-01", "PIK_TOGGLE", "600.0", "350.0", "", "", "True", "0.0", "150000.0", "Borrower elected to pay 250 bps of the margin in kind (+50 bps PIK premium)"],
                  ["AMD-GC01-L2-02", "GC01-L2", "2022-11-10", "COVENANT_WAIVER", "", "", "", "", "False", "0.0", "75000.0", "One-off waiver of the Q3 2022 covenant breaches"],
              ])
    return tx, pos


# ----------------------------------------------------------------------------------- fund administration
LPS = [
    dict(investor_id="LPA", investor_name="Arbor State Pension Plan", investor_type="PUBLIC_PENSION", domicile_country="US", region="North America", tax_id="11-0000001",
         contact_email="ir@lpa.example", relationship_manager="Investor Relations - Americas", aum_band=">50bn", kyc_status="APPROVED", updated_at="2021-01-01 00:00:00"),
    dict(investor_id="LPB", investor_name="Bellwether Foundation", investor_type="FOUNDATION", domicile_country="US", region="North America", tax_id="11-0000002",
         contact_email="ir@lpb.example", relationship_manager="Investor Relations - Americas", aum_band="1-10bn", kyc_status="APPROVED", updated_at="2021-01-01 00:00:00"),
    dict(investor_id="LPC", investor_name="Cobalt Mutual Insurance", investor_type="INSURANCE", domicile_country="GB", region="Europe", tax_id="11-0000003",
         contact_email="ir@lpc.example", relationship_manager="Investor Relations - EMEA", aum_band="10-50bn", kyc_status="APPROVED", updated_at="2021-01-01 00:00:00"),
]
COMMIT = {  # (investor, fund): (amount, date, close, fee_discount)
    ("LPA", "GB01"): (60 * M, date(2021, 3, 31), 1, 0.0),
    ("LPB", "GB01"): (40 * M, date(2021, 3, 31), 1, 0.5),
    ("LPA", "GC01"): (120 * M, date(2021, 3, 31), 1, 0.0),
    ("LPC", "GC01"): (80 * M, date(2021, 3, 31), 1, 0.0),
    ("LPA", "GE01"): (30 * M, date(2022, 3, 31), 1, 0.0),
    ("LPC", "GE01"): (20 * M, date(2022, 3, 31), 1, 0.0),
    ("LPA", "GL01"): (12 * M, date(2021, 3, 31), 1, 0.0),
    ("LPB", "GL01"): (8 * M, date(2021, 3, 31), 1, 0.0),
}
FUND_SIZE = {"GB01": 100 * M, "GC01": 200 * M, "GE01": 50 * M, "GL01": 20 * M}
FUND_CCY = {"GB01": "USD", "GC01": "USD", "GE01": "EUR", "GL01": "USD"}


def fund_admin(loan_tx, loan_pos):
    # ---- fund master: three snapshots (SCD2). GB01's first snapshot carries the first-close size 90m.
    s0 = [fund_row("GB01", "Larkspur Buyout Fund I", "PRIVATE_EQUITY", "BUYOUT", 2021, "USD", 120 * M, 90 * M, "2021-03-31", "2021-12-31", "2026-03-31", "2031-03-31",
                   0.02, 0.015, 0.2, 0.08, "North America", "US_LARGE_CAP_TR", "Delaware", "LP", "FUNDRAISING", "2021-03-15 00:00:00"),
          fund_row("GC01", "Larkspur Direct Lending Fund I", "PRIVATE_CREDIT", "DIRECT_LENDING", 2021, "USD", 200 * M, 200 * M, "2021-03-31", "2021-03-31",
                   "2024-03-31", "2028-03-31", 0.0125, 0.01, 0.1, 0.06, "North America", "LEV_LOAN_TR", "Delaware", "LP", "INVESTING", "2021-03-15 00:00:00"),
          fund_row("GL01", "Larkspur Legacy Growth Fund", "PRIVATE_EQUITY", "GROWTH", 2021, "USD", 20 * M, 20 * M, "2021-03-31", "2021-03-31",
                   "2022-03-31", "2023-09-30", 0.01, 0.01, 0.2, 0.08, "North America", "US_LARGE_CAP_TR", "Delaware", "LP", "INVESTING", "2021-03-15 00:00:00")]
    s1 = [fund_row("GB01", "Larkspur Buyout Fund I", "PRIVATE_EQUITY", "BUYOUT", 2021, "USD", 120 * M, 100 * M, "2021-03-31", "2021-12-31", "2026-03-31", "2031-03-31",
                   0.02, 0.015, 0.2, 0.08, "North America", "US_LARGE_CAP_TR", "Delaware", "LP", "INVESTING", "2021-12-31 18:00:00"),
          fund_row("GE01", "Larkspur Europe Growth Fund I", "PRIVATE_EQUITY", "GROWTH", 2022, "EUR", 50 * M, 50 * M, "2022-03-31", "2022-03-31", "2027-03-31",
                   "2032-03-31", 0.02, 0.015, 0.2, 0.08, "Europe", "EUROPE_EQUITY_TR", "Luxembourg", "SCSp", "INVESTING", "2022-03-15 00:00:00")]
    s2 = [fund_row("GB01", "Larkspur Buyout Fund I", "PRIVATE_EQUITY", "BUYOUT", 2021, "USD", 120 * M, 100 * M, "2021-03-31", "2021-12-31", "2026-03-31", "2031-03-31",
                   0.02, 0.015, 0.2, 0.08, "North America", "US_LARGE_CAP_TR", "Delaware", "LP", "HARVESTING", "2023-12-31 18:00:00"),
          # GL01 wound up: the LIQUIDATED version starts at this snapshot's load (2023-12-31), two quarters after the economic wind-up
          fund_row("GL01", "Larkspur Legacy Growth Fund", "PRIVATE_EQUITY", "GROWTH", 2021, "USD", 20 * M, 20 * M, "2021-03-31", "2021-03-31",
                   "2022-03-31", "2023-09-30", 0.01, 0.01, 0.2, 0.08, "North America", "US_LARGE_CAP_TR", "Delaware", "LP", "LIQUIDATED", "2023-12-31 18:00:00")]
    write_csv("fund_admin/funds/funds_snapshot_initial.csv", FUND_HDR, s0)
    write_csv("fund_admin/funds/funds_snapshot_2021-12-31.csv", FUND_HDR, s1)
    write_csv("fund_admin/funds/funds_snapshot_2023-12-31.csv", FUND_HDR, s2)
    write_jsonl("fund_admin/investors/investors_initial.json", LPS)
    upd = dict(LPS[2], relationship_manager="Investor Relations - Strategic Accounts", updated_at="2023-06-30 09:00:00")
    write_jsonl("fund_admin/investors/investors_update_2023-06-30.json", [upd])
    write_csv("fund_admin/commitments/commitments.csv",
              ["commitment_id", "investor_id", "fund_id", "commitment_date", "commitment_amount", "currency", "close_number", "fee_discount_pct", "is_gp_commitment"],
              [[f"CMT-{f}-{i}", i, f, iso(d), fmt(a), FUND_CCY[f], c, disc, "False"] for (i, f), (a, d, c, disc) in COMMIT.items()])

    ftx = []  # [tid, fund, date, notice, direction, type, subtype, amount, ccy, recallable, desc, lp_split]
    navs = {}  # fund -> {q: dict}
    carry_paid = []

    def ft(fund, d, direction, typ, sub, amount, recallable=False, desc="", split=None):
        tid = f"{fund}-TX{len([x for x in ftx if x[1] == fund]) + 1:03d}"
        ftx.append([tid, fund, d, d - timedelta(days=10), direction, typ, sub, amount, FUND_CCY[fund], recallable, desc, split])
        return tid

    # ---------------- GB01 (buyout)
    wf = Waterfall()
    gb_fee = {"LPA": 1.2 * M, "LPB": 0.4 * M}  # 2% of commitment, LPB 50% discount
    calls = {date(2021, 3, 31): [("CAPITAL_CALL", "INVESTMENT", 40 * M)], date(2021, 6, 30): [("CAPITAL_CALL", "INVESTMENT", 20 * M), ("FUND_EXPENSES", "FUND_EXPENSES", 0.2 * M)],
             date(2021, 9, 30): [("CAPITAL_CALL", "INVESTMENT", 10 * M)], date(2021, 12, 31): [("CAPITAL_CALL", "INVESTMENT", 5 * M)],
             date(2022, 6, 30): [("CAPITAL_CALL", "INVESTMENT", 10 * M)]}
    fee_dates = [date(2021, 3, 31), date(2022, 3, 31), date(2023, 3, 31)]
    gross_dist = {date(2022, 9, 30): (4 * M, "RETURN_OF_CAPITAL", True), date(2023, 3, 31): (120 * M, "REALIZED_GAIN", False), date(2023, 6, 30): (10.5 * M, "REALIZED_GAIN", False)}
    cash = {q: (0.0 if q == QE[0] else 200_000.0) for q in QE}
    gb_nav = {}
    for q in QE:
        for d in sorted(set(list(calls) + fee_dates + list(gross_dist))):
            if not (date(q.year, q.month - 2, 1) <= d <= q):
                continue
            for typ, sub, amt in calls.get(d, []):
                ft("GB01", d, "CALL", typ, sub, amt, desc="Capital call" if typ == "CAPITAL_CALL" else "Fund operating expenses")
                wf.contrib.append((d, amt))
            if d in fee_dates:
                ft("GB01", d, "CALL", "MANAGEMENT_FEE", "MANAGEMENT_FEE", 1.6 * M, desc=f"{d.year} management fee", split=gb_fee)
                wf.contrib.append((d, 1.6 * M))
            if d in gross_dist:
                g, sub, rec = gross_dist[d]
                if rec:
                    wf.lp_dist.append((d, g))
                    lp, gp = g, 0
                else:
                    lp, gp = wf.distribute(d, g)
                ft("GB01", d, "DISTRIBUTION", "DISTRIBUTION", sub, lp, recallable=rec, desc="Distribution")
                if gp:
                    carry_paid.append(["GB01", iso(d), fmt(gp), "USD"])
        iav = sum(deal_fv(did, q) or 0 for did in DEALS if DEALS[did]["fund"] == "GB01" and q in deal_marks(did)) * M
        gb_nav[q] = dict(iav=iav)
    # NAV reports with accrued carry by hypothetical liquidation; the last NAV makes TVPI an exact 1/16th (peer tie)
    paid_cum = 0.0
    paid_by = {}
    for r in carry_paid:
        paid_by[date.fromisoformat(r[1])] = float(r[2])
    contrib_all, lpdist_all = list(wf.contrib), list(wf.lp_dist)
    for q in QE:
        paid_cum = sum(v for d, v in paid_by.items() if d <= q)
        w2 = Waterfall()
        w2.contrib = [(d, a) for d, a in contrib_all if d <= q]
        w2.lp_dist = [(d, a) for d, a in lpdist_all if d <= q]
        w2.gp = paid_cum
        gav = gb_nav[q]["iav"] + cash[q]
        if q == QE[-1]:
            paid_in = sum(a for d, a in w2.contrib)
            dist = sum(a for d, a in w2.lp_dist)
            acc = w2.accrued(q, gav)
            tvpi = (dist + gav - acc) / paid_in
            target = round(tvpi * 16) / 16
            if target < tvpi:
                target += 1 / 16
            nav = target * paid_in - dist
            for _ in range(5):
                gav = nav + acc
                acc = w2.accrued(q, gav)
            cash[q] = nav + acc - gb_nav[q]["iav"]
            gav = nav + acc
        else:
            acc = w2.accrued(q, gav)
        gb_nav[q].update(cash=cash[q], gav=gav, acc=acc, paid=paid_cum, nav=gav - acc)
    navs["GB01"] = gb_nav

    # ---------------- GE01 (EUR growth)
    wf_e = Waterfall()
    ge_nav = {}
    for q in QE[4:]:
        if q == date(2022, 3, 31):
            ft("GE01", q, "CALL", "CAPITAL_CALL", "INVESTMENT", 20 * M, desc="Capital call")
            ft("GE01", q, "CALL", "MANAGEMENT_FEE", "MANAGEMENT_FEE", 1 * M, desc="2022 management fee")
            wf_e.contrib += [(q, 20 * M), (q, 1 * M)]
        if q == date(2023, 3, 31):
            ft("GE01", q, "CALL", "MANAGEMENT_FEE", "MANAGEMENT_FEE", 1 * M, desc="2023 management fee")
            wf_e.contrib.append((q, 1 * M))
        if q == date(2023, 9, 30):
            lp, gp = wf_e.distribute(q, 3 * M)
            assert gp == 0
            ft("GE01", q, "DISTRIBUTION", "DISTRIBUTION", "DIVIDEND_INCOME", lp, desc="Distribution of dividend")
        gav = deal_fv("GE01-D5", q) * M
        acc = wf_e.accrued(q, gav)
        ge_nav[q] = dict(iav=gav, cash=0.0, gav=gav, acc=acc, paid=0.0, nav=gav - acc)
    navs["GE01"] = ge_nav

    # ---------------- GC01 (credit): calls fund loans net of OID/fees received at funding; distributions pass through cash received
    cls = {"FUNDING": "F", "REVOLVER_DRAW": "F", "INTEREST": "I", "UPFRONT_FEE_AND_OID": "I", "COMMITMENT_FEE": "I", "AMENDMENT_FEE": "I",
           "PREPAYMENT_PREMIUM": "I", "SCHEDULED_AMORTIZATION": "P", "PREPAYMENT": "P", "RECOVERY": "P"}
    gc_nav = {}
    for q in QE:
        qs = date(q.year, q.month - 2, 1)
        fund_d = sorted({date.fromisoformat(t[3]) for t in loan_tx if qs <= date.fromisoformat(t[3]) <= q})
        for d in fund_d:
            rows = [t for t in loan_tx if date.fromisoformat(t[3]) == d]
            funding = sum(float(t[5]) for t in rows if cls.get(t[4]) == "F")
            fees_at_funding = sum(float(t[5]) for t in rows if t[4] == "UPFRONT_FEE_AND_OID")
            if funding:
                ft("GC01", d, "CALL", "CAPITAL_CALL", "INVESTMENT", round(funding - fees_at_funding, 2), desc="Capital call for loan fundings (net of OID)")
            income = sum(float(t[5]) for t in rows if cls.get(t[4]) == "I") - (fees_at_funding if funding else 0.0)
            principal = sum(float(t[5]) for t in rows if cls.get(t[4]) == "P")
            if d in (date(2021, 3, 31), date(2022, 3, 31), date(2023, 3, 31)):
                ft("GC01", d, "CALL", "MANAGEMENT_FEE", "MANAGEMENT_FEE", 2.5 * M, desc=f"{d.year} management fee")
            if round(income, 2) > 0:
                ft("GC01", d, "DISTRIBUTION", "DISTRIBUTION", "INCOME", round(income, 2), desc="Distribution of loan income")
            if round(principal, 2) > 0:
                ft("GC01", d, "DISTRIBUTION", "DISTRIBUTION", "RETURN_OF_CAPITAL", round(principal, 2), recallable=False, desc="Distribution of loan principal")
        fv = sum(float(p[8]) + float(p[6]) for p in loan_pos if p[2] == iso(q))
        gc_nav[q] = dict(iav=fv, cash=0.0, gav=fv, acc=0.0, paid=0.0, nav=fv)
    navs["GC01"] = gc_nav

    # ---------------- GL01 (liquidated): 8.2m called of 20m, realised below the hurdle (no carry), NAV 0 from 2023-06-30
    ft("GL01", date(2021, 3, 31), "CALL", "CAPITAL_CALL", "INVESTMENT", 8 * M, desc="Capital call")
    ft("GL01", date(2021, 3, 31), "CALL", "MANAGEMENT_FEE", "MANAGEMENT_FEE", 0.2 * M, desc="2021 management fee")
    ft("GL01", date(2022, 12, 15), "DISTRIBUTION", "DISTRIBUTION", "REALIZED_GAIN", 9 * M, desc="Distribution on sale of the portfolio")
    ft("GL01", date(2023, 6, 30), "DISTRIBUTION", "DISTRIBUTION", "REALIZED_GAIN", 0.5 * M, desc="Final distribution (escrow release)")
    gl_path = [8.0, 8.5, 9.0, 9.5, 9.5, 9.5, 9.6, 0.5, 0.5, 0.0, 0.0, 0.0]
    navs["GL01"] = {q: dict(iav=v * M, cash=0.0, gav=v * M, acc=0.0, paid=0.0, nav=v * M) for q, v in zip(QE, gl_path)}

    # ---- write fund cash flows with DQ defects
    hdr = ["transaction_id", "fund_id", "transaction_date", "notice_date", "direction", "transaction_type", "transaction_subtype", "amount", "currency", "recallable", "description"]
    out = []
    for t in ftx:
        out.append([t[0], t[1], iso(t[2]), iso(t[3]), t[4], t[5], t[6], fmt(round(t[7], 2)), t[8], str(t[9]), t[10]])
    files = {}
    for r in out:
        files.setdefault(ql(date.fromisoformat(r[2])), []).append(r)
    # DQ: US-format date on the 2022 GB01 management fee call
    for r in files["2022Q1"]:
        if r[1] == "GB01" and r[5] == "MANAGEMENT_FEE":
            r[2] = "03/31/2022"
    # DQ: exact duplicate in the same file, and re-delivery of a 2021Q2 row in the 2021Q3 file
    files["2021Q2"].append(list(next(r for r in files["2021Q2"] if r[1] == "GB01" and r[5] == "CAPITAL_CALL")))
    files["2021Q3"].append(list(next(r for r in files["2021Q2"] if r[1] == "GB01" and r[5] == "FUND_EXPENSES")))
    # DQ: null amount, negative amount, orphan fund
    files["2022Q4"].append(["GB01-TX900", "GB01", "2022-12-15", "2022-12-05", "CALL", "CAPITAL_CALL", "INVESTMENT", "", "USD", "False", "Capital call (amount missing)"])
    files["2022Q4"].append(["GB01-TX901", "GB01", "2022-12-16", "2022-12-06", "CALL", "CAPITAL_CALL", "INVESTMENT", "-500000.0", "USD", "False", "Capital call (negative amount)"])
    files["2022Q4"].append(["GZ99-TX001", "GZ99", "2022-12-20", "2022-12-10", "CALL", "CAPITAL_CALL", "INVESTMENT", "7000000.0", "USD", "False", "Capital call (unknown fund)"])
    for q, rows in files.items():
        write_csv(f"fund_admin/fund_cash_flows/fund_cash_flows_{q}.csv", hdr, rows)

    # ---- LP notices
    lps_of = {f: [(i, a) for (i, ff), (a, *_r) in COMMIT.items() if ff == f] for f in FUND_SIZE}
    itx = []
    for t in ftx:
        fund, amt = t[1], t[7]
        split = t[11]
        parts = []
        for i, a in lps_of[fund]:
            parts.append((i, round(split[i], 2) if split else round(amt * a / FUND_SIZE[fund], 2)))
        for i, a in parts:
            itx.append([f"{t[0]}-{i}", t[0], i, fund, iso(t[2]), t[4], t[5], t[6], fmt(a), t[8]])
    ifiles = {}
    for r in itx:
        ifiles.setdefault(ql(date.fromisoformat(r[4])), []).append(r)
    ifiles["2023Q1"].append(list(ifiles["2023Q1"][0]))  # DQ: duplicate LP notice line
    for q, rows in ifiles.items():
        write_csv(f"fund_admin/investor_cash_flows/investor_cash_flows_{q}.csv",
                  ["investor_transaction_id", "fund_transaction_id", "investor_id", "fund_id", "transaction_date", "direction", "transaction_type",
                   "transaction_subtype", "amount", "currency"], rows)

    # ---- NAV reports
    nav_rows = []
    for fund, qs in navs.items():
        for q, n in qs.items():
            rep = q + timedelta(days=45)
            row = lambda gav, acc, cashv, nav, status, at: [fund, iso(q), FUND_CCY[fund], fmt(round(gav, 2)), fmt(round(acc, 2)), fmt(round(n["paid"], 2)),
                                                            fmt(round(cashv, 2)), fmt(round(nav, 2)), status, f"{iso(at)} 00:00:00"]
            if fund == "GB01" and q == date(2022, 12, 31):
                nav_rows.append(row(n["gav"] - 2 * M, n["acc"], n["cash"], n["nav"] - 2 * M, "ESTIMATE", date(2023, 1, 15)))
                nav_rows.append(row(n["gav"], n["acc"], n["cash"], n["nav"], "FINAL", date(2023, 2, 14)))
                nav_rows.append(row(n["gav"] + 1 * M, n["acc"], n["cash"] + 1 * M, n["nav"] + 1 * M, "RESTATED", date(2023, 5, 10)))
                continue
            if fund == "GE01" and q == QE[-1]:
                nav_rows.append(row(n["gav"], n["acc"], n["cash"], n["nav"], "ESTIMATE", date(2024, 1, 20)))
                continue
            nav_rows.append(row(n["gav"], n["acc"], n["cash"], n["nav"], "FINAL", rep))
    for q, rows in by_quarter(nav_rows, 1).items():
        write_csv(f"fund_admin/fund_nav_reports/fund_nav_reports_{q}.csv",
                  ["fund_id", "period_end_date", "currency", "gross_asset_value", "accrued_carried_interest", "cumulative_carried_interest_paid",
                   "cash_and_equivalents", "net_asset_value", "report_status", "reported_at"], rows)
    write_csv("fund_admin/carried_interest/carried_interest_payments.csv", ["fund_id", "payment_date", "carried_interest_paid", "currency"], carry_paid)

    # ---- capital account statements: LP NAV = share * (fund NAV + cumulative fund fees) - LP cumulative fees (fee discount credit)
    cas = []
    for (inv, fund), (ca, cd, _c, _disc) in COMMIT.items():
        share = ca / FUND_SIZE[fund]
        prev_end, cum = 0.0, 0.0
        for q in sorted(navs[fund]):
            qs = date(q.year, q.month - 2, 1)
            mine = [r for r in itx if r[2] == inv and r[3] == fund and qs <= date.fromisoformat(r[4]) <= q]
            ci = sum(float(r[8]) for r in mine if r[6] == "CAPITAL_CALL")
            cf = sum(float(r[8]) for r in mine if r[6] == "MANAGEMENT_FEE")
            ce = sum(float(r[8]) for r in mine if r[6] == "FUND_EXPENSES")
            di = sum(float(r[8]) for r in mine if r[5] == "DISTRIBUTION")
            cum += ci + cf + ce
            fees_fund = sum(t[7] for t in ftx if t[1] == fund and t[5] == "MANAGEMENT_FEE" and t[2] <= q)
            fees_me = sum(float(r[8]) for r in itx if r[2] == inv and r[3] == fund and r[6] == "MANAGEMENT_FEE" and date.fromisoformat(r[4]) <= q)
            nav = navs[fund][q]["nav"]
            if fund == "GB01" and q == date(2022, 12, 31):
                nav += 1 * M  # LP statements follow the restated NAV
            end = round(share * (nav + fees_fund) - fees_me, 2)
            gain = round(end - prev_end - ci - cf - ce + di, 2)
            cas.append(dict(statement_id=f"CAS-{fund}-{inv}-{ql(q)}", investor_id=inv, fund_id=fund, period_start_date=iso(date(q.year, q.month - 2, 1)),
                            period_end_date=iso(q), currency=FUND_CCY[fund],
                            balances=dict(beginning_balance=prev_end, contributions_investments=round(ci, 2), contributions_management_fees=round(cf, 2),
                                          contributions_expenses=round(ce, 2), distributions=round(di, 2), net_investment_income_and_gains=gain, ending_balance=end),
                            commitment=dict(commitment_amount=ca, cumulative_contributions=round(cum, 2), unfunded_commitment=round(max(ca - cum, 0.0), 2)),
                            issued_date=iso(q + timedelta(days=50))))
            prev_end = end
    for q in QE:
        write_jsonl(f"fund_admin/capital_account_statements/capital_account_statements_{ql(q)}.json", [c for c in cas if c["period_end_date"] == iso(q)])

    # ---- fund finance (feeds declared by the client; module not enabled)
    write_csv("fund_admin/fund_financing_facilities/fund_financing_facilities.csv",
              ["financing_id", "fund_id", "facility_type", "lender_name", "currency", "commitment_amount", "spread_bps", "reference_rate", "origination_date",
               "maturity_date", "advance_rate", "max_ltv"],
              [["FF-GB01-SL", "GB01", "SUBSCRIPTION_LINE", "Quarry Hill Bank (fictional)", "USD", "20000000.0", "175.0", "USD_TERM_SOFR_3M", "2021-03-31", "2024-03-31", "0.85", ""]])
    for q in QE[:4]:
        write_csv(f"fund_admin/fund_financing_balances/fund_financing_balances_{ql(q)}.csv",
                  ["financing_id", "as_of_date", "drawn_amount", "borrowing_base", "interest_paid", "ltv"], [["FF-GB01-SL", iso(q), "0.0", "20000000.0", "10000.0", ""]])
    return navs


def main():
    shutil.rmtree(OUT, ignore_errors=True)
    market_data()
    reference()
    portfolio_monitoring()
    loan_tx, loan_pos = loan_servicing()
    navs = fund_admin(loan_tx, loan_pos)
    write_csv("market_data/peer_benchmarks/peer_benchmarks.csv",
              ["as_of_date", "strategy", "sub_strategy", "vintage_year", "peer_fund_id", "net_irr", "tvpi", "dpi", "rvpi", "source"], peer_rows(navs))
    print("golden raw written to", OUT)


def peer_rows(navs):
    """Peer groups of 5 (odd, so nearest-rank and interpolated quartiles coincide). The 2023-12-31 BUYOUT group
    contains a peer whose TVPI equals the fund's TVPI exactly (1/16th multiple) to pin down tie handling."""
    gb = navs["GB01"][QE[-1]]
    # fund TVPI at 2023-12-31 is an exact multiple of 1/16 by construction; recompute from the flows written
    rows = []
    def add(asof, sub, strat, vint, vals):
        for k, (irr, tv, dp) in enumerate(vals):
            rows.append([asof, strat, sub, vint, f"PEER-{sub[:3]}-{vint}-{k:02d}", irr, tv, dp, round(tv - dp, 4), "GOLDEN_PEER_UNIVERSE"])
    add("2022-12-31", "BUYOUT", "PRIVATE_EQUITY", 2021, [(0.05, 1.10, 0.00), (0.12, 1.25, 0.02), (0.20, 1.40, 0.05), (0.30, 1.60, 0.10), (0.45, 1.90, 0.20)])
    add("2023-12-31", "BUYOUT", "PRIVATE_EQUITY", 2021, [(0.08, 1.40, 0.30), (0.15, 1.80, 0.90), (0.22, TVPI_TIE, 1.20), (0.40, 2.50, 1.60), (0.55, 2.90, 2.00)])
    add("2022-12-31", "DIRECT_LENDING", "PRIVATE_CREDIT", 2021, [(0.02, 1.01, 0.05), (0.04, 1.03, 0.08), (0.06, 1.05, 0.10), (0.08, 1.07, 0.12), (0.10, 1.09, 0.15)])
    add("2023-12-31", "BUYOUT", "PRIVATE_EQUITY", 2020, [(0.10, 1.5, 0.5)])  # different vintage: must not enter GB01's group
    return rows


TVPI_TIE = None

if __name__ == "__main__":
    # first pass to learn the exact GB01 TVPI (a 1/16th multiple), then write peers with that value
    shutil.rmtree(OUT, ignore_errors=True)
    market_data(); reference(); portfolio_monitoring()
    _tx, _pos = loan_servicing()
    _navs = fund_admin(_tx, _pos)
    import glob
    paid, dist = 0.0, 0.0
    seen = set()
    for f in sorted(glob.glob(os.path.join(OUT, "fund_admin/fund_cash_flows/*.csv"))):
        for r in csv.DictReader(open(f)):
            if r["fund_id"] != "GB01" or not r["amount"] or float(r["amount"]) <= 0 or r["transaction_id"] in seen:
                continue
            seen.add(r["transaction_id"])
            if r["direction"] == "CALL":
                paid += float(r["amount"])
            else:
                dist += float(r["amount"])
    TVPI_TIE = (dist + _navs["GB01"][QE[-1]]["nav"]) / paid
    assert abs(TVPI_TIE * 16 - round(TVPI_TIE * 16)) < 1e-12, TVPI_TIE
    main()
    print("GB01 TVPI 2023-12-31 =", TVPI_TIE)

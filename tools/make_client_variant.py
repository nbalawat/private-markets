"""Create the raw feeds of a second (fictional) client, "Aldermoor Partners", whose administrator,
loan agent and data vendor deliver the SAME economic facts in a completely different format.

It is the proof that the canonical model + declarative mappings make the product client-agnostic:
running Aldermoor's feeds through clients/aldermoor/mappings must produce canonical tables identical
to the reference client's (tests/test_canonical_equivalence.py).

Differences introduced (typical of real-world onboarding):
* fund master:    different column names, strategy codes (BO/GR/VC/SEC/DL/MZ/OC), asset class PE/PC,
                  sizes in millions, fees and carry in percent, Y/N flags, dd/MM/yyyy dates,
                  free-text waterfall/fee-basis labels
* capital activity: one signed NetAmount (calls negative) instead of direction + positive amount,
                  administrator category codes, dd/MM/yyyy dates
* NAV statements: amounts in thousands, status labels Prelim/Final/Restated
* loan tape:      letter ratings A-E, status codes, price in points, Y/N non-accrual flag
* loan cash flows: agent transaction codes
* everything else is delivered unchanged (identity mappings)

Usage: python tools/make_client_variant.py --src data/raw --out <dir>
"""

from __future__ import annotations

import argparse
import glob
import os
import shutil

import pandas as pd

STRAT = {"BUYOUT": "BO", "GROWTH": "GR", "VENTURE": "VC", "SECONDARIES": "SEC", "DIRECT_LENDING": "DL", "MEZZANINE": "MZ", "OPPORTUNISTIC_CREDIT": "OC"}
ASSET = {"PRIVATE_EQUITY": "PE", "PRIVATE_CREDIT": "PC"}
FEE_BASIS = {"COMMITMENT": "Committed capital", "INVESTED_CAPITAL": "Invested capital"}
WATERFALL = {"EUROPEAN": "Whole of fund", "AMERICAN": "Deal by deal"}
CF_CAT = {"CAPITAL_CALL": "CC", "MANAGEMENT_FEE": "MF", "FUND_EXPENSES": "EXP", "DISTRIBUTION": "DIST"}
CF_SUB = {"INVESTMENT": "INV", "MANAGEMENT_FEE": "FEE", "FUND_EXPENSES": "EXP", "RETURN_OF_CAPITAL": "ROC", "REALIZED_GAIN": "GAIN",
          "DIVIDEND_INCOME": "DIV", "INCOME": "INC",
          # LP-to-LP reallocations (subsequent-close equalisation, secondary transfer): excluded from fund-level performance
          "EQUALIZATION": "EQL", "EQUALIZATION_RETURN": "EQLR", "EQUALIZATION_INTEREST": "EQLI", "TRANSFER_IN": "XFRI", "TRANSFER_OUT": "XFRO"}
NAV_STATUS = {"ESTIMATE": "Prelim", "FINAL": "Final", "RESTATED": "Restated"}
RATING = {"1": "A", "2": "B", "3": "C", "4": "D", "5": "E"}
LOAN_STATUS = {"PERFORMING": "PERF", "WATCHLIST": "WATCH", "NON_ACCRUAL": "NACC", "REPAID": "REPD", "RESOLVED_RESTRUCTURED": "RSTR", "RESOLVED_LOSS": "LOSS"}
LOAN_TXN = {"FUNDING": "FUND", "PURCHASE": "PURCH", "REVOLVER_DRAW": "RCF_DRAW", "REVOLVER_REPAYMENT": "RCF_REPAY", "INTEREST": "INT", "PIK_CAPITALIZATION": "PIK",
            "COMMITMENT_FEE": "CMT_FEE", "AMENDMENT_FEE": "AMD_FEE", "UPFRONT_FEE_AND_OID": "OID", "SCHEDULED_AMORTIZATION": "AMORT", "PREPAYMENT": "PREPAY",
            "PREPAYMENT_PREMIUM": "PREPAY_PREM", "REPAYMENT_AT_MATURITY": "MATURITY", "RECOVERY": "RECOV", "WRITE_OFF": "WO"}
YN = {"true": "Y", "false": "N", "True": "Y", "False": "N"}


def _dmy(s: pd.Series) -> pd.Series:
    """Re-render dates as dd/MM/yyyy (ISO and the reference client's occasional US dates both parsed)."""
    iso = pd.to_datetime(s.str[:10], format="%Y-%m-%d", errors="coerce")
    us = pd.to_datetime(s, format="%m/%d/%Y", errors="coerce")
    d = iso.fillna(us)
    out = d.dt.strftime("%d/%m/%Y")
    return out.where(d.notna(), s)  # unparseable values are delivered as-is (still a defect)


def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.str.replace(",", "", regex=False), errors="coerce")


def _read_all(folder: str) -> list[tuple[str, pd.DataFrame]]:
    return [(f, pd.read_csv(f, dtype=str, keep_default_na=False, na_values=[""])) for f in sorted(glob.glob(os.path.join(folder, "*.csv")))]


def _write(df: pd.DataFrame, out_dir: str, name: str) -> None:
    os.makedirs(out_dir, exist_ok=True)
    df.to_csv(os.path.join(out_dir, name), index=False)


def funds(src, out):
    for f, d in _read_all(os.path.join(src, "fund_admin/funds")):
        o = pd.DataFrame({
            "FundCode": d.fund_id, "FundLegalName": d.fund_name, "Sponsor": d.general_partner, "AssetClass": d.strategy.map(ASSET),
            "StrategyCode": d.sub_strategy.map(STRAT), "Vintage": d.vintage_year, "Ccy": d.fund_currency,
            "TargetSizeMn": _num(d.target_size) / 1e6, "FundSizeMn": _num(d.fund_size) / 1e6,
            "FirstClose": _dmy(d.first_close_date), "FinalClose": _dmy(d.final_close_date), "IPEnd": _dmy(d.investment_period_end_date), "TermEnd": _dmy(d.term_end_date),
            "MgmtFeePct": _num(d.management_fee_rate) * 100, "PostIPFeePct": _num(d.post_ip_management_fee_rate) * 100,
            "FeeBasis": d.fee_basis_investment_period.map(FEE_BASIS), "CarryPct": _num(d.carried_interest_rate) * 100, "HurdlePct": _num(d.preferred_return_rate) * 100,
            "CatchUpPct": _num(d.catch_up_rate) * 100, "Waterfall": d.waterfall_type.map(WATERFALL), "Recycling": d.recycling_allowed.map(YN),
            "Region": d.primary_region, "Benchmark": d.primary_benchmark, "Domicile": d.domicile, "Vehicle": d.legal_structure, "Status": d.fund_status.str.title(),
            "LastUpdated": d.updated_at,
        })
        _write(o, os.path.join(out, "administrator/fund_master"), "FundMaster_" + os.path.basename(f).split("_", 1)[-1])


def capital_activity(src, out):
    for f, d in _read_all(os.path.join(src, "fund_admin/fund_cash_flows")):
        amt = _num(d.amount)
        o = pd.DataFrame({
            "TxnRef": d.transaction_id, "FundCode": d.fund_id, "ValueDate": _dmy(d.transaction_date), "NoticeDate": _dmy(d.notice_date),
            "Category": d.transaction_type.map(CF_CAT), "SubCategory": d.transaction_subtype.map(CF_SUB),
            "NetAmount": amt.where(d.direction != "CALL", -amt), "Ccy": d.currency, "Recallable": d.recallable.map(YN), "Narrative": d.description,
        })
        _write(o, os.path.join(out, "administrator/capital_activity"), "CapitalActivity_" + os.path.basename(f).split("_")[-1])


def nav(src, out):
    for f, d in _read_all(os.path.join(src, "fund_admin/fund_nav_reports")):
        o = pd.DataFrame({
            "FundCode": d.fund_id, "PeriodEnd": _dmy(d.period_end_date), "Ccy": d.currency,
            "GAV_000": _num(d.gross_asset_value) / 1e3, "AccruedCarry_000": _num(d.accrued_carried_interest) / 1e3,
            "CumCarryPaid_000": _num(d.cumulative_carried_interest_paid) / 1e3, "Cash_000": _num(d.cash_and_equivalents) / 1e3,
            "NAV_000": _num(d.net_asset_value) / 1e3, "Status": d.report_status.map(NAV_STATUS), "Published": d.reported_at,
        })
        _write(o, os.path.join(out, "administrator/nav_statements"), "NAV_" + os.path.basename(f).split("_")[-1])


def loan_tape(src, out):
    for f, d in _read_all(os.path.join(src, "loan_servicing/loan_positions")):
        o = pd.DataFrame({
            "FacilityRef": d.loan_id, "Fund": d.fund_id, "AsOf": _dmy(d.as_of_date), "OutstandingPar": d.principal_outstanding, "Undrawn": d.unfunded_commitment,
            "AmortisedCost": d.amortized_cost, "AccruedInt": d.accrued_interest, "PricePts": d.fair_value_price, "MarketValue": d.fair_value,
            "RiskGrade": d.internal_risk_rating.str.replace(r"\.0$", "", regex=True).map(RATING), "StatusCode": d.loan_status.map(LOAN_STATUS),
            "NonAccrual": d.non_accrual_flag.map(YN), "DPD": d.days_past_due, "Ccy": d.currency,
        })
        _write(o, os.path.join(out, "loan_agent/loan_tape"), "LoanTape_" + os.path.basename(f).split("_")[-1])


def loan_cash(src, out):
    for f, d in _read_all(os.path.join(src, "loan_servicing/loan_transactions")):
        o = pd.DataFrame({"CashflowId": d.transaction_id, "FacilityRef": d.loan_id, "Fund": d.fund_id, "ValueDate": _dmy(d.transaction_date),
                          "TxnCode": d.transaction_type.map(LOAN_TXN), "Amount": d.amount, "Ccy": d.currency})
        _write(o, os.path.join(out, "loan_agent/loan_cashflows"), "LoanCF_" + os.path.basename(f).split("_")[-1])


TRANSFORMED = {"fund_admin/funds", "fund_admin/fund_cash_flows", "fund_admin/fund_nav_reports", "loan_servicing/loan_positions", "loan_servicing/loan_transactions"}


def main(src: str, out: str) -> None:
    shutil.rmtree(out, ignore_errors=True)
    funds(src, out)
    capital_activity(src, out)
    nav(src, out)
    loan_tape(src, out)
    loan_cash(src, out)
    for folder in sorted(glob.glob(os.path.join(src, "*", "*"))):
        rel = os.path.relpath(folder, src)
        if rel.startswith("_manifest") or rel in TRANSFORMED:
            continue
        shutil.copytree(folder, os.path.join(out, "unchanged", rel))
    print("wrote", out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="data/raw")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    main(os.path.abspath(a.src), os.path.abspath(a.out))

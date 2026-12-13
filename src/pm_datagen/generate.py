"""Synthetic, internally consistent raw data for a private markets platform.

Simulates a fictional multi-strategy manager ("Halcyon Crest Capital") from 2012 to the as-of
date, organised the way a real GP is organised - as *franchises* of successor funds:

    PE      North American Buyout Fund I-V (size step-ups, fee step-downs), a parallel EUR vehicle
            to Fund IV, a pooled co-investment fund and a single-asset co-invest SPV, a GP-led
            continuation vehicle that bought Fund I's two trophy assets in 2023, Growth I-III,
            Venture I-II, European Buyout I-III, Secondaries I-II
    Credit  Direct Lending I-IV, European Direct Lending I-II, Capital Solutions (junior capital),
            Opportunistic Credit I-II
    Fund    subscription lines that bridge capital calls by 1-4 months (and lift early IRR), a NAV
    finance facility on Buyout Fund III used for a DPI distribution and add-ons

Deals follow the cycle: entry EV/EBITDA and leverage rise 2014-2021 (software ~14-16x in 2021) and
compress in 2022-2023; buy-and-build platforms buy add-ons at lower multiples; dividend recaps in
open credit windows; exits by trade sale, sponsor-to-sponsor, staged IPO sell-downs or continuation
vehicle; exits slow and holds lengthen in 2022-2024 (DPI drought); venture/growth write-offs.
Credit: unitranche dominance, sponsor-backed borrowers (some are companies the PE funds sold to
other sponsors), LIBOR -> Term SOFR transition with a credit spread adjustment, floors, OID, DDTLs
and revolvers, amendments (resets, waivers, PIK toggles, amend & extend, repricings, incrementals)
that cluster in 2023-2024, defaults clustered in 2020 and 2023-2024 with recoveries by seniority.
LPs: public / corporate pensions, endowments, foundations, sovereign wealth, insurers, family
offices, fund-of-funds and wealth platforms with re-ups, closes, fee discounts and one secondary
transfer of an LP interest.

Feeds written (raw zone):

    fund_admin/            funds, investors, commitments, fund & investor cash flows, NAV reports,
                           capital account statements, carried interest, fund financing
                           facilities + quarterly balances
    portfolio_monitoring/  companies, investments, deal transactions, company financials,
                           valuations, board commentary (free text)
    loan_servicing/        borrowers, facilities, positions, loan transactions, borrower
                           financials, covenant tests, facility amendments
    market_data/           index levels (daily), reference rates, FX, peer benchmarks
    reference/             sectors, countries

Deliberate data-quality defects are injected and documented in
``_manifest/data_quality_defects.json`` so the silver layer has work to do.

ALL NAMES, ENTITIES AND NUMBERS ARE FICTIONAL. Market series are synthetic: shaped like history
(direction and turning points), not actual index, rate or FX levels.
"""

from __future__ import annotations

import argparse
import json
import math
import os
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from pm_analytics.cashflows import xirr
from pm_analytics.credit import price_from_yield
from pm_analytics.waterfall import FundTerms, accrued_preferred_return, european_waterfall

AS_OF = pd.Timestamp("2026-09-30")
START = pd.Timestamp("2012-01-01")
GP_NAME = "Halcyon Crest Capital"
OPEN = ("PERFORMING", "WATCHLIST", "NON_ACCRUAL")

# --------------------------------------------------------------------------------------
# Static reference data
# --------------------------------------------------------------------------------------
SECTORS = {
    "Technology": dict(code="TEC", growth=0.13, margin=0.27, prem=1.17, rev_multiple=5.0, vol=0.10, beta=1.3, weight=0.27),
    "Healthcare": dict(code="HCR", growth=0.08, margin=0.18, prem=1.05, rev_multiple=3.0, vol=0.08, beta=0.8, weight=0.18),
    "Business Services": dict(code="BSV", growth=0.07, margin=0.17, prem=1.00, rev_multiple=2.0, vol=0.07, beta=0.9, weight=0.18),
    "Industrials": dict(code="IND", growth=0.045, margin=0.16, prem=0.82, rev_multiple=1.5, vol=0.08, beta=1.0, weight=0.14),
    "Consumer": dict(code="CON", growth=0.05, margin=0.14, prem=0.86, rev_multiple=1.6, vol=0.09, beta=1.1, weight=0.10),
    "Financial Services": dict(code="FIN", growth=0.08, margin=0.27, prem=0.97, rev_multiple=3.0, vol=0.08, beta=1.1, weight=0.09),
    "Energy Transition": dict(code="ENT", growth=0.12, margin=0.20, prem=0.95, rev_multiple=2.5, vol=0.11, beta=1.0, weight=0.025),
    "Media & Telecom": dict(code="MTL", growth=0.03, margin=0.30, prem=0.80, rev_multiple=2.2, vol=0.08, beta=0.9, weight=0.015),
}
CYCLICAL = ("Consumer", "Industrials", "Media & Telecom")
SUBSECTORS = {
    "Technology": [("vertical SaaS", "Software"), ("cybersecurity software", "Security"), ("data & analytics software", "Analytics"),
                   ("IT managed services", "Technologies"), ("payments software", "Pay Systems"), ("healthcare IT", "Health Systems")],
    "Healthcare": [("dental services organisation", "Dental Partners"), ("physician practice management", "Physician Partners"), ("veterinary clinics", "Veterinary Group"),
                   ("home health & hospice", "Home Health"), ("behavioural health", "Behavioral Health"), ("outsourced pharma services", "Pharma Services"),
                   ("medical device components", "Medical")],
    "Business Services": [("testing, inspection & certification", "Testing Services"), ("commercial facility services", "Facility Services"),
                          ("outsourced HR & payroll", "Payroll Solutions"), ("environmental services", "Environmental"), ("legal & compliance services", "Compliance Group"),
                          ("B2B distribution", "Distribution")],
    "Industrials": [("flow control equipment", "Flow Controls"), ("precision components", "Precision"), ("specialty packaging", "Packaging"),
                    ("HVAC & building products", "Building Products"), ("aerospace aftermarket", "Aero Components"), ("specialty chemicals", "Chemicals")],
    "Consumer": [("branded food", "Foods"), ("pet care products", "Pet Brands"), ("fitness franchising", "Fitness"), ("multi-site restaurants", "Restaurant Group"),
                 ("beauty & personal care", "Beauty")],
    "Financial Services": [("wealth management platform", "Wealth Partners"), ("insurance brokerage", "Insurance Brokers"), ("fund administration", "Fund Services"),
                           ("specialty lending platform", "Capital"), ("payments processing", "Payments")],
    "Energy Transition": [("commercial solar development", "Solar"), ("EV charging infrastructure", "Charge"), ("energy efficiency services", "Energy Services")],
    "Media & Telecom": [("fibre broadband", "Fiber"), ("B2B information services", "Media"), ("towers & connectivity", "Networks")],
}
REGIONS = {
    "North America": [("US", "United States", 0.85), ("CA", "Canada", 0.15)],
    "Europe": [("GB", "United Kingdom", 0.30), ("DE", "Germany", 0.20), ("FR", "France", 0.20), ("NL", "Netherlands", 0.10), ("SE", "Sweden", 0.10), ("ES", "Spain", 0.10)],
    "APAC": [("AU", "Australia", 0.40), ("JP", "Japan", 0.30), ("SG", "Singapore", 0.30)],
    "MEA": [("AE", "United Arab Emirates", 0.6), ("SA", "Saudi Arabia", 0.4)],
}
DEAL_REGIONS = ["North America", "Europe", "APAC"]

# Realised CAGR each synthetic index is calibrated to over the simulation window
INDEX_TARGET_CAGR = {"GLOBAL_EQUITY_TR": 0.100, "US_LARGE_CAP_TR": 0.135, "US_SMALL_CAP_TR": 0.090, "EUROPE_EQUITY_TR": 0.075,
                     "US_TECH_TR": 0.180, "LEV_LOAN_TR": 0.055, "HY_BOND_TR": 0.060}
INDICES = {
    # code: (name, currency, base drift, vol, beta to common factor, asset_class)
    "GLOBAL_EQUITY_TR": ("Synthetic Global Equity Total Return", "USD", 0.085, 0.14, 1.00, "Public Equity"),
    "US_LARGE_CAP_TR": ("Synthetic US Large Cap Total Return", "USD", 0.110, 0.16, 1.05, "Public Equity"),
    "US_SMALL_CAP_TR": ("Synthetic US Small Cap Total Return", "USD", 0.075, 0.21, 1.25, "Public Equity"),
    "EUROPE_EQUITY_TR": ("Synthetic Europe Equity Total Return", "EUR", 0.065, 0.16, 1.00, "Public Equity"),
    "US_TECH_TR": ("Synthetic US Technology Total Return", "USD", 0.150, 0.23, 1.30, "Public Equity"),
    "LEV_LOAN_TR": ("Synthetic Leveraged Loan Total Return", "USD", 0.055, 0.035, 0.22, "Credit"),
    "HY_BOND_TR": ("Synthetic High Yield Bond Total Return", "USD", 0.060, 0.07, 0.40, "Credit"),
}
# periods with a common-factor drift override (annualised), scaled by beta
REGIMES = [
    ("2015-08-17", "2016-02-11", -0.30),
    ("2018-10-01", "2018-12-24", -0.80),
    ("2020-02-20", "2020-03-23", -4.50),
    ("2020-03-24", "2020-08-31", 1.10),
    ("2021-01-04", "2021-12-31", 0.12),
    ("2022-01-03", "2022-10-12", -0.45),
    ("2022-10-13", "2023-07-31", 0.15),
    ("2025-02-20", "2025-04-08", -1.00),
]

USD_RATE_ANCHORS = [  # 3M Term SOFR-like base rate
    ("2011-12", 0.0030), ("2015-11", 0.0030), ("2016-12", 0.0090), ("2017-12", 0.0160), ("2018-12", 0.0275),
    ("2019-06", 0.0235), ("2019-12", 0.0190), ("2020-02", 0.0160), ("2020-04", 0.0030), ("2021-12", 0.0020),
    ("2022-03", 0.0060), ("2022-06", 0.0210), ("2022-09", 0.0350), ("2022-12", 0.0460), ("2023-06", 0.0520),
    ("2023-09", 0.0540), ("2024-08", 0.0530), ("2024-12", 0.0440), ("2025-06", 0.0430), ("2025-12", 0.0390),
    ("2026-09", 0.0365),
]
LIBOR_BASIS_ANCHORS = [  # 3M USD LIBOR minus Term SOFR
    ("2011-12", 0.0028), ("2015-12", 0.0030), ("2016-12", 0.0035), ("2018-12", 0.0030), ("2019-12", 0.0020),
    ("2020-02", 0.0020), ("2020-04", 0.0090), ("2020-07", 0.0022), ("2021-12", 0.0015), ("2023-06", 0.0025),
]
EUR_RATE_ANCHORS = [
    ("2011-12", 0.0130), ("2012-12", 0.0010), ("2015-06", -0.0005), ("2016-06", -0.0030), ("2021-12", -0.0057),
    ("2022-06", -0.0020), ("2022-12", 0.0210), ("2023-09", 0.0390), ("2024-06", 0.0370), ("2024-12", 0.0280),
    ("2025-06", 0.0200), ("2026-09", 0.0200),
]
EURUSD_ANCHORS = [
    ("2011-12", 1.30), ("2014-06", 1.37), ("2015-03", 1.08), ("2017-12", 1.20), ("2018-12", 1.14), ("2020-12", 1.22),
    ("2022-09", 0.98), ("2023-07", 1.10), ("2024-12", 1.04), ("2025-09", 1.17), ("2026-09", 1.16),
]
GBPUSD_ANCHORS = [
    ("2011-12", 1.55), ("2014-06", 1.70), ("2015-06", 1.52), ("2016-10", 1.23), ("2018-01", 1.35), ("2019-08", 1.22),
    ("2021-06", 1.37), ("2022-09", 1.07), ("2023-12", 1.27), ("2024-12", 1.25), ("2025-06", 1.34), ("2026-09", 1.33),
]

# ---- private markets cycle (synthetic, shaped like history) -------------------------
BUYOUT_MULT = [  # median buyout entry EV/EBITDA (broad market); sector premium applied on top
    ("2011-12", 8.9), ("2012-12", 9.3), ("2013-12", 9.9), ("2014-12", 10.4), ("2015-12", 10.6), ("2016-12", 10.9), ("2017-12", 11.4),
    ("2018-12", 11.5), ("2019-12", 11.9), ("2020-03", 11.4), ("2020-06", 10.9), ("2020-12", 12.2), ("2021-06", 12.9), ("2021-12", 13.2),
    ("2022-06", 12.4), ("2022-12", 11.2), ("2023-06", 10.6), ("2023-12", 10.7), ("2024-06", 11.0), ("2024-12", 11.3), ("2025-06", 11.4),
    ("2025-12", 11.7), ("2026-09", 11.8),
]
LEVERAGE = [  # total debt / EBITDA at entry
    ("2011-12", 4.7), ("2013-12", 5.2), ("2014-12", 5.5), ("2016-12", 5.5), ("2018-12", 5.9), ("2019-12", 6.0), ("2020-06", 5.4),
    ("2021-12", 6.3), ("2022-06", 5.9), ("2022-12", 5.1), ("2023-06", 4.7), ("2023-12", 4.8), ("2024-12", 5.1), ("2025-12", 5.4), ("2026-09", 5.4),
]
VC_REV_MULT = [  # venture / growth software EV/Revenue
    ("2011-12", 4.0), ("2014-12", 5.5), ("2016-12", 5.5), ("2018-12", 7.0), ("2019-12", 7.5), ("2020-06", 8.5), ("2020-12", 12.0),
    ("2021-09", 15.0), ("2021-12", 14.0), ("2022-06", 8.5), ("2022-12", 6.0), ("2023-06", 5.5), ("2023-12", 6.0), ("2024-12", 6.8),
    ("2025-12", 7.2), ("2026-09", 7.5),
]
SEC_PRICE = [  # LP-interest secondary pricing, % of NAV
    ("2011-12", 0.86), ("2013-12", 0.90), ("2014-12", 0.94), ("2017-12", 0.95), ("2019-12", 0.93), ("2020-03", 0.82), ("2020-09", 0.84),
    ("2021-06", 0.95), ("2021-12", 0.96), ("2022-09", 0.86), ("2023-06", 0.84), ("2023-12", 0.86), ("2024-12", 0.89), ("2025-12", 0.91), ("2026-09", 0.92),
]
UNI_SPREAD = [  # new-issue unitranche spread (bps) - USD
    ("2011-12", 650), ("2014-12", 600), ("2016-12", 600), ("2017-12", 575), ("2018-12", 550), ("2019-12", 550), ("2020-03", 575),
    ("2020-06", 675), ("2020-12", 600), ("2021-12", 550), ("2022-06", 600), ("2022-12", 675), ("2023-06", 650), ("2023-12", 625),
    ("2024-06", 550), ("2024-12", 510), ("2025-06", 500), ("2025-12", 490), ("2026-09", 485),
]
RECAP_YEARS = {2013, 2014, 2017, 2018, 2019, 2021, 2024, 2025, 2026}
STRESS_BPS = {"2020-03-31": 300, "2020-06-30": 140, "2020-09-30": 60, "2022-09-30": 90, "2022-12-31": 70, "2023-03-31": 60, "2023-06-30": 40,
              "2023-09-30": 30, "2025-06-30": 30}

NAME_A = ["Bright", "North", "Silver", "Iron", "Blue", "Summit", "Clear", "Harbor", "Granite", "Cedar", "Atlas", "Nova", "Vector", "Keystone", "Lumen",
          "Pioneer", "Crescent", "Evergreen", "Falcon", "Meridian", "Orbit", "Quantum", "Redwood", "Sterling", "Tidal", "Union", "Vertex", "Willow",
          "Zenith", "Apex", "Beacon", "Cobalt", "Delta", "Echo", "Forge", "Glacier", "Helix", "Ion", "Juniper", "Kestrel", "Larch", "Mosaic", "Onyx",
          "Prairie", "Quarry", "Rook", "Saffron", "Talon", "Umber", "Verdant"]
NAME_B = ["path", "field", "stone", "wave", "point", "bridge", "core", "line", "works", "gate", "peak", "light", "ridge", "brook", "spring", "view",
          "dale", "port", "haven", "mark", "wood", "well", "ford", "mont"]
PLACES = ["Northvale", "Ashford", "Calder", "Ridgemont", "Silverlake", "Brookhaven", "Easton", "Fairmont", "Glenwood", "Hartwell", "Kingsbridge",
          "Lakeshore", "Marston", "Oakridge", "Pinecrest", "Redcliff", "Stonebridge", "Thornbury", "Westfield", "Yarrow", "Ambervale", "Coldridge",
          "Dunmere", "Elmsworth", "Foxhollow", "Greymarsh", "Hollowmere", "Ivorden", "Kestwick", "Larkmere", "Mirefield", "Northwick", "Orrindale",
          "Pembrook Vale", "Quellmont", "Rosemere", "Sandmere", "Tallowmere", "Umberfield", "Varrow"]
SURNAMES = ["Whitcombe", "Arlington-Hayes", "Delacroix", "Fennimore", "Holloway", "Marchetti", "Okonkwo", "Lindqvist", "Tanabe", "Vasquez-Reyes",
            "Ashcombe", "Bellweather", "Castellane", "Drummond-Ives", "Ekwueme", "Farrowby", "Gallister", "Harrowgate", "Imbert", "Jessamy"]
CORPORATES = ["Ashford Industries", "Calder Motors", "Westfield Chemicals", "Marston Aerospace", "Brookhaven Utilities", "Pinecrest Foods",
              "Redcliff Steelworks", "Thornbury Telecom", "Larkmere Paper", "Quellmont Rail"]
SOVEREIGNS = ["Valmora Investment Authority", "Kestria Sovereign Holdings", "Aldoran State Investment Fund", "Norvanne Future Fund"]
# third-party financial sponsors: club partners, buyers of Halcyon exits, sponsors of credit borrowers, GPs of secondaries
SPONSORS = ["Thornfield Equity Partners", "Calloway Ridge Capital", "Brackenhurst Partners", "Linden Vale Capital", "Quillmoor Equity",
            "Ashgrove Harbor Partners", "Merrow Point Capital", "Starling Brook Partners", "Halverson Gate Capital", "Kittering Equity Partners",
            "Ravensmoor Capital", "Coldwater Bay Partners", "Penrose Hill Equity", "Whitlock Square Capital", "Dunmore Lake Capital",
            "Ellery Park Partners", "Greywell Capital", "Orrin Bay Equity", "Tarrow Partners", "Vellacott Capital", "Wexcombe Partners",
            "Yarborough Equity", "Ironbark Partners", "Elmstead Capital"]
STRATEGICS = ["Arden Global Industries", "Corvane Holdings", "Meridale Group", "Tessaline Corporation", "Brookvale Systems", "Norlund AG",
              "Pellham Health", "Oskarsen Group", "Varga Technologies", "Kelmscott Brands"]
SUB_LINE_BANKS = ["Northmere Bank, N.A.", "Castellan Trust Company", "Ardmore Federal Bank", "Kingsway Commercial Bank"]
EUR_BANK = "Banque Valmont S.A."
NAV_LENDER = "Selwyn Fund Finance Partners"
ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X"]


def T(fee, post_fee, carry, pref, catch_up=1.0, ip=5, term=10, basis="COMMITMENT", recycle=False):
    return dict(fee=fee, post_fee=post_fee, fee_basis_ip=basis, carry=carry, pref=pref, catch_up=catch_up, ip_years=ip, term_years=term, recycle=recycle,
                equalization_rate=EQUALIZATION_RATE)


# Subsequent-close equalisation: LPs admitted after the first close pay their pro-rata share of every earlier
# call (investments, fees, expenses) plus simple interest at this rate from each original call date; earlier LPs
# receive the excess capital back (recallable) and the interest (non-recallable). Market convention is 6-8% p.a.
EQUALIZATION_RATE = 0.07


PE, PC = "PRIVATE_EQUITY", "PRIVATE_CREDIT"
DL_T = dict(basis="INVESTED_CAPITAL", ip=3, term=7, recycle=True)
FUNDS = [
    # ---- North American buyout franchise (Funds I-V) + parallel, co-invest and continuation vehicles
    dict(fund_id="F001", fund_name="Halcyon Crest Buyout Fund I", strategy=PE, sub_strategy="BUYOUT", vintage=2012, ccy="USD", size=1_100e6, target=1_000e6,
         region="North America", benchmark="US_LARGE_CAP_TR", family="NA_BUYOUT", close=(2012, 3), close_months=9, n_deals=12, terms=T(0.02, 0.015, 0.20, 0.08)),
    dict(fund_id="F002", fund_name="Halcyon Crest Buyout Fund II", strategy=PE, sub_strategy="BUYOUT", vintage=2015, ccy="USD", size=2_000e6, target=1_750e6,
         region="North America", benchmark="US_LARGE_CAP_TR", family="NA_BUYOUT", close=(2015, 5), close_months=7, n_deals=14, terms=T(0.02, 0.015, 0.20, 0.08),
         sub_line=dict(pct=0.15)),
    dict(fund_id="F003", fund_name="Halcyon Crest Buyout Fund III", strategy=PE, sub_strategy="BUYOUT", vintage=2018, ccy="USD", size=3_250e6, target=3_000e6,
         region="North America", benchmark="US_LARGE_CAP_TR", family="NA_BUYOUT", close=(2018, 4), close_months=8, n_deals=15, terms=T(0.0175, 0.0125, 0.20, 0.08),
         sub_line=dict(pct=0.18), nav_facility=dict(date="2024-03-28", ltv=0.11, spread=600, distribute=0.6, sweep=0.5)),
    dict(fund_id="F004", fund_name="Halcyon Crest Buyout Fund IV", strategy=PE, sub_strategy="BUYOUT", vintage=2021, ccy="USD", size=4_500e6, target=4_000e6,
         region="North America", benchmark="US_LARGE_CAP_TR", family="NA_BUYOUT", close=(2021, 2), close_months=8, n_deals=15, pace=(1.1, 2.6),
         terms=T(0.0175, 0.0125, 0.20, 0.08), sub_line=dict(pct=0.20), parallel="F005"),
    dict(fund_id="F005", fund_name="Halcyon Crest Buyout Fund IV (EUR) SCSp", strategy=PE, sub_strategy="BUYOUT", vintage=2021, ccy="EUR", size=700e6, target=600e6,
         region="North America", benchmark="US_LARGE_CAP_TR", family="NA_BUYOUT_EUR", close=(2021, 3), close_months=7, n_deals=0, terms=T(0.0175, 0.0125, 0.20, 0.08),
         sub_line=dict(pct=0.20), parallel_of="F004", legal="SCSp (parallel fund)"),
    dict(fund_id="F006", fund_name="Halcyon Crest Buyout Fund V", strategy=PE, sub_strategy="BUYOUT", vintage=2025, ccy="USD", size=5_250e6, target=6_000e6,
         region="North America", benchmark="US_LARGE_CAP_TR", family="NA_BUYOUT", close=(2025, 4), close_months=14, n_deals=14, terms=T(0.015, 0.0125, 0.20, 0.08),
         sub_line=dict(pct=0.20)),
    dict(fund_id="F007", fund_name="Halcyon Crest Co-Investment Partners I", strategy=PE, sub_strategy="BUYOUT", vintage=2019, ccy="USD", size=500e6, target=500e6,
         region="North America", benchmark="US_LARGE_CAP_TR", family="COINVEST", close=(2019, 6), close_months=5, n_deals=0,
         terms=T(0.005, 0.005, 0.10, 0.08, ip=4, basis="INVESTED_CAPITAL"), coinvest_from=("F003", "F004"), legal="LP (co-investment fund)"),
    dict(fund_id="F008", fund_name="Halcyon Crest Co-Invest (Project Beacon) LP", strategy=PE, sub_strategy="BUYOUT", vintage=2021, ccy="USD", size=180e6, target=180e6,
         region="North America", benchmark="US_LARGE_CAP_TR", family="COINVEST_SPV", close=(2021, 6), close_months=0, n_deals=0,
         terms=T(0.0, 0.0, 0.0, 0.0, ip=1, term=8), spv_from="F004", legal="LP (single-asset co-investment vehicle)"),
    dict(fund_id="F009", fund_name="Halcyon Crest Continuation Fund I", strategy=PE, sub_strategy="SECONDARIES", vintage=2023, ccy="USD", size=1.0, target=1.0,
         region="North America", benchmark="US_LARGE_CAP_TR", family="CONTINUATION", close=(2023, 7), close_months=0, n_deals=0,
         terms=T(0.01, 0.01, 0.125, 0.08, ip=3, term=6, basis="INVESTED_CAPITAL"), cv_from="F001", cv_date="2023-07-14", legal="LP (GP-led continuation vehicle)"),
    # ---- growth / venture
    dict(fund_id="F010", fund_name="Halcyon Crest Growth Equity Fund I", strategy=PE, sub_strategy="GROWTH", vintage=2014, ccy="USD", size=600e6, target=500e6,
         region="North America", benchmark="US_TECH_TR", family="GROWTH", close=(2014, 2), close_months=9, n_deals=12, terms=T(0.02, 0.015, 0.20, 0.08)),
    dict(fund_id="F011", fund_name="Halcyon Crest Growth Equity Fund II", strategy=PE, sub_strategy="GROWTH", vintage=2018, ccy="USD", size=1_100e6, target=1_000e6,
         region="North America", benchmark="US_TECH_TR", family="GROWTH", close=(2018, 9), close_months=8, n_deals=14, terms=T(0.02, 0.015, 0.20, 0.08),
         sub_line=dict(pct=0.15)),
    dict(fund_id="F012", fund_name="Halcyon Crest Growth Equity Fund III", strategy=PE, sub_strategy="GROWTH", vintage=2021, ccy="USD", size=1_800e6, target=1_500e6,
         region="North America", benchmark="US_TECH_TR", family="GROWTH", close=(2021, 5), close_months=6, n_deals=15, pace=(1.0, 2.8),
         terms=T(0.02, 0.0175, 0.20, 0.08), sub_line=dict(pct=0.20)),
    dict(fund_id="F013", fund_name="Halcyon Crest Venture Fund I", strategy=PE, sub_strategy="VENTURE", vintage=2016, ccy="USD", size=350e6, target=300e6,
         region="North America", benchmark="US_TECH_TR", family="VENTURE", close=(2016, 3), close_months=9, n_deals=20, terms=T(0.025, 0.02, 0.20, 0.0)),
    dict(fund_id="F014", fund_name="Halcyon Crest Venture Fund II", strategy=PE, sub_strategy="VENTURE", vintage=2020, ccy="USD", size=650e6, target=500e6,
         region="North America", benchmark="US_TECH_TR", family="VENTURE", close=(2020, 9), close_months=7, n_deals=24, pace=(1.0, 2.4),
         terms=T(0.025, 0.02, 0.25, 0.0)),
    # ---- European buyout
    dict(fund_id="F015", fund_name="Halcyon Crest European Buyout Fund I", strategy=PE, sub_strategy="BUYOUT", vintage=2014, ccy="EUR", size=650e6, target=600e6,
         region="Europe", benchmark="EUROPE_EQUITY_TR", family="EU_BUYOUT", close=(2014, 6), close_months=10, n_deals=10, terms=T(0.02, 0.015, 0.20, 0.08)),
    dict(fund_id="F016", fund_name="Halcyon Crest European Buyout Fund II", strategy=PE, sub_strategy="BUYOUT", vintage=2018, ccy="EUR", size=1_000e6, target=900e6,
         region="Europe", benchmark="EUROPE_EQUITY_TR", family="EU_BUYOUT", close=(2018, 10), close_months=8, n_deals=12, terms=T(0.0175, 0.0125, 0.20, 0.08),
         sub_line=dict(pct=0.15)),
    dict(fund_id="F017", fund_name="Halcyon Crest European Buyout Fund III", strategy=PE, sub_strategy="BUYOUT", vintage=2023, ccy="EUR", size=1_400e6, target=1_500e6,
         region="Europe", benchmark="EUROPE_EQUITY_TR", family="EU_BUYOUT", close=(2023, 5), close_months=13, n_deals=12, terms=T(0.0175, 0.0125, 0.20, 0.08),
         sub_line=dict(pct=0.20)),
    # ---- secondaries
    dict(fund_id="F018", fund_name="Halcyon Crest Secondaries Fund I", strategy=PE, sub_strategy="SECONDARIES", vintage=2017, ccy="USD", size=900e6, target=750e6,
         region="North America", benchmark="GLOBAL_EQUITY_TR", family="SECONDARIES", close=(2017, 4), close_months=8, n_deals=18,
         terms=T(0.0125, 0.01, 0.125, 0.08, ip=4, term=8), sub_line=dict(pct=0.20)),
    dict(fund_id="F019", fund_name="Halcyon Crest Secondaries Fund II", strategy=PE, sub_strategy="SECONDARIES", vintage=2021, ccy="USD", size=1_750e6, target=1_500e6,
         region="North America", benchmark="GLOBAL_EQUITY_TR", family="SECONDARIES", close=(2021, 9), close_months=9, n_deals=20,
         terms=T(0.01, 0.0085, 0.125, 0.08, ip=4, term=8), sub_line=dict(pct=0.25)),
    # ---- private credit
    dict(fund_id="F020", fund_name="Halcyon Crest Direct Lending Fund I", strategy=PC, sub_strategy="DIRECT_LENDING", vintage=2015, ccy="USD", size=1_000e6, target=1_000e6,
         region="North America", benchmark="LEV_LOAN_TR", family="DL", close=(2015, 3), close_months=9, n_deals=40, terms=T(0.0125, 0.01, 0.10, 0.06, **DL_T)),
    dict(fund_id="F021", fund_name="Halcyon Crest Direct Lending Fund II", strategy=PC, sub_strategy="DIRECT_LENDING", vintage=2018, ccy="USD", size=2_000e6, target=1_750e6,
         region="North America", benchmark="LEV_LOAN_TR", family="DL", close=(2018, 6), close_months=9, n_deals=50, terms=T(0.0125, 0.01, 0.10, 0.06, **DL_T)),
    dict(fund_id="F022", fund_name="Halcyon Crest Direct Lending Fund III", strategy=PC, sub_strategy="DIRECT_LENDING", vintage=2021, ccy="USD", size=3_000e6, target=2_500e6,
         region="North America", benchmark="LEV_LOAN_TR", family="DL", close=(2021, 4), close_months=9, n_deals=58, terms=T(0.01, 0.01, 0.10, 0.06, **DL_T),
         sub_line=dict(pct=0.15)),
    dict(fund_id="F023", fund_name="Halcyon Crest Direct Lending Fund IV", strategy=PC, sub_strategy="DIRECT_LENDING", vintage=2024, ccy="USD", size=4_000e6, target=3_500e6,
         region="North America", benchmark="LEV_LOAN_TR", family="DL", close=(2024, 3), close_months=10, n_deals=46, terms=T(0.01, 0.01, 0.10, 0.06, **DL_T),
         sub_line=dict(pct=0.20)),
    dict(fund_id="F024", fund_name="Halcyon Crest European Direct Lending Fund I", strategy=PC, sub_strategy="DIRECT_LENDING", vintage=2019, ccy="EUR", size=1_000e6, target=1_000e6,
         region="Europe", benchmark="LEV_LOAN_TR", family="EU_DL", close=(2019, 5), close_months=8, n_deals=30, terms=T(0.01, 0.01, 0.10, 0.05, **DL_T)),
    dict(fund_id="F025", fund_name="Halcyon Crest European Direct Lending Fund II", strategy=PC, sub_strategy="DIRECT_LENDING", vintage=2023, ccy="EUR", size=1_600e6, target=1_500e6,
         region="Europe", benchmark="LEV_LOAN_TR", family="EU_DL", close=(2023, 2), close_months=10, n_deals=30, terms=T(0.01, 0.01, 0.10, 0.05, **DL_T),
         sub_line=dict(pct=0.15)),
    dict(fund_id="F026", fund_name="Halcyon Crest Capital Solutions Fund I", strategy=PC, sub_strategy="MEZZANINE", vintage=2017, ccy="USD", size=750e6, target=750e6,
         region="North America", benchmark="HY_BOND_TR", family="CAP_SOL", close=(2017, 7), close_months=8, n_deals=24,
         terms=T(0.015, 0.0125, 0.15, 0.07, basis="INVESTED_CAPITAL", ip=4, term=8, recycle=True)),
    dict(fund_id="F027", fund_name="Halcyon Crest Opportunistic Credit Fund I", strategy=PC, sub_strategy="OPPORTUNISTIC_CREDIT", vintage=2020, ccy="USD", size=1_200e6,
         target=1_000e6, region="North America", benchmark="HY_BOND_TR", family="OPP", close=(2020, 5), close_months=6, n_deals=26,
         terms=T(0.015, 0.015, 0.20, 0.08, catch_up=0.8, ip=3, term=7, basis="INVESTED_CAPITAL", recycle=True)),
    dict(fund_id="F028", fund_name="Halcyon Crest Opportunistic Credit Fund II", strategy=PC, sub_strategy="OPPORTUNISTIC_CREDIT", vintage=2023, ccy="USD", size=1_600e6,
         target=1_500e6, region="North America", benchmark="HY_BOND_TR", family="OPP", close=(2023, 3), close_months=9, n_deals=24,
         terms=T(0.015, 0.015, 0.20, 0.08, catch_up=0.8, ip=3, term=7, basis="INVESTED_CAPITAL", recycle=True), sub_line=dict(pct=0.15)),
]
FUND_FAMILIES = {}  # family -> ordered fund ids (successor chain); filled in generate()


# --------------------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------------------
@dataclass
class Ctx:
    rng: np.random.Generator
    bdays: pd.DatetimeIndex
    quarter_ends: pd.DatetimeIndex
    seed: int = 42
    defects: list = field(default_factory=list)
    ref: dict = field(default_factory=dict)
    fx: dict = field(default_factory=dict)
    levels: dict = field(default_factory=dict)

    def bday_on_or_before(self, d) -> pd.Timestamp:
        i = self.bdays.searchsorted(pd.Timestamp(d), side="right") - 1
        return self.bdays[max(i, 0)]

    def bday_on_or_after(self, d) -> pd.Timestamp:
        d = pd.Timestamp(d)
        if d > self.bdays[-1]:
            return (d + pd.offsets.BDay(0)).normalize()  # beyond the simulated calendar (future dates)
        i = self.bdays.searchsorted(d, side="left")
        return self.bdays[i]

    def random_bday_in_quarter(self, qe: pd.Timestamp, lo_frac=0.0, hi_frac=1.0, rng=None) -> pd.Timestamp:
        rng = rng or self.rng
        qs = (qe - pd.offsets.QuarterEnd(1)) + pd.Timedelta(days=1)
        span = (qe - qs).days
        d = qs + pd.Timedelta(days=int(rng.uniform(lo_frac, hi_frac) * span))
        return min(self.bday_on_or_after(d), self.bday_on_or_before(qe))


def qlabel(qe: pd.Timestamp) -> str:
    return f"{qe.year}Q{(qe.month - 1) // 3 + 1}"


def quarter_end_of(d: pd.Timestamp) -> pd.Timestamp:
    return (pd.Timestamp(d) + pd.offsets.QuarterEnd(0)).normalize()


def interp_monthly(anchors, months: pd.DatetimeIndex) -> np.ndarray:
    x = np.array([pd.Timestamp(a + "-01").value for a, _ in anchors], dtype=float)
    y = np.array([v for _, v in anchors], dtype=float)
    return np.interp(months.values.astype("datetime64[ns]").astype(float), x, y)


_ANCHOR_CACHE: dict = {}


def anchor_at(anchors, d) -> float:
    key = id(anchors)
    if key not in _ANCHOR_CACHE:
        _ANCHOR_CACHE[key] = (np.array([pd.Timestamp(a + "-01").value for a, _ in anchors], dtype=float), np.array([v for _, v in anchors], dtype=float))
    xs, ys = _ANCHOR_CACHE[key]
    return float(np.interp(float(pd.Timestamp(d).value), xs, ys))


def pick_country(rng, region: str):
    opts = REGIONS[region]
    i = rng.choice(len(opts), p=[w for _, _, w in opts])
    return opts[i][0]


def region_of(country: str) -> str:
    return next(r for r, opts in REGIONS.items() if country in [c for c, _, _ in opts])


def rate_at(ref: dict, code: str, d: pd.Timestamp) -> float:
    s = ref[code]
    i = s.index.searchsorted(pd.Timestamp(d), side="right") - 1
    return float(s.iloc[max(i, 0)])


def fx_usd(ctx: Ctx, ccy: str, d) -> float:
    """USD per one unit of ``ccy`` (month-end spot of the latest month on or before ``d``)."""
    if ccy == "USD":
        return 1.0
    s = ctx.fx[ccy]
    i = s.index.searchsorted(pd.Timestamp(d), side="right") - 1
    return float(s.iloc[max(i, 0)])


def convert(ctx: Ctx, amount: float, from_ccy: str, to_ccy: str, d) -> float:
    if from_ccy == to_ccy:
        return amount
    return amount * fx_usd(ctx, from_ccy, d) / fx_usd(ctx, to_ccy, d)


def years_between(a, b) -> float:
    return (pd.Timestamp(b) - pd.Timestamp(a)).days / 365.25


VC_SUBSECTORS = {  # venture / growth businesses: tech-enabled niches within each sector
    "Healthcare": [("digital health platform", "Health"), ("healthcare IT", "Health Systems"), ("medtech", "Medical"), ("tele-behavioural health", "Mind")],
    "Financial Services": [("fintech lending platform", "Lending"), ("insurtech", "Insure"), ("embedded payments", "Payments"), ("wealthtech software", "Wealth")],
    "Business Services": [("B2B marketplace", "Marketplace"), ("workforce software", "Workforce")],
    "Consumer": [("direct-to-consumer brand", "Brands"), ("consumer subscription app", "App")],
}


def company_name(rng, sector: str, used: set, vc: bool = False) -> tuple[str, str]:
    opts = VC_SUBSECTORS.get(sector, SUBSECTORS[sector]) if vc else SUBSECTORS[sector]
    while True:
        sub, word = opts[rng.integers(len(opts))]
        nm = f"{rng.choice(NAME_A)}{rng.choice(NAME_B)} {word}"
        if nm not in used:
            used.add(nm)
            return nm, sub


def pick_sector(rng, weights: dict | None = None) -> str:
    w = weights or {k: v["weight"] for k, v in SECTORS.items()}
    keys = list(w)
    p = np.array([w[k] for k in keys], dtype=float)
    return keys[rng.choice(len(keys), p=p / p.sum())]


def rating_from(lev, icr, headroom):
    score = 0.0
    score += np.clip((lev - 4.5) / 1.1, 0, 3)
    score += np.clip((2.0 - icr) / 0.5, 0, 3)
    if headroom is not None and np.isfinite(headroom):
        score += 1.5 if headroom < 0 else (0.7 if headroom < 0.1 else 0)
    return int(np.clip(1 + round(score * 0.75), 1, 5))


# --------------------------------------------------------------------------------------
# Market data
# --------------------------------------------------------------------------------------
def gen_market(ctx: Ctx):
    rng = ctx.rng
    bdays = ctx.bdays
    n = len(bdays)
    dt = 1 / 252
    z = rng.standard_normal(n)
    regime_adj = np.zeros(n)
    for s, e, adj in REGIMES:
        m = (bdays >= s) & (bdays <= e)
        regime_adj[m] = adj
    levels = {}
    rows = []
    for code, (name, ccy, mu, sig, beta, _ac) in INDICES.items():
        rho = 0.85 if beta >= 0.8 else 0.5
        eps = rng.standard_normal(n)
        shock = rho * z + math.sqrt(1 - rho * rho) * eps
        drift = (mu + beta * regime_adj - 0.5 * sig * sig) * dt
        # Brownian bridge: pin cumulative noise to 0 at each year start so the long-run path is
        # driven by drift + crisis regimes (realistic decade-scale shape) while daily vol is kept
        noise = np.cumsum(sig * math.sqrt(dt) * shock)
        anchors = np.r_[0, np.flatnonzero(np.diff(bdays.year) != 0) + 1, n - 1]
        noise = noise - np.interp(np.arange(n), anchors, noise[anchors])
        lr = drift + np.diff(np.r_[0.0, noise])
        lr[0] = 0.0
        years = (bdays[-1] - bdays[0]).days / 365.25
        lr[1:] += (math.log(1 + INDEX_TARGET_CAGR[code]) * years - lr.sum()) / (n - 1)
        lvl = 1000.0 * np.exp(np.cumsum(lr))
        levels[code] = pd.Series(lvl, index=bdays)
        rows.append(pd.DataFrame({"price_date": bdays.strftime("%Y-%m-%d"), "index_code": code, "index_level": np.round(lvl, 4), "currency": ccy}))
    idx = pd.concat(rows, ignore_index=True)
    # defect: drop a handful of days for a few indices (gaps to forward-fill)
    drop = idx.sample(25, random_state=7).index
    idx = idx.drop(drop)
    ctx.defects.append({"feed": "market_data/index_levels", "defect": "missing_business_days", "count": 25})

    meta = pd.DataFrame([dict(index_code=c, index_name=v[0], currency=v[1], asset_class=v[5], return_type="TOTAL_RETURN", provider="SYNTHETIC") for c, v in INDICES.items()])

    months = pd.date_range("2011-12-01", AS_OF, freq="MS")
    month_ends = months + pd.offsets.MonthEnd(0)
    sofr = np.clip(interp_monthly(USD_RATE_ANCHORS, months) + rng.normal(0, 0.0004, len(months)), 0.0005, None)
    libor = sofr + interp_monthly(LIBOR_BASIS_ANCHORS, months) + rng.normal(0, 0.0002, len(months))
    eur = interp_monthly(EUR_RATE_ANCHORS, months) + rng.normal(0, 0.0003, len(months))
    me = month_ends.strftime("%Y-%m-%d")
    sofr_live = month_ends >= pd.Timestamp("2018-04-30")
    libor_live = month_ends <= pd.Timestamp("2023-06-30")
    rates = pd.concat(
        [
            pd.DataFrame({"rate_date": me, "rate_code": "USD_3M_TERM_RATE", "currency": "USD", "tenor": "3M", "rate": np.round(sofr, 6)}),
            pd.DataFrame({"rate_date": me[libor_live], "rate_code": "USD_LIBOR_3M", "currency": "USD", "tenor": "3M", "rate": np.round(libor[libor_live], 6)}),
            pd.DataFrame({"rate_date": me[sofr_live], "rate_code": "USD_TERM_SOFR_3M", "currency": "USD", "tenor": "3M", "rate": np.round(sofr[sofr_live], 6)}),
            pd.DataFrame({"rate_date": me, "rate_code": "EUR_3M_INTERBANK", "currency": "EUR", "tenor": "3M", "rate": np.round(eur, 6)}),
        ]
    )

    eurusd = interp_monthly(EURUSD_ANCHORS, months) * np.exp(rng.normal(0, 0.012, len(months)))
    gbpusd = interp_monthly(GBPUSD_ANCHORS, months) * np.exp(rng.normal(0, 0.012, len(months)))
    fx = []
    for ccy, s in (("EUR", eurusd), ("GBP", gbpusd)):
        avg = (s + np.roll(s, 1)) / 2
        avg[0] = s[0]
        fx.append(pd.DataFrame({"rate_date": me, "from_currency": ccy, "to_currency": "USD", "spot_rate": np.round(s, 6), "average_rate": np.round(avg, 6)}))
    fx = pd.concat(fx, ignore_index=True)

    ref = {
        "USD": pd.Series(sofr, index=month_ends), "EUR": pd.Series(eur, index=month_ends),
        "USD_3M_TERM_RATE": pd.Series(sofr, index=month_ends), "USD_TERM_SOFR_3M": pd.Series(sofr, index=month_ends),
        "USD_LIBOR_3M": pd.Series(libor, index=month_ends), "EUR_3M_INTERBANK": pd.Series(eur, index=month_ends),
    }
    fxs = {"EUR": pd.Series(eurusd, index=month_ends), "GBP": pd.Series(gbpusd, index=month_ends)}
    return levels, idx, meta, rates, fx, ref, fxs


def _advance_shared_stream(ctx: Ctx) -> None:
    """Consume exactly the draws the original peer generator took from ctx.rng (7 strategies x 16 vintages x 30 peers,
    one normal per peer plus one per reported as-of), so every dataset generated after the peers is unchanged."""
    as_ofs = [pd.Timestamp(f"{y}-12-31") for y in range(2014, 2026)] + [pd.Timestamp("2026-06-30")]
    for _sub in range(7):
        for vintage in range(2010, 2026):
            n_asof = sum((a - pd.Timestamp(f"{vintage}-07-01")).days / 365.25 >= 1.0 for a in as_ofs)
            for _p in range(30):
                ctx.rng.normal()
                for _ in range(n_asof):
                    ctx.rng.normal()


def gen_peer_benchmarks(ctx: Ctx) -> pd.DataFrame:
    """Peer universe with vintage effects (2010-2013 strong, 2021 weak) and a 2022-2024 DPI drought.

    Cohort sizes vary like a commercial peer database: deep buyout / venture cohorts, thin secondaries and credit
    cohorts, fewer reporting funds in the most recent vintages. Own random stream so peer changes never perturb fund data."""
    rng = np.random.default_rng(ctx.seed + 7919)
    _advance_shared_stream(ctx)
    base_n = {"BUYOUT": 42, "GROWTH": 28, "VENTURE": 55, "SECONDARIES": 14, "DIRECT_LENDING": 24, "MEZZANINE": 11, "OPPORTUNISTIC_CREDIT": 13}
    params = {
        "BUYOUT": (0.58, 0.26), "GROWTH": (0.52, 0.36), "VENTURE": (0.58, 0.58), "SECONDARIES": (0.43, 0.17),
        "DIRECT_LENDING": (0.23, 0.05), "MEZZANINE": (0.30, 0.09), "OPPORTUNISTIC_CREDIT": (0.40, 0.18),
    }
    vint_adj = {2010: 0.10, 2011: 0.09, 2012: 0.08, 2013: 0.06, 2014: 0.03, 2015: 0.0, 2016: 0.02, 2017: -0.02, 2018: -0.05, 2019: -0.03,
                2020: 0.03, 2021: -0.14, 2022: -0.08, 2023: -0.02, 2024: 0.0, 2025: 0.0}
    strategy_of = {k: (PC if k in ("DIRECT_LENDING", "MEZZANINE", "OPPORTUNISTIC_CREDIT") else PE) for k in params}
    as_ofs = [pd.Timestamp(f"{y}-12-31") for y in range(2014, 2026)] + [pd.Timestamp("2026-06-30")]
    rows = []
    for sub, (mu, sd) in params.items():
        is_pe = strategy_of[sub] == PE
        life = 9.0 if is_pe else 6.0
        for vintage in range(2010, 2026):
            adj = vint_adj[vintage] * (1.0 if is_pe else 0.3)
            recency = min(1.0, max(0.35, (2026 - vintage) / 6))  # recent vintages: fewer funds have reported yet
            n_peers = max(6, int(round(base_n[sub] * recency * rng.uniform(0.75, 1.25))))
            for p in range(n_peers):
                final_tvpi = math.exp(rng.normal(mu + adj, sd))
                peer_id = f"PEER-{sub[:3]}-{vintage}-{p:02d}"
                for a in as_ofs:
                    age = (a - pd.Timestamp(f"{vintage}-07-01")).days / 365.25
                    if age < 1.0:
                        continue
                    prog = min(age / life, 1.0)
                    early_drag = 0.10 * math.exp(-age) if is_pe else 0.02 * math.exp(-age)
                    tvpi = max(1 + (final_tvpi - 1) * prog ** 0.8 - early_drag + rng.normal(0, 0.03), 0.05)
                    drought = max(0.0, min(years_between("2022-07-01", a), 2.0)) * (0.55 if is_pe else 0.15)  # years of lost exit activity
                    age_eff = max(age - drought, 0.5)
                    prog_d = min(age_eff / life, 1.0)
                    dpi = tvpi * min(prog_d ** (1.8 if is_pe else 1.1), 1.0)
                    dur = max(min(0.5 * age, 5.0 if is_pe else 3.0), 0.6)
                    irr = tvpi ** (1 / dur) - 1
                    rows.append(dict(as_of_date=a.strftime("%Y-%m-%d"), strategy=strategy_of[sub], sub_strategy=sub, vintage_year=vintage, peer_fund_id=peer_id,
                                     net_irr=round(irr, 5), tvpi=round(tvpi, 4), dpi=round(dpi, 4), rvpi=round(tvpi - dpi, 4), source="SYNTHETIC_PEER_UNIVERSE"))
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------------------
# Fund calendar
# --------------------------------------------------------------------------------------
def fund_dates(f: dict, ctx: Ctx) -> dict:
    rng = ctx.rng
    y, m = f["close"]
    first_close = ctx.bday_on_or_after(pd.Timestamp(f"{y}-{m:02d}-{int(rng.integers(8, 22)):02d}"))
    final_close = ctx.bday_on_or_after(first_close + pd.DateOffset(months=int(f.get("close_months", 8)))) if f.get("close_months") else first_close
    t = f["terms"]
    ip_end = (first_close + pd.DateOffset(years=t["ip_years"])).normalize()
    term_end = (first_close + pd.DateOffset(years=t["term_years"])).normalize()
    return dict(first_close=first_close, final_close=final_close, ip_end=ip_end, term_end=term_end)


def set_dates(f: dict, first_close: pd.Timestamp, ctx: Ctx):
    t = f["terms"]
    f["first_close"] = ctx.bday_on_or_after(first_close)
    f["final_close"] = f["first_close"]
    f["ip_end"] = (f["first_close"] + pd.DateOffset(years=t["ip_years"])).normalize()
    f["term_end"] = (f["first_close"] + pd.DateOffset(years=t["term_years"])).normalize()


# --------------------------------------------------------------------------------------
# Private equity: deal planning
# --------------------------------------------------------------------------------------
PE_KIND_PARAMS = {
    #           budget share of deployable, beta pace, quality sd, fail prob, star prob, hold (years)
    "BUYOUT": dict(budget=0.70, pace=(1.3, 2.2), q_sd=0.07, fail=0.07, star=0.10, hold=4.6),
    "GROWTH": dict(budget=0.68, pace=(1.3, 2.2), q_sd=0.09, fail=0.12, star=0.10, hold=4.6),
    "VENTURE": dict(budget=0.48, pace=(1.2, 2.0), q_sd=0.15, fail=0.35, star=0.10, hold=6.0),
    "SECONDARIES": dict(budget=0.95, pace=(1.4, 2.0), q_sd=0.02, fail=0.02, star=0.08, hold=4.2),
}
VENTURE_SECTORS = {"Technology": 0.6, "Healthcare": 0.2, "Financial Services": 0.15, "Energy Transition": 0.05}
GROWTH_SECTORS = {"Technology": 0.45, "Healthcare": 0.2, "Financial Services": 0.15, "Business Services": 0.1, "Consumer": 0.1}
DEAL_LEADS = ["A. Chen", "J. Patel", "M. Garcia", "S. Okafor", "R. Novak", "K. Schmidt", "L. Tanaka", "D. Rossi", "E. Lindgren", "P. Mensah", "C. Dubois", "T. Brennan"]


def ipo_prob(d: pd.Timestamp, kind: str, sector: str) -> float:
    y = d.year + (d.month - 1) / 12
    if 2013 <= y < 2015.0:
        p = 0.14
    elif 2020.5 <= y < 2022.0:
        p = 0.24
    elif 2022.0 <= y < 2024.0:
        p = 0.0
    elif 2024.0 <= y < 2025.0:
        p = 0.04
    elif y >= 2025.0:
        p = 0.08
    else:
        p = 0.07
    if kind in ("GROWTH", "VENTURE") and sector == "Technology":
        p *= 1.5
    return p


def plan_exit(rng, kind, entry, failing, hold_mean):
    hold = max(rng.lognormal(math.log(hold_mean), 0.28), 1.6)
    if failing:
        hold = max(hold * 0.85, 2.0)
    ex = entry + pd.Timedelta(days=int(hold * 365.25))
    if not failing:
        if pd.Timestamp("2022-04-01") <= ex <= pd.Timestamp("2024-09-30") and rng.random() < 0.85:
            ex += pd.Timedelta(days=int(rng.uniform(1.0, 2.6) * 365.25))  # exit market shut: hold longer
        elif pd.Timestamp("2020-03-01") <= ex <= pd.Timestamp("2020-09-30"):
            ex += pd.Timedelta(days=int(rng.uniform(0.5, 1.0) * 365.25))
        elif pd.Timestamp("2022-01-01") <= ex < pd.Timestamp("2022-07-01") and rng.random() < 0.35:
            ex = pd.Timestamp("2021-10-01") + pd.Timedelta(days=int(rng.uniform(0, 85)))  # rushed to market before the window closed
    return ex


def plan_pe_deals(funds: dict, ctx: Ctx, used_names: set) -> list[dict]:
    rng = ctx.rng
    deals = []
    for fid, f in funds.items():
        if f["strategy"] != PE or not f["n_deals"]:
            continue
        kind = f["sub_strategy"]
        kp = PE_KIND_PARAMS[kind]
        n = f["n_deals"]
        deployable = f["size"] * (0.88 if kind != "SECONDARIES" else 0.92)
        weights = rng.dirichlet(np.full(n, 4.0))
        budget = deployable * kp["budget"]
        ip_days = (f["ip_end"] - f["first_close"]).days
        pace = f.get("pace", kp["pace"])
        par = funds.get(f.get("parallel")) if f.get("parallel") else None
        for k in range(n):
            frac = min(rng.beta(*pace), 0.97)
            entry = ctx.bday_on_or_after(f["first_close"] + pd.Timedelta(days=int(40 + frac * ip_days)))
            sector = pick_sector(rng, VENTURE_SECTORS if kind == "VENTURE" else GROWTH_SECTORS if kind == "GROWTH" else None)
            name, subsector = company_name(rng, sector, used_names, vc=kind in ("VENTURE", "GROWTH"))
            home = f["region"]
            country = pick_country(rng, home) if rng.random() < 0.9 else pick_country(rng, rng.choice([r for r in DEAL_REGIONS if r != home]))
            failing = rng.random() < kp["fail"]
            star = (not failing) and rng.random() < kp["star"]
            ticket = budget * weights[k]
            d = dict(company_id=f"C{fid[1:]}{k + 1:03d}", company_name=name, sector=sector, subsector=subsector, country=country, region=region_of(country),
                     ccy=f["ccy"], kind=kind, lead=fid, entry=entry, failing=failing, star=star, lead_ticket=ticket, k=k,
                     deal_lead=DEAL_LEADS[rng.integers(len(DEAL_LEADS))])
            d["exit_plan"] = plan_exit(rng, kind, entry, failing, kp["hold"])
            # holders: lead fund (+ parallel vehicle pro rata); co-invest added below
            segs = [dict(fund_id=fid, share=1.0, start=entry, end=None, role="LEAD")]
            if par is not None:
                lead_usd = f["size"] * fx_usd(ctx, f["ccy"], f["first_close"])
                par_usd = par["size"] * fx_usd(ctx, par["ccy"], par["first_close"])
                w_par = par_usd / (lead_usd + par_usd)
                segs = [dict(fund_id=fid, share=1 - w_par, start=entry, end=None, role="LEAD"), dict(fund_id=par["fund_id"], share=w_par, start=entry, end=None, role="PARALLEL")]
                d["fund_side_ticket"] = ticket / (1 - w_par)
            else:
                d["fund_side_ticket"] = ticket
            d["segments"] = segs
            # plan route
            if failing:
                d["route"] = "WRITE_OFF"
            elif kind == "SECONDARIES":
                d["route"] = "TAIL_SALE" if rng.random() < 0.35 else "FUND_WIND_DOWN"
            else:
                r = rng.random()
                pi = ipo_prob(d["exit_plan"], kind, sector) * (1.0 if ticket > 0.04 * f["size"] else 0.4)
                if r < pi:
                    d["route"] = "IPO"
                elif r < pi + (0.42 if kind == "BUYOUT" else 0.30):
                    d["route"] = "SPONSOR_TO_SPONSOR"
                else:
                    d["route"] = "TRADE_SALE"
            # add-ons (buy-and-build platforms) / follow-on rounds
            d["addons"], d["rounds"] = [], []
            platform_p = {"Business Services": 0.7, "Healthcare": 0.7, "Industrials": 0.5, "Technology": 0.45, "Financial Services": 0.5}.get(sector, 0.2)
            if kind in ("BUYOUT",) and not failing and rng.random() < platform_p:
                n_add = min(1 + rng.poisson(1.8), 6)
                span_end = min(d["exit_plan"], AS_OF) - pd.Timedelta(days=200)
                span = (span_end - entry).days - 150
                if span > 60:
                    d["addons"] = sorted(ctx.bday_on_or_after(entry + pd.Timedelta(days=150 + int(rng.uniform(0, 1) * span))) for _ in range(n_add))
                    d["platform"] = True
            if kind == "VENTURE":
                t_ = entry
                while True:
                    t_ = t_ + pd.Timedelta(days=int(rng.uniform(1.3, 2.4) * 365))
                    if t_ >= d["exit_plan"] or t_ > AS_OF or rng.random() > 0.8:
                        break
                    d["rounds"].append(ctx.bday_on_or_after(t_))
            elif kind == "GROWTH" and rng.random() < 0.35:
                d["rounds"].append(ctx.bday_on_or_after(entry + pd.Timedelta(days=int(rng.uniform(1.0, 2.5) * 365))))
            if entry > AS_OF - pd.Timedelta(days=20):
                continue
            deals.append(d)
    return deals


def attach_coinvest_and_cv(deals: list[dict], funds: dict, ctx: Ctx):
    rng = ctx.rng
    # ---- single-asset co-invest SPV: the largest 2021 software (else any) deal of Buyout Fund IV
    spv = next((f for f in funds.values() if f.get("spv_from")), None)
    spv_deal = None
    if spv is not None:
        cands = [d for d in deals if d["lead"] == spv["spv_from"] and d["entry"].year == 2021 and not d["failing"]]
        tech = [d for d in cands if d["sector"] == "Technology"]
        pool = tech or cands
        if pool:
            spv_deal = max(pool, key=lambda d: d["fund_side_ticket"])
            spv_deal["failing"], spv_deal["star"] = False, False
            co = spv["size"] * 0.85
            total = spv_deal["fund_side_ticket"] + co
            for s in spv_deal["segments"]:
                s["share"] *= spv_deal["fund_side_ticket"] / total
            spv_deal["segments"].append(dict(fund_id=spv["fund_id"], share=co / total, start=spv_deal["entry"], end=None, role="COINVEST"))
            spv_deal["equity_total"] = total
            set_dates(spv, spv_deal["entry"] - pd.Timedelta(days=24), ctx)
            spv["project"] = spv_deal["company_name"]
    # ---- pooled co-investment fund: the 7 largest Fund III / IV deals inside its investment period
    pool_f = next((f for f in funds.values() if f.get("coinvest_from")), None)
    if pool_f is not None:
        cands = [d for d in deals if d["lead"] in pool_f["coinvest_from"] and d is not spv_deal and d["kind"] == "BUYOUT"
                 and pool_f["first_close"] + pd.Timedelta(days=20) <= d["entry"] <= pool_f["ip_end"]]
        cands = sorted(cands, key=lambda d: -d["fund_side_ticket"])[:7]
        raw = np.array([0.4 * d["fund_side_ticket"] for d in cands])
        if len(raw):
            raw = raw * (0.80 * pool_f["size"] / raw.sum())
            for d, co in zip(cands, raw):
                co = min(co, 0.6 * d["fund_side_ticket"])
                total = d["fund_side_ticket"] + co
                for s in d["segments"]:
                    s["share"] *= d["fund_side_ticket"] / total
                d["segments"].append(dict(fund_id=pool_f["fund_id"], share=co / total, start=d["entry"], end=None, role="COINVEST"))
                d["equity_total"] = total
    for d in deals:
        d.setdefault("equity_total", d["fund_side_ticket"])
    # ---- continuation vehicle: Fund I's two best 2013-2014 deals are held and sold to the CV in 2023
    cv = next((f for f in funds.values() if f.get("cv_from")), None)
    if cv is not None:
        cv_date = ctx.bday_on_or_after(pd.Timestamp(cv["cv_date"]))
        src = [d for d in deals if d["lead"] == cv["cv_from"]]
        cands = sorted([d for d in src if d["entry"].year in (2013, 2014) and d["kind"] == "BUYOUT"], key=lambda d: -d["lead_ticket"])[:2]
        for d in cands:
            d["failing"], d["star"], d["route"] = False, True, "HOLD"
            d["exit_plan"] = None
            d["cv_date"] = cv_date
            d["segments"][0]["end"] = cv_date
            d["segments"].append(dict(fund_id=cv["fund_id"], share=1.0, start=cv_date, end=None, role="CV"))
            if not d["addons"]:
                d["addons"] = [ctx.bday_on_or_after(d["entry"] + pd.Timedelta(days=int(rng.uniform(400, 900))))]
            d["addons"] += [ctx.bday_on_or_after(cv_date + pd.Timedelta(days=int(rng.uniform(250, 700))))]
            d["addons"] = sorted(d["addons"])
            d["platform"] = True
        for d in src:  # every other Fund I deal is realised before the CV so Fund I can wind down
            if d in cands:
                continue
            if d["exit_plan"] > pd.Timestamp("2023-03-31"):
                d["exit_plan"] = pd.Timestamp("2021-04-01") + pd.Timedelta(days=int(rng.uniform(0, 700)))
                if d["route"] == "IPO":
                    d["route"] = "SPONSOR_TO_SPONSOR"
        set_dates(cv, cv_date - pd.Timedelta(days=10), ctx)
        cv["cv_deals"] = [d["company_id"] for d in cands]


# --------------------------------------------------------------------------------------
# Private equity: deal simulation (company path + sponsor-level events)
# --------------------------------------------------------------------------------------
def macro_growth(qe: pd.Timestamp, sector: str) -> float:
    k = qe.strftime("%Y-%m-%d")
    cyc = sector in CYCLICAL
    if k == "2020-06-30":
        return -0.60 if cyc else (-0.28 if sector in ("Business Services", "Healthcare") else -0.05)
    if k == "2020-09-30":
        return 0.35 if cyc else 0.14
    if k in ("2020-12-31", "2021-03-31"):
        return 0.20 if cyc else 0.05
    if "2021-06-30" <= k <= "2021-12-31":
        return 0.04
    if "2022-07-01" <= k <= "2023-12-31":
        return -0.06 if sector == "Technology" else (-0.03 if cyc else -0.01)
    return 0.0


def board_comment(rng, d, qe, yoy, margin, ebitda, prev_ebitda, nd, notes):
    yoy_txt = f"{yoy * 100:.1f}%" if yoy is not None else "n/a"
    lev = nd / ebitda if ebitda and ebitda > 0 else None
    pos = [
        f"Revenue grew {yoy_txt} year-over-year, ahead of the budget approved by the board.",
        "The commercial team signed several multi-year contracts with new enterprise customers.",
        "Pricing initiatives delivered meaningful gross margin improvement.",
        "Procurement savings and a shared-services programme are tracking ahead of the value creation plan.",
        "Net revenue retention remained above 110% and churn fell for the third consecutive quarter.",
    ]
    neg = [
        f"Revenue growth of {yoy_txt} was below plan as order intake slowed in key end markets.",
        "Customer churn increased and two of the top ten customers have put renewals under review.",
        "Input cost inflation and wage pressure compressed margins during the year.",
        "The CFO resigned and an interim replacement has been appointed while a search is under way.",
        "Liquidity is tight; management is in discussions with lenders regarding covenant flexibility.",
        "A key product launch has been delayed by two quarters due to regulatory review.",
    ]
    risks = ["customer concentration", "supply chain disruption", "cyber security", "regulatory change", "key person dependency", "FX exposure",
             "refinancing risk", "competitive pricing pressure", "integration of acquired businesses", "labour availability"]
    good = (yoy is not None and yoy > 0.05 and not d["failing"]) or (ebitda > prev_ebitda and not d["failing"])
    body = [f"{d['company_name']} ({d['subsector']})."]
    body += list(rng.choice(pos, 2, replace=False)) if good else list(rng.choice(neg, 2, replace=False))
    body += notes
    if qe.year in (2023, 2024) and nd > 0 and d["kind"] in ("BUYOUT", "GROWTH"):
        body.append("Cash interest expense rose sharply on the floating-rate unitranche as base rates increased; the board approved an interest rate cap on 60% of the term debt.")
    if qe.year == 2020 and d["sector"] in CYCLICAL:
        body.append("COVID-19 disruption: sites temporarily closed in Q2; the company drew its revolver as a precaution and repaid it in Q4.")
    if lev is not None:
        body.append(f"Net leverage stands at {lev:.1f}x LTM EBITDA with an EBITDA margin of {margin * 100:.1f}%.")
    body.append(f"Key risks discussed: {', '.join(rng.choice(risks, 2, replace=False))}.")
    body.append("The board approved the updated value creation plan." if good else "The board requested a revised operating plan and a 13-week cash flow forecast.")
    return dict(company_id=d["company_id"], document_type="BOARD_UPDATE", period_end_date=qe.strftime("%Y-%m-%d"), author="Portfolio Operations",
                title=f"{d['company_name']} - FY{qe.year} board update", body=" ".join(body), _date=qe)


def simulate_deal(d: dict, ctx: Ctx, used_names: set):
    rng = np.random.default_rng(ctx.seed * 1_000_033 + int(d["company_id"][1:]))  # per-deal stream: stable under tuning
    kind, sector, ccy = d["kind"], d["sector"], d["ccy"]
    sp = SECTORS[sector]
    entry = d["entry"]
    E = d["equity_total"]
    kp = PE_KIND_PARAMS[kind]
    star, failing = d["star"], d["failing"]
    M0 = anchor_at(BUYOUT_MULT, entry)
    V0 = anchor_at(VC_REV_MULT, entry)
    price_pct = 1.0
    if kind == "BUYOUT":
        own = rng.uniform(0.82, 0.95)
        x0 = M0 * sp["prem"] * math.exp(rng.normal(0, 0.07)) * (1.05 if star else 1.0)
        lev = anchor_at(LEVERAGE, entry) + {"Technology": 0.6, "Industrials": -0.4, "Consumer": -0.4, "Healthcare": 0.2}.get(sector, 0.0) + rng.normal(0, 0.35)
        lev = float(np.clip(lev, 3.0, min(7.5, x0 - 4.0)))
        basis = "EBITDA"
        m0 = sp["margin"] * rng.uniform(0.8, 1.05)
        m_target = m0 + rng.uniform(0.0, 0.03)
    elif kind == "GROWTH":
        own = rng.uniform(0.2, 0.45)
        x0 = M0 * sp["prem"] * 1.35 * math.exp(rng.normal(0, 0.10))
        lev = rng.uniform(0.0, 1.5)
        basis = "EBITDA"
        m0 = sp["margin"] * rng.uniform(0.6, 0.85)
        m_target = sp["margin"] * rng.uniform(0.85, 1.05)
    elif kind == "VENTURE":
        own = rng.uniform(0.08, 0.22)
        x0 = V0 * sp["rev_multiple"] / 5.0 * math.exp(rng.normal(0, 0.25))
        lev = 0.0
        basis = "REVENUE"
        m0 = rng.uniform(-0.6, -0.15)
        m_target = 0.15
    else:  # SECONDARIES: an LP interest in a third-party fund, valued on a look-through basis
        own = rng.uniform(0.02, 0.10)
        x0 = M0 * 0.95 * math.exp(rng.normal(0, 0.06))
        lev = rng.uniform(3.5, 5.0)
        basis = "EBITDA"
        m0 = sp["margin"] * rng.uniform(0.9, 1.1)
        m_target = m0 + 0.01
        price_pct = float(np.clip(anchor_at(SEC_PRICE, entry) * math.exp(rng.normal(0, 0.04)), 0.6, 1.02))
        gp = SPONSORS[rng.integers(len(SPONSORS))]
        d["underlying_fund"] = f"{gp} Fund {ROMAN[int(rng.integers(3, 9))]}"
        d["company_name"] = f"{d['underlying_fund']} (LP interest)"
        d["sponsor"] = gp
    equity_co = E / own / price_pct
    if basis == "EBITDA":
        ebitda0 = equity_co / max(x0 - lev, 2.0)
        nd0 = lev * ebitda0
        rev0 = ebitda0 / m0
    else:
        nd0 = -0.12 * equity_co  # net cash from the round
        rev0 = (equity_co + nd0) / x0
        ebitda0 = m0 * rev0
    alpha = float(np.clip(rng.normal(0, kp["q_sd"]), -2 * kp["q_sd"], 2 * kp["q_sd"]))
    if failing:
        alpha = -abs(alpha) - {"VENTURE": 0.30, "GROWTH": 0.14}.get(kind, 0.10)
    if star:
        alpha = abs(alpha) + (0.14 if kind == "VENTURE" else 0.035)
    if d.get("cv_date") is not None:
        alpha = float(np.clip(alpha, 0.02, 0.05))  # steady compounders, not lottery tickets
    g_base = sp["growth"] * (0.8 if kind == "BUYOUT" else 0.6 if kind == "SECONDARIES" else 1.0) + alpha + (0.03 if kind == "GROWTH" else 0.0)
    d.update(g_base=g_base, alpha=alpha, own0=own, x0=x0, lev0=lev, basis=basis, rev0=rev0, ebitda0=ebitda0, nd0=nd0, equity0=equity_co, price_pct=price_pct)

    events, path, comments = [], [], []
    events.append(dict(date=entry, type="INITIAL_INVESTMENT", amount=E, frac=0.0,
                       note=("Secondary purchase of LP interest at %.0f%% of reference NAV" % (price_pct * 100)) if kind == "SECONDARIES"
                       else ("Initial investment (%s)" % ("platform acquisition" if d.get("platform") else "control buyout" if kind == "BUYOUT" else "minority growth equity" if kind == "GROWTH" else "Series A/B preferred"))))
    rev, marg, nd, x_mark, u = rev0, m0, nd0, x0, 0.0
    cost = E
    entry_q = quarter_end_of(entry)
    addons = list(d.get("addons", []))
    rounds = list(d.get("rounds", []))
    recapped = False
    listed = False
    ipo_stages: list = []
    exited = False
    exit_plan = d.get("exit_plan")
    year_notes: list = []
    prev_ebitda = ebitda0
    round_letter = 0
    reserve_left = E * (0.8 if kind == "VENTURE" else 0.4)
    last_round_q = entry_q
    for qe in [q for q in ctx.quarter_ends if q >= entry_q]:
        qs = qe - pd.offsets.QuarterEnd(1)
        age = years_between(entry, qe)
        if qe > entry_q:
            g = g_base + macro_growth(qe, sector) + (0.55 * math.exp(-age / 2.0) if kind == "VENTURE" else 0.0)
            rev *= math.exp(g / 4 + sp["vol"] / 2 * rng.standard_normal())
            if basis == "EBITDA":
                marg += (m_target - marg) * 0.08 + 0.004 * rng.standard_normal() - (0.008 if failing else 0.0)
                if sector in ("Consumer", "Industrials") and "2022-04-01" <= qe.strftime("%Y-%m-%d") <= "2023-03-31":
                    marg -= 0.004
            else:
                marg = min(marg + (0.035 if not failing else -0.01) + 0.01 * rng.standard_normal(), m_target)
            ebitda = rev * marg
            if basis == "EBITDA":
                rate = max(rate_at(ctx.ref, "USD" if ccy == "USD" else "EUR", qe), 0.0) + (0.055 if kind != "SECONDARIES" else 0.045)
                interest = max(nd, 0.0) * rate
                fcf = (0.38 if not failing else 0.20) * ebitda - interest
                nd = max(nd - fcf / 4 * (0.85 if fcf > 0 else 1.0), 0.0)
            else:
                nd -= ebitda / 4  # cash burn
            u = 0.8 * u + rng.normal(0, 0.03)
            drift = (0.012 if star else 0.0) - (0.05 if failing else 0.0)
            if basis == "EBITDA":
                ratio = anchor_at(BUYOUT_MULT, qe) / M0
                if kind == "GROWTH":
                    ratio = ratio ** 0.3 * (anchor_at(VC_REV_MULT, qe - pd.Timedelta(days=90)) / V0) ** 0.7
                x_target = x0 * ratio * math.exp(u + drift * age)
            else:
                lagged = anchor_at(VC_REV_MULT, qe - pd.Timedelta(days=150))  # venture marks lag public markets
                x_target = x0 * (lagged / V0) * math.exp(u + drift * age - 0.06 * age)
            x_mark = 0.55 * x_mark + 0.45 * x_target
        ebitda = rev * marg

        def ev_now():
            return max(x_mark * (ebitda if basis == "EBITDA" else rev), 0.0)

        # ---- events in this quarter --------------------------------------------------
        for ad in [a for a in addons if qs < a <= qe and a <= AS_OF]:
            if exited or ebitda <= 0:
                continue
            a_ebitda = ebitda * rng.uniform(0.06, 0.22)
            a_mult = anchor_at(BUYOUT_MULT, ad) * rng.uniform(0.66, 0.85)
            price = a_ebitda * a_mult
            debt_share = 0.6 if nd / max(ebitda, 1) < 6.0 else 0.35
            eq_in = price * (1 - debt_share)
            a_name, _ = company_name(rng, sector, used_names)
            a_margin = sp["margin"] * rng.uniform(0.8, 1.0)
            rev_new = rev + a_ebitda / a_margin
            marg = (ebitda + a_ebitda) / rev_new
            rev = rev_new
            ebitda = rev * marg
            nd += price * debt_share
            cost += eq_in
            events.append(dict(date=ad, type="FOLLOW_ON_INVESTMENT", amount=eq_in, frac=0.0, note=f"Add-on acquisition of {a_name} at {a_mult:.1f}x EBITDA"))
            year_notes.append(f"Completed the add-on acquisition of {a_name} at {a_mult:.1f}x EBITDA, funded with incremental term debt and sponsor equity.")
            d.setdefault("addon_log", []).append(dict(date=ad, name=a_name, multiple=round(a_mult, 2), ebitda=a_ebitda))
        for rd in [r for r in rounds if qs < r <= qe and r <= AS_OF]:
            if exited:
                continue
            if failing and rd.year >= 2022:
                continue  # cannot raise: runway ends
            pre = max(ev_now() - nd, 1.0)
            raise_ = pre * rng.uniform(0.15, 0.35)
            inv_amt = min(raise_ * min(own * rng.uniform(1.0, 1.6), 0.7), max(reserve_left, 0.0))
            if inv_amt < 0.02 * E:
                continue
            reserve_left -= inv_amt
            own = (own * pre + inv_amt) / (pre + raise_)
            nd -= raise_
            cost += inv_amt
            round_letter += 1
            down = anchor_at(VC_REV_MULT, rd) < 0.75 * anchor_at(VC_REV_MULT, d["entry"])
            label = ("Series " + "CDEFGH"[min(round_letter - 1, 5)]) if kind == "VENTURE" else "Follow-on growth round"
            events.append(dict(date=rd, type="FOLLOW_ON_INVESTMENT", amount=inv_amt, frac=0.0,
                               note=f"{label} ({'down round, ' if down else ''}pre-money {pre / 1e6:,.0f}m, pro-rata plus)"))
            last_round_q = qe
        if (kind == "BUYOUT" and not recapped and not failing and not exited and age >= 2.0 and qe.year in RECAP_YEARS and ebitda > 0
                and nd / ebitda <= d["lev0"] - 1.0 and rng.random() < 0.14 and qe <= AS_OF):
            new_lev = min(d["lev0"], anchor_at(LEVERAGE, qe))
            add_debt = (new_lev - nd / ebitda) * ebitda
            if add_debt > 0:
                rd = ctx.random_bday_in_quarter(qe, 0.3, 0.8, rng)
                div = add_debt * 0.98 * own
                nd += add_debt
                recapped = True
                events.append(dict(date=rd, type="DIVIDEND", amount=div, frac=0.0, note=f"Dividend recapitalisation (re-levered to {new_lev:.1f}x EBITDA)"))
                year_notes.append(f"Completed a dividend recapitalisation, re-levering to {new_lev:.1f}x and returning capital to shareholders.")
        if kind == "SECONDARIES" and not exited and age >= 0.75:
            k = qe.strftime("%Y-%m-%d")
            r_ = 0.03 if "2020-04-01" <= k <= "2020-09-30" else 0.06 if "2022-07-01" <= k <= "2024-06-30" else 0.10 if k >= "2024-07-01" else 0.16
            f_ = min(r_ / 4 * rng.uniform(0.4, 1.6), 0.25)
            dist = own * max(ev_now() - nd, 0) * f_
            if dist > 0:
                rev *= 1 - f_
                ebitda = rev * marg
                nd *= 1 - f_
                cost *= 1 - f_
                events.append(dict(date=ctx.random_bday_in_quarter(qe, 0.2, 0.9, rng), type="PARTIAL_REALIZATION", amount=dist, frac=f_,
                                   note=f"Distribution from {d['underlying_fund']} (underlying realisations)"))
        if d.get("cv_date") is not None and qs < d["cv_date"] <= qe:
            price = own * max(ev_now() - nd, 0) * 0.985
            events.append(dict(date=d["cv_date"], type="CV_TRANSFER", amount=price, frac=1.0, note="GP-led continuation vehicle transfer (priced at 98.5% of NAV)"))
            d["cv_price"] = price
            year_notes.append("The company was transferred to Halcyon Crest Continuation Fund I in a GP-led secondary led by third-party secondary investors.")
        for st in [s for s in ipo_stages if qs < s["date"] <= qe and s["date"] <= AS_OF and not s.get("done")]:
            st["done"] = True
            eq = max(ev_now() - nd, 0)
            last = st is ipo_stages[-1]
            frac = 1.0 if last else st["frac"]
            amt = own * eq * frac * 0.975
            events.append(dict(date=st["date"], type="FULL_REALIZATION" if last else "PARTIAL_REALIZATION", amount=amt, frac=frac,
                               note="IPO sell-down: final block trade" if last else "IPO sell-down: follow-on secondary offering after lock-up expiry"))
            own *= 1 - frac
            if last:
                exited = True
                d["exit_date"] = st["date"]
        if not exited and exit_plan is not None and qs < exit_plan <= qe and exit_plan <= AS_OF and not listed:
            ed = ctx.bday_on_or_after(exit_plan)
            eq = max(ev_now() - nd, 0)
            route = d["route"]
            if route == "WRITE_OFF":
                events.append(dict(date=ed, type="WRITE_OFF", amount=own * eq * 0.2, frac=1.0,
                                   note="Written off: equity impaired, lenders took control in a restructuring" if basis == "EBITDA" else "Written off: company wound down after failing to raise"))
                exited = True
            elif route == "IPO":
                frac = rng.uniform(0.2, 0.3)
                amt = own * eq * frac * 0.95
                events.append(dict(date=ed, type="PARTIAL_REALIZATION", amount=amt, frac=frac, note="IPO: secondary shares sold at listing"))
                own *= 1 - frac
                listed = True
                ipo_stages = [dict(date=ctx.bday_on_or_after(ed + pd.Timedelta(days=int(rng.uniform(190, 260)))), frac=rng.uniform(0.4, 0.55)),
                              dict(date=ctx.bday_on_or_after(ed + pd.Timedelta(days=int(rng.uniform(380, 560)))), frac=1.0)]
                year_notes.append("The company completed its IPO; the sponsor sold a minority of its shares at listing and is subject to a 180-day lock-up.")
            else:
                prem = rng.uniform(0.90, 0.97) if kind == "SECONDARIES" and route == "TAIL_SALE" else rng.uniform(1.00, 1.10)
                exit_ev = ev_now() * prem
                gross = own * max(exit_ev - nd, 0) * 0.98
                mip = 0.08 * max(gross - cost, 0) if kind in ("BUYOUT", "GROWTH") else 0.0
                if route == "SPONSOR_TO_SPONSOR":
                    buyer = SPONSORS[rng.integers(len(SPONSORS))]
                    note = f"Sale to {buyer} (sponsor-to-sponsor)"
                    d["buyer"] = buyer
                    d["exit_info"] = dict(date=ed, ebitda=ebitda, ev_mult=exit_ev / max(ebitda, 1), sponsor=buyer)
                elif route == "TRADE_SALE":
                    note = f"Sale to strategic acquirer {STRATEGICS[rng.integers(len(STRATEGICS))]}"
                elif route == "TAIL_SALE":
                    note = "Tail-end interest sold in the secondary market"
                else:
                    note = "Final distribution on wind-down of the underlying fund"
                events.append(dict(date=ed, type="FULL_REALIZATION", amount=gross - mip, frac=1.0, note=note))
                exited = True
            d["exit_date"] = ed
        # failing companies that run out of road before their planned exit
        if failing and not exited and qe > entry_q and age > 1.5 and qe <= AS_OF:
            dead = (basis == "REVENUE" and nd > 0) or (basis == "EBITDA" and ev_now() - nd < 0.05 * equity_co)
            if dead and rng.random() < 0.5:
                ed = ctx.random_bday_in_quarter(qe, 0.3, 0.9, rng)
                events.append(dict(date=ed, type="WRITE_OFF", amount=own * max(ev_now() - nd, 0) * 0.2, frac=1.0,
                                   note="Written off: company wound down after failing to raise" if basis == "REVENUE" else "Written off: equity impaired, lenders took control in a restructuring"))
                exited = True
                d["exit_date"] = ed
        ev = ev_now()
        equity = max(ev - nd, 0.0)
        signed = (not exited and not listed and exit_plan is not None and d["route"] not in ("WRITE_OFF", "IPO")
                  and qe < exit_plan <= qe + pd.offsets.QuarterEnd(1) and exit_plan <= AS_OF)
        if listed:
            method, mark = "QUOTED_PRICE", 1.0
        elif kind == "SECONDARIES":
            method, mark = "REPORTED_NAV", 1.0
        elif signed:
            method, mark = "EXIT_PRICE", 1.03
        elif (qe - entry_q).days < 200 or (kind == "VENTURE" and (qe - last_round_q).days < 200) or (d.get("cv_date") is not None and 0 <= (qe - d["cv_date"]).days < 100):
            method, mark = "RECENT_TRANSACTION", 1.0
        else:
            method, mark = ("MARKET_COMPARABLES" if rng.random() < 0.7 else "DCF"), (0.96 if kind != "VENTURE" else 1.0)
        path.append(dict(qe=qe, rev=rev, ebitda=ebitda, nd=nd, ev=ev, equity=equity, x=x_mark, own=own, method=method, mark=mark, held=not exited))
        # board commentary at Q4 (not for LP interests)
        if qe.month == 12 and qe > entry_q and kind != "SECONDARIES" and qe <= AS_OF:
            yoy = (rev / path[-5]["rev"] - 1) if len(path) >= 5 else None
            comments.append(board_comment(rng, d, qe, yoy, marg, ebitda, prev_ebitda, nd, year_notes))
            year_notes = []
            prev_ebitda = ebitda
        if exited:
            break
    d["events"], d["path"], d["comments"] = events, path, comments
    d["listed"] = listed
    return d


def process_holders(d: dict, ctx: Ctx, funds: dict, inv_seq: dict, out: dict, fund_ev: dict):
    """Slice a deal into each holder fund's investment, transactions, valuations and fund-engine events."""
    rng = ctx.rng
    dccy = d["ccy"]
    path = d["path"]
    for seg in d["segments"]:
        f = funds[seg["fund_id"]]
        fid, hccy, share = f["fund_id"], f["ccy"], seg["share"]
        inv_seq[fid] = inv_seq.get(fid, 0) + 1
        inv_id = f"INV-{fid}-{inv_seq[fid]:03d}"
        seg["inv_id"] = inv_id
        start, end = seg["start"], seg["end"]
        start_q = quarter_end_of(start)
        # entry metrics at the segment start (company level, converted to the holder currency)
        if seg["role"] == "CV":
            p = next(x for x in path if x["qe"] >= start_q)
            ev0, nd0, rev0, ebitda0, x0 = p["ev"], p["nd"], p["rev"], p["ebitda"], p["x"]
            own0 = p["own"] * share
            eq0 = ev0 - nd0
        else:
            ev0 = d["equity0"] + d["nd0"]
            nd0, rev0, ebitda0, x0, eq0 = d["nd0"], d["rev0"], d["ebitda0"], d["x0"], d["equity0"]
            own0 = d["own0"] * share
        c = lambda a, dt: convert(ctx, a, dccy, hccy, dt)  # noqa: E731
        deal_type = {"COINVEST": "CO_INVESTMENT", "CV": "CONTINUATION_VEHICLE"}.get(seg["role"]) or (
            "LP_INTEREST_PURCHASE" if d["kind"] == "SECONDARIES" else "CONTROL" if d["kind"] == "BUYOUT" else "MINORITY")
        out["investments"].append(dict(
            investment_id=inv_id, fund_id=fid, company_id=d["company_id"], investment_date=start.strftime("%Y-%m-%d"),
            security_type=("LP_INTEREST" if d["kind"] == "SECONDARIES" else "COMMON_EQUITY" if d["kind"] == "BUYOUT" else "PREFERRED_EQUITY"), deal_type=deal_type,
            initial_ownership_pct=round(own0, 4), entry_enterprise_value=round(c(ev0, start), 2), entry_equity_value=round(c(eq0, start), 2),
            entry_net_debt=round(c(nd0, start), 2), entry_revenue_ltm=round(c(rev0, start), 2), entry_ebitda_ltm=round(c(ebitda0, start), 2),
            entry_multiple=round(x0, 3), valuation_basis=d["basis"], deal_lead=d["deal_lead"], currency=hccy))
        seq = 0
        cost = 0.0
        ev_f = fund_ev.setdefault(fid, dict(invest=[], proceed=[], nav={}, cost={}))

        def txn(dt, ttype, amt, note):
            nonlocal seq
            seq += 1
            out["txns"].append(dict(transaction_id=f"{inv_id}-T{seq:03d}", investment_id=inv_id, fund_id=fid, transaction_date=dt.strftime("%Y-%m-%d"),
                                    transaction_type=ttype, amount=round(max(amt, 0.0), 2), currency=hccy, note=note))

        seg_events = []
        for e in d["events"]:
            if e["type"] == "CV_TRANSFER":
                if end is not None and e["date"] == end:
                    seg_events.append(dict(e, type="FULL_REALIZATION", note=f"Sale to {funds[[s for s in d['segments'] if s['role'] == 'CV'][0]['fund_id']]['fund_name']} (GP-led continuation vehicle)"))
                elif seg["role"] == "CV" and e["date"] == start:
                    seg_events.append(dict(e, type="INITIAL_INVESTMENT", note=f"Acquisition from {funds[d['lead']]['fund_name']} (GP-led continuation vehicle)"))
                continue
            if e["type"] == "INITIAL_INVESTMENT" and seg["role"] == "CV":
                continue
            if e["date"] < start or (end is not None and e["date"] > end):
                continue
            seg_events.append(e)
        seg_events.sort(key=lambda e: e["date"])
        ei = 0
        closed = False
        for p in path:
            qe = p["qe"]
            if qe < start_q:
                continue
            while ei < len(seg_events) and seg_events[ei]["date"] <= qe:
                e = seg_events[ei]
                ei += 1
                amt = c(e["amount"] * share, e["date"])
                if e["type"] in ("INITIAL_INVESTMENT", "FOLLOW_ON_INVESTMENT"):
                    txn(e["date"], e["type"], amt, e["note"])
                    cost += amt
                    ev_f["invest"].append((e["date"], amt))
                elif e["type"] == "DIVIDEND":
                    txn(e["date"], "DIVIDEND", amt, e["note"])
                    ev_f["proceed"].append((e["date"], amt, "DIVIDEND"))
                else:
                    released = cost * e["frac"]
                    txn(e["date"], e["type"], amt, e["note"])
                    cost -= released
                    if amt > 0:
                        ev_f["proceed"].append((e["date"], min(amt, released), "PRINCIPAL"))
                        if amt > released:
                            ev_f["proceed"].append((e["date"], amt - released, "GAIN"))
                    if e["frac"] >= 1.0:
                        closed = True
            if closed or not p["held"] or (end is not None and qe >= quarter_end_of(end)):
                ev_f["nav"][qe] = ev_f["nav"].get(qe, 0.0)
                break
            fv_d = share * p["own"] * p["equity"] * p["mark"]
            fv = c(fv_d, qe)
            ev_f["nav"][qe] = ev_f["nav"].get(qe, 0.0) + fv
            ev_f["cost"][qe] = ev_f["cost"].get(qe, 0.0) + cost
            out["vals"].append(dict(investment_id=inv_id, valuation_date=qe.strftime("%Y-%m-%d"), fair_value=round(fv, 2), cost_basis=round(cost, 2),
                                    ownership_pct=round(share * p["own"], 5), enterprise_value=round(c(p["ev"], qe), 2), net_debt=round(c(p["nd"], qe), 2),
                                    equity_value=round(c(p["equity"], qe), 2), valuation_multiple=round(p["x"], 3),
                                    valuation_metric=("EV/EBITDA" if d["basis"] == "EBITDA" else "EV/REVENUE"), valuation_method=p["method"],
                                    currency=hccy, version=1, reported_at=(qe + pd.Timedelta(days=int(rng.integers(40, 70)))).strftime("%Y-%m-%d %H:%M:%S")))
    # company master, financials, board commentary (once per company)
    sp = SECTORS[d["sector"]]
    desc = (f"{d['company_name']} is a {d['subsector']} business in the {d['sector'].lower()} sector, headquartered in {d['country']}."
            if d["kind"] != "SECONDARIES" else
            f"Secondary purchase of an LP interest in {d['underlying_fund']}, a buyout fund managed by {d['sponsor']}; valued on the GP-reported NAV (look-through portfolio metrics).")
    if d.get("platform"):
        desc += " Buy-and-build platform."
    out["companies"].append(dict(company_id=d["company_id"], company_name=d["company_name"], sector=d["sector"], sector_code=sp["code"], country_code=d["country"],
                                 region=d["region"], currency=dccy,
                                 founded_year=int(d["entry"].year - (rng.integers(8, 45) if d["kind"] in ("BUYOUT", "SECONDARIES") else rng.integers(2, 9))),
                                 business_description=desc, website=f"https://www.{d['company_name'].split()[0].lower()}.example"))
    for p in path:
        rev = p["rev"]
        out["fins"].append(dict(company_id=d["company_id"], period_end_date=p["qe"].strftime("%Y-%m-%d"),
                                reported_date=(p["qe"] + pd.Timedelta(days=int(rng.integers(30, 55)))).strftime("%Y-%m-%d"),
                                revenue_ltm=round(rev, 2), ebitda_ltm=round(p["ebitda"], 2), net_debt=round(p["nd"], 2), cash_balance=round(max(rev * 0.06, 0), 2),
                                capex_ltm=round(rev * rng.uniform(0.02, 0.06), 2), employees=int(max(rev, 1e6) / rng.uniform(180e3, 320e3)), currency=dccy,
                                reporting_basis="LTM"))
    for cm in d["comments"]:
        holder = next((s for s in d["segments"] if s["start"] <= cm["_date"] and (s["end"] is None or cm["_date"] <= s["end"]) and s["role"] in ("LEAD", "CV")),
                      d["segments"][0])
        row = {k: v for k, v in cm.items() if k != "_date"}
        row["investment_id"] = holder["inv_id"]
        row["document_id"] = f"DOC-{holder['inv_id']}-{cm['_date'].year}"
        out["docs"].append(row)


# --------------------------------------------------------------------------------------
# Private credit: borrower paths (obligor level) and facilities (lender level)
# --------------------------------------------------------------------------------------
DL_SECTORS = {"Technology": 0.25, "Healthcare": 0.2, "Business Services": 0.22, "Industrials": 0.13, "Consumer": 0.08, "Financial Services": 0.08,
              "Energy Transition": 0.02, "Media & Telecom": 0.02}
RECOVERY = {"REVOLVER": (0.80, 0.10), "FIRST_LIEN": (0.68, 0.13), "UNITRANCHE": (0.62, 0.14), "SECOND_LIEN": (0.32, 0.15), "MEZZANINE": (0.18, 0.12)}
TYPE_SPREAD_ADJ = {"UNITRANCHE": 0, "FIRST_LIEN_TERM_LOAN": -75, "DELAYED_DRAW_TERM_LOAN": 0, "REVOLVER": -25, "SECOND_LIEN_TERM_LOAN": 300, "RESCUE_FINANCING": 350}
RATING_SPREAD_ADJ = {1: -75, 2: -25, 3: 0, 4: 250, 5: 650}


def credit_stress(qe: pd.Timestamp) -> float:
    k = qe.strftime("%Y-%m-%d")
    return {"2020-06-30": 2.0, "2020-09-30": 1.4, "2020-12-31": 0.6}.get(k, 0.95 if "2023-01-01" <= k <= "2024-06-30" else 0.4 if "2024-07-01" <= k <= "2024-12-31" else 0.0)


def prepay_hazard(qe: pd.Timestamp, rating: int) -> float:
    k = qe.strftime("%Y-%m-%d")
    if "2022-07-01" <= k <= "2023-12-31":
        base = 0.015
    elif "2021-01-01" <= k <= "2021-12-31":
        base = 0.09
    elif "2024-01-01" <= k <= "2025-12-31":
        base = 0.08
    elif "2020-04-01" <= k <= "2020-12-31":
        base = 0.01
    else:
        base = 0.055
    return base if rating <= 2 else base * 0.5 if rating == 3 else 0.005


def simulate_borrower_path(b: dict, ctx: Ctx):
    """Obligor-level quarterly path shared by every facility lent to the borrower (by any fund)."""
    rng = np.random.default_rng(ctx.seed * 1_000_003 + int(b["borrower_id"][1:]))
    ccy, sector = b["currency"], b["sector"]
    cyc = sector in CYCLICAL
    ebitda = b["ebitda0"]
    debt = b["lev0"] * ebitda
    maturity = b["maturity"]
    max_cov, min_icr = b["max_lev_cov"], b["min_icr_cov"]
    quality = b["quality"]
    growth = 0.05 + 0.035 * quality + b.get("growth_adj", 0.0)
    status = b.get("initial_status", "PERFORMING")
    toggle_left, toggled, repriced, ext_count = 0, False, False, 0
    rec_q, restructured = None, False
    exit_date = b["start"] + pd.Timedelta(days=int(rng.lognormal(math.log(4.6), 0.3) * 365.25)) if b["sponsor"] else None
    path = {}
    qes = [q for q in ctx.quarter_ends if q >= b["start_q"]]
    for i, qe in enumerate(qes):
        qs = qe - pd.offsets.QuarterEnd(1)
        k = qe.strftime("%Y-%m-%d")
        ev = []
        base = max(rate_at(ctx.ref, "USD" if ccy == "USD" else "EUR", qe), 0.0)
        if i > 0 and status in OPEN:
            shock = rng.normal(0, 0.045)
            if k == "2020-06-30":
                shock -= 0.18 if cyc else 0.08 if sector == "Business Services" else 0.03
            if k == "2021-03-31" and cyc:
                shock += 0.10
            if "2022-07-01" <= k <= "2023-06-30" and cyc:
                shock -= 0.015
            if status == "NON_ACCRUAL":
                shock -= 0.02
            ebitda *= math.exp(growth / 4 + shock)
        floor = 0.0075 if ccy == "USD" else 0.0
        cash_rate = max(base, floor) + b["path_spread"] - (0.03 if toggle_left > 0 else 0.0)
        interest = debt * cash_rate
        if i > 0 and status in ("PERFORMING", "WATCHLIST"):
            fcf = 0.5 * max(ebitda, 0) - interest
            debt = max(debt - 0.35 * max(fcf, 0) / 4 + max(-fcf, 0) / 4 + (debt * 0.03 / 4 if toggle_left > 0 else 0.0), 0.2 * max(ebitda, 1.0))
            interest = debt * cash_rate
        lev = debt / max(ebitda, 1.0)
        icr = ebitda / max(interest, 1.0)
        age = years_between(b["start"], qe)
        cov_now = (max_cov - min(int(age), 3) * 0.25) if max_cov else None
        headroom = (cov_now - lev) / cov_now if cov_now else None
        rating = rating_from(lev, icr, headroom)
        test = None
        if i > 0 and status in ("PERFORMING", "WATCHLIST"):
            if not b["cov_lite"]:
                lev_b, icr_b = lev > cov_now, icr < min_icr
                waived = False
                if lev_b or icr_b:
                    r = rng.random()
                    post = k >= "2022-07-01"
                    if r < (0.30 if post else 0.5):
                        ev.append(("COVENANT_WAIVER", dict(fee=0.0025)))
                        waived = True
                    elif r < (0.85 if post else 0.8):
                        new_cov = round(lev * 1.2 + 0.5, 2)
                        new_icr = round(max(1.0, min(min_icr, icr * 0.85)), 2)
                        ev.append(("COVENANT_RESET", dict(fee=0.005, step=50, new_cov=new_cov, old_cov=round(cov_now, 2), new_icr=new_icr)))
                        max_cov = new_cov + min(int(age), 3) * 0.25
                        min_icr = new_icr
                        waived = True
                test = dict(cov=cov_now, lev=lev, min_icr=min_icr if not ev or ev[-1][0] != "COVENANT_RESET" else b["min_icr_cov"], icr=icr,
                            lev_b=lev_b, icr_b=icr_b, waived=waived)
            if b.get("transition_date") is not None and qs < b["transition_date"] <= qe:
                ev.append(("BENCHMARK_TRANSITION", dict(csa=b["csa"], date=b["transition_date"])))
            if toggle_left > 0:
                toggle_left -= 1
                if toggle_left == 0:
                    ev.append(("PIK_TOGGLE_END", {}))
            elif "2022-12-31" <= k <= "2025-06-30" and icr < 1.6 and not toggled and rng.random() < 0.30:
                n_q = int(rng.integers(4, 9))
                toggle_left, toggled = n_q, True
                ev.append(("PIK_TOGGLE", dict(bps=int(rng.choice([200, 250, 300, 350])), premium=50, quarters=n_q, fee=0.0025)))
            if "2024-01-01" <= k <= "2025-12-31" and rating <= 2 and age >= 1 and not repriced and rng.random() < 0.10:
                ev.append(("REPRICING", dict(bps=-int(rng.choice([25, 50, 50, 75])))))
                repriced = True
            inc_p = 0.06 if k[:4] in ("2021", "2024", "2025") else 0.03
            if b["sponsor"] and rating <= 2 and age >= 0.5 and rng.random() < inc_p:
                pct = rng.uniform(0.12, 0.30)
                ev.append(("INCREMENTAL", dict(pct=pct, fee=0.01)))
                debt *= 1 + pct * 0.6
                ebitda *= 1 + pct * 0.55
            logit = -6.9 + 0.75 * (lev - 6.0) + 1.2 * max(0.0, 1.25 - icr) - 0.5 * quality + credit_stress(qe) + (0.5 if b["opp"] else 0.0)
            hz = 1 / (1 + math.exp(-logit))
            q_to_mat = (quarter_end_of(maturity) - qe).days / 91.3
            if rng.random() < hz:
                status = "NON_ACCRUAL"
                rec_q = qe + pd.offsets.QuarterEnd(int(rng.integers(2, 6)))
                restructured = rng.random() < 0.45
                ev.append(("DEFAULT", {}))
            elif q_to_mat <= 3:
                if rating <= 2 or (rating == 3 and rng.random() < 0.6):
                    ev.append(("PAYOFF", dict(kind="REFINANCING")))
                    status = "REPAID"
                elif k >= "2022-06-30" and ext_count < 2 and rng.random() < 0.8:
                    yrs = int(rng.choice([1, 2, 2, 3]))
                    new_mat = maturity + pd.DateOffset(years=yrs)
                    ev.append(("MATURITY_EXTENSION", dict(old=maturity, new=new_mat, step=50, fee=0.005)))
                    maturity = new_mat
                    ext_count += 1
                elif q_to_mat <= 0:
                    if rating >= 5:
                        status = "NON_ACCRUAL"
                        rec_q = qe + pd.offsets.QuarterEnd(int(rng.integers(2, 6)))
                        restructured = rng.random() < 0.5
                        ev.append(("DEFAULT", {}))
                    else:
                        ev.append(("PAYOFF", dict(kind="MATURITY")))
                        status = "REPAID"
            elif "2023-01-01" <= k <= "2025-12-31" and q_to_mat <= 8 and rating >= 3 and ext_count == 0 and rng.random() < 0.10:
                yrs = int(rng.choice([1, 2, 2, 3]))
                new_mat = maturity + pd.DateOffset(years=yrs)
                ev.append(("MATURITY_EXTENSION", dict(old=maturity, new=new_mat, step=int(rng.choice([25, 50, 75])), fee=0.005)))
                maturity = new_mat
                ext_count += 1
            elif age >= 1.0:
                ph = prepay_hazard(qe, rating)
                if exit_date is not None and qe >= exit_date and rating <= 3:
                    ph = max(ph, 0.35)  # sponsor sells the company: loan repaid at change of control
                if b["opp"] and rating <= 3:
                    ph = max(ph, 0.10)
                if rng.random() < ph:
                    ev.append(("PAYOFF", dict(kind="PREPAYMENT")))
                    status = "REPAID"
            if status in ("PERFORMING", "WATCHLIST"):
                status = "WATCHLIST" if rating >= 4 else "PERFORMING"
        elif status == "NON_ACCRUAL" and rec_q is not None and qe >= rec_q:
            ev.append(("RESOLUTION", dict(restructured=restructured)))
            status = "RESOLVED_RESTRUCTURED" if restructured else "RESOLVED_LOSS"
        if status == "NON_ACCRUAL":
            rating = 5
        path[qe] = dict(status=status, rating=rating, lev=lev, icr=icr, ebitda=ebitda, debt=debt, interest=interest, maturity=maturity, events=ev, test=test,
                        default_q=None)
        if status in ("REPAID", "RESOLVED_RESTRUCTURED", "RESOLVED_LOSS"):
            break
    dq = None
    for qe in sorted(path):
        if any(e[0] == "DEFAULT" for e in path[qe]["events"]):
            dq = qe
        path[qe]["default_q"] = dq
    b["path"] = path
    b["final_maturity"] = maturity


def new_borrower(ctx: Ctx, cstate: dict, f: dict, orig: pd.Timestamp, ftype: str, used_names: set, overlap: dict | None = None, budget: float = 0.0, rng=None):
    rng = rng or ctx.rng
    sub = f["sub_strategy"]
    cstate["seq"] += 1
    bid = f"B{cstate['seq']:04d}"
    opp = sub == "OPPORTUNISTIC_CREDIT"
    if overlap is not None:
        sector, name, country, sponsor = overlap["sector"], overlap["company_name"] + " Holdings", overlap["country"], overlap["sponsor"]
        quality = rng.normal(0.3, 0.8)
    else:
        sector = pick_sector(rng, DL_SECTORS)
        nm, _ = company_name(rng, sector, used_names)
        name = nm + rng.choice([" Holdings", " Group", " Inc.", " LLC", " Topco", " Intermediate"])
        country = pick_country(rng, f["region"])
        sp_p = {"DIRECT_LENDING": 0.92, "MEZZANINE": 0.75, "OPPORTUNISTIC_CREDIT": 0.45}[sub]
        sponsor = SPONSORS[rng.integers(len(SPONSORS))] if rng.random() < sp_p else None
        quality = rng.normal(0, 1) - (0.6 if ftype == "RESCUE_FINANCING" else 0.0) + (0.5 if ftype == "DISTRESSED_PURCHASE" else 0.0)
    cyc_adj = (anchor_at(LEVERAGE, orig) - 5.5) * 0.6
    if ftype == "UNITRANCHE":
        lev_tranche = rng.uniform(5.0, 6.25) + cyc_adj + (0.5 if sector == "Technology" and 2020 <= orig.year <= 2022 else 0.0)
        lev0, path_spread = lev_tranche, 0.06
    elif ftype == "FIRST_LIEN_TERM_LOAN":
        lev_tranche = rng.uniform(4.0, 5.25) + cyc_adj
        lev0, path_spread = lev_tranche + rng.uniform(0.0, 1.0), 0.055
    elif ftype in ("MEZZANINE_NOTE", "SECOND_LIEN_TERM_LOAN"):
        senior = rng.uniform(4.0, 5.0) + cyc_adj
        lev_tranche = rng.uniform(1.25, 2.25)
        lev0, path_spread = senior + lev_tranche, 0.068
    elif ftype == "RESCUE_FINANCING":
        lev_tranche = rng.uniform(2.0, 3.5)
        lev0, path_spread = rng.uniform(6.0, 8.0), 0.075
    else:  # DISTRESSED_PURCHASE
        lev_tranche = rng.uniform(4.0, 6.0)
        lev0, path_spread = rng.uniform(6.5, 8.5), 0.065
    lev0 = float(max(lev0, 3.0))
    if overlap is not None:
        ebitda0 = overlap["ebitda"]
        ev_mult = overlap["ev_mult"]
    else:
        share = rng.uniform(0.25, 0.8) if sub == "DIRECT_LENDING" else rng.uniform(0.15, 0.5)
        ebitda0 = float(np.clip(budget / share / max(lev_tranche, 1.0), 6e6, 300e6))
        ev_mult = anchor_at(BUYOUT_MULT, orig) * SECTORS[sector]["prem"] * rng.uniform(0.88, 1.12)
    tenor = {"UNITRANCHE": 6, "FIRST_LIEN_TERM_LOAN": 6, "MEZZANINE_NOTE": 8, "SECOND_LIEN_TERM_LOAN": 7, "RESCUE_FINANCING": 4, "DISTRESSED_PURCHASE": 3}[ftype]
    tenor += int(rng.integers(0, 2))
    maturity = ctx.bday_on_or_after(orig + pd.DateOffset(years=tenor))
    big = ebitda0 > 75e6
    cov_lite = rng.random() < (0.35 if big and 2020 <= orig.year <= 2022 else 0.08) if ftype in ("UNITRANCHE", "FIRST_LIEN_TERM_LOAN") else False
    max_cov = None if cov_lite else round(lev0 * 1.30 + 0.25, 2)
    min_icr = None if cov_lite else (2.0 if orig.year <= 2021 else 1.5 if orig.year <= 2023 else 1.75) if ftype in ("UNITRANCHE", "FIRST_LIEN_TERM_LOAN") else 1.5
    if min_icr is not None and ftype in ("RESCUE_FINANCING", "DISTRESSED_PURCHASE"):
        min_icr = 1.0
    ccy = f["ccy"]
    libor = ccy == "USD" and orig < pd.Timestamp("2021-12-01")
    b = dict(borrower_id=bid, borrower_name=name, sector=sector, country=country, currency=ccy, sponsor=sponsor, ebitda0=ebitda0, lev0=lev0,
             path_spread=path_spread, quality=quality, ev_mult=ev_mult, start=orig, start_q=quarter_end_of(orig), maturity=maturity, cov_lite=cov_lite,
             max_lev_cov=max_cov, min_icr_cov=min_icr, opp=opp, company_id=overlap["company_id"] if overlap else None,
             initial_status="WATCHLIST" if ftype in ("DISTRESSED_PURCHASE", "RESCUE_FINANCING") else "PERFORMING",
             growth_adj=0.02 if ftype == "DISTRESSED_PURCHASE" else 0.0, lev_tranche=lev_tranche, funds=set())
    if libor:
        u = rng.random()
        lo, hi = (("2021-10-01", "2022-06-30") if u < 0.25 else ("2022-07-01", "2022-12-31") if u < 0.55 else ("2023-01-01", "2023-06-30"))
        b["transition_date"] = ctx.bday_on_or_after(pd.Timestamp(lo) + pd.Timedelta(days=int(rng.uniform(0, (pd.Timestamp(hi) - pd.Timestamp(lo)).days))))
        b["csa"] = float(rng.choice([10.0, 15.0, 26.161], p=[0.5, 0.15, 0.35]))
    simulate_borrower_path(b, ctx)
    cstate["borrowers"][bid] = b
    return b


def market_spread(ccy: str, d) -> float:
    return anchor_at(UNI_SPREAD, d) - (35 if ccy == "EUR" else 0)


def simulate_credit_fund(f: dict, ctx: Ctx, used_names: set, cstate: dict, out: dict):
    rng = np.random.default_rng(ctx.seed * 7919 + int(f["fund_id"][1:]))  # per-fund stream: stable under PE tuning
    sub = f["sub_strategy"]
    fid, ccy = f["fund_id"], f["ccy"]
    t = f["terms"]
    n = f["n_deals"]
    deploy = f["size"] * (1.0 if t["recycle"] else 0.9)
    sizes = rng.dirichlet(np.full(n, 5.0)) * deploy
    deploy_days = (f["ip_end"] - f["first_close"]).days + 180
    ev_f = dict(invest=[], proceed=[], nav={}, cost={})
    specs = []
    if sub == "DIRECT_LENDING":
        opps = [o for o in cstate["pe_exits"] if not o.get("used") and o["ccy"] == ccy and f["first_close"] + pd.Timedelta(days=45) <= o["date"] <= f["ip_end"]
                and o["date"] <= AS_OF - pd.Timedelta(days=30)]
        for o in opps:
            if len(specs) < n // 4 and rng.random() < 0.7:
                o["used"] = True
                specs.append(dict(orig=ctx.bday_on_or_after(o["date"]), overlap=o))
    pred = cstate["prev_fund"].get(fid)
    while len(specs) < n:
        orig = ctx.bday_on_or_after(f["first_close"] + pd.Timedelta(days=int(45 + rng.uniform(0, 1) ** 1.15 * deploy_days)))
        spec = dict(orig=orig)
        if pred and rng.random() < 0.12:
            spec["incumbent_from"] = pred
        specs.append(spec)
    loan_k = 0
    for k, spec in enumerate(specs):
        orig = spec["orig"]
        if orig > AS_OF - pd.Timedelta(days=30):
            continue
        budget = sizes[k]
        y = orig.year
        # ---- primary facility type
        if sub == "DIRECT_LENDING":
            p_uni = (0.35 if y <= 2016 else 0.55 if y <= 2019 else 0.72) if ccy == "USD" else 0.8
            ftype = "UNITRANCHE" if rng.random() < p_uni else "FIRST_LIEN_TERM_LOAN"
        elif sub == "MEZZANINE":
            ftype = "MEZZANINE_NOTE" if rng.random() < 0.6 else "SECOND_LIEN_TERM_LOAN"
        else:
            dis = 0.55 if (pd.Timestamp("2020-04-01") <= orig <= pd.Timestamp("2020-12-31") or pd.Timestamp("2022-07-01") <= orig <= pd.Timestamp("2023-12-31")) else 0.25
            r = rng.random()
            ftype = "DISTRESSED_PURCHASE" if r < dis else "RESCUE_FINANCING" if r < dis + 0.45 * (1 - dis) else "SECOND_LIEN_TERM_LOAN"
        b = None
        if spec.get("incumbent_from"):
            cands = [cstate["borrowers"][x] for x in cstate["by_fund"].get(spec["incumbent_from"], [])]
            cands = [x for x in cands if quarter_end_of(orig) in x["path"] and x["path"][quarter_end_of(orig)]["status"] == "PERFORMING"
                     and x["path"][quarter_end_of(orig)]["rating"] <= 3 and x["final_maturity"] > orig + pd.DateOffset(years=2)
                     and max(x["path"]) > quarter_end_of(orig) and fid not in x["funds"]]
            if cands:
                b = cands[rng.integers(len(cands))]
                ftype = b["primary_type"] if b["primary_type"] in ("UNITRANCHE", "FIRST_LIEN_TERM_LOAN") else ftype
        if b is None:
            b = new_borrower(ctx, cstate, f, orig, ftype, used_names, spec.get("overlap"), budget, rng)
            b["primary_type"] = ftype
        b["funds"].add(fid)
        cstate["by_fund"].setdefault(fid, []).append(b["borrower_id"])
        orig_q = quarter_end_of(orig)
        maturity = b["path"][max(p for p in b["path"] if p <= orig_q)]["maturity"] if orig_q in b["path"] else b["maturity"]
        # ---- facility package
        seniority = {"UNITRANCHE": "UNITRANCHE", "FIRST_LIEN_TERM_LOAN": "FIRST_LIEN", "MEZZANINE_NOTE": "MEZZANINE", "SECOND_LIEN_TERM_LOAN": "SECOND_LIEN",
                     "RESCUE_FINANCING": "FIRST_LIEN", "DISTRESSED_PURCHASE": "FIRST_LIEN"}[ftype]
        package = [dict(ftype=ftype, seniority=seniority, primary=True)]
        rev_share = ddtl_share = 0.0
        if sub == "DIRECT_LENDING" and not spec.get("incumbent_from"):
            if rng.random() < 0.45:
                rev_share = rng.uniform(0.08, 0.12)
                package.append(dict(ftype="REVOLVER", seniority="REVOLVER", primary=False))
            if y >= 2018 and rng.random() < 0.38:
                ddtl_share = rng.uniform(0.18, 0.30)
                package.append(dict(ftype="DELAYED_DRAW_TERM_LOAN", seniority=seniority, primary=False))
        prim_amt = budget / (1 + rev_share + ddtl_share)
        for fac in package:
            fac["commit"] = prim_amt * (1.0 if fac["primary"] else rev_share if fac["ftype"] == "REVOLVER" else ddtl_share)
        # ---- pricing at origination
        is_fixed = ftype == "MEZZANINE_NOTE"
        mkt = market_spread(ccy, orig)
        libor = ccy == "USD" and orig < pd.Timestamp("2021-12-01")
        ref_code = None if is_fixed else ("USD_LIBOR_3M" if libor else "USD_TERM_SOFR_3M" if ccy == "USD" else "EUR_3M_INTERBANK")
        floor = 0 if (is_fixed or ccy == "EUR") else int(100 if y <= 2021 else rng.choice([50, 75, 75, 100]) if y <= 2023 else rng.choice([50, 50, 75]))
        lev_adj = (b["lev0"] - 5.5) * 25
        for fac in package:
            loan_k += 1
            fac["loan_id"] = f"LN-{fid}-{loan_k:03d}"
            if is_fixed:
                fac.update(spread=None, fixed=round(rng.uniform(0.105, 0.125), 4), pik=round(rng.uniform(0.02, 0.035), 4))
            else:
                s = mkt + TYPE_SPREAD_ADJ.get(fac["ftype"] if fac["primary"] or fac["ftype"] == "REVOLVER" else ftype, 0) + lev_adj + rng.normal(0, 30)
                if ftype == "DISTRESSED_PURCHASE":
                    s = mkt - 100 + rng.normal(0, 50)
                if fac["ftype"] == "REVOLVER":
                    s = s - 25
                fac.update(spread=int(round(s / 25) * 25), fixed=None, pik=round(rng.uniform(0.02, 0.04), 4) if ftype == "RESCUE_FINANCING" and fac["primary"] else 0.0)
            if ftype == "DISTRESSED_PURCHASE":
                k_ = orig.strftime("%Y-%m-%d")
                fac["oid"] = round(rng.uniform(58, 78) if "2020-04-01" <= k_ <= "2020-12-31" else rng.uniform(72, 88) if "2022-07-01" <= k_ <= "2023-12-31" else rng.uniform(80, 92), 2)
                fac["fee"] = 0.0
            elif ftype == "RESCUE_FINANCING":
                fac["oid"], fac["fee"] = round(rng.uniform(95.0, 97.0), 2), 0.0
            else:
                fac["oid"] = round(rng.uniform(98.0, 99.0), 2) if fac["ftype"] != "REVOLVER" else 100.0
                fac["fee"] = round(rng.uniform(0.0, 0.005), 4) if fac["ftype"] != "REVOLVER" else 0.01
            fac["ref"] = ref_code
            fac["floor"] = None if is_fixed else floor
            fac["maturity"] = maturity if fac["ftype"] != "REVOLVER" else min(maturity, ctx.bday_on_or_after(maturity - pd.DateOffset(years=1)))
            if fac["maturity"] <= orig + pd.DateOffset(months=18):
                fac["maturity"] = maturity
            fac["amort"] = 0.01 if fac["ftype"] in ("UNITRANCHE", "FIRST_LIEN_TERM_LOAN", "DELAYED_DRAW_TERM_LOAN") else 0.0
            fac["call_prot"] = ({"UNITRANCHE": "102/101", "FIRST_LIEN_TERM_LOAN": "102/101", "SECOND_LIEN_TERM_LOAN": "103/102/101", "MEZZANINE_NOTE": "104/102/101",
                                 "RESCUE_FINANCING": "105/103/101"}.get(fac["ftype"]) if (fac["primary"] and rng.random() < (0.75 if y <= 2023 else 0.55)) else None)
            if fac["call_prot"] and y >= 2024 and fac["ftype"] in ("UNITRANCHE", "FIRST_LIEN_TERM_LOAN"):
                fac["call_prot"] = "101"  # soft call only once spreads tightened
        simulate_facilities(f, b, package, orig, ctx, out, ev_f, rng)
    return ev_f


def simulate_facilities(f: dict, b: dict, package: list, orig: pd.Timestamp, ctx: Ctx, out: dict, ev_f: dict, rng=None):
    rng = rng or ctx.rng
    fid, ccy = f["fund_id"], f["ccy"]
    orig_q = quarter_end_of(orig)
    path = b["path"]
    qes = [q for q in sorted(path) if q >= orig_q]
    if not qes:
        return
    lien_rate = {}
    state = []
    for fac in package:
        is_fixed = fac["spread"] is None
        fs = dict(fac)
        fs.update(principal=0.0, cost=0.0, disc0=0.0, avail_end=(orig + pd.DateOffset(months=24)) if fac["ftype"] == "DELAYED_DRAW_TERM_LOAN" else None,
                  pik_switch=0, csa=0.0, amd_seq=0, tseq=0, last_mod=orig, is_fixed=is_fixed, status="PERFORMING", done=False, drawn0=0.0,
                  max_cov=b["max_lev_cov"] if fac["primary"] else None, min_icr=b["min_icr_cov"] if fac["primary"] else None,
                  rating0=path[qes[0]]["rating"], recovery=float(np.clip(rng.normal(*RECOVERY[fac["seniority"]]), 0.02, 0.98)))
        state.append(fs)

    def lt(fs, d, ttype, amt):
        if amt <= 0.005:
            return
        fs["tseq"] += 1
        out["ltxns"].append(dict(transaction_id=f"{fs['loan_id']}-T{fs['tseq']:04d}", loan_id=fs["loan_id"], fund_id=fid, transaction_date=d.strftime("%Y-%m-%d"),
                                 transaction_type=ttype, amount=round(amt, 2), currency=ccy))

    def amend(fs, d, atype, desc, old_spread=None, new_spread=None, old_mat=None, new_mat=None, pik_toggle=False, incr=0.0, fee=0.0):
        fs["amd_seq"] += 1
        fs["last_mod"] = d
        out["amendments"].append(dict(amendment_id=f"AMD-{fs['loan_id']}-{fs['amd_seq']:02d}", loan_id=fs["loan_id"], effective_date=d.strftime("%Y-%m-%d"),
                                      amendment_type=atype, old_spread_bps=old_spread, new_spread_bps=new_spread,
                                      old_maturity_date=old_mat.strftime("%Y-%m-%d") if old_mat is not None else None,
                                      new_maturity_date=new_mat.strftime("%Y-%m-%d") if new_mat is not None else None, pik_toggle=bool(pik_toggle),
                                      incremental_commitment=round(incr, 2), amendment_fee=round(fee, 2), description=desc))
        if fee > 0:
            lt(fs, d, "AMENDMENT_FEE", fee)
            ev_f["proceed"].append((d, fee, "INCOME"))

    # ---- origination
    for fs in state:
        if fs["ftype"] == "DISTRESSED_PURCHASE":
            par = fs["commit"] / (fs["oid"] / 100.0)
            fs.update(principal=par, cost=fs["commit"], drawn0=par)
            lt(fs, orig, "PURCHASE", fs["commit"])
            ev_f["invest"].append((orig, fs["commit"]))
        else:
            draw = fs["commit"] * (rng.uniform(0.0, 0.2) if fs["ftype"] == "REVOLVER" else 0.0 if fs["ftype"] == "DELAYED_DRAW_TERM_LOAN" else 1.0)
            fs.update(principal=draw, cost=draw, drawn0=draw)
            if draw > 0:
                lt(fs, orig, "FUNDING", draw)
                ev_f["invest"].append((orig, draw))
            upfront = draw * ((100 - fs["oid"]) / 100.0 + fs["fee"]) + (fs["commit"] * 0.01 if fs["ftype"] in ("REVOLVER", "DELAYED_DRAW_TERM_LOAN") else 0.0)
            fs["disc0"] = draw * ((100 - fs["oid"]) / 100.0 + fs["fee"])
            lt(fs, orig, "UPFRONT_FEE_AND_OID", upfront)
            if upfront > 0:
                ev_f["proceed"].append((orig, upfront, "INCOME"))

    for qe in qes:
        p = path[qe]
        st = p["status"]
        pay_d = ctx.random_bday_in_quarter(qe, 0.85, 1.0, rng)
        mid_d = ctx.random_bday_in_quarter(qe, 0.3, 0.8, rng)
        terminal = False
        if qe > orig_q:
            for et, ep in p["events"]:
                for fs in state:
                    if fs["done"]:
                        continue
                    term = fs["ftype"] != "REVOLVER"
                    if et == "BENCHMARK_TRANSITION" and fs["ref"] == "USD_LIBOR_3M":
                        old = fs["spread"]
                        fs["ref"], fs["csa"] = "USD_TERM_SOFR_3M", ep["csa"]
                        fs["spread"] = old + ep["csa"]
                        amend(fs, ep["date"], "BENCHMARK_TRANSITION", f"Benchmark transition from 3M USD LIBOR to 3M Term SOFR; credit spread adjustment of {ep['csa']:g} bps added to the margin",
                              old_spread=old, new_spread=fs["spread"])
                    elif et == "COVENANT_WAIVER" and fs["primary"]:
                        amend(fs, mid_d, "COVENANT_WAIVER", "One-off waiver of the quarter's financial covenant breach", fee=fs["principal"] * ep["fee"])
                    elif et == "COVENANT_RESET":
                        old = fs["spread"]
                        if fs["primary"]:
                            fs["max_cov"] = ep["new_cov"]
                            fs["min_icr"] = ep["new_icr"]
                        if old is not None:
                            fs["spread"] = old + ep["step"]
                        amend(fs, mid_d, "COVENANT_RESET", f"Financial covenants reset (max net leverage {ep['old_cov']:.2f}x -> {ep['new_cov']:.2f}x); margin step-up of {ep['step']} bps; sponsor equity cure",
                              old_spread=old, new_spread=fs["spread"], fee=(fs["principal"] if term else fs["commit"]) * ep["fee"])
                    elif et == "PIK_TOGGLE" and term and fs["principal"] > 0:
                        old = fs["spread"] if fs["spread"] is not None else None
                        fs["pik_switch"] = ep["bps"] + ep["premium"]
                        if fs["spread"] is not None:
                            fs["spread"] = old + ep["premium"]
                        amend(fs, mid_d, "PIK_TOGGLE", f"Borrower elected to pay {ep['bps']} bps of the margin in kind for {ep['quarters']} quarters (+{ep['premium']} bps PIK premium)",
                              old_spread=old, new_spread=(fs["spread"] - fs["pik_switch"]) if fs["spread"] is not None else None, pik_toggle=True,
                              fee=fs["principal"] * ep["fee"])
                    elif et == "PIK_TOGGLE_END":
                        fs["pik_switch"] = 0
                    elif et == "REPRICING" and fs["spread"] is not None:
                        old = fs["spread"]
                        fs["spread"] = old + ep["bps"]
                        amend(fs, mid_d, "REPRICING", f"Margin repriced by {ep['bps']} bps (borrower threatened a broadly syndicated refinancing)", old_spread=old, new_spread=fs["spread"])
                    elif et == "INCREMENTAL" and fs["primary"] and fs["principal"] > 0:
                        inc = fs["commit"] * ep["pct"]
                        fs["commit"] += inc
                        fs["principal"] += inc
                        fs["cost"] += inc
                        lt(fs, mid_d, "FUNDING", inc)
                        ev_f["invest"].append((mid_d, inc))
                        amend(fs, mid_d, "INCREMENTAL", "Incremental term loan to fund a sponsor add-on acquisition", incr=inc, fee=inc * ep["fee"])
                    elif et == "MATURITY_EXTENSION":
                        old_m = fs["maturity"]
                        new_m = max(ep["new"], old_m)
                        old = fs["spread"]
                        if old is not None:
                            fs["spread"] = old + ep["step"]
                        fs["maturity"] = new_m
                        amend(fs, mid_d, "MATURITY_EXTENSION", f"Amend & extend: maturity extended by {round(years_between(old_m, new_m))} years with a {ep['step']} bps margin step-up",
                              old_spread=old, new_spread=fs["spread"], old_mat=old_m, new_mat=new_m, fee=(fs["principal"] if term else fs["commit"]) * ep["fee"])
        accruing = st in ("PERFORMING", "WATCHLIST") or (qe > orig_q and any(e[0] == "PAYOFF" for e in p["events"]))
        for fs in state:
            if fs["done"]:
                continue
            code = fs["ref"]
            base = rate_at(ctx.ref, code, qe) if code else 0.0
            age = years_between(orig, qe)
            if fs["is_fixed"]:
                cash_cpn = fs["fixed"] - fs["pik_switch"] / 1e4
            else:
                cash_cpn = max(base, (fs["floor"] or 0) / 1e4) + (fs["spread"] - fs["pik_switch"]) / 1e4
            pik_total = fs["pik"] + fs["pik_switch"] / 1e4
            if qe > orig_q and accruing:
                interest = fs["principal"] * cash_cpn / 4
                lt(fs, pay_d, "INTEREST", interest)
                ev_f["proceed"].append((pay_d, interest, "INCOME"))
                if pik_total > 0 and fs["principal"] > 0:
                    pk = fs["principal"] * pik_total / 4
                    fs["principal"] += pk
                    fs["cost"] += pk
                    lt(fs, pay_d, "PIK_CAPITALIZATION", pk)
                if fs["ftype"] == "REVOLVER":
                    k = qe.strftime("%Y-%m-%d")
                    if k in ("2020-03-31", "2020-06-30") or p["rating"] >= 4:
                        target = fs["commit"] * rng.uniform(0.6, 0.95)
                    else:
                        target = fs["commit"] * float(np.clip(rng.normal(0.22, 0.12), 0.0, 1.0))
                    delta = target - fs["principal"]
                    if delta > 0:
                        lt(fs, pay_d, "REVOLVER_DRAW", delta)
                        ev_f["invest"].append((pay_d, delta))
                    elif delta < 0:
                        lt(fs, pay_d, "REVOLVER_REPAYMENT", -delta)
                        ev_f["proceed"].append((pay_d, -delta, "PRINCIPAL"))
                    fs["principal"] = target
                    fs["cost"] = target
                    cfee = (fs["commit"] - target) * 0.005 / 4
                    lt(fs, pay_d, "COMMITMENT_FEE", cfee)
                    ev_f["proceed"].append((pay_d, cfee, "INCOME"))
                elif fs["ftype"] == "DELAYED_DRAW_TERM_LOAN" and fs["avail_end"] is not None:
                    undrawn = fs["commit"] - fs["drawn0"]
                    if qe <= quarter_end_of(fs["avail_end"]) and undrawn > 0:
                        if rng.random() < 0.3 and p["rating"] <= 3:
                            draw = undrawn * rng.uniform(0.4, 0.8)
                            fs["drawn0"] += draw
                            fs["principal"] += draw
                            fs["cost"] += draw
                            lt(fs, mid_d, "FUNDING", draw)
                            ev_f["invest"].append((mid_d, draw))
                            undrawn -= draw
                        tick = undrawn * 0.01 / 4
                        lt(fs, pay_d, "COMMITMENT_FEE", tick)
                        ev_f["proceed"].append((pay_d, tick, "INCOME"))
                    elif qe > quarter_end_of(fs["avail_end"]):
                        fs["avail_end"] = None  # availability period lapsed: undrawn commitment cancelled
                if fs["amort"] > 0 and fs["principal"] > 0 and fs["ftype"] != "DISTRESSED_PURCHASE":
                    a = min(fs["drawn0"] * fs["amort"] / 4, fs["principal"])
                    ratio = fs["cost"] / fs["principal"] if fs["principal"] else 1.0
                    fs["principal"] -= a
                    fs["cost"] -= a * ratio
                    lt(fs, pay_d, "SCHEDULED_AMORTIZATION", a)
                    ev_f["proceed"].append((pay_d, a, "PRINCIPAL"))
            if qe > orig_q:
                for et, ep in p["events"]:
                    if et == "PAYOFF":
                        prem = 0.0
                        if fs["call_prot"] and ep["kind"] == "PREPAYMENT":
                            prems = [float(x) for x in fs["call_prot"].split("/")]
                            yr = int(age)
                            prem = (prems[yr] - 100) / 100 if yr < len(prems) else 0.0
                        ttype = "REPAYMENT_AT_MATURITY" if ep["kind"] == "MATURITY" else ("REVOLVER_REPAYMENT" if fs["ftype"] == "REVOLVER" else "PREPAYMENT")
                        amt = fs["principal"]
                        lt(fs, pay_d, ttype, amt)
                        if fs["ftype"] == "DISTRESSED_PURCHASE":
                            ev_f["proceed"].append((pay_d, min(amt, fs["cost"]), "PRINCIPAL"))
                            if amt > fs["cost"]:
                                ev_f["proceed"].append((pay_d, amt - fs["cost"], "GAIN"))
                        else:
                            ev_f["proceed"].append((pay_d, amt, "PRINCIPAL"))
                        if prem > 0:
                            lt(fs, pay_d, "PREPAYMENT_PREMIUM", amt * prem)
                            ev_f["proceed"].append((pay_d, amt * prem, "INCOME"))
                        fs["status"], fs["done"] = "REPAID", True
                    elif et == "RESOLUTION":
                        rec = fs["principal"] * (fs["recovery"] if fs["ftype"] != "DISTRESSED_PURCHASE" else max(fs["recovery"], fs["oid"] / 100 * 0.9))
                        lt(fs, pay_d, "RECOVERY", rec)
                        ev_f["proceed"].append((pay_d, min(rec, max(fs["cost"], 0)), "PRINCIPAL"))
                        if rec > fs["cost"]:
                            ev_f["proceed"].append((pay_d, rec - fs["cost"], "GAIN"))
                        lt(fs, pay_d, "WRITE_OFF", fs["principal"] - rec)
                        fs["status"], fs["done"] = ("RESOLVED_RESTRUCTURED" if ep["restructured"] else "RESOLVED_LOSS"), True
            if not fs["done"]:
                fs["status"] = st if st in OPEN else fs["status"]
            # ---- fair value & position
            repaid = fs["done"]
            principal = 0.0 if repaid else fs["principal"]
            remaining_y = max(years_between(qe, fs["maturity"]), 0.25)
            rating = p["rating"]
            if not repaid and fs["status"] in ("PERFORMING", "WATCHLIST"):
                k = qe.strftime("%Y-%m-%d")
                stress = STRESS_BPS.get(k, 0)
                if fs["is_fixed"]:
                    mkt_yield = max(rate_at(ctx.ref, "USD", qe), 0.0) + 0.07 + (RATING_SPREAD_ADJ[rating] + stress) / 1e4
                    total_cpn = fs["fixed"] + fs["pik"]
                else:
                    mspread = market_spread(ccy, qe) + TYPE_SPREAD_ADJ.get(fs["ftype"], 0) + RATING_SPREAD_ADJ[rating] + stress + (b["lev0"] - 5.5) * 25
                    mkt_yield = max(base, (fs["floor"] or 0) / 1e4) + mspread / 1e4
                    total_cpn = max(base, (fs["floor"] or 0) / 1e4) + fs["spread"] / 1e4 + fs["pik"]
                price = min(price_from_yield(mkt_yield, total_cpn, min(remaining_y, 3.0), fs["amort"]), 100.75)
                if fs["ftype"] == "DISTRESSED_PURCHASE":
                    price = min(fs["oid"] + (100 - fs["oid"]) * min(age / 2.0, 1.0) * (0.85 if rating <= 3 else 0.3), 100.0)
            elif fs["status"] == "NON_ACCRUAL" and not repaid:
                price = 100.0 * fs["recovery"] * rng.uniform(0.9, 1.05)
            else:
                price = 0.0
            fv = 0.0 if repaid else principal * price / 100.0
            if fs["ftype"] == "DISTRESSED_PURCHASE":
                amort_cost = 0.0 if repaid else fs["cost"]
            else:
                amort_cost = 0.0 if repaid else max(fs["cost"] - fs["disc0"] * max(0.0, 1 - years_between(orig, qe) / 3.0), 0.0)
            accr_rate = 0.0 if fs["is_fixed"] and False else ((fs["fixed"] or 0) if fs["is_fixed"] else max(base, (fs["floor"] or 0) / 1e4) + fs["spread"] / 1e4)
            accrued = 0.0 if (repaid or fs["status"] == "NON_ACCRUAL") else principal * accr_rate / 4 * rng.uniform(0.0, 0.3)
            dq = p["default_q"]
            dpd = 0 if fs["status"] == "PERFORMING" else (int(rng.integers(0, 45)) if fs["status"] == "WATCHLIST" else (int(90 + (qe - dq).days) if fs["status"] == "NON_ACCRUAL" and dq is not None else 0))
            unfunded = 0.0
            if not repaid and fs["ftype"] == "REVOLVER":
                unfunded = max(fs["commit"] - fs["principal"], 0)
            elif not repaid and fs["ftype"] == "DELAYED_DRAW_TERM_LOAN" and fs["avail_end"] is not None:
                unfunded = max(fs["commit"] - fs["drawn0"], 0)
            ev_f["nav"][qe] = ev_f["nav"].get(qe, 0.0) + fv + accrued
            if not repaid:
                ev_f["cost"][qe] = ev_f["cost"].get(qe, 0.0) + amort_cost
            out["positions"].append(dict(loan_id=fs["loan_id"], fund_id=fid, as_of_date=qe.strftime("%Y-%m-%d"), principal_outstanding=round(principal, 2),
                                         unfunded_commitment=round(unfunded, 2), amortized_cost=round(amort_cost, 2), accrued_interest=round(accrued, 2),
                                         fair_value_price=round(price, 4), fair_value=round(fv, 2), internal_risk_rating=None if repaid else int(rating),
                                         loan_status=fs["status"], non_accrual_flag=fs["status"] == "NON_ACCRUAL", days_past_due=dpd, currency=ccy))
            # covenant tests on the primary facility
            if fs["primary"] and p["test"] is not None and qe > orig_q and not b["cov_lite"]:
                tst = p["test"]
                for ctype, thr, act, direction, br in (("MAX_NET_LEVERAGE", tst["cov"], tst["lev"], "MAX", tst["lev_b"]), ("MIN_INTEREST_COVERAGE", tst["min_icr"], tst["icr"], "MIN", tst["icr_b"])):
                    if thr is None:
                        continue
                    out["cov_tests"].append(dict(test_id=f"{fs['loan_id']}-{qlabel(qe)}-{ctype[:7]}", loan_id=fs["loan_id"], test_date=qe.strftime("%Y-%m-%d"), covenant_type=ctype,
                                                 threshold=round(thr, 3), actual_value=round(act, 3), direction=direction, test_result=("BREACH" if br else "PASS"),
                                                 waiver_granted=bool(br and tst["waived"]), reported_date=(qe + pd.Timedelta(days=int(rng.integers(35, 60)))).strftime("%Y-%m-%d")))
        if all(fs["done"] for fs in state):
            terminal = True
        if terminal:
            break
    # ---- facility master rows (latest terms)
    for fs in state:
        cur_pik = fs["pik"] + fs["pik_switch"] / 1e4
        out["facilities"].append(dict(
            loan_id=fs["loan_id"], fund_id=fid, borrower_id=b["borrower_id"], facility_type=fs["ftype"], seniority=fs["seniority"], currency=ccy,
            commitment_amount=round(fs["commit"], 2), origination_date=orig.strftime("%Y-%m-%d"), maturity_date=fs["maturity"].strftime("%Y-%m-%d"),
            rate_type="FIXED" if fs["is_fixed"] else "FLOATING", reference_rate=fs["ref"], spread_bps=None if fs["is_fixed"] else fs["spread"] - fs["pik_switch"],
            floor_bps=fs["floor"], fixed_coupon=(round(fs["fixed"] - fs["pik_switch"] / 1e4, 4) if fs["is_fixed"] else None), pik_rate=round(cur_pik, 4),
            oid_price=fs["oid"], upfront_fee_pct=fs["fee"], amortization_pct_annual=fs["amort"], call_protection=fs["call_prot"], covenant_lite=b["cov_lite"],
            max_net_leverage_covenant=fs["max_cov"] if fs["primary"] else (b["max_lev_cov"] if not b["cov_lite"] else None),
            min_interest_coverage_covenant=fs["min_icr"] if fs["primary"] else (b["min_icr_cov"] if not b["cov_lite"] else None),
            entry_senior_leverage=round(min(b["lev0"], b["lev0"] - (b["lev_tranche"] if fs["seniority"] in ("MEZZANINE", "SECOND_LIEN") else 0)), 2),
            entry_total_leverage=round(b["lev0"], 2), entry_ltv=round(b["lev0"] / b["ev_mult"], 4), entry_ev_multiple=round(b["ev_mult"], 2),
            internal_rating_at_close=int(min(fs["rating0"], 4)), last_modified=fs["last_mod"].strftime("%Y-%m-%d %H:%M:%S")))


# --------------------------------------------------------------------------------------
# Fund engine: fees, sub-line, NAV facility, recycling, waterfall, NAV, carry
# --------------------------------------------------------------------------------------
def _sl_code(ccy: str, d) -> str:
    if ccy == "EUR":
        return "EUR_3M_INTERBANK"
    return "USD_LIBOR_3M" if pd.Timestamp(d) < pd.Timestamp("2022-07-01") else "USD_TERM_SOFR_3M"


def run_fund_engine(f: dict, ctx: Ctx, evs: dict, fee_factor: float = 1.0, use_sub_line: bool = True, rng=None):
    """Turn gross (deal/loan level) events into LP-level fund cash flows, NAV, carry and financing balances."""
    rng = rng or ctx.rng
    t = f["terms"]
    terms = FundTerms(carry_rate=t["carry"], pref_rate=t["pref"], catch_up_rate=t["catch_up"], mgmt_fee_rate=t["fee"], post_ip_fee_rate=t["post_fee"])
    commitment = f["size"]
    first_qe = quarter_end_of(f["first_close"])
    qes = [q for q in ctx.quarter_ends if q >= first_qe]
    inv_by_q, pro_by_q = {}, {}
    for d, a in evs["invest"]:
        inv_by_q.setdefault(quarter_end_of(d), []).append((d, a))
    for d, a, k in evs["proceed"]:
        pro_by_q.setdefault(quarter_end_of(d), []).append((d, a, k))
    gross_nav_q, cost_basis_q = evs["nav"], evs["cost"]
    sl = f.get("sub_line_spec") if use_sub_line else None
    nf = f.get("nav_facility")

    flows, navs, carry_rows, fin_rows = [], [], [], []
    c_dates, c_amts, d_dates, d_amts = [], [], [], []
    cash = reserve = 0.0
    cum_distributable = cum_gp = paid_in = returned_capital = 0.0
    seq = 0
    last_activity_q = max([first_qe] + list(inv_by_q) + list(pro_by_q))
    sl_bal, sl_hist, pending, sl_interest_due = 0.0, [], [], 0.0
    nf_bal, nf_drawn = 0.0, False
    fc = ctx.bday_on_or_after(f["first_close"])
    held_income = held_principal = 0.0  # proceeds received before the final close are held until the final close

    def add_flow(date, direction, ttype, subtype, amount, desc):
        nonlocal seq
        if amount <= 0.005:
            return
        date = max(date, fc)  # nothing is called or paid before the first close (pre-close deals are warehoused by the GP)
        seq += 1
        notice = ctx.bday_on_or_before(date - pd.Timedelta(days=int(rng.integers(7, 15))))
        flows.append(dict(transaction_id=f"{f['fund_id']}-TX{seq:05d}", fund_id=f["fund_id"], transaction_date=date, notice_date=notice,
                          direction=direction, transaction_type=ttype, transaction_subtype=subtype, amount=round(amount, 2), currency=f["ccy"],
                          recallable=(direction == "DISTRIBUTION" and subtype == "RETURN_OF_CAPITAL" and date <= f["ip_end"]), description=desc))

    def call(date, ttype, subtype, amount, desc):
        nonlocal paid_in
        if amount <= 0.005:
            return
        add_flow(date, "CALL", ttype, subtype, amount, desc)
        c_dates.append(date)
        c_amts.append(amount)
        paid_in += amount

    for qe in qes:
        in_ip = qe <= f["ip_end"]
        prev_q = qe - pd.offsets.QuarterEnd(1)
        qs = prev_q + pd.Timedelta(days=1)
        gross_nav = gross_nav_q.get(qe, 0.0)
        active = qe <= max(f["term_end"] + pd.DateOffset(years=2), last_activity_q)
        if not active and gross_nav < 1 and cash < 1 and sl_bal < 1 and nf_bal < 1 and not pending:
            break

        # --- management fee & expenses (+ last quarter's subscription facility interest), called at the start of the quarter
        fd = ctx.random_bday_in_quarter(qe, 0.0, 0.15, rng)
        if qe <= f["term_end"] + pd.DateOffset(years=2) and (gross_nav > 1 or in_ip):
            if in_ip and t["fee_basis_ip"] == "COMMITMENT":
                base, rate = commitment, t["fee"]
            else:
                base = cost_basis_q.get(prev_q, cost_basis_q.get(qe, 0.0))
                rate = t["fee"] if in_ip else t["post_fee"]
            call(fd, "MANAGEMENT_FEE", "MANAGEMENT_FEE", base * rate / 4 * fee_factor, f"Q{(qe.month - 1) // 3 + 1} {qe.year} management fee")
            exp = commitment * 0.0008 / 4 if in_ip else gross_nav * 0.0008 / 4
            call(fd, "FUND_EXPENSES", "FUND_EXPENSES", exp, "Fund operating expenses")
        if sl_interest_due > 0.005:
            call(fd, "FUND_EXPENSES", "FUND_EXPENSES", sl_interest_due, "Subscription facility interest and unused fees")
            sl_interest_due = 0.0

        # --- NAV facility draw (mature fund): part distributed to LPs, part reserved for follow-ons
        nf_dist = 0.0
        if nf is not None and not nf_drawn and qe == quarter_end_of(nf["date_ts"]):
            amt = nf["ltv"] * gross_nav_q.get(prev_q, 0.0)
            nf_bal, nf_drawn = amt, True
            nf["amount"] = amt
            nf_dist = amt * nf["distribute"]
            reserve += amt - nf_dist

        # --- investments: recycled cash -> reserve -> subscription line -> capital call
        for d, amt in sorted(inv_by_q.get(qe, [])):
            use = min(cash, amt)
            cash -= use
            rem = amt - use
            if rem > 0 and reserve > 0:
                u2 = min(reserve, rem)
                reserve -= u2
                rem -= u2
            if rem <= 0.005:
                continue
            if sl is not None and sl["start"] <= d <= sl["end"]:
                bb = min(sl["limit"], 0.85 * 0.85 * max(commitment - paid_in - sum(p[1] for p in pending), 0.0))
                if sl_bal + rem <= bb:
                    sl_bal += rem
                    sl_hist.append((d, rem))
                    k = d.strftime("%Y-%m-%d")
                    lo, hi = ((30, 60) if f["strategy"] == PC else (90, 180) if "2020-03-01" <= k <= "2020-09-30" else (60, 120) if k < "2022-07-01" else (35, 75))
                    pending.append([ctx.bday_on_or_after(d + pd.Timedelta(days=int(rng.integers(lo, hi)))), rem])
                    continue
            cd = max(ctx.bday_on_or_before(d - pd.Timedelta(days=3)), ctx.bday_on_or_after(qs))
            call(cd, "CAPITAL_CALL", "INVESTMENT", rem, "Capital call for new investment")
        # --- capital calls that repay subscription line drawings
        if sl is not None and qe >= quarter_end_of(sl["end"]):
            for p in pending:  # line matures: everything outstanding is called
                p[0] = min(p[0], ctx.bday_on_or_before(min(sl["end"] + pd.Timedelta(days=60), AS_OF)))
        for p in sorted([p for p in pending if p[0] <= qe and p[0] <= AS_OF]):
            call(p[0], "CAPITAL_CALL", "INVESTMENT", p[1], "Capital call to repay subscription facility drawings")
            sl_bal -= p[1]
            sl_hist.append((p[0], -p[1]))
            pending.remove(p)
        # --- subscription line interest for the quarter (called next quarter) and balance row
        if sl is not None and qe >= quarter_end_of(sl["start"]):
            days = (qe - prev_q).days
            bal = sum(a for d_, a in sl_hist if d_ < qs)
            integral, last = 0.0, qs
            for d_, a in sorted(x for x in sl_hist if qs <= x[0] <= qe):
                integral += bal * (d_ - last).days
                bal += a
                last = d_
            integral += bal * (qe - last).days + bal
            r = max(rate_at(ctx.ref, _sl_code(f["ccy"], qe), qe), 0.0) + sl["spread"] / 1e4 + (sl["csa"] / 1e4 if qe >= pd.Timestamp("2022-07-01") and f["ccy"] == "USD" else 0.0)
            live = qe <= quarter_end_of(sl["maturity"])
            interest = integral * r / 365 + (max(sl["limit"] - sl_bal, 0) * 0.0025 * days / 365 if live else 0.0)
            sl_interest_due += interest
            if live or sl_bal > 1 or interest > 1:
                fin_rows.append(dict(financing_id=sl["financing_id"], as_of_date=qe.strftime("%Y-%m-%d"), drawn_amount=round(max(sl_bal, 0.0), 2),
                                     borrowing_base=round(min(sl["limit"], 0.85 * 0.85 * max(commitment - paid_in, 0.0)) if live else 0.0, 2),
                                     interest_paid=round(interest, 2), ltv=None))

        # --- proceeds
        dist_income, dist_principal = 0.0, 0.0
        last_evt = None
        for d, amt, kind in sorted(pro_by_q.get(qe, [])):
            last_evt = d if last_evt is None else max(last_evt, d)
            if kind in ("INCOME", "DIVIDEND"):
                dist_income += amt
            elif t["recycle"] and d <= f["ip_end"]:
                cash += amt
            else:
                dist_principal += amt
        if not in_ip and cash > 0:
            dist_principal += cash
            cash = 0.0
            last_evt = last_evt or ctx.random_bday_in_quarter(qe, 0.5, 0.9, rng)
        # --- NAV facility service: interest first, then cash sweep of realisation proceeds
        nf_interest = 0.0
        if nf is not None and nf_bal > 0 and qe > quarter_end_of(nf["date_ts"]):
            nf_interest = nf_bal * (max(rate_at(ctx.ref, "USD_TERM_SOFR_3M", qe), 0.0) + nf["spread"] / 1e4) / 4
            pay = min(nf_interest, dist_income + dist_principal + reserve)
            from_inc = min(pay, dist_income)
            dist_income -= from_inc
            from_pr = min(pay - from_inc, dist_principal)
            dist_principal -= from_pr
            reserve -= pay - from_inc - from_pr
            nf_bal += nf_interest - pay  # unpaid interest is capitalised (PIK)
            sweep = min(nf_bal, nf["sweep"] * dist_principal)
            dist_principal -= sweep
            nf_bal -= sweep
        if nf is not None and (nf_drawn and (nf_bal > 1 or nf_interest > 1)):
            fin_rows.append(dict(financing_id=nf["financing_id"], as_of_date=qe.strftime("%Y-%m-%d"), drawn_amount=round(nf_bal, 2),
                                 borrowing_base=round(0.20 * gross_nav, 2), interest_paid=round(nf_interest, 2), ltv=round(nf_bal / gross_nav, 4) if gross_nav > 1 else None))
        if held_income + held_principal > 0.005:
            dist_income += held_income
            dist_principal += held_principal
            held_income = held_principal = 0.0
            last_evt = last_evt if last_evt is not None else max(f["final_close"], qs)
        distributable = dist_income + dist_principal + nf_dist
        dd = None
        if distributable > 0.005:
            if nf_dist > 0 and last_evt is None:
                last_evt = nf["date_ts"]
            dd = min(ctx.bday_on_or_after(max(last_evt, nf["date_ts"] if nf_dist > 0 else last_evt) + pd.Timedelta(days=10)), ctx.bday_on_or_before(qe))
            if dd < f["final_close"]:  # no distributions before the final close: hold the cash in the fund
                held_income, held_principal = dist_income, dist_principal
                distributable = 0.0
        if distributable > 0.005:
            cum_distributable += distributable
            pref = accrued_preferred_return(c_dates, c_amts, d_dates, d_amts, dd, terms.pref_rate)
            w = european_waterfall(cum_distributable, paid_in, pref, terms)
            gp_now = min(max(w["gp_total"] - cum_gp, 0.0), distributable)
            lp_now = distributable - gp_now
            cum_gp += gp_now
            if gp_now > 0:
                carry_rows.append(dict(fund_id=f["fund_id"], payment_date=dd.strftime("%Y-%m-%d"), carried_interest_paid=round(gp_now, 2), currency=f["ccy"]))
            income_share = dist_income / distributable
            lp_income = lp_now * income_share
            lp_principal = lp_now - lp_income
            roc = min(lp_principal, max(paid_in - returned_capital, 0.0))
            gain = lp_principal - roc
            returned_capital += roc
            tag = "Distribution funded by NAV facility proceeds" if nf_dist > 0 else "Distribution"
            add_flow(dd, "DISTRIBUTION", "DISTRIBUTION", "RETURN_OF_CAPITAL", roc, f"{tag} - return of capital")
            add_flow(dd, "DISTRIBUTION", "DISTRIBUTION", "REALIZED_GAIN", gain, f"{tag} - realized gain")
            add_flow(dd, "DISTRIBUTION", "DISTRIBUTION", "INCOME" if f["strategy"] == PC else "DIVIDEND_INCOME", lp_income, f"{tag} - income")
            if lp_now > 0:
                d_dates.append(dd)
                d_amts.append(lp_now)

        # --- NAV (hypothetical liquidation for carry accrual), net of fund-level borrowings
        gnav = gross_nav + cash + reserve + held_income + held_principal
        equity_val = gnav - max(sl_bal, 0.0) - nf_bal
        pref_h = accrued_preferred_return(c_dates, c_amts, d_dates, d_amts, qe, terms.pref_rate)
        wh = european_waterfall(cum_distributable + max(equity_val, 0.0), paid_in, pref_h, terms)
        accrued_carry = min(max(wh["gp_total"] - cum_gp, 0.0), max(equity_val, 0.0))
        navs.append(dict(fund_id=f["fund_id"], as_of_date=qe, gross_asset_value=gnav, accrued_carry=accrued_carry, carry_paid_cumulative=cum_gp,
                         nav=max(equity_val - accrued_carry, 0.0), cash=cash + reserve + held_income + held_principal, paid_in_cumulative=paid_in, distributed_cumulative=sum(d_amts),
                         currency=f["ccy"], debt=max(sl_bal, 0.0) + nf_bal))
    return flows, navs, carry_rows, fin_rows


def lp_net_irr(flows: list, navs: list) -> float:
    if not flows or not navs:
        return float("nan")
    amts = [(-r["amount"] if r["direction"] == "CALL" else r["amount"]) for r in flows] + [navs[-1]["nav"]]
    dates = [r["transaction_date"] for r in flows] + [navs[-1]["as_of_date"]]
    return xirr(amts, dates)


# --------------------------------------------------------------------------------------
# Investors / commitments
# --------------------------------------------------------------------------------------
LP_TYPE_SPEC = {
    # type: count, ticket range (USD, for a ~$2.5bn flagship), region weights, aum bands, strategy affinity
    "PUBLIC_PENSION": dict(n=14, ticket=(75e6, 300e6), regions={"North America": 0.8, "Europe": 0.15, "APAC": 0.05}, aum=[">50bn", "10-50bn"],
                           aff=dict(BUYOUT=1.0, GROWTH=0.5, VENTURE=0.15, SECONDARIES=0.6, CREDIT=0.8, COINVEST=0.7)),
    "CORPORATE_PENSION": dict(n=8, ticket=(25e6, 90e6), regions={"North America": 0.7, "Europe": 0.3}, aum=["10-50bn", "1-10bn"],
                              aff=dict(BUYOUT=0.8, GROWTH=0.3, VENTURE=0.1, SECONDARIES=0.5, CREDIT=0.9, COINVEST=0.2)),
    "ENDOWMENT": dict(n=9, ticket=(15e6, 60e6), regions={"North America": 0.9, "Europe": 0.1}, aum=["10-50bn", "1-10bn"],
                      aff=dict(BUYOUT=0.7, GROWTH=0.9, VENTURE=1.0, SECONDARIES=0.4, CREDIT=0.2, COINVEST=0.3)),
    "FOUNDATION": dict(n=7, ticket=(10e6, 40e6), regions={"North America": 0.85, "Europe": 0.15}, aum=["1-10bn", "<1bn"],
                       aff=dict(BUYOUT=0.6, GROWTH=0.8, VENTURE=0.9, SECONDARIES=0.4, CREDIT=0.3, COINVEST=0.1)),
    "SOVEREIGN_WEALTH": dict(n=4, ticket=(150e6, 500e6), regions={"MEA": 0.6, "APAC": 0.4}, aum=[">50bn"],
                             aff=dict(BUYOUT=1.0, GROWTH=0.6, VENTURE=0.1, SECONDARIES=0.4, CREDIT=0.9, COINVEST=1.0)),
    "INSURANCE": dict(n=12, ticket=(30e6, 150e6), regions={"North America": 0.5, "Europe": 0.3, "APAC": 0.2}, aum=[">50bn", "10-50bn"],
                      aff=dict(BUYOUT=0.4, GROWTH=0.1, VENTURE=0.05, SECONDARIES=0.6, CREDIT=1.0, COINVEST=0.2)),
    "FAMILY_OFFICE": dict(n=12, ticket=(5e6, 30e6), regions={"North America": 0.6, "Europe": 0.25, "APAC": 0.1, "MEA": 0.05}, aum=["<1bn", "1-10bn"],
                          aff=dict(BUYOUT=0.5, GROWTH=0.8, VENTURE=0.8, SECONDARIES=0.3, CREDIT=0.3, COINVEST=0.6)),
    "FUND_OF_FUNDS": dict(n=8, ticket=(20e6, 80e6), regions={"North America": 0.6, "Europe": 0.3, "APAC": 0.1}, aum=["10-50bn", "1-10bn"],
                          aff=dict(BUYOUT=0.8, GROWTH=0.7, VENTURE=0.6, SECONDARIES=0.3, CREDIT=0.3, COINVEST=0.5)),
    "WEALTH_PLATFORM": dict(n=5, ticket=(40e6, 200e6), regions={"North America": 0.7, "Europe": 0.2, "APAC": 0.1}, aum=["10-50bn"],
                            aff=dict(BUYOUT=0.3, GROWTH=0.1, VENTURE=0.0, SECONDARIES=0.3, CREDIT=1.0, COINVEST=0.0)),
}


def _lp_names(rng, typ: str, n: int, used: set) -> list[str]:
    places = list(rng.permutation(PLACES))
    out = []
    pi = 0

    def nxt_place():
        nonlocal pi
        pi += 1
        return places[pi % len(places)]

    i = 0
    while len(out) < n:
        i += 1
        if typ == "PUBLIC_PENSION":
            nm = rng.choice(["{p} Public Employees' Retirement System", "{p} Teachers' Retirement System", "{p} County Employees' Retirement Association",
                             "{p} Municipal Pension Fund", "Pensioenfonds {p}"]).format(p=nxt_place())
        elif typ == "CORPORATE_PENSION":
            nm = CORPORATES[(i - 1) % len(CORPORATES)] + rng.choice([" Pension Plan", " Retirement Trust", " Pension Trust"])
        elif typ == "ENDOWMENT":
            nm = rng.choice(["{p} University Endowment", "{p} Institute of Technology Endowment", "{p} College Investment Office"]).format(p=nxt_place())
        elif typ == "FOUNDATION":
            nm = rng.choice(["The {s} Foundation", "{p} Community Foundation", "The {s} Charitable Trust"]).format(s=SURNAMES[(i * 3) % len(SURNAMES)], p=nxt_place())
        elif typ == "SOVEREIGN_WEALTH":
            nm = SOVEREIGNS[(i - 1) % len(SOVEREIGNS)]
        elif typ == "INSURANCE":
            nm = rng.choice(["{p} Mutual Life Insurance Company", "{p} General Assurance", "{p} Re", "{p} Life & Annuity"]).format(p=nxt_place())
        elif typ == "FAMILY_OFFICE":
            nm = rng.choice(["{s} Family Office", "{s} Capital (Family Office)", "{s} Family Holdings"]).format(s=SURNAMES[(i * 7) % len(SURNAMES)])
        elif typ == "FUND_OF_FUNDS":
            nm = rng.choice(["{p} Private Markets Fund of Funds", "{p} Capital Allocators", "{p} Alternatives Partners"]).format(p=nxt_place())
        else:
            nm = rng.choice(["{p} Private Wealth Access Fund", "{p} Wealth Partners Feeder LP"]).format(p=nxt_place())
        if nm not in used:
            used.add(nm)
            out.append(nm)
        if i > 500:
            out.append(f"{nm} {i}")
    return out


def gen_investors(ctx: Ctx) -> pd.DataFrame:
    rng = ctx.rng
    rows, used = [], set()
    specs = []
    for typ, s in LP_TYPE_SPEC.items():
        names = _lp_names(rng, typ, s["n"], used)
        if typ == "FUND_OF_FUNDS":
            names[-2:] = ["Larkmoor Secondary Partners", "Windrose Secondary Opportunities"]  # secondary buyers
        for nm in names:
            specs.append((typ, nm))
    order = rng.permutation(len(specs))
    for i, j in enumerate(order):
        typ, nm = specs[j]
        s = LP_TYPE_SPEC[typ]
        regs = list(s["regions"])
        region = regs[rng.choice(len(regs), p=np.array(list(s["regions"].values())) / sum(s["regions"].values()))]
        if nm.startswith("Pensioenfonds"):
            region = "Europe"
        country = pick_country(rng, region) if not nm.startswith("Pensioenfonds") else "NL"
        rm = {"North America": rng.choice(["Investor Relations - East", "Investor Relations - West"]), "Europe": "Investor Relations - EMEA",
              "MEA": "Investor Relations - EMEA", "APAC": "Investor Relations - APAC"}[region]
        rows.append(dict(investor_id=f"LP{i + 1:03d}", investor_name=nm, investor_type=typ, domicile_country=country, region=region,
                         tax_id=f"{rng.integers(10, 99)}-{rng.integers(1000000, 9999999)}", contact_email=f"pm.team{i + 1}@lp{i + 1:03d}.example",
                         relationship_manager=rm, aum_band=rng.choice(s["aum"]), kyc_status="APPROVED", updated_at="2012-01-01 00:00:00"))
    return pd.DataFrame(rows)


def _strategy_key(f: dict) -> str:
    if f["strategy"] == PC:
        return "CREDIT"
    if f.get("coinvest_from") or f.get("spv_from"):
        return "COINVEST"
    return f["sub_strategy"]


def gen_commitments(ctx: Ctx, funds: list, investors: pd.DataFrame, transfer_spec: dict):
    rng = ctx.rng
    inv = investors.set_index("investor_id")
    rows = []
    family_prev: dict = {}  # family -> {investor_id: commitment_usd}
    for f in sorted(funds, key=lambda x: (x["first_close"], x["fund_id"])):
        key = _strategy_key(f)
        fx0 = fx_usd(ctx, f["ccy"], f["first_close"])
        size_usd = f["size"] * fx0
        gp_pct = 0.05 if f.get("cv_from") else 0.01 if f["strategy"] == PC or f.get("spv_from") else 0.02
        gp_commit = f["size"] * gp_pct
        n_lp = int(np.clip(round(9 + size_usd / 160e6), 12, 38))
        if f.get("spv_from"):
            n_lp = 6
        elif f.get("cv_from"):
            n_lp = 8
        elif f.get("coinvest_from"):
            n_lp = 10
        prev = family_prev.get(f["family"], {})
        reup_p = 0.62 if f["fund_id"] == "F006" else 0.8
        chosen = {}
        for lp, amt_usd in prev.items():
            if rng.random() < reup_p and len(chosen) < n_lp:
                ratio = size_usd / max(sum(prev.values()), 1.0)
                chosen[lp] = amt_usd * ratio * rng.uniform(0.8, 1.3)
        pool = []
        for lp, r in inv.iterrows():
            if lp in chosen:
                continue
            aff = LP_TYPE_SPEC[r["investor_type"]]["aff"].get(key, 0.3)
            if f["ccy"] == "EUR":
                aff *= 2.0 if r["region"] == "Europe" else 0.6
            if r["investor_type"] == "WEALTH_PLATFORM" and f["vintage"] < 2019:
                aff = 0.0
            if r["investor_name"] in ("Larkmoor Secondary Partners", "Windrose Secondary Opportunities"):
                aff = 3.0 if f.get("cv_from") else 0.05
            if aff > 0:
                pool.append((lp, aff))
        need = n_lp - len(chosen)
        if need > 0 and pool:
            ids = np.array([p[0] for p in pool])
            w = np.array([p[1] for p in pool], dtype=float)
            g = np.log(w) + rng.gumbel(size=len(w))
            for lp in ids[np.argsort(-g)[:need]]:
                lo, hi = LP_TYPE_SPEC[inv.loc[lp, "investor_type"]]["ticket"]
                chosen[lp] = math.exp(rng.uniform(math.log(lo), math.log(hi))) * (size_usd / 2.5e9) ** 0.6
        if f.get("cv_from"):  # rolling Fund I LPs commit smaller amounts; the lead secondary buyers anchor
            for lp in chosen:
                if inv.loc[lp, "investor_name"] in ("Larkmoor Secondary Partners", "Windrose Secondary Opportunities"):
                    chosen[lp] *= 6.0
        lps = list(chosen)
        amts = np.array([chosen[x] for x in lps])
        amts = amts * ((f["size"] - gp_commit) / fx0) / amts.sum() * fx0 / fx0
        amts = amts / amts.sum() * (f["size"] - gp_commit)
        order = np.argsort(-(amts * (1 + np.array([2.0 if x in prev else 0.0 for x in lps]))))
        cum, closes = 0.0, {}
        tot = amts.sum()
        c1 = rng.uniform(0.55, 0.65)
        for j in order:
            cum += amts[j]
            closes[lps[j]] = 1 if cum <= c1 * tot or not closes else (2 if cum <= (c1 + 0.25) * tot else 3)
        close_dates = {1: f["first_close"], 2: ctx.bday_on_or_after(f["first_close"] + (f["final_close"] - f["first_close"]) / 2), 3: f["final_close"]}
        family_prev[f["family"]] = {lp: a * fx0 for lp, a in zip(lps, amts)}
        no_fee_discounts = bool(f.get("cv_from") or f.get("spv_from") or f.get("coinvest_from"))
        for lp, amt in zip(lps, amts):
            cl = closes[lp] if f.get("close_months") else 1
            usd = amt * fx0
            disc = 0.0
            if not no_fee_discounts:
                disc = max(0.10 if cl == 1 else 0.0, 0.15 if usd >= 150e6 else 0.0, 0.25 if usd >= 350e6 else 0.0)
            rows.append(dict(commitment_id=f"CMT-{f['fund_id']}-{lp}", investor_id=lp, fund_id=f["fund_id"], commitment_date=close_dates[cl].strftime("%Y-%m-%d"),
                             commitment_amount=round(amt, 2), currency=f["ccy"], close_number=cl, fee_discount_pct=disc, is_gp_commitment=False))
        rows.append(dict(commitment_id=f"CMT-{f['fund_id']}-GP", investor_id="GP001", fund_id=f["fund_id"], commitment_date=f["first_close"].strftime("%Y-%m-%d"),
                         commitment_amount=round(gp_commit, 2), currency=f["ccy"], close_number=1, fee_discount_pct=1.0, is_gp_commitment=True))
    cm = pd.DataFrame(rows)
    # ---- secondary transfer: a corporate pension sells 60% of its interest in Buyout Fund II to a secondary buyer
    fid = transfer_spec["fund_id"]
    sub = cm[(cm["fund_id"] == fid) & (~cm["is_gp_commitment"])].merge(investors[["investor_id", "investor_type", "investor_name"]], on="investor_id")
    sellers = sub[sub["investor_type"] == "CORPORATE_PENSION"].sort_values("commitment_amount", ascending=False)
    if sellers.empty:
        sellers = sub[sub["investor_type"].isin(["PUBLIC_PENSION", "INSURANCE"])].sort_values("commitment_amount", ascending=False)
    seller = sellers.iloc[0]
    buyer = investors[investors["investor_name"] == "Larkmoor Secondary Partners"].iloc[0]["investor_id"]
    pct = transfer_spec["pct"]
    i = cm.index[cm["commitment_id"] == f"CMT-{fid}-{seller['investor_id']}"][0]
    orig = cm.loc[i, "commitment_amount"]
    cm.loc[i, "commitment_amount"] = round(orig * (1 - pct), 2)
    new = cm.loc[i].copy()
    new["commitment_id"] = f"CMT-{fid}-{buyer}"
    new["investor_id"] = buyer
    new["commitment_date"] = transfer_spec["date"].strftime("%Y-%m-%d")
    new["commitment_amount"] = round(orig * pct, 2)
    if (cm["commitment_id"] == new["commitment_id"]).any():  # buyer already an LP: top up instead
        j = cm.index[cm["commitment_id"] == new["commitment_id"]][0]
        cm.loc[j, "commitment_amount"] = round(cm.loc[j, "commitment_amount"] + orig * pct, 2)
        transfer_spec["buyer_existing"] = True
    else:
        cm = pd.concat([cm, new.to_frame().T], ignore_index=True)
    transfer_spec.update(seller=seller["investor_id"], seller_name=seller["investor_name"], buyer=buyer, original_commitment=float(orig))
    cm["close_number"] = cm["close_number"].astype(int)
    return cm


# --------------------------------------------------------------------------------------
# Writers & defects
# --------------------------------------------------------------------------------------
def write_df(df: pd.DataFrame, out: str, rel: str, fmt: str = "csv"):
    path = os.path.join(out, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if fmt == "csv":
        df.to_csv(path, index=False)
    else:
        df.to_json(path, orient="records", lines=True, date_format="iso")


def write_by_quarter(df: pd.DataFrame, date_col: str, out: str, folder: str, stem: str, fmt="csv"):
    d = pd.to_datetime(df[date_col].astype(str).str.slice(0, 10), errors="coerce")
    q = d.map(lambda x: qlabel(quarter_end_of(x)) if pd.notna(x) else "UNKNOWN")
    for lab, part in df.groupby(q):
        ext = "csv" if fmt == "csv" else "json"
        write_df(part, out, f"{folder}/{stem}_{lab}.{ext}", fmt)


def inject_cash_flow_defects(ctx: Ctx, df: pd.DataFrame, feed: str) -> pd.DataFrame:
    rng = ctx.rng
    df = df.copy()
    dup = df.sample(frac=0.006, random_state=11)
    df = pd.concat([df, dup], ignore_index=True)
    # null amounts / orphan fund ids land on fee & expense notices (small admin rows), never on a call or distribution leg
    small = df[df["transaction_type"].isin(["MANAGEMENT_FEE", "FUND_EXPENSES"])]
    nul = small.sample(4, random_state=12).index
    df.loc[nul, "amount"] = np.nan
    fmt_idx = df.sample(frac=0.02, random_state=13).index
    df["transaction_date"] = df["transaction_date"].astype(str)
    df.loc[fmt_idx, "transaction_date"] = pd.to_datetime(df.loc[fmt_idx, "transaction_date"]).dt.strftime("%m/%d/%Y")
    orphan = small.drop(nul, errors="ignore").sample(2, random_state=14).index
    df.loc[orphan, "fund_id"] = "F999"
    # thousands separators in a few amounts (administrator export formatted as text)
    df["amount"] = df["amount"].astype(object)
    big = df[(pd.to_numeric(df["amount"], errors="coerce") > 1e6)].sample(6, random_state=16).index
    df.loc[big, "amount"] = df.loc[big, "amount"].map(lambda v: f"{float(v):,.2f}")
    ctx.defects += [
        {"feed": feed, "defect": "exact_duplicate_rows", "count": int(len(dup))},
        {"feed": feed, "defect": "null_amount", "count": 4},
        {"feed": feed, "defect": "alternate_date_format_MM/dd/yyyy", "count": int(len(fmt_idx))},
        {"feed": feed, "defect": "orphan_fund_id_F999", "count": 2},
        {"feed": feed, "defect": "thousands_separator_in_amount", "count": int(len(big))},
    ]
    return df.sample(frac=1.0, random_state=int(rng.integers(0, 1000))).reset_index(drop=True)


# --------------------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------------------
def generate(out: str, seed: int = 42) -> dict:
    rng = np.random.default_rng(seed)
    ctx = Ctx(rng=rng, bdays=pd.bdate_range("2011-12-30", AS_OF), quarter_ends=pd.date_range("2012-03-31", AS_OF, freq="QE"), seed=seed)
    used_names: set = set()

    levels, idx, idx_meta, rates, fx, ref, fxs = gen_market(ctx)
    ctx.levels, ctx.ref, ctx.fx = levels, ref, fxs
    peers = gen_peer_benchmarks(ctx)

    funds = {}
    for f in FUNDS:
        f = dict(f)
        f["terms"] = dict(f["terms"])
        f.update(fund_dates(f, ctx))
        funds[f["fund_id"]] = f
    FUND_FAMILIES.clear()
    for f in funds.values():
        FUND_FAMILIES.setdefault(f["family"], []).append(f["fund_id"])

    # ---------------- private equity
    deals = plan_pe_deals(funds, ctx, used_names)
    attach_coinvest_and_cv(deals, funds, ctx)
    for d in deals:
        simulate_deal(d, ctx, used_names)
    cv = next(f for f in funds.values() if f.get("cv_from"))
    cv_price = sum(d.get("cv_price", 0.0) for d in deals if d.get("cv_date") is not None)
    cv["size"] = round(cv_price * 1.15 / 1e6) * 1e6
    cv["target"] = cv["size"]
    pe_out = dict(companies=[], investments=[], txns=[], fins=[], vals=[], docs=[])
    fund_ev: dict = {}
    inv_seq: dict = {}
    for d in sorted(deals, key=lambda x: (x["lead"], x["k"])):
        process_holders(d, ctx, funds, inv_seq, pe_out, fund_ev)

    # ---------------- private credit
    pe_exits = []
    for d in deals:
        if d.get("exit_info") and d["kind"] in ("BUYOUT", "GROWTH"):
            ei = d["exit_info"]
            pe_exits.append(dict(date=ei["date"], company_id=d["company_id"], company_name=d["company_name"], sector=d["sector"], country=d["country"],
                                 ccy=d["ccy"], ebitda=ei["ebitda"], ev_mult=ei["ev_mult"], sponsor=ei["sponsor"], seller_fund=d["lead"]))
    pe_exits.sort(key=lambda o: o["date"])
    prev_fund = {}
    for fam, ids in FUND_FAMILIES.items():
        ids = sorted(ids, key=lambda x: funds[x]["first_close"])
        for a, b_ in zip(ids, ids[1:]):
            prev_fund[b_] = a
    cstate = dict(seq=0, borrowers={}, by_fund={}, pe_exits=pe_exits, prev_fund=prev_fund)
    cr_out = dict(facilities=[], positions=[], ltxns=[], cov_tests=[], amendments=[])
    for f in sorted(funds.values(), key=lambda x: (x["first_close"], x["fund_id"])):
        if f["strategy"] == PC:
            fund_ev[f["fund_id"]] = simulate_credit_fund(f, ctx, used_names, cstate, cr_out)

    # ---------------- LPs & commitments (fee discounts feed the fund engine)
    investors = gen_investors(ctx)
    transfer = dict(fund_id="F002", pct=0.6, date=pd.Timestamp("2024-06-30"), price_pct_nav=0.91)
    commitments = gen_commitments(ctx, list(funds.values()), investors, transfer)

    # ---------------- fund financing specs
    fin_fac_rows = []
    for i, f in enumerate(sorted(funds.values(), key=lambda x: x["fund_id"])):
        if f.get("sub_line"):
            start = ctx.bday_on_or_after(f["first_close"] + pd.Timedelta(days=20))
            end = f["ip_end"]
            y = start.year
            spread = (int(rng.choice([150, 160, 175])) if y < 2020 else int(rng.choice([165, 175, 185])) if y < 2022 else int(rng.choice([200, 215, 225])) if y < 2024
                      else int(rng.choice([180, 190, 200])))
            if f["ccy"] == "EUR":
                spread -= 15
            lender = EUR_BANK if f["ccy"] == "EUR" else SUB_LINE_BANKS[i % len(SUB_LINE_BANKS)]
            maturity = ctx.bday_on_or_after(end + pd.DateOffset(months=6))
            csa = 10.0 if (f["ccy"] == "USD" and start < pd.Timestamp("2022-07-01")) else 0.0
            spec = dict(financing_id=f"FF-{f['fund_id']}-SL", start=start, end=end, limit=f["sub_line"]["pct"] * f["size"], spread=spread, csa=csa,
                        maturity=maturity, lender=lender)
            f["sub_line_spec"] = spec
            ref_code = "EUR_3M_INTERBANK" if f["ccy"] == "EUR" else ("USD_TERM_SOFR_3M" if maturity >= pd.Timestamp("2022-07-01") else "USD_LIBOR_3M")
            fin_fac_rows.append(dict(financing_id=spec["financing_id"], fund_id=f["fund_id"], facility_type="SUBSCRIPTION_LINE", lender_name=lender, currency=f["ccy"],
                                     commitment_amount=round(spec["limit"], 2), spread_bps=float(spread + csa if ref_code == "USD_TERM_SOFR_3M" and csa else spread),
                                     reference_rate=ref_code, origination_date=start.strftime("%Y-%m-%d"), maturity_date=maturity.strftime("%Y-%m-%d"),
                                     advance_rate=0.85, max_ltv=None))
        if f.get("nav_facility"):
            nf = f["nav_facility"]
            nf["date_ts"] = ctx.bday_on_or_after(pd.Timestamp(nf["date"]))
            nf["financing_id"] = f"FF-{f['fund_id']}-NAV"
    # fee factor per fund: sum of commitment shares x (1 - fee discount); the GP pays no fees
    fee_factor = {}
    for fid, cm in commitments.groupby("fund_id"):
        fee_factor[fid] = float((cm["commitment_amount"] * (1 - cm["fee_discount_pct"])).sum() / cm["commitment_amount"].sum())

    # ---------------- fund engine
    fund_flows, navs, carry, fin_bal, uplift = [], [], [], [], {}
    for i, f in enumerate(sorted(funds.values(), key=lambda x: x["fund_id"])):
        evs = fund_ev.get(f["fund_id"], dict(invest=[], proceed=[], nav={}, cost={}))
        frng = np.random.default_rng(seed * 101 + i)
        fl, nv, cr, fb = run_fund_engine(f, ctx, evs, fee_factor.get(f["fund_id"], 1.0), True, frng)
        if f.get("sub_line_spec"):
            fl0, nv0, _, _ = run_fund_engine(f, ctx, evs, fee_factor.get(f["fund_id"], 1.0), False, np.random.default_rng(seed * 101 + i))
            a, b0 = lp_net_irr(fl, nv), lp_net_irr(fl0, nv0)
            uplift[f["fund_id"]] = dict(net_irr_with_sub_line=round(a, 4), net_irr_without_sub_line=round(b0, 4), uplift_bps=round((a - b0) * 1e4, 0),
                                        fund_age_years=round(years_between(f["first_close"], AS_OF), 1),
                                        meaningful=bool(years_between(f["first_close"], AS_OF) >= 3))  # IRR of a fund < 3 years old is not meaningful
        fund_flows += fl
        navs += nv
        carry += cr
        fin_bal += fb
        last_nav = nv[-1] if nv else None
        f["status"] = ("LIQUIDATED" if last_nav and last_nav["nav"] < 1 and (last_nav["as_of_date"] < AS_OF or f["fund_id"] == "F001")
                       else "HARVESTING" if AS_OF > f["term_end"] - pd.DateOffset(years=3) and AS_OF > f["ip_end"]
                       else "INVESTING" if AS_OF <= f["ip_end"] else "HOLDING")
        if f.get("nav_facility") and f["nav_facility"].get("amount"):
            nf = f["nav_facility"]
            fin_fac_rows.append(dict(financing_id=nf["financing_id"], fund_id=f["fund_id"], facility_type="NAV_FACILITY", lender_name=NAV_LENDER, currency=f["ccy"],
                                     commitment_amount=round(nf["amount"], 2), spread_bps=float(nf["spread"]), reference_rate="USD_TERM_SOFR_3M",
                                     origination_date=nf["date_ts"].strftime("%Y-%m-%d"), maturity_date=(nf["date_ts"] + pd.DateOffset(years=4)).strftime("%Y-%m-%d"),
                                     advance_rate=0.20, max_ltv=0.25))

    flows_df = pd.DataFrame(fund_flows)
    nav_df = pd.DataFrame(navs)

    # ---------------- LP allocations (fee discounts, GP pays no fees, secondary transfer)
    size = {f["fund_id"]: f["size"] for f in funds.values()}
    tr_fid, tr_date, tr_pct = transfer["fund_id"], transfer["date"], transfer["pct"]
    inv_flows, cas = [], []
    orig_cm = commitments.copy()
    # original (pre-transfer) commitment of the seller for share computations
    seller_row = (orig_cm["fund_id"] == tr_fid) & (orig_cm["investor_id"] == transfer["seller"])
    eq_fund_rows, eq_story = [], {}
    self_checks = dict(max_prorata_deviation=0.0)
    for fid, cm in orig_cm.groupby("fund_id"):
        ff = flows_df[flows_df["fund_id"] == fid].sort_values(["transaction_date", "transaction_id"])
        fn = nav_df[nav_df["fund_id"] == fid].sort_values("as_of_date")
        fccy = funds[fid]["ccy"]
        eq_rate = funds[fid]["terms"]["equalization_rate"]
        holders = []
        for c in cm.itertuples():
            amt = c.commitment_amount
            h = dict(investor_id=c.investor_id, commit_now=amt, disc=c.fee_discount_pct, pre=amt, post=amt, start=None, admit=pd.Timestamp(c.commitment_date),
                     close=int(c.close_number), xfer_buyer=False)
            if fid == tr_fid and c.investor_id == transfer["seller"]:
                h["pre"], h["post"] = transfer["original_commitment"], amt
            if fid == tr_fid and c.investor_id == transfer["buyer"]:
                if transfer.get("buyer_existing"):
                    h["pre"] = amt - transfer["original_commitment"] * tr_pct
                else:
                    h["pre"], h["start"], h["xfer_buyer"] = 0.0, tr_date, True
                h["post"] = amt
            holders.append(h)
        tot = size[fid]

        def commit_at(h, d, strict=False):
            """Commitment of an LP at date d; 0 before admission (strict: admitted strictly before d)."""
            if (h["admit"] >= d) if strict else (h["admit"] > d):
                return 0.0
            return (h["pre"] if d <= tr_date else h["post"]) if fid == tr_fid else h["post"]

        def shares(d, strict=False, fee=False):
            w = {h["investor_id"]: commit_at(h, d, strict) * ((1 - h["disc"]) if fee else 1.0) for h in holders}
            den = sum(w.values())
            return {k: (v / den if den > 0 else 0.0) for k, v in w.items()}

        def lp_row(ftid, inv, d, direction, ttype, sub_, amt, suffix=""):
            inv_flows.append(dict(investor_transaction_id=f"{ftid}-{inv}{suffix}", fund_transaction_id=ftid, investor_id=inv, fund_id=fid,
                                  transaction_date=d.strftime("%Y-%m-%d"), direction=direction, transaction_type=ttype, transaction_subtype=sub_,
                                  amount=round(amt, 2), currency=fccy))
            return round(amt, 2)

        start_n = len(inv_flows)
        share_cache = {}
        for r in ff.itertuples():
            is_fee = r.transaction_type == "MANAGEMENT_FEE"
            key = (r.transaction_date, is_fee)
            if key not in share_cache:
                share_cache[key] = shares(r.transaction_date, fee=is_fee)
            sh = share_cache[key]
            for h in holders:
                s = sh[h["investor_id"]]
                if s <= 0:
                    continue
                lp_row(r.transaction_id, h["investor_id"], r.transaction_date, r.direction, r.transaction_type, r.transaction_subtype, r.amount * s)

        # ---- subsequent-close equalisation (not for the secondary-transfer buyer, which is not a fund close)
        close_dates = sorted({h["admit"] for h in holders if not h["xfer_buyer"]})
        calls = ff[ff["direction"] == "CALL"]
        eq_n = 0
        for t_ in close_dates[1:]:
            prior = calls[calls["transaction_date"] < t_]
            if prior.empty:
                continue
            eq_n += 1
            new_ids = {h["investor_id"] for h in holders if h["admit"] == t_ and not h["xfer_buyer"]}
            pay = {}  # (investor, transaction_type) -> equalisation contribution
            refund, int_pay, int_rec = {}, {}, {}
            for r in prior.itertuples():
                is_fee = r.transaction_type == "MANAGEMENT_FEE"
                s_old, s_new = shares(t_, strict=True, fee=is_fee), shares(t_, fee=is_fee)
                days = (t_ - r.transaction_date).days
                for inv in s_new:
                    dlt = r.amount * (s_new[inv] - s_old[inv])
                    if inv in new_ids and dlt > 0:
                        pay[(inv, r.transaction_type)] = pay.get((inv, r.transaction_type), 0.0) + dlt
                        int_pay[inv] = int_pay.get(inv, 0.0) + dlt * eq_rate * days / 365.0
                    elif dlt < 0:
                        refund[inv] = refund.get(inv, 0.0) - dlt
                        int_rec[inv] = int_rec.get(inv, 0.0) - dlt * eq_rate * days / 365.0
            tag = f"{fid}-EQ{eq_n:02d}"
            fsub = {"CAPITAL_CALL": ("CC", "INVESTMENT"), "MANAGEMENT_FEE": ("MF", "MANAGEMENT_FEE"), "FUND_EXPENSES": ("EX", "FUND_EXPENSES")}
            for ttype, (code, fsubtype) in fsub.items():
                rows = {inv: a for (inv, tt), a in pay.items() if tt == ttype and a > 0.005}
                if rows:
                    ftid = f"{tag}-{code}"
                    tot_ = sum(lp_row(ftid, inv, t_, "CALL", ttype, "EQUALIZATION", a) for inv, a in sorted(rows.items()))
                    # fund level: an investor-to-investor rebalancing, not a fee or expense of the fund (keeps the fund NAV bridge clean)
                    eq_fund_rows.append(dict(transaction_id=ftid, fund_id=fid, transaction_date=t_, direction="CALL", transaction_type="CAPITAL_CALL", transaction_subtype="EQUALIZATION",
                                             amount=round(tot_, 2), description=f"Equalisation: subsequent-close investors' share of {ttype.replace('_', ' ').lower()} called before {t_.date()}"))
            legs = (
                (f"{tag}-RET", refund, "DISTRIBUTION", "DISTRIBUTION", "EQUALIZATION_RETURN", "EQUALIZATION_RETURN", "Equalisation: excess contributions returned to earlier-close investors (recallable)"),
                (f"{tag}-INTC", int_pay, "CALL", "CAPITAL_CALL", "EQUALIZATION_INTEREST", "EQUALIZATION_INTEREST", f"Equalisation interest ({eq_rate:.0%} p.a. simple) charged to subsequent-close investors"),
                (f"{tag}-INTD", int_rec, "DISTRIBUTION", "DISTRIBUTION", "EQUALIZATION_INTEREST", "EQUALIZATION_INTEREST",
                 "Equalisation interest paid to earlier-close investors (not recallable)"),
            )
            for ftid, amts, direction, ttype, lsub, fsubtype, desc in legs:
                amts = {k: v for k, v in amts.items() if v > 0.005}
                if not amts:
                    continue
                tot_ = sum(lp_row(ftid, inv, t_, direction, ttype, lsub, a) for inv, a in sorted(amts.items()))
                eq_fund_rows.append(dict(transaction_id=ftid, fund_id=fid, transaction_date=t_, direction=direction, transaction_type=ttype, transaction_subtype=fsubtype,
                                         amount=round(tot_, 2), description=desc))
            if t_ == close_dates[-1]:  # self-check: after the final close every LP has paid in exactly pro rata
                upto = [x for x in inv_flows[start_n:] if x["direction"] == "CALL" or x["transaction_subtype"] == "EQUALIZATION_RETURN"]
                upto = [x for x in upto if pd.Timestamp(x["transaction_date"]) <= t_ and x["transaction_subtype"] not in ("EQUALIZATION_INTEREST", "TRANSFER_IN")]
                fin = calls[calls["transaction_date"] <= t_]
                for h in holders:
                    if h["xfer_buyer"]:
                        continue
                    got = sum((x["amount"] if x["direction"] == "CALL" else -x["amount"]) for x in upto if x["investor_id"] == h["investor_id"])
                    exp_ = sum(r.amount * shares(t_, fee=r.transaction_type == "MANAGEMENT_FEE")[h["investor_id"]] for r in fin.itertuples())
                    dev = abs(got - exp_)
                    self_checks["max_prorata_deviation"] = max(self_checks["max_prorata_deviation"], dev)
                    if dev > 1.0 + 0.01 * len(fin):
                        raise AssertionError(f"equalisation: {fid} {h['investor_id']} paid {got:,.2f} vs pro-rata {exp_:,.2f}")
            eq_story.setdefault(fid, []).append(dict(close_date=t_.strftime("%Y-%m-%d"), new_investors=len(new_ids), equalisation_contributions=round(sum(pay.values()), 2),
                                                     equalisation_interest=round(sum(int_pay.values()), 2)))
        # secondary transfer: non-cash transfer of the capital account at NAV (no fund-level transaction)
        xfer_value = 0.0
        if fid == tr_fid:
            nav_t = fn[fn["as_of_date"] == tr_date]["nav"]
            seller_pre = transfer["original_commitment"] / tot
            xfer_value = float(nav_t.iloc[0]) * seller_pre * tr_pct if len(nav_t) else 0.0
            transfer["transfer_value"] = round(xfer_value, 2)  # NAV of the interest moved between the capital accounts
            price = round(xfer_value * transfer["price_pct_nav"], 2)  # consideration paid by the buyer to the seller
            transfer["transfer_price"] = price
            for leg, inv_id, direction, ttype, sub_, fsub, desc in (
                    ("OUT", transfer["seller"], "DISTRIBUTION", "DISTRIBUTION", "TRANSFER_OUT", "TRANSFER_OUT",
                     "Secondary transfer of an LP interest: sale proceeds to the selling LP (LP-to-LP; offsets the matching transfer-in, no net fund cash)"),
                    ("IN", transfer["buyer"], "CALL", "CAPITAL_CALL", "TRANSFER_IN", "TRANSFER_IN",
                     "Secondary transfer of an LP interest: purchase price paid by the buying LP (LP-to-LP; offsets the matching transfer-out, no net fund cash)")):
                ftid = f"{fid}-XFER-001-{leg}"
                inv_flows.append(dict(investor_transaction_id=f"{ftid}-{inv_id}", fund_transaction_id=ftid, investor_id=inv_id, fund_id=fid,
                                      transaction_date=tr_date.strftime("%Y-%m-%d"), direction=direction, transaction_type=ttype, transaction_subtype=sub_,
                                      amount=price, currency=funds[fid]["ccy"]))
                eq_fund_rows.append(dict(transaction_id=ftid, fund_id=fid, transaction_date=tr_date, direction=direction, transaction_type=ttype,
                                         transaction_subtype=fsub, amount=price, description=desc))
        # capital account statements (from the quarter of admission)
        lp_rows = pd.DataFrame(inv_flows[start_n:])
        lp_cum = {}
        for h in holders:
            mine = lp_rows[lp_rows["investor_id"] == h["investor_id"]] if len(lp_rows) else lp_rows
            if len(mine):
                mine = mine.assign(_d=pd.to_datetime(mine["transaction_date"]))
            prev_end = 0.0
            first_q = quarter_end_of(h["start"] if h["start"] is not None else h["admit"])
            for n_ in fn.itertuples():
                qe = n_.as_of_date
                if qe < first_q:
                    continue
                qs = qe - pd.offsets.QuarterEnd(1)
                q = mine[(mine["_d"] > qs) & (mine["_d"] <= qe)] if len(mine) else mine
                calls_q = q[q["direction"] == "CALL"] if len(q) else q

                def sm(df, typ):
                    return float(df.loc[df["transaction_type"] == typ, "amount"].sum()) if len(df) else 0.0

                contrib_inv = sm(calls_q, "CAPITAL_CALL")
                fees = sm(calls_q, "MANAGEMENT_FEE")
                exp = sm(calls_q, "FUND_EXPENSES")
                dist = float(q.loc[q["direction"] == "DISTRIBUTION", "amount"].sum()) if len(q) else 0.0
                sh_q = shares(qe + pd.Timedelta(days=1) if (fid == tr_fid and qe == tr_date) else qe)  # transfer effective end of day
                end = n_.nav * sh_q[h["investor_id"]]
                if len(mine):
                    upto = mine[mine["_d"] <= qe]
                    # commitment drawn = calls net of equalisation returns; equalisation interest and transfers sit outside the commitment
                    cum = float(upto.loc[(upto["direction"] == "CALL") & (~upto["transaction_subtype"].isin(["TRANSFER_IN", "EQUALIZATION_INTEREST"])), "amount"].sum()
                                - upto.loc[upto["transaction_subtype"] == "EQUALIZATION_RETURN", "amount"].sum())
                else:
                    cum = 0.0
                commit_now = 0.0 if h["admit"] > qe else (h["pre"] if (fid == tr_fid and qe < tr_date) else h["post"])
                if fid == tr_fid and qe >= tr_date and h["investor_id"] in (transfer["seller"], transfer["buyer"]):
                    # contributed capital follows the transferred interest
                    if "_seller_cum_t" not in lp_cum and h["investor_id"] == transfer["seller"]:
                        sm_ = mine[mine["_d"] <= tr_date]
                        lp_cum["_seller_cum_t"] = float(sm_.loc[(sm_["direction"] == "CALL") & (~sm_["transaction_subtype"].isin(["EQUALIZATION_INTEREST"])), "amount"].sum()
                                                        - sm_.loc[sm_["transaction_subtype"] == "EQUALIZATION_RETURN", "amount"].sum())
                    if h["investor_id"] == transfer["seller"]:
                        cum = cum - lp_cum["_seller_cum_t"] * tr_pct
                    elif "_seller_cum_t" in lp_cum:
                        cum = cum + lp_cum["_seller_cum_t"] * tr_pct
                cas.append(dict(statement_id=f"CAS-{fid}-{h['investor_id']}-{qlabel(qe)}", investor_id=h["investor_id"], fund_id=fid,
                                period_start_date=(qs + pd.Timedelta(days=1)).strftime("%Y-%m-%d"), period_end_date=qe.strftime("%Y-%m-%d"), currency=n_.currency,
                                balances=dict(beginning_balance=round(prev_end, 2), contributions_investments=round(contrib_inv, 2), contributions_management_fees=round(fees, 2),
                                              contributions_expenses=round(exp, 2), distributions=round(dist, 2),
                                              net_investment_income_and_gains=round(end - prev_end - contrib_inv - fees - exp + dist, 2), ending_balance=round(end, 2)),
                                commitment=dict(commitment_amount=round(commit_now, 2), cumulative_contributions=round(cum, 2),
                                                unfunded_commitment=round(max(commit_now - cum, 0), 2)),
                                issued_date=(qe + pd.Timedelta(days=int(rng.integers(45, 75)))).strftime("%Y-%m-%d")))
                prev_end = end
    inv_flows_df = pd.DataFrame(inv_flows)
    cas_df = pd.DataFrame(cas)
    if eq_fund_rows:  # fund-level legs of the equalisation, so LP allocations reconcile to fund transactions
        eq = pd.DataFrame(eq_fund_rows)
        eq["notice_date"] = [ctx.bday_on_or_before(d - pd.Timedelta(days=10)) for d in eq["transaction_date"]]
        eq["currency"] = eq["fund_id"].map({k: v["ccy"] for k, v in funds.items()})
        eq["recallable"] = eq["transaction_id"].str.endswith("-RET")
        flows_df = pd.concat([flows_df, eq[flows_df.columns]], ignore_index=True)

    # ---------------- self-checks: nothing before the first close / before an LP's admission; LP flows reconcile to fund flows
    fc_map = {k: ctx.bday_on_or_after(v["first_close"]) for k, v in funds.items()}
    early_fund = int((flows_df["transaction_date"] < flows_df["fund_id"].map(fc_map)).sum())
    adm = commitments.assign(_a=pd.to_datetime(commitments["commitment_date"])).set_index(["investor_id", "fund_id"])["_a"]
    lp_adm = inv_flows_df.set_index(["investor_id", "fund_id"]).index.map(adm)
    early_lp = int((pd.to_datetime(inv_flows_df["transaction_date"]).values < np.asarray(lp_adm, dtype="datetime64[ns]")).sum())
    rec = inv_flows_df.groupby("fund_transaction_id")["amount"].sum().reindex(flows_df["transaction_id"]).fillna(0.0).values - flows_df["amount"].values
    breaks = int((np.abs(rec) > 1.0).sum())
    unmatched = sorted(set(inv_flows_df["fund_transaction_id"]) - set(flows_df["transaction_id"]))
    self_checks.update(fund_flows_before_first_close=early_fund, lp_flows_before_commitment_date=early_lp, allocation_breaks=breaks,
                       lp_flows_without_fund_transaction=unmatched, max_prorata_deviation=round(self_checks["max_prorata_deviation"], 2))
    # capital-account statements agree with the commitment register (as of each statement date: before the transfer
    # the seller still holds the transferred slice; from the transfer date the register amounts apply)
    reg = commitments.set_index(["investor_id", "fund_id"])["commitment_amount"].astype(float)
    cas_chk = cas_df[["investor_id", "fund_id", "period_end_date"]].copy()
    cas_chk["stated"] = [c["commitment_amount"] for c in cas_df["commitment"]]
    cas_chk["register"] = cas_chk.set_index(["investor_id", "fund_id"]).index.map(reg).values
    pre = (cas_chk["fund_id"] == tr_fid) & (pd.to_datetime(cas_chk["period_end_date"]) < tr_date)
    cas_chk.loc[pre & (cas_chk["investor_id"] == transfer["seller"]), "register"] = transfer["original_commitment"]
    cas_mismatch = int((np.abs(cas_chk["stated"] - cas_chk["register"]) > 0.01).sum())
    latest = cas_chk.sort_values("period_end_date").groupby(["investor_id", "fund_id"]).tail(1)
    latest_mismatch = int((np.abs(latest["stated"] - reg.reindex(latest.set_index(["investor_id", "fund_id"]).index).values) > 0.01).sum())
    self_checks.update(cas_commitment_mismatches=cas_mismatch, latest_cas_vs_register_mismatches=latest_mismatch)
    if early_fund or early_lp or breaks or unmatched or cas_mismatch or latest_mismatch:
        raise AssertionError(f"generator self-check failed: {self_checks}")

    # ---------------- NAV reports: ESTIMATE / FINAL / RESTATED versions, filed in the quarter they were reported
    nav_reports = []
    for r in nav_df.itertuples():
        base = dict(fund_id=r.fund_id, period_end_date=r.as_of_date.strftime("%Y-%m-%d"), currency=r.currency,
                    gross_asset_value=round(r.gross_asset_value, 2), accrued_carried_interest=round(r.accrued_carry, 2),
                    cumulative_carried_interest_paid=round(r.carry_paid_cumulative, 2), cash_and_equivalents=round(r.cash, 2))
        if rng.random() < 0.25:
            nav_reports.append({**base, "net_asset_value": round(r.nav * rng.uniform(0.97, 1.03), 2), "report_status": "ESTIMATE",
                                "reported_at": (r.as_of_date + pd.Timedelta(days=int(rng.integers(20, 30)))).strftime("%Y-%m-%d %H:%M:%S")})
        # restatements only where the RESTATED report lands before the extract cut-off, so the latest
        # visible NAV always ties to the capital accounts (no pending restatement at the as-of date)
        if rng.random() < 0.06 and r.as_of_date <= AS_OF - pd.Timedelta(days=70):
            nav_reports.append({**base, "net_asset_value": round(r.nav * rng.uniform(0.985, 1.015), 2), "report_status": "FINAL",
                                "reported_at": (r.as_of_date + pd.Timedelta(days=int(rng.integers(55, 70)))).strftime("%Y-%m-%d %H:%M:%S")})
            nav_reports.append({**base, "net_asset_value": round(r.nav, 2), "report_status": "RESTATED",
                                "reported_at": (r.as_of_date + pd.Timedelta(days=int(rng.integers(110, 140)))).strftime("%Y-%m-%d %H:%M:%S")})
        else:
            nav_reports.append({**base, "net_asset_value": round(r.nav, 2), "report_status": "FINAL",
                                "reported_at": (r.as_of_date + pd.Timedelta(days=int(rng.integers(55, 70)))).strftime("%Y-%m-%d %H:%M:%S")})
    nav_rep_df = pd.DataFrame(nav_reports)
    nav_rep_df = nav_rep_df[pd.to_datetime(nav_rep_df["reported_at"]) <= AS_OF + pd.Timedelta(days=75)]

    # ---------------- valuation restatements (version 2) for ~3% of marks
    vals_df = pd.DataFrame(pe_out["vals"])
    rest = vals_df.sample(frac=0.03, random_state=21).copy()
    rest["fair_value"] = (rest["fair_value"] * rng.uniform(0.95, 1.05, len(rest))).round(2)
    rest["version"] = 2
    rest["reported_at"] = (pd.to_datetime(rest["reported_at"]) + pd.Timedelta(days=45)).dt.strftime("%Y-%m-%d %H:%M:%S")
    vals_df = pd.concat([vals_df, rest], ignore_index=True)
    ctx.defects.append({"feed": "portfolio_monitoring/valuations", "defect": "restated_versions", "count": int(len(rest))})

    fins_df = pd.DataFrame(pe_out["fins"])
    bad = fins_df[fins_df["revenue_ltm"] > 0].sample(3, random_state=31).index
    fins_df.loc[bad, "revenue_ltm"] = fins_df.loc[bad, "revenue_ltm"] * 1000  # unit error (thousands vs units)
    miss = fins_df.sample(frac=0.01, random_state=32).index
    fins_df.loc[miss, "ebitda_ltm"] = np.nan
    ctx.defects += [{"feed": "portfolio_monitoring/company_financials", "defect": "revenue_unit_error_x1000", "count": 3},
                    {"feed": "portfolio_monitoring/company_financials", "defect": "missing_ebitda", "count": int(len(miss))}]

    pos_df = pd.DataFrame(cr_out["positions"])
    neg = pos_df[pos_df["principal_outstanding"] > 0].sample(5, random_state=41).index
    pos_df.loc[neg, "principal_outstanding"] *= -1
    ctx.defects.append({"feed": "loan_servicing/loan_positions", "defect": "negative_principal_sign_error", "count": 5})

    # ---------------- borrowers & borrower financials (obligor level, once per borrower)
    brows, bfins = [], []
    for b in cstate["borrowers"].values():
        brows.append(dict(borrower_id=b["borrower_id"], borrower_name=b["borrower_name"], sector=b["sector"], sector_code=SECTORS[b["sector"]]["code"],
                          country_code=b["country"], sponsor_name=b["sponsor"], sponsor_backed=b["sponsor"] is not None, ebitda_at_close=round(b["ebitda0"], 2),
                          currency=b["currency"], company_id=b["company_id"]))
        brng = np.random.default_rng(seed * 7 + int(b["borrower_id"][1:]))
        lev_t = b["lev_tranche"]
        for qe, p in sorted(b["path"].items()):
            e = p["ebitda"]
            bfins.append(dict(borrower_id=b["borrower_id"], period_end_date=qe.strftime("%Y-%m-%d"), reported_date=(qe + pd.Timedelta(days=int(brng.integers(35, 60)))).strftime("%Y-%m-%d"),
                              revenue_ltm=round(e / brng.uniform(0.15, 0.30), 2), ebitda_ltm=round(e, 2), total_debt=round(p["debt"], 2),
                              senior_debt=round(p["debt"] * (1 - lev_t / b["lev0"] if b["primary_type"] in ("MEZZANINE_NOTE", "SECOND_LIEN_TERM_LOAN") else 1.0), 2),
                              cash_balance=round(abs(e) * brng.uniform(0.1, 0.4), 2), interest_expense_ltm=round(p["interest"], 2),
                              capex_ltm=round(abs(e) * brng.uniform(0.1, 0.3), 2),
                              enterprise_value_estimate=round(max(e, 0) * b["ev_mult"] * anchor_at(BUYOUT_MULT, qe) / anchor_at(BUYOUT_MULT, b["start"]) * math.exp(brng.normal(0, 0.05)), 2),
                              currency=b["currency"]))

    # ---------------- fund master (SCD2: three snapshots)
    def fund_row(f, status, updated):
        t = f["terms"]
        legal = f.get("legal") or ("SCSp" if f["ccy"] == "EUR" else "LP")
        return dict(fund_id=f["fund_id"], fund_name=f["fund_name"], general_partner=GP_NAME, strategy=f["strategy"], sub_strategy=f["sub_strategy"],
                    vintage_year=f["vintage"], fund_currency=f["ccy"], target_size=round(f["target"], 0), fund_size=f["size"],
                    first_close_date=f["first_close"].strftime("%Y-%m-%d"), final_close_date=f["final_close"].strftime("%Y-%m-%d"),
                    investment_period_end_date=f["ip_end"].strftime("%Y-%m-%d"), term_end_date=f["term_end"].strftime("%Y-%m-%d"),
                    management_fee_rate=t["fee"], post_ip_management_fee_rate=t["post_fee"], fee_basis_investment_period=t["fee_basis_ip"],
                    carried_interest_rate=t["carry"], preferred_return_rate=t["pref"], catch_up_rate=t["catch_up"], waterfall_type="EUROPEAN",
                    recycling_allowed=t["recycle"], primary_region=f["region"], primary_benchmark=f["benchmark"],
                    domicile=("Luxembourg" if f["ccy"] == "EUR" else "Delaware"), legal_structure=legal, fund_status=status, updated_at=updated)

    snaps = []
    for f in funds.values():
        snaps.append(fund_row(f, "FUNDRAISING", (f["first_close"] - pd.Timedelta(days=30)).strftime("%Y-%m-%d 00:00:00")))
        if f["ip_end"] <= pd.Timestamp("2024-12-31"):
            snaps.append(fund_row(f, "HOLDING" if f["term_end"] > pd.Timestamp("2024-12-31") else "HARVESTING", "2024-12-31 18:00:00"))
        snaps.append(fund_row(f, f["status"], "2026-09-30 18:00:00"))
    funds_hist = pd.DataFrame(snaps)

    investors_v2 = investors.sample(8, random_state=51).copy()
    investors_v2["relationship_manager"] = "Investor Relations - Strategic Accounts"
    investors_v2["updated_at"] = "2025-03-31 09:00:00"

    # ---------------- write raw zone
    os.makedirs(out, exist_ok=True)
    write_df(funds_hist[funds_hist["updated_at"] < "2024-01-01"], out, "fund_admin/funds/funds_snapshot_initial.csv")
    write_df(funds_hist[(funds_hist["updated_at"] >= "2024-01-01") & (funds_hist["updated_at"] < "2026-01-01")], out, "fund_admin/funds/funds_snapshot_2024-12-31.csv")
    write_df(funds_hist[funds_hist["updated_at"] >= "2026-01-01"], out, "fund_admin/funds/funds_snapshot_2026-09-30.csv")
    write_df(investors, out, "fund_admin/investors/investors_initial.json", "json")
    write_df(investors_v2, out, "fund_admin/investors/investors_update_2025-03-31.json", "json")
    write_df(commitments, out, "fund_admin/commitments/commitments.csv")

    fdf = flows_df.copy()
    fdf["transaction_date"] = fdf["transaction_date"].dt.strftime("%Y-%m-%d")
    fdf["notice_date"] = fdf["notice_date"].dt.strftime("%Y-%m-%d")
    fdf = inject_cash_flow_defects(ctx, fdf, "fund_admin/fund_cash_flows")
    write_by_quarter(fdf, "notice_date", out, "fund_admin/fund_cash_flows", "fund_cash_flows")
    idup = inv_flows_df.sample(frac=0.003, random_state=15)
    inv_flows_df = pd.concat([inv_flows_df, idup], ignore_index=True)
    ctx.defects.append({"feed": "fund_admin/investor_cash_flows", "defect": "exact_duplicate_rows", "count": int(len(idup))})
    write_by_quarter(inv_flows_df, "transaction_date", out, "fund_admin/investor_cash_flows", "investor_cash_flows")
    write_by_quarter(nav_rep_df, "reported_at", out, "fund_admin/fund_nav_reports", "fund_nav_reports")
    write_by_quarter(cas_df, "period_end_date", out, "fund_admin/capital_account_statements", "capital_account_statements", "json")
    write_df(pd.DataFrame(carry), out, "fund_admin/carried_interest/carried_interest_payments.csv")
    write_df(pd.DataFrame(fin_fac_rows), out, "fund_admin/fund_financing_facilities/fund_financing_facilities.csv")
    write_by_quarter(pd.DataFrame(fin_bal), "as_of_date", out, "fund_admin/fund_financing_balances", "fund_financing_balances")

    write_df(pd.DataFrame(pe_out["companies"]), out, "portfolio_monitoring/companies/companies.json", "json")
    write_df(pd.DataFrame(pe_out["investments"]), out, "portfolio_monitoring/investments/investments.csv")
    write_by_quarter(pd.DataFrame(pe_out["txns"]), "transaction_date", out, "portfolio_monitoring/investment_transactions", "investment_transactions")
    write_by_quarter(fins_df, "period_end_date", out, "portfolio_monitoring/company_financials", "company_financials")
    write_by_quarter(vals_df, "reported_at", out, "portfolio_monitoring/valuations", "valuations")
    docs_df = pd.DataFrame(pe_out["docs"])[["document_id", "company_id", "investment_id", "document_type", "period_end_date", "author", "title", "body"]]
    for y, part in docs_df.groupby(docs_df["period_end_date"].str.slice(0, 4)):
        write_df(part, out, f"portfolio_monitoring/board_commentary/board_commentary_{y}.json", "json")

    write_df(pd.DataFrame(brows), out, "loan_servicing/borrowers/borrowers.json", "json")
    write_df(pd.DataFrame(cr_out["facilities"]), out, "loan_servicing/loan_facilities/loan_facilities.csv")
    write_by_quarter(pos_df, "as_of_date", out, "loan_servicing/loan_positions", "loan_positions")
    write_by_quarter(pd.DataFrame(cr_out["ltxns"]), "transaction_date", out, "loan_servicing/loan_transactions", "loan_transactions")
    write_by_quarter(pd.DataFrame(bfins), "period_end_date", out, "loan_servicing/borrower_financials", "borrower_financials")
    write_by_quarter(pd.DataFrame(cr_out["cov_tests"]), "test_date", out, "loan_servicing/covenant_tests", "covenant_tests")
    write_df(pd.DataFrame(cr_out["amendments"]), out, "loan_servicing/facility_amendments/facility_amendments.csv")

    for y, part in idx.groupby(idx["price_date"].str.slice(0, 4)):
        write_df(part, out, f"market_data/index_levels/index_levels_{y}.csv")
    write_df(idx_meta, out, "market_data/index_metadata/index_metadata.csv")
    write_df(rates, out, "market_data/reference_rates/reference_rates.csv")
    write_df(fx, out, "market_data/fx_rates/fx_rates.csv")
    write_df(peers, out, "market_data/peer_benchmarks/peer_benchmarks.csv")

    write_df(pd.DataFrame([dict(sector=k, sector_code=v["code"], sector_group=("Defensive" if k in ("Healthcare", "Business Services", "Media & Telecom") else "Cyclical")) for k, v in SECTORS.items()]),
             out, "reference/sectors/sectors.csv")
    write_df(pd.DataFrame([dict(country_code=c, country_name=n_, region=r) for r, opts in REGIONS.items() for c, n_, _ in opts]), out, "reference/countries/countries.csv")

    story = dict(
        continuation_vehicle=dict(fund_id=cv["fund_id"], source_fund=cv["cv_from"], date=cv["cv_date"], companies=cv.get("cv_deals"),
                                  purchase_price=round(cv_price, 2), fund_size=cv["size"]),
        coinvest_spv=dict(fund_id=next(f["fund_id"] for f in funds.values() if f.get("spv_from")), project=next(f.get("project") for f in funds.values() if f.get("spv_from"))),
        nav_facility={f["fund_id"]: dict(date=f["nav_facility"]["date_ts"].strftime("%Y-%m-%d"), amount=round(f["nav_facility"].get("amount", 0.0), 2)) for f in funds.values() if f.get("nav_facility")},
        sub_line_irr_uplift=uplift,
        lp_transfer={k: (v.strftime("%Y-%m-%d") if isinstance(v, pd.Timestamp) else v) for k, v in transfer.items()},
        equalisation=dict(rate=EQUALIZATION_RATE, convention="simple interest from each original call date to the subsequent close", closes=eq_story),
        overlap_borrowers=[dict(borrower_id=b["borrower_id"], company_id=b["company_id"], sponsor=b["sponsor"]) for b in cstate["borrowers"].values() if b["company_id"]],
    )
    manifest = dict(generated_as_of=AS_OF.strftime("%Y-%m-%d"), seed=seed, funds=len(funds), companies=len(pe_out["companies"]), loans=len(cr_out["facilities"]),
                    borrowers=len(brows), investors=len(investors), fund_cash_flows=len(flows_df), investor_cash_flows=len(inv_flows_df),
                    facility_amendments=len(cr_out["amendments"]), self_checks=self_checks, story=story, defects=ctx.defects)
    os.makedirs(os.path.join(out, "_manifest"), exist_ok=True)
    with open(os.path.join(out, "_manifest", "data_quality_defects.json"), "w") as fh:
        json.dump(manifest, fh, indent=2, default=str)
    return manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description="Generate synthetic private markets raw data")
    ap.add_argument("--out", default="data/raw", help="output folder (local path or /Volumes/... path)")
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args(argv)
    m = generate(a.out, a.seed)
    print(json.dumps({k: v for k, v in m.items() if k not in ("defects", "story")}, indent=2))
    print(json.dumps(m["story"], indent=2, default=str)[:4000])


if __name__ == "__main__":
    main()

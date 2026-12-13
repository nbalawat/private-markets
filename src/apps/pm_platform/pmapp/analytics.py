"""Read-side queries against the governed consumption layer (SQL warehouse or local DuckDB).

Every LP-level query is additionally scoped to the caller's entitled investor ids, on top of the
Unity Catalog row filter that already applies when running as the user.
"""

from __future__ import annotations

from collections.abc import Callable

import pandas as pd

from .backends import in_clause

Run = Callable[..., pd.DataFrame]

FUND_BASIS = "currency_basis = 'LOCAL' AND benchmark_code = primary_benchmark"
LATEST_PER_FUND = "QUALIFY row_number() OVER (PARTITION BY fund_id ORDER BY as_of_date DESC) = 1"


# ------------------------------------------------------------------------------------------ LP side
def lp_programme_latest(run: Run, investor_id: str) -> pd.DataFrame:
    return run("""SELECT * FROM {cons}.lp_portfolio_performance WHERE investor_id = :inv
                  QUALIFY row_number() OVER (PARTITION BY portfolio_scope ORDER BY as_of_date DESC) = 1""", {"inv": investor_id})


def lp_programme_history(run: Run, investor_id: str) -> pd.DataFrame:
    return run("""SELECT as_of_date, portfolio_scope, paid_in, distributed, nav, unfunded, irr, tvpi, dpi, ks_pme
                  FROM {cons}.lp_portfolio_performance WHERE investor_id = :inv ORDER BY as_of_date""", {"inv": investor_id})


def lp_funds_latest(run: Run, investor_id: str) -> pd.DataFrame:
    return run("""SELECT fund_id, fund_name, strategy, sub_strategy, vintage_year, fund_currency, as_of_date, commitment, paid_in,
                         distributed, nav, unfunded, irr, tvpi, dpi, rvpi, ks_pme, direct_alpha, benchmark_code
                  FROM {cons}.lp_fund_performance WHERE investor_id = :inv
                  QUALIFY row_number() OVER (PARTITION BY fund_id ORDER BY as_of_date DESC) = 1
                  ORDER BY vintage_year, fund_id""", {"inv": investor_id})


def lp_fund_history(run: Run, investor_id: str, fund_id: str) -> pd.DataFrame:
    return run("""SELECT as_of_date, paid_in, distributed, nav, unfunded, irr, tvpi, dpi, ks_pme
                  FROM {cons}.lp_fund_performance WHERE investor_id = :inv AND fund_id = :fund ORDER BY as_of_date""",
               {"inv": investor_id, "fund": fund_id})


def lp_capital_accounts(run: Run, investor_id: str, fund_id: str) -> pd.DataFrame:
    return run("""SELECT period_start_date, period_end_date, currency, beginning_balance, contributions_total, contributions_investments,
                         contributions_management_fees, contributions_expenses, distributions, net_investment_income_and_gains,
                         ending_balance, commitment_amount, cumulative_contributions, unfunded_commitment, issued_date
                  FROM {cons}.lp_capital_account WHERE investor_id = :inv AND fund_id = :fund ORDER BY period_end_date DESC""",
               {"inv": investor_id, "fund": fund_id})


def lp_cash_flows(run: Run, investor_id: str, fund_id: str | None = None) -> pd.DataFrame:
    extra = " AND fund_id = :fund" if fund_id else ""
    p = {"inv": investor_id} | ({"fund": fund_id} if fund_id else {})
    return run(f"""SELECT flow_date, fund_id, direction, transaction_type, transaction_subtype, amount, currency, contribution_usd, distribution_usd
                   FROM {{cons}}.lp_cash_flows WHERE investor_id = :inv{extra} ORDER BY flow_date DESC""", p)


def lp_liquidity(run: Run, investor_id: str) -> pd.DataFrame:
    return run("SELECT * FROM {cons}.lp_liquidity WHERE investor_id = :inv ORDER BY as_of_date", {"inv": investor_id})


def lp_forecast(run: Run, investor_id: str) -> pd.DataFrame:
    return run("""SELECT forecast_quarter_end, sum(projected_call_usd) AS calls, sum(projected_distribution_usd) AS distributions,
                         sum(projected_nav_usd) AS nav, sum(projected_unfunded_usd) AS unfunded
                  FROM {cons}.lp_cash_flow_forecast WHERE investor_id = :inv GROUP BY forecast_quarter_end ORDER BY forecast_quarter_end""",
               {"inv": investor_id})


def lp_exposure(run: Run, investor_id: str, dimension: str) -> pd.DataFrame:
    return run("""SELECT dimension_value, look_through_value_usd, weight FROM {cons}.lp_look_through_exposure
                  WHERE investor_id = :inv AND dimension = :dim
                    AND as_of_date = (SELECT max(as_of_date) FROM {cons}.lp_look_through_exposure WHERE investor_id = :inv)
                  ORDER BY look_through_value_usd DESC""", {"inv": investor_id, "dim": dimension})


def fund_lp_positions(run: Run, fund_id: str, investor_ids: list[str] | None = None) -> pd.DataFrame:
    """Latest commitment / paid-in / unfunded per LP in a fund (basis for call & distribution allocation)."""
    extra, p = "", {"fund": fund_id}
    if investor_ids is not None:
        frag, ip = in_clause("i", investor_ids)
        extra, p = f" AND investor_id IN {frag}", p | ip
    return run(f"""SELECT investor_id, investor_name, commitment, paid_in, distributed, nav, unfunded, irr, tvpi, dpi, as_of_date
                   FROM {{cons}}.lp_fund_performance WHERE fund_id = :fund{extra}
                   QUALIFY row_number() OVER (PARTITION BY investor_id ORDER BY as_of_date DESC) = 1 ORDER BY commitment DESC""", p)


# ------------------------------------------------------------------------------------------ GP side
def funds_latest(run: Run) -> pd.DataFrame:
    return run(f"SELECT * FROM {{cons}}.fund_performance WHERE {FUND_BASIS} {LATEST_PER_FUND} ORDER BY fund_id")


def funds_latest_usd(run: Run) -> pd.DataFrame:
    return run(f"""SELECT fund_id, strategy, sub_strategy, commitment, paid_in, distributed, nav, unfunded FROM {{cons}}.fund_performance
                   WHERE currency_basis = 'USD' AND benchmark_code = 'GLOBAL_EQUITY_TR' {LATEST_PER_FUND}""")


def fund_history(run: Run, fund_id: str) -> pd.DataFrame:
    return run(f"SELECT * FROM {{cons}}.fund_performance WHERE fund_id = :f AND {FUND_BASIS} ORDER BY as_of_date", {"f": fund_id})


def fund_benchmarks_latest(run: Run, fund_id: str) -> pd.DataFrame:
    return run("""SELECT fund_id, as_of_date, currency_basis, benchmark_code, ks_pme, direct_alpha, ln_pme_irr, pme_plus_irr, pme_plus_lambda, pme_plus_reliable, irr FROM {cons}.fund_performance
                  WHERE fund_id = :f AND currency_basis = 'LOCAL'
                    AND as_of_date = (SELECT max(as_of_date) FROM {cons}.fund_performance WHERE fund_id = :f)""", {"f": fund_id})


def gross_to_net_latest(run: Run) -> pd.DataFrame:
    return run(f"SELECT * FROM {{cons}}.fund_gross_to_net {LATEST_PER_FUND}")


def peers_latest(run: Run) -> pd.DataFrame:
    return run(f"SELECT * FROM {{cons}}.fund_peer_ranking {LATEST_PER_FUND}")


def nav_bridge(run: Run, fund_id: str) -> pd.DataFrame:
    return run("SELECT * FROM {cons}.fund_nav_bridge WHERE fund_id = :f ORDER BY as_of_date", {"f": fund_id})


def deals(run: Run, fund_id: str | None = None) -> pd.DataFrame:
    if fund_id:
        return run("SELECT * FROM {cons}.deal_performance WHERE fund_id = :f ORDER BY total_value DESC", {"f": fund_id})
    return run("SELECT * FROM {cons}.deal_performance ORDER BY total_value DESC")


def firm_aum(run: Run) -> pd.DataFrame:
    return run("SELECT as_of_date, strategy, sum(nav_usd) AS nav_usd, sum(dry_powder_usd) AS dry_powder_usd, sum(aum_usd) AS aum_usd "
               "FROM {cons}.firm_aum GROUP BY as_of_date, strategy ORDER BY as_of_date")


def credit_portfolio(run: Run) -> pd.DataFrame:
    return run("SELECT * FROM {cons}.credit_portfolio ORDER BY as_of_date")


def covenant_watchlist(run: Run) -> pd.DataFrame:
    return run("""SELECT loan_id, borrower_id, borrower_name, sector, fund_id, seniority, covenant_type, threshold, actual_value, headroom_pct,
                         headroom_change, breaches_last_4, waivers_last_4, is_breach, early_warning, deteriorating, test_date
                  FROM {cons}.covenant_monitoring WHERE early_warning OR is_breach OR deteriorating ORDER BY headroom_pct""")


def open_loans_latest(run: Run, fund_id: str) -> pd.DataFrame:
    return run("""SELECT loan_id, borrower_name, sector, seniority, facility_type, loan_status, internal_risk_rating, rating_change_qoq,
                         principal_outstanding, fair_value, fair_value_price, spread_bps, total_coupon, ytm, ytw, net_leverage,
                         interest_coverage, loan_to_value, min_covenant_headroom, pd_1y, lgd, ead, expected_loss_1y, as_of_date
                  FROM {cons}.loan_metrics WHERE fund_id = :f AND is_open
                    AND as_of_date = (SELECT max(as_of_date) FROM {cons}.loan_metrics WHERE fund_id = :f)
                  ORDER BY expected_loss_1y DESC""", {"f": fund_id})


def loan_history(run: Run, loan_id: str) -> pd.DataFrame:
    return run("""SELECT as_of_date, fair_value_price, internal_risk_rating, net_leverage, interest_coverage, min_covenant_headroom, loan_status
                  FROM {cons}.loan_metrics WHERE loan_id = :l ORDER BY as_of_date""", {"l": loan_id})


def model_pd_latest(run: Run, fund_id: str) -> pd.DataFrame:
    return run("""SELECT loan_id, model_pd_4q, rating_based_pd_1y, model_expected_loss FROM {cons}.loan_pd_predictions
                  WHERE fund_id = :f AND as_of_date = (SELECT max(as_of_date) FROM {cons}.loan_pd_predictions WHERE fund_id = :f)""", {"f": fund_id})


def fund_forecast(run: Run) -> pd.DataFrame:
    return run("""SELECT forecast_quarter_end, fund_id, contribution, distribution, nav, unfunded FROM {cons}.fund_cash_flow_forecast
                  ORDER BY forecast_quarter_end""")


def nav_restatements(run: Run, fund_id: str | None = None) -> pd.DataFrame:
    if fund_id:
        return run("SELECT * FROM {cons}.nav_restatements WHERE fund_id = :f ORDER BY period_end_date DESC", {"f": fund_id})
    return run("SELECT * FROM {cons}.nav_restatements ORDER BY period_end_date DESC")


def dq_scorecard_latest(run: Run) -> pd.DataFrame:
    return run("SELECT * FROM {cons}.dq_scorecard QUALIFY run_at = max(run_at) OVER () ORDER BY status, control")


def ai_commentary_draft(run: Run, fund_id: str, as_of_date) -> pd.DataFrame:
    return run("SELECT draft_commentary, model, generated_at FROM {cons}.fund_commentary_drafts WHERE fund_id = :f AND as_of_date = :d",
               {"f": fund_id, "d": str(as_of_date)[:10]})


def investors_directory(run: Run) -> pd.DataFrame:
    return run("""SELECT i.investor_id, i.investor_name, i.investor_type, i.region, i.relationship_manager,
                         l.nav_usd, l.unfunded_usd, l.total_exposure_usd, l.calls_ltm_usd, l.distributions_ltm_usd
                  FROM {cons}.investors i
                  LEFT JOIN (SELECT * FROM {cons}.lp_liquidity QUALIFY row_number() OVER (PARTITION BY investor_id ORDER BY as_of_date DESC) = 1) l
                    ON l.investor_id = i.investor_id
                  ORDER BY l.total_exposure_usd DESC NULLS LAST""")

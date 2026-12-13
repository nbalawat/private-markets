-- =====================================================================================
-- Private Markets — analyst question pack
-- Each block answers one business question against the governed consumption layer.
-- Replace ${catalog} with your catalog (e.g. private_markets_dev).
-- Every query is executed by tests/test_analyst_questions.py against a locally built lakehouse.
-- =====================================================================================

-- Q01 | Fund performance | How is every fund performing net of fees, and did it beat public markets?
WITH latest AS (
  SELECT *, row_number() OVER (PARTITION BY fund_id ORDER BY as_of_date DESC) rn
  FROM ${catalog}.consumption.fund_performance
  WHERE currency_basis = 'LOCAL' AND benchmark_code = primary_benchmark)
SELECT fund_name, sub_strategy, vintage_year, as_of_date,
       round(irr * 100, 1) AS net_irr_pct, round(tvpi, 2) AS tvpi, round(dpi, 2) AS dpi, round(rvpi, 2) AS rvpi,
       round(ks_pme, 2) AS ks_pme, round(direct_alpha * 100, 1) AS direct_alpha_pct,
       CASE WHEN ks_pme > 1 THEN 'outperformed' ELSE 'underperformed' END AS vs_public_markets
FROM latest WHERE rn = 1 ORDER BY vintage_year;

-- Q02 | Fund performance | Is the outperformance robust to the choice of benchmark?
SELECT fund_name, benchmark_code, round(ks_pme, 2) AS ks_pme, round(direct_alpha * 100, 1) AS direct_alpha_pct,
       round(ln_pme_irr * 100, 1) AS ln_pme_irr_pct, round(pme_plus_irr * 100, 1) AS pme_plus_irr_pct, round(irr * 100, 1) AS fund_irr_pct
FROM ${catalog}.consumption.fund_performance
WHERE currency_basis = 'LOCAL'
  AND as_of_date = (SELECT max(as_of_date) FROM ${catalog}.consumption.fund_performance)
ORDER BY fund_name, benchmark_code;

-- Q03 | Fund performance | How much of gross performance is lost to fees, expenses and carry?
WITH latest AS (SELECT *, row_number() OVER (PARTITION BY fund_id ORDER BY as_of_date DESC) rn FROM ${catalog}.consumption.fund_gross_to_net)
SELECT fund_name, round(gross_irr * 100, 1) AS gross_irr_pct, round(net_irr * 100, 1) AS net_irr_pct,
       round(irr_gross_net_spread * 100, 1) AS fee_carry_drag_pct, round(gross_moic, 2) AS gross_moic, round(net_tvpi, 2) AS net_tvpi,
       round(cumulative_management_fees / 1e6, 1) AS mgmt_fees_mm, round(total_carry / 1e6, 1) AS carry_paid_and_accrued_mm,
       round(total_cost_pct_of_paid_in * 100, 1) AS total_cost_pct_of_paid_in
FROM latest WHERE rn = 1 ORDER BY fee_carry_drag_pct DESC;

-- Q04 | Peer benchmarking | Where does each fund rank against peers of the same strategy and vintage?
WITH latest AS (SELECT *, row_number() OVER (PARTITION BY fund_id ORDER BY as_of_date DESC) rn FROM ${catalog}.consumption.fund_peer_ranking)
SELECT fund_name, sub_strategy, vintage_year, as_of_date, round(irr * 100, 1) AS irr_pct,
       round(peer_irr_lower_quartile * 100, 1) AS peer_lq_pct, round(peer_irr_median * 100, 1) AS peer_median_pct, round(peer_irr_upper_quartile * 100, 1) AS peer_uq_pct,
       irr_quartile, tvpi_quartile, dpi_quartile, round(irr_percentile) AS irr_percentile
FROM latest WHERE rn = 1 ORDER BY irr_quartile, irr_percentile DESC;

-- Q05 | J-curve | How deep was each fund's J-curve and how long did it take to break even?
WITH latest AS (
  SELECT *, row_number() OVER (PARTITION BY fund_id ORDER BY as_of_date DESC) rn FROM ${catalog}.consumption.fund_performance
  WHERE currency_basis = 'LOCAL' AND benchmark_code = primary_benchmark)
SELECT fund_name, sub_strategy, round(trough_net_cash_flow / commitment * 100, 1) AS trough_pct_of_commitment, trough_date,
       breakeven_date, round(years_to_breakeven, 1) AS years_to_breakeven, round(capital_duration_years, 1) AS capital_duration_years
FROM latest WHERE rn = 1 ORDER BY sub_strategy, years_to_breakeven;

-- Q06 | NAV bridge | What drove NAV change in the most recent quarter for each fund?
WITH latest AS (SELECT *, row_number() OVER (PARTITION BY fund_id ORDER BY as_of_date DESC) rn FROM ${catalog}.consumption.fund_nav_bridge)
SELECT fund_name, as_of_date, round(begin_nav / 1e6, 1) AS begin_nav_mm, round(contributions / 1e6, 1) AS contributions_mm,
       round(-distributions / 1e6, 1) AS distributions_mm, round(gross_value_change / 1e6, 1) AS investment_gains_mm,
       round(fees_and_expenses / 1e6, 1) AS fees_mm, round(carried_interest_change / 1e6, 1) AS carry_mm, round(other / 1e6, 1) AS other_mm,
       round(end_nav / 1e6, 1) AS end_nav_mm, round(quarterly_net_return_modified_dietz * 100, 2) AS quarter_return_pct
FROM latest WHERE rn = 1;

-- Q07 | Firm | How has AUM and dry powder evolved by strategy?
SELECT as_of_date, strategy, round(sum(nav_usd) / 1e9, 2) AS nav_bn, round(sum(dry_powder_usd) / 1e9, 2) AS dry_powder_bn, round(sum(aum_usd) / 1e9, 2) AS aum_bn
FROM ${catalog}.consumption.firm_aum WHERE month(as_of_date) = 12 OR as_of_date = (SELECT max(as_of_date) FROM ${catalog}.consumption.firm_aum)
GROUP BY ALL ORDER BY as_of_date, strategy;

-- Q08 | Deals | Which deals created the most value, and are they realised?
SELECT fund_name, company_name, sector, realization_status, round(holding_period_years, 1) AS hold_years,
       round(invested_capital / 1e6, 1) AS invested_mm, round(total_value / 1e6, 1) AS total_value_mm,
       round(gross_moic, 2) AS gross_moic, round(gross_irr * 100, 1) AS gross_irr_pct
FROM ${catalog}.consumption.deal_performance ORDER BY value_gain DESC LIMIT 15;

-- Q09 | Value creation | Was value created by operations (growth, margins) or by multiple expansion and leverage?
SELECT sub_strategy, round(sum(vc_revenue_growth) / 1e6) AS revenue_growth_mm, round(sum(vc_margin_expansion) / 1e6) AS margin_mm,
       round(sum(vc_multiple_expansion) / 1e6) AS multiple_mm, round(sum(vc_deleveraging) / 1e6) AS deleveraging_mm, round(sum(vc_other) / 1e6) AS other_mm,
       round((sum(vc_revenue_growth) + sum(vc_margin_expansion)) / nullif(sum(vc_total), 0) * 100, 1) AS operational_share_pct
FROM ${catalog}.consumption.deal_performance GROUP BY sub_strategy;

-- Q10 | Deals | Which sectors have the best and worst loss ratios and batting averages?
SELECT sector, count(*) AS deals, round(sum(total_value) / sum(invested_capital), 2) AS pooled_moic,
       round(sum(CASE WHEN is_loss THEN invested_capital - total_value ELSE 0 END) / sum(invested_capital) * 100, 1) AS loss_ratio_pct,
       round(avg(CASE WHEN is_loss THEN 0 ELSE 1 END) * 100, 1) AS batting_average_pct,
       round(avg(CASE WHEN gross_moic >= 3 THEN 1 ELSE 0 END) * 100, 1) AS home_run_pct
FROM ${catalog}.consumption.deal_performance GROUP BY sector ORDER BY loss_ratio_pct DESC;

-- Q11 | Portfolio risk | How concentrated is each fund and how dispersed are outcomes?
SELECT fund_name, deal_count, realized_deal_count, round(loss_ratio * 100, 1) AS loss_ratio_pct, round(batting_average * 100) AS batting_avg_pct,
       round(median_deal_moic, 2) AS median_moic, round(p90_deal_moic, 2) AS p90_moic, round(deal_moic_stddev, 2) AS moic_stddev,
       round(top5_nav_concentration * 100, 1) AS top5_nav_pct, round(nav_hhi, 3) AS nav_hhi
FROM ${catalog}.consumption.fund_portfolio_risk ORDER BY loss_ratio_pct DESC;

-- Q12 | Portfolio companies | Which held companies are deteriorating (falling growth, rising leverage)?
WITH k AS (
  SELECT *, row_number() OVER (PARTITION BY company_id ORDER BY period_end_date DESC) rn
  FROM ${catalog}.consumption.portfolio_company_kpis WHERE is_held)
SELECT company_name, sector, period_end_date, round(revenue_growth_yoy * 100, 1) AS revenue_growth_pct, round(ebitda_margin * 100, 1) AS ebitda_margin_pct,
       round(ebitda_margin_change_yoy_bps) AS margin_change_bps, round(net_leverage, 1) AS net_leverage, round(ev_to_ebitda, 1) AS ev_ebitda, round(rule_of_40, 1) AS rule_of_40
FROM k WHERE rn = 1 AND (revenue_growth_yoy < 0 OR net_leverage > 6) ORDER BY revenue_growth_yoy;

-- Q13 | Exposure | What is the firm's current exposure by sector and region?
WITH latest AS (SELECT fund_id, max(as_of_date) AS d FROM ${catalog}.consumption.fund_exposure GROUP BY fund_id)
SELECT e.dimension, e.dimension_value, round(sum(e.fair_value_usd) / 1e6, 1) AS fair_value_usd_mm
FROM ${catalog}.consumption.fund_exposure e JOIN latest l ON e.fund_id = l.fund_id AND e.as_of_date = l.d
WHERE e.dimension IN ('SECTOR', 'REGION') GROUP BY ALL ORDER BY dimension, fair_value_usd_mm DESC;

-- Q14 | LPs | Which LPs have the best performing private markets programmes (pooled, USD)?
WITH latest AS (SELECT *, row_number() OVER (PARTITION BY investor_id, portfolio_scope ORDER BY as_of_date DESC) rn
                FROM ${catalog}.consumption.lp_portfolio_performance WHERE portfolio_scope = 'ALL')
SELECT investor_name, investor_type, round(commitment / 1e6) AS commitment_mm, round(irr * 100, 1) AS pooled_irr_pct, round(tvpi, 2) AS tvpi,
       round(dpi, 2) AS dpi, round(ks_pme, 2) AS ks_pme_vs_global_equity
FROM latest WHERE rn = 1 ORDER BY pooled_irr_pct DESC LIMIT 10;

-- Q15 | LPs | Which LPs face the largest net capital calls next year relative to their NAV? (liquidity stress)
WITH l AS (SELECT *, row_number() OVER (PARTITION BY investor_id ORDER BY as_of_date DESC) rn FROM ${catalog}.consumption.lp_liquidity)
SELECT investor_name, round(nav_usd / 1e6) AS nav_mm, round(unfunded_usd / 1e6) AS unfunded_mm, round(unfunded_to_nav_ratio, 2) AS unfunded_to_nav,
       round(calls_ltm_usd / 1e6, 1) AS calls_ltm_mm, round(distributions_ltm_usd / 1e6, 1) AS distributions_ltm_mm, round(distribution_to_call_ratio_ltm, 2) AS dist_to_call
FROM l WHERE rn = 1 ORDER BY unfunded_to_nav DESC LIMIT 10;

-- Q16 | LPs | What is an LP's true look-through exposure by sector?
WITH x AS (SELECT investor_id, max(as_of_date) d FROM ${catalog}.consumption.lp_look_through_exposure GROUP BY investor_id)
SELECT e.investor_name, e.dimension_value AS sector, round(e.look_through_value_usd / 1e6, 1) AS value_mm, round(e.weight * 100, 1) AS weight_pct
FROM ${catalog}.consumption.lp_look_through_exposure e JOIN x ON e.investor_id = x.investor_id AND e.as_of_date = x.d
WHERE e.dimension = 'SECTOR' AND e.investor_id = 'LP001' ORDER BY weight_pct DESC;

-- Q17 | Credit | How is each credit fund's book priced and levered today?
WITH latest AS (SELECT *, row_number() OVER (PARTITION BY fund_id ORDER BY as_of_date DESC) rn FROM ${catalog}.consumption.credit_portfolio)
SELECT fund_name, as_of_date, open_loan_count, round(par_outstanding / 1e6) AS par_mm, round(wa_price, 2) AS wa_price, round(wa_spread_bps) AS wa_spread_bps,
       round(wa_all_in_yield_at_par * 100, 2) AS all_in_yield_pct, round(wa_ytm * 100, 2) AS ytm_pct, round(wa_ytw * 100, 2) AS ytw_pct,
       round(wa_net_leverage, 2) AS net_leverage, round(wa_interest_coverage, 2) AS icr, round(wa_ltv * 100, 1) AS ltv_pct,
       round(pct_first_lien * 100) AS first_lien_pct, round(pik_income_share * 100, 1) AS pik_income_pct
FROM latest WHERE rn = 1;

-- Q18 | Credit | How have non-accruals, defaults and losses trended through the rate cycle?
SELECT as_of_date, fund_name, round(non_accrual_rate_cost * 100, 2) AS non_accrual_pct, round(watchlist_rate * 100, 1) AS watchlist_pct,
       round(default_rate_ltm * 100, 2) AS default_rate_ltm_pct, round(net_loss_rate_ltm * 100, 2) AS net_loss_ltm_pct, round(wa_interest_coverage, 2) AS icr
FROM ${catalog}.consumption.credit_portfolio WHERE month(as_of_date) IN (6, 12) ORDER BY fund_name, as_of_date;

-- Q19 | Credit | Which borrowers are closest to breaching covenants, and is headroom shrinking?
SELECT borrower_name, sector, fund_id, covenant_type, threshold, round(actual_value, 2) AS actual, round(headroom_pct * 100, 1) AS headroom_pct,
       round(headroom_change * 100, 1) AS headroom_change_pct, breaches_last_4, waivers_last_4, deteriorating
FROM ${catalog}.consumption.covenant_monitoring WHERE early_warning OR is_breach ORDER BY headroom_pct LIMIT 20;

-- Q20 | Credit | What do recoveries look like by seniority, and how long do workouts take?
SELECT seniority, count(*) AS defaults, round(avg(recovery_rate) * 100, 1) AS avg_recovery_pct, round(avg(realized_lgd) * 100, 1) AS realized_lgd_pct,
       round(avg(modelled_lgd) * 100, 1) AS modelled_lgd_pct, round(avg(months_to_resolution), 1) AS months_to_resolution,
       round(avg(leverage_at_default), 1) AS leverage_at_default
FROM ${catalog}.consumption.credit_default_events GROUP BY seniority ORDER BY avg_recovery_pct DESC;

-- Q21 | Credit | Are newer vintages defaulting faster than older ones at the same age?
SELECT cohort, max(CASE WHEN quarters_since_origination = 8 THEN cdr END) AS cdr_q8_pct, max(CASE WHEN quarters_since_origination = 12 THEN cdr END) AS cdr_q12_pct,
       max(CASE WHEN quarters_since_origination = 20 THEN cdr END) AS cdr_q20_pct
FROM (SELECT concat(sub_strategy, ' ', origination_vintage) AS cohort, quarters_since_origination, round(cumulative_default_rate * 100, 2) AS cdr
      FROM ${catalog}.consumption.credit_vintage_loss_curve) GROUP BY cohort ORDER BY cohort;

-- Q22 | Credit | How stable are internal ratings? (1-year migration matrix)
SELECT from_rating, to_state, loan_count, round(transition_probability * 100, 1) AS probability_pct
FROM ${catalog}.consumption.credit_rating_migration WHERE is_pooled_all_years ORDER BY from_rating, to_state;

-- Q23 | Credit | Where is expected loss concentrated?
WITH latest AS (SELECT * FROM ${catalog}.consumption.loan_metrics WHERE is_open AND as_of_date = (SELECT max(as_of_date) FROM ${catalog}.consumption.loan_metrics))
SELECT sector, seniority, round(sum(principal_outstanding) / 1e6, 1) AS par_mm, round(sum(expected_loss_1y) / 1e6, 2) AS el_mm,
       round(sum(expected_loss_1y) / nullif(sum(ead), 0) * 100, 2) AS el_rate_pct
FROM latest GROUP BY ALL ORDER BY el_mm DESC;

-- Q24 | Credit | How much of credit returns came from income vs price changes over the last 4 quarters?
WITH latest AS (SELECT *, row_number() OVER (PARTITION BY fund_id ORDER BY as_of_date DESC) rn FROM ${catalog}.consumption.credit_return_attribution)
SELECT fund_name, as_of_date, round(income_return_ltm * 100, 2) AS income_return_ltm_pct, round(capital_return_ltm * 100, 2) AS capital_return_ltm_pct,
       round(total_gross_return_ltm * 100, 2) AS total_gross_return_ltm_pct
FROM latest WHERE rn = 1;

-- Q25 | Credit | Which loans are exposed if base rates fall (floors in the money, high spread duration)?
SELECT fund_name, borrower_name, seniority, round(principal_outstanding / 1e6, 1) AS par_mm, spread_bps, floor_bps, round(base_rate * 100, 2) AS base_rate_pct,
       floor_in_the_money, round(modified_duration, 2) AS spread_duration, round(ytw * 100, 2) AS ytw_pct
FROM ${catalog}.consumption.loan_metrics
WHERE is_open AND as_of_date = (SELECT max(as_of_date) FROM ${catalog}.consumption.loan_metrics)
ORDER BY spread_duration DESC LIMIT 15;

-- Q26 | Data quality | How reliable are preliminary NAV estimates?
SELECT fund_name, count(estimate_nav) AS estimates, round(avg(abs(estimate_vs_final_pct)) * 100, 2) AS avg_abs_estimate_error_pct,
       round(max(abs(estimate_vs_final_pct)) * 100, 2) AS max_abs_estimate_error_pct, sum(CAST(was_restated AS INT)) AS restatements,
       round(avg(days_to_final)) AS avg_days_to_final
FROM ${catalog}.consumption.nav_restatements GROUP BY fund_name ORDER BY avg_abs_estimate_error_pct DESC;

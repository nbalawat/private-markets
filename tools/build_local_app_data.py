"""Build, locally, the gold outputs that on Databricks come from the ML / DQ notebooks, so the apps
can be run and tested without a workspace:

* gold.fund_cash_flow_forecast, gold.lp_cash_flow_forecast  (notebook 30 logic)
* gold.loan_pd_predictions                                   (notebook 31 logic)
* gold.dq_scorecard                                          (notebook 50 controls)

Prerequisite: python tools/run_pipeline_locally.py
Usage:        python tools/build_local_app_data.py
"""

from __future__ import annotations

import glob
import os
import sys

import duckdb
import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from pm_analytics.ml import (  # noqa: E402
    PD_FEATURES_CAT,
    PD_FEATURES_NUM,
    PD_TARGET,
    build_pd_dataset,
    calibrate_by_strategy,
    evaluate_pd_model,
    forecast_funds,
    ta_history_from_jcurve,
    time_split,
    train_pd_model,
)

WH = os.environ.get("PM_LOCAL_WAREHOUSE", os.path.join(ROOT, ".local_warehouse"))


def read(table: str) -> pd.DataFrame:
    schema, name = table.split(".")
    return pd.read_parquet(os.path.join(WH, f"{schema}.db", name))


def write(df: pd.DataFrame, name: str) -> None:
    path = os.path.join(WH, "gold.db", name)
    os.makedirs(path, exist_ok=True)
    for f in glob.glob(os.path.join(path, "*")):
        os.remove(f)
    df.to_parquet(os.path.join(path, "part-0.parquet"), index=False)
    print(f"wrote gold.{name}: {len(df)} rows")


def months_between(d1: pd.Series, d2: pd.Series) -> pd.Series:
    """Spark months_between(d1, d2): whole months when the days of month match or both are month ends,
    otherwise months + (day1 - day2) / 31."""
    d1, d2 = pd.to_datetime(d1), pd.to_datetime(d2)
    whole = (d1.dt.year - d2.dt.year) * 12 + (d1.dt.month - d2.dt.month)
    same = (d1.dt.day == d2.dt.day) | (d1.dt.is_month_end & d2.dt.is_month_end)
    return whole + ((d1.dt.day - d2.dt.day) / 31.0).where(~same, 0.0)


def fund_age_quarters(as_of: pd.Series, first_close: pd.Series) -> pd.Series:
    """Fund age in quarters, the J-curve convention (gold.fund_cash_flow_jcurve.fund_age_quarters):
    floor(months_between(as_of, first_close) / 3) + 1."""
    return (months_between(as_of, first_close) // 3 + 1).astype(int)


def forecasts() -> None:
    jc = read("gold.fund_cash_flow_jcurve")
    nav = read("silver.fact_fund_nav")[["fund_id", "period_end_date", "net_asset_value"]].rename(columns={"period_end_date": "quarter_end", "net_asset_value": "nav"})
    funds = read("silver.dim_fund")
    funds = funds[funds["__END_AT"].isna()]
    for df in (jc, nav):
        df["quarter_end"] = pd.to_datetime(df["quarter_end"])
    params = calibrate_by_strategy(ta_history_from_jcurve(jc, nav, funds))
    perf = read("gold.fund_performance_quarterly")
    perf = perf[(perf["currency_basis"] == "LOCAL") & (perf["benchmark_code"] == perf["primary_benchmark"])]
    latest = perf.sort_values("as_of_date").groupby("fund_id").tail(1)
    latest = latest[latest["nav"] > 0]
    state = latest.assign(age_quarters=lambda d: fund_age_quarters(d["as_of_date"], d["first_close_date"]))
    fc = forecast_funds(params, state[["fund_id", "sub_strategy", "fund_size", "age_quarters", "paid_in", "nav", "as_of_date"]], 12)
    fc["model_version"] = 0
    write(fc, "fund_cash_flow_forecast")

    com = read("silver.fact_commitment")
    fx = read("silver.market_fx_rate_monthly").sort_values("month_end").groupby("currency").tail(1)[["currency", "spot_rate"]]
    lp = (fc.merge(com[["investor_id", "fund_id", "commitment_amount"]], on="fund_id")
            .merge(funds[["fund_id", "fund_size", "fund_currency"]], on="fund_id")
            .merge(fx, left_on="fund_currency", right_on="currency"))
    share = lp["commitment_amount"] / lp["fund_size"] * lp["spot_rate"]
    out = lp[["investor_id", "fund_id", "forecast_quarter_end", "horizon_q"]].assign(
        projected_call_usd=lp["contribution"] * share, projected_distribution_usd=lp["distribution"] * share,
        projected_nav_usd=lp["nav"] * share, projected_unfunded_usd=lp["unfunded"] * share)
    write(out, "lp_cash_flow_forecast")


def pd_predictions() -> None:
    lm = read("gold.loan_metrics_quarterly")
    cols = ["loan_id", "fund_id", "as_of_date", "loan_status", "is_open", "lgd", "ead", "pd_1y", *PD_FEATURES_NUM, *PD_FEATURES_CAT]
    data = build_pd_dataset(lm[list(dict.fromkeys(cols))])
    labelled = data[data["is_labelled"]]
    # out-of-time test set = the last 4 labelled quarters, when at least 8 quarters (two years) remain to train on;
    # otherwise train on every labelled quarter and skip the evaluation
    quarters = sorted(pd.to_datetime(labelled["as_of_date"]).unique())
    if len(quarters) >= 12:
        train, test = time_split(labelled, str(pd.Timestamp(quarters[-4]).date()))
    else:
        train, test = labelled, labelled.iloc[0:0]
    model = train_pd_model(train)
    if len(test):
        print("PD model (out-of-time):", evaluate_pd_model(model, test))
    else:
        print("PD model: too few labelled quarters for an out-of-time test; evaluation skipped")
    data["model_pd_4q"] = model.predict_proba(data[PD_FEATURES_NUM + PD_FEATURES_CAT])[:, 1]
    data["model_expected_loss"] = data["model_pd_4q"] * data["lgd"] * data["ead"]
    data["rating_based_pd_1y"] = data["pd_1y"]
    data["model_version"] = 0
    data["scored_at"] = pd.Timestamp.now(tz="UTC")
    write(data[["loan_id", "fund_id", "as_of_date", "loan_status", "model_pd_4q", "rating_based_pd_1y", "lgd", "ead", "model_expected_loss",
                PD_TARGET, "is_labelled", "model_version", "scored_at"]], "loan_pd_predictions")


def dq_scorecard() -> None:
    con = duckdb.connect()

    def v(name, table):
        schema, t = table.split(".")
        con.execute(f"CREATE VIEW {name} AS SELECT * FROM read_parquet('{os.path.join(WH, f'{schema}.db', t)}/**/*.parquet')")

    v("q", "silver.fact_fund_cash_flow_quarantine")
    v("rec", "silver.dq_investor_allocation_reconciliation")
    v("rs", "gold.nav_restatement_analysis")
    v("cf", "silver.fact_company_financials")
    v("lp", "silver.fact_loan_position")
    v("nb", "gold.fund_nav_bridge_quarterly")
    df = con.execute("""
      SELECT now() AS run_at, control, domain, metric, threshold, CASE WHEN metric <= threshold THEN 'PASS' ELSE 'FAIL' END AS status, detail FROM (
        SELECT 'fund_cash_flow_quarantined_rows' control, 'fund_admin' domain, count(*)::DOUBLE metric, 10.0 threshold, 'rows rejected by expectations' detail FROM q
        UNION ALL SELECT 'lp_allocation_reconciliation_breaks', 'fund_admin', sum(is_break::INT)::DOUBLE, 0.0, 'LP notices not summing to fund transaction' FROM rec
        UNION ALL SELECT 'nav_restatement_rate', 'fund_admin', avg(was_restated::DOUBLE), 0.10, 'share of fund-quarters restated after FINAL' FROM rs
        UNION ALL SELECT 'max_abs_estimate_vs_final_nav_pct', 'fund_admin', max(abs(estimate_vs_final_pct)), 0.05, 'largest estimate vs final NAV deviation' FROM rs
        UNION ALL SELECT 'company_financials_units_corrected', 'portfolio_monitoring', sum(dq_units_error_corrected::INT)::DOUBLE, 5.0, 'revenue auto-divided by 1,000' FROM cf
        UNION ALL SELECT 'loan_position_sign_corrected', 'loan_servicing', sum(dq_sign_corrected::INT)::DOUBLE, 5.0, 'negative principal flipped' FROM lp
        UNION ALL SELECT 'nav_bridge_unexplained_pct_max', 'fund_admin', max(abs(other_pct_of_begin_nav)), 0.05, 'largest unexplained NAV residual' FROM nb WHERE begin_nav > 1e6)
    """).df()
    write(df, "dq_scorecard")


if __name__ == "__main__":
    forecasts()
    pd_predictions()
    dq_scorecard()

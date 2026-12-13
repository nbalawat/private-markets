"""ML feature engineering & model helpers (pure pandas / scikit-learn), used by the
Databricks ML notebooks and unit-tested locally.

1. Cash-flow forecasting  : Takahashi-Alexander per sub-strategy (see forecasting.py)
2. Credit default model   : P(loan enters non-accrual within the next 4 quarters)
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .forecasting import TAParams, calibrate, project

PD_FEATURES_NUM = [
    "net_leverage",
    "senior_leverage",
    "interest_coverage",
    "fixed_charge_coverage",
    "loan_to_value",
    "min_covenant_headroom",
    "internal_risk_rating",
    "rating_change_qoq",
    "leverage_change_vs_entry",
    "spread_bps",
    "pik_coupon",
    "years_since_origination",
    "years_to_maturity",
    "fair_value_price",
    "base_rate",
]
PD_FEATURES_CAT = ["seniority", "sector", "sub_strategy"]
PD_TARGET = "default_next_4q"


def ta_history_from_jcurve(jc: pd.DataFrame, nav: pd.DataFrame, funds: pd.DataFrame) -> pd.DataFrame:
    """Build the TA calibration panel (fraction-of-commitment curves by fund age)."""
    df = jc.merge(nav, on=["fund_id", "quarter_end"], how="left").merge(funds[["fund_id", "fund_size", "sub_strategy"]], on="fund_id", how="left", suffixes=("", "_f"))
    df = df.sort_values(["fund_id", "quarter_end"])
    df["nav"] = df.groupby("fund_id")["nav"].ffill().fillna(0.0)
    return pd.DataFrame(
        {
            "fund_id": df["fund_id"],
            "sub_strategy": df["sub_strategy"],
            "age_quarters": df["fund_age_quarters"],
            "cum_contribution_pct": df["cum_contributions"] / df["fund_size"],
            "cum_distribution_pct": df["cum_distributions"] / df["fund_size"],
            "nav_pct": df["nav"] / df["fund_size"],
        }
    )


def calibrate_by_strategy(history: pd.DataFrame, min_funds: int = 1) -> dict[str, tuple[TAParams, float]]:
    """Calibrate one TA parameter set per sub-strategy; falls back to the pooled fit."""
    out = {"__ALL__": calibrate(history)}
    for sub, h in history.groupby("sub_strategy"):
        if h["fund_id"].nunique() >= min_funds and h["age_quarters"].max() >= 8:
            out[sub] = calibrate(h)
    return out


def forecast_funds(params: dict, state: pd.DataFrame, horizon_quarters: int = 12) -> pd.DataFrame:
    """state columns: fund_id, sub_strategy, fund_size, age_quarters, paid_in, nav, as_of_date"""
    rows = []
    for r in state.itertuples(index=False):
        p = params.get(r.sub_strategy, params["__ALL__"])[0]
        f = project(p, r.fund_size, int(r.age_quarters), float(r.paid_in), float(r.nav), horizon_quarters)
        f.insert(0, "fund_id", r.fund_id)
        f["forecast_quarter_end"] = [pd.Timestamp(r.as_of_date) + pd.offsets.QuarterEnd(h) for h in f["horizon_q"]]
        f["as_of_date"] = pd.Timestamp(r.as_of_date)
        f["model_sub_strategy"] = r.sub_strategy if r.sub_strategy in params else "__ALL__"
        rows.append(f)
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()


def build_pd_dataset(loan_quarters: pd.DataFrame) -> pd.DataFrame:
    """Label each open, performing loan-quarter with whether it defaults in the next 4 quarters.
    Quarters within 4 quarters of the data end that have not defaulted are unlabelled (censored)."""
    df = loan_quarters.sort_values(["loan_id", "as_of_date"]).copy()
    df["as_of_date"] = pd.to_datetime(df["as_of_date"])
    first_default = df[df["loan_status"] == "NON_ACCRUAL"].groupby("loan_id")["as_of_date"].min().rename("default_date")
    df = df.merge(first_default, on="loan_id", how="left")
    end = df["as_of_date"].max()
    df = df[df["loan_status"].isin(["PERFORMING", "WATCHLIST"])].copy()
    horizon = df["as_of_date"] + pd.offsets.QuarterEnd(4)
    df[PD_TARGET] = ((df["default_date"].notna()) & (df["default_date"] > df["as_of_date"]) & (df["default_date"] <= horizon)).astype(int)
    df["is_labelled"] = (horizon <= end) | (df[PD_TARGET] == 1)
    return df


def train_pd_model(train: pd.DataFrame, random_state: int = 7):
    """Gradient-boosted classifier in a sklearn Pipeline (imputation + one-hot)."""
    from sklearn.compose import ColumnTransformer
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.impute import SimpleImputer
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder

    pre = ColumnTransformer(
        [
            ("num", SimpleImputer(strategy="median"), PD_FEATURES_NUM),
            ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), PD_FEATURES_CAT),
        ]
    )
    model = Pipeline([("pre", pre), ("clf", HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=300, class_weight="balanced", random_state=random_state))])
    model.fit(train[PD_FEATURES_NUM + PD_FEATURES_CAT], train[PD_TARGET])
    return model


def evaluate_pd_model(model, test: pd.DataFrame) -> dict:
    from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

    p = model.predict_proba(test[PD_FEATURES_NUM + PD_FEATURES_CAT])[:, 1]
    y = test[PD_TARGET].values
    out = {"test_rows": int(len(y)), "test_defaults": int(y.sum())}
    if 0 < y.sum() < len(y):
        out.update({"roc_auc": float(roc_auc_score(y, p)), "pr_auc": float(average_precision_score(y, p)), "brier": float(brier_score_loss(y, p))})
    return out


def time_split(df: pd.DataFrame, test_from: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    d = pd.to_datetime(df["as_of_date"])
    return df[d < test_from], df[d >= test_from]

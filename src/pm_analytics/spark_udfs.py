"""Spark glue: run the pure-python metric engine at scale with ``applyInPandas``.

The *performance engine* takes a long table of cash flows already "exploded"
to every as-of date they belong to, e.g.

    entity keys | as_of_date | benchmark_code | flow_date | contribution | distribution
                | nav_at_asof | commitment | index_at_flow | index_at_asof

and returns one row per (keys, as_of_date, benchmark_code) with ~35 metrics.
The same engine powers fund net, fund gross, LP-in-fund, LP portfolio and deal
level gold tables, so every number in the platform is computed by one audited
implementation (see ``tests/``).
"""

from __future__ import annotations

from typing import Sequence

import numpy as np
import pandas as pd

from .fund_metrics import performance_summary

METRIC_FIELDS: list[tuple[str, str]] = [
    ("commitment", "double"),
    ("paid_in", "double"),
    ("distributed", "double"),
    ("nav", "double"),
    ("total_value", "double"),
    ("net_gain", "double"),
    ("tvpi", "double"),
    ("dpi", "double"),
    ("rvpi", "double"),
    ("pic", "double"),
    ("unfunded", "double"),
    ("exposure", "double"),
    ("irr", "double"),
    ("irr_has_multiple_roots", "boolean"),
    ("realized_irr", "double"),
    ("first_cash_flow_date", "date"),
    ("years_since_first_flow", "double"),
    ("capital_duration_years", "double"),
    ("trough_net_cash_flow", "double"),
    ("trough_date", "date"),
    ("breakeven_date", "date"),
    ("years_to_breakeven", "double"),
    ("ks_pme", "double"),
    ("direct_alpha", "double"),
    ("direct_alpha_continuous", "double"),
    ("ln_pme_irr", "double"),
    ("ln_pme_nav", "double"),
    ("pme_plus_irr", "double"),
    ("pme_plus_lambda", "double"),
    ("pme_plus_reliable", "boolean"),
    ("index_irr_equivalent", "double"),
    ("irr_excess_vs_ln_pme", "double"),
    ("cash_flow_count", "int"),
]

DATE_FIELDS = {n for n, t in METRIC_FIELDS if t == "date"}
INT_FIELDS = {n for n, t in METRIC_FIELDS if t == "int"}
BOOL_FIELDS = {n for n, t in METRIC_FIELDS if t == "boolean"}


def metric_schema_ddl() -> str:
    return ", ".join(f"{n} {t}" for n, t in METRIC_FIELDS)


def _first(pdf: pd.DataFrame, col: str):
    if col not in pdf.columns:
        return None
    s = pdf[col].dropna()
    return s.iloc[0] if len(s) else None


def performance_for_group(pdf: pd.DataFrame, key_cols: Sequence[str]) -> pd.DataFrame:
    """Compute metrics for one group (one entity, one as-of date, one benchmark)."""
    keys = {k: pdf[k].iloc[0] for k in key_cols}
    as_of = pd.Timestamp(pdf["as_of_date"].iloc[0])
    flows = pdf[pdf["flow_date"].notna()].copy()
    flows = flows[pd.to_datetime(flows["flow_date"]) <= as_of]
    nav = _first(pdf, "nav_at_asof")
    commitment = _first(pdf, "commitment")
    idx_asof = _first(pdf, "index_at_asof")
    called = _first(pdf, "paid_in_against_commitment")
    released = bool(_first(pdf, "commitment_released") or False) if "commitment_released" in pdf.columns else False
    recallable = flows["recallable_distribution"].fillna(0.0).astype(float).values if "recallable_distribution" in flows.columns else None
    has_index = "index_at_flow" in flows.columns and idx_asof is not None and flows["index_at_flow"].notna().all()

    res = performance_summary(
        dates=pd.to_datetime(flows["flow_date"]).tolist(),
        contributions=flows["contribution"].fillna(0.0).astype(float).values,
        distributions=flows["distribution"].fillna(0.0).astype(float).values,
        nav=float(nav) if nav is not None else 0.0,
        as_of=as_of,
        commitment=float(commitment) if commitment is not None else None,
        index_at_flow=flows["index_at_flow"].astype(float).values if has_index else None,
        index_at_asof=float(idx_asof) if has_index else None,
        recallable_distributions=recallable,
        paid_in_against_commitment=float(called) if called is not None else None,
        commitment_released=released,
    )
    res["cash_flow_count"] = int(len(flows))
    res["commitment"] = float(commitment) if commitment is not None else float("nan")
    ln = res.get("ln_pme_irr", np.nan)
    res["irr_excess_vs_ln_pme"] = res["irr"] - ln if ln is not None and np.isfinite(ln) else np.nan

    row = dict(keys)
    for name, typ in METRIC_FIELDS:
        v = res.get(name)
        if name in DATE_FIELDS:
            row[name] = pd.Timestamp(v).date() if v is not None and not pd.isna(v) else None
        elif name in INT_FIELDS:
            row[name] = int(v) if v is not None else None
        elif name in BOOL_FIELDS:
            row[name] = bool(v) if v is not None and not pd.isna(v) else None
        else:
            row[name] = float(v) if v is not None and np.isfinite(v) else None
    return pd.DataFrame([row])


def run_performance_engine(df, key_cols: Sequence[str]):
    """Spark entry point. ``df`` must contain ``key_cols`` (which should include
    ``as_of_date`` and, if PME is wanted, ``benchmark_code``) plus the flow columns."""
    from pyspark.sql import types as T  # local import keeps the module importable without Spark

    fields = [df.schema[k] for k in key_cols]
    type_map = {"double": T.DoubleType(), "date": T.DateType(), "int": T.IntegerType(), "boolean": T.BooleanType()}
    for name, typ in METRIC_FIELDS:
        fields.append(T.StructField(name, type_map[typ], True))
    schema = T.StructType(fields)
    keys = list(key_cols)

    def _fn(pdf: pd.DataFrame) -> pd.DataFrame:
        return performance_for_group(pdf, keys)

    return df.groupBy(*keys).applyInPandas(_fn, schema=schema)


# ---------------------------------------------------------------------------------
# Input builders
# ---------------------------------------------------------------------------------
def explode_flows_to_asof(asof_df, flows_df, keys: Sequence[str]):
    """Attach to every as-of row all flows of the same entity dated on/before the as-of date.

    asof_df : keys + as_of_date + nav_at_asof [+ commitment] [+ paid_in_against_commitment] [+ benchmark_code]
    flows_df: keys + flow_date + contribution + distribution [+ recallable_distribution]
    An as-of row with no prior flows is kept (flow columns NULL) so NAV-only
    entities still produce a row.
    """
    from pyspark.sql import functions as F

    extra = ["recallable_distribution"] if "recallable_distribution" in flows_df.columns else []
    f = flows_df.select(*keys, "flow_date", "contribution", "distribution", *extra)
    for k in keys:
        f = f.withColumnRenamed(k, f"_f_{k}")
    cond = [asof_df[k] == f[f"_f_{k}"] for k in keys] + [f["flow_date"] <= asof_df["as_of_date"]]
    out = asof_df.join(f, cond, "left")
    out = out.drop(*[f"_f_{k}" for k in keys])
    for c in ["contribution", "distribution", *extra]:
        out = out.withColumn(c, F.coalesce(c, F.lit(0.0)))
    return out


def fund_liquidation_dates(dim_fund_df, fund_flows_df, fund_nav_df):
    """fund_id -> liquidated_from: the economic liquidation date of wound-up funds (Spark twin of
    pm_analytics.fund_metrics.fund_liquidated_from). A fund is wound up when its CURRENT dim_fund status is LIQUIDATED or
    its term_end_date is on/before the latest NAV period in the data (the SCD2 __START_AT of the LIQUIDATED version is a
    load date, not the economic date). liquidated_from = the quarter end of the last fund-level cash flow (LP-to-LP
    subtypes excluded) or, if later, the first quarter end after the last positive NAV. From then on unfunded is 0.

    dim_fund_df: silver dim_fund (all versions); fund_flows_df: fund_id, flow_date [, transaction_subtype];
    fund_nav_df: fund_id, period_end_date, net_asset_value."""
    from pyspark.sql import functions as F

    from .lakeflow_config import LP_TO_LP_SUBTYPES

    data_end = fund_nav_df.agg(F.max("period_end_date").alias("_data_end"))
    cur = dim_fund_df.where(F.col("__END_AT").isNull()).select("fund_id", "fund_status", "term_end_date").crossJoin(data_end)
    wound = cur.where((F.col("fund_status") == "LIQUIDATED") | (F.col("term_end_date") <= F.col("_data_end"))).select("fund_id")
    fl = fund_flows_df
    if "transaction_subtype" in fl.columns:
        fl = fl.where(~F.coalesce(F.col("transaction_subtype").isin(*LP_TO_LP_SUBTYPES), F.lit(False)))
    last_flow = fl.groupBy("fund_id").agg(F.max("flow_date").alias("_last_flow"))
    last_pos = fund_nav_df.where(F.col("net_asset_value") > 0).groupBy("fund_id").agg(F.max("period_end_date").alias("_last_pos_nav"))
    qe = lambda c: F.last_day(F.make_date(F.year(c), F.quarter(c) * 3, F.lit(1)))
    return (
        wound.join(last_flow, "fund_id").join(last_pos, "fund_id", "left")
        .select("fund_id", F.greatest(qe(F.col("_last_flow")), F.coalesce(qe(F.date_add("_last_pos_nav", 1)), qe(F.col("_last_flow")))).alias("liquidated_from"))
    )


def attach_index_levels(df, index_daily_df, benchmark_col: str = "benchmark_code"):
    """Join index level at each flow date and at the as-of date (calendar-day, forward-filled)."""
    idx_f = index_daily_df.select(index_daily_df["index_code"].alias("_if_code"), index_daily_df["calendar_date"].alias("_if_date"), index_daily_df["index_level"].alias("index_at_flow"))
    idx_a = index_daily_df.select(index_daily_df["index_code"].alias("_ia_code"), index_daily_df["calendar_date"].alias("_ia_date"), index_daily_df["index_level"].alias("index_at_asof"))
    out = df.join(idx_f, (df[benchmark_col] == idx_f["_if_code"]) & (df["flow_date"] == idx_f["_if_date"]), "left")
    out = out.join(idx_a, (out[benchmark_col] == idx_a["_ia_code"]) & (out["as_of_date"] == idx_a["_ia_date"]), "left")
    return out.drop("_if_code", "_if_date", "_ia_code", "_ia_date")

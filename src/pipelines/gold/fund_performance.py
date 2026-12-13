"""GOLD — fund-level performance (private equity AND private credit funds).

Tables
* fund_performance_quarterly     net (LP) returns per fund x quarter x currency basis x benchmark:
                                 PI, D, NAV, TVPI, DPI, RVPI, PIC, IRR, PMEs, J-curve, duration
* fund_gross_performance_quarterly gross (deal / loan level) returns per fund x quarter
* fund_gross_to_net              gross vs net IRR & multiple, fee and carry drag
* fund_peer_ranking              quartile / percentile vs peer universe (same strategy & vintage)
* fund_nav_bridge_quarterly      begin NAV -> contributions -> distributions -> gross value change
                                 -> fees & expenses -> carry -> end NAV
* fund_cash_flow_jcurve          cumulative net cash flow (% of commitment) by fund age
* firm_aum_quarterly             AUM, NAV, dry powder by strategy (USD)
"""

from pyspark import pipelines as dp
from pyspark.sql import Window
from pyspark.sql import functions as F

from pm_analytics.fund_metrics import peer_rank
from pm_analytics.lakeflow_config import LP_TO_LP_SUBTYPES, SILVER_AUDIT_COLUMNS, load_config
from pm_analytics.spark_udfs import attach_index_levels, explode_flows_to_asof, fund_liquidation_dates, run_performance_engine

try:
    spark  # noqa: B018
except NameError:  # pragma: no cover
    from pyspark.sql import SparkSession

    spark = SparkSession.getActiveSession()

cfg = load_config(spark)


def _silver(name):
    """A conformed silver table without its row-lineage / audit columns (they stay in silver for the explain API)."""
    return spark.read.table(name).drop(*SILVER_AUDIT_COLUMNS)


def _nz(c):
    """NULL-if-zero denominator guard (ANSI mode raises on division by zero)."""
    return F.nullif(c, F.lit(0))
GOLD_PROPS = {"quality": "gold", "delta.enableChangeDataFeed": "true"}
UNIVERSAL_BENCHMARK = "GLOBAL_EQUITY_TR"


def _funds():
    return _silver(cfg.s("dim_fund")).where("__END_AT IS NULL").drop("__START_AT", "__END_AT")


def _fund_flows():
    """Fund-level cash flows for fund metrics: silver fact_fund_cash_flow without the LP-to-LP subtypes (equalisation legs
    and LP transfers reallocate capital between LPs; they are not cash between the fund and its investors)."""
    cf = _silver(cfg.s("fact_fund_cash_flow"))
    return cf.where(~F.coalesce(F.col("transaction_subtype").isin(*LP_TO_LP_SUBTYPES), F.lit(False))).withColumn(
        "_recallable", F.coalesce(F.col("recallable"), F.lit(False)) & (F.col("distribution") > 0)
    )


def _liquidation_dates():
    """fund_id -> liquidated_from (economic wind-up date; uncalled commitments released from then on)."""
    return fund_liquidation_dates(
        _silver(cfg.s("dim_fund")), _silver(cfg.s("fact_fund_cash_flow")).select("fund_id", "flow_date", "transaction_subtype"),
        _silver(cfg.s("fact_fund_nav")).select("fund_id", "period_end_date", "net_asset_value"),
    )


def _fx_spot():
    return _silver(cfg.s("market_fx_rate_monthly")).select("currency", "month_end", "spot_rate")


def _fund_attrs():
    return _funds().select(
        "fund_id", "fund_name", "strategy", "sub_strategy", "vintage_year", "fund_currency", "fund_size", "primary_benchmark", "primary_region", "fund_status", "first_close_date"
    )


# ------------------------------------------------------------------------------------------
# Net performance (LP perspective)
# ------------------------------------------------------------------------------------------
@dp.materialized_view(
    name=cfg.g("fund_performance_quarterly"),
    comment=(
        "Net fund performance since inception at every quarter end. Grain: fund_id x as_of_date x currency_basis (LOCAL/USD) x benchmark_code. "
        "Metrics computed by pm_analytics.performance_summary (XIRR, TVPI, DPI, RVPI, PIC, KS-PME, Direct Alpha, LN-PME, PME+, J-curve)."
    ),
    table_properties=GOLD_PROPS,
    cluster_by=["fund_id", "as_of_date"],
)
def fund_performance_quarterly():
    funds = _funds()
    nav = _silver(cfg.s("fact_fund_nav")).select("fund_id", F.col("period_end_date").alias("as_of_date"), "net_asset_value", "currency")
    fx = _fx_spot()
    nav = nav.join(fx, (nav.currency == fx.currency) & (nav.as_of_date == fx.month_end), "left").select(
        nav.fund_id, nav.as_of_date, nav.net_asset_value, fx.spot_rate
    )
    base = nav.join(funds.select("fund_id", "fund_size", "primary_benchmark"), "fund_id").join(_liquidation_dates(), "fund_id", "left").withColumn(
        # a wound-up fund releases its uncalled commitment: unfunded 0 (no dry powder / AUM) from its liquidation date
        "commitment_released", F.coalesce(F.col("as_of_date") >= F.col("liquidated_from"), F.lit(False))
    )
    benches = F.array_distinct(F.array(F.col("primary_benchmark"), F.lit(UNIVERSAL_BENCHMARK)))
    asof_local = base.select(
        "fund_id", "as_of_date", F.lit("LOCAL").alias("currency_basis"), F.col("net_asset_value").alias("nav_at_asof"), F.col("fund_size").alias("commitment"),
        "commitment_released", F.explode(benches).alias("benchmark_code")
    )
    asof_usd = base.select(
        "fund_id",
        "as_of_date",
        F.lit("USD").alias("currency_basis"),
        (F.col("net_asset_value") * F.col("spot_rate")).alias("nav_at_asof"),
        (F.col("fund_size") * F.col("spot_rate")).alias("commitment"),
        "commitment_released",
        F.explode(benches).alias("benchmark_code"),
    )
    cf = _fund_flows()
    flows_local = cf.select(
        "fund_id", F.lit("LOCAL").alias("currency_basis"), "flow_date", "contribution", "distribution",
        F.when(F.col("_recallable"), F.col("distribution")).otherwise(0.0).alias("recallable_distribution"),
    )
    flows_usd = cf.select(
        "fund_id", F.lit("USD").alias("currency_basis"), "flow_date", F.col("contribution_usd").alias("contribution"), F.col("distribution_usd").alias("distribution"),
        F.when(F.col("_recallable"), F.col("distribution_usd")).otherwise(0.0).alias("recallable_distribution"),
    )
    keys = ["fund_id", "currency_basis"]
    exploded = explode_flows_to_asof(asof_local.unionByName(asof_usd), flows_local.unionByName(flows_usd), keys)
    exploded = attach_index_levels(exploded, _silver(cfg.s("market_index_level_daily")))
    perf = run_performance_engine(exploded, ["fund_id", "as_of_date", "currency_basis", "benchmark_code"])
    return perf.join(_fund_attrs(), "fund_id", "left").withColumn("fund_age_years", F.months_between("as_of_date", "first_close_date") / 12)


# ------------------------------------------------------------------------------------------
# Gross performance (deal / loan level aggregated to fund)
# ------------------------------------------------------------------------------------------
def _gross_flows_and_values():
    pe_flows = _silver(cfg.s("fact_investment_transaction")).select("fund_id", "flow_date", "contribution", "distribution")
    cr_flows = _silver(cfg.s("fact_loan_transaction")).select("fund_id", "flow_date", "contribution", "distribution")
    pe_val = _silver(cfg.s("fact_valuation")).groupBy("fund_id", F.col("valuation_date").alias("as_of_date")).agg(F.sum("fair_value").alias("gross_value"))
    cr_val = (
        _silver(cfg.s("fact_loan_position"))
        .groupBy("fund_id", "as_of_date")
        .agg(F.sum(F.col("fair_value") + F.coalesce("accrued_interest", F.lit(0.0))).alias("gross_value"))
    )
    return pe_flows.unionByName(cr_flows), pe_val.unionByName(cr_val)


@dp.materialized_view(
    name=cfg.g("fund_gross_performance_quarterly"),
    comment="Gross (before fees, expenses and carry) fund returns from deal/loan cash flows and unrealised value. Grain: fund_id x as_of_date. Local currency, primary benchmark.",
    table_properties=GOLD_PROPS,
)
def fund_gross_performance_quarterly():
    flows, values = _gross_flows_and_values()
    nav_dates = _silver(cfg.s("fact_fund_nav")).select("fund_id", F.col("period_end_date").alias("as_of_date"))
    asof = (
        nav_dates.join(values, ["fund_id", "as_of_date"], "left")
        .select("fund_id", "as_of_date", F.coalesce("gross_value", F.lit(0.0)).alias("nav_at_asof"))
        .join(_funds().select("fund_id", F.col("primary_benchmark").alias("benchmark_code")), "fund_id")
    )
    exploded = attach_index_levels(explode_flows_to_asof(asof, flows, ["fund_id"]), _silver(cfg.s("market_index_level_daily")))
    perf = run_performance_engine(exploded, ["fund_id", "as_of_date", "benchmark_code"])
    keep = ["fund_id", "as_of_date", "benchmark_code", "paid_in", "distributed", "nav", "tvpi", "dpi", "irr", "irr_has_multiple_roots", "ks_pme", "direct_alpha"]
    out = perf.select(*keep)
    for c in keep[3:]:
        out = out.withColumnRenamed(c, f"gross_{c}" if not c.startswith("gross") else c)
    return out.withColumnRenamed("gross_paid_in", "gross_invested").withColumnRenamed("gross_distributed", "gross_realized").withColumnRenamed(
        "gross_nav", "gross_unrealized_value"
    ).withColumnRenamed("gross_tvpi", "gross_moic")


@dp.materialized_view(
    name=cfg.g("fund_gross_to_net"),
    comment="Gross-to-net bridge: gross IRR/MOIC vs net IRR/TVPI, management fees, expenses and carried interest (paid + accrued). Grain: fund_id x as_of_date.",
    table_properties=GOLD_PROPS,
)
def fund_gross_to_net():
    net = spark.read.table(cfg.g("fund_performance_quarterly")).where(
        (F.col("currency_basis") == "LOCAL") & (F.col("benchmark_code") == F.col("primary_benchmark"))
    ).select("fund_id", "fund_name", "strategy", "sub_strategy", "vintage_year", "as_of_date", "fund_size", F.col("irr").alias("net_irr"), F.col("tvpi").alias("net_tvpi"), F.col("paid_in").alias("net_paid_in"))
    gross = spark.read.table(cfg.g("fund_gross_performance_quarterly"))
    cf = _fund_flows()
    nav = _silver(cfg.s("fact_fund_nav")).select("fund_id", F.col("period_end_date").alias("as_of_date"), "accrued_carried_interest", "cumulative_carried_interest_paid")
    fees = (
        nav.select("fund_id", "as_of_date")
        .join(cf.select("fund_id", "flow_date", "transaction_type", "contribution"), "fund_id")
        .where("flow_date <= as_of_date")
        .groupBy("fund_id", "as_of_date")
        .agg(
            F.sum(F.when(F.col("transaction_type") == "MANAGEMENT_FEE", F.col("contribution")).otherwise(0.0)).alias("cumulative_management_fees"),
            F.sum(F.when(F.col("transaction_type") == "FUND_EXPENSES", F.col("contribution")).otherwise(0.0)).alias("cumulative_fund_expenses"),
        )
    )
    return (
        net.join(gross, ["fund_id", "as_of_date"], "left")
        .join(fees, ["fund_id", "as_of_date"], "left")
        .join(nav, ["fund_id", "as_of_date"], "left")
        .withColumn("irr_gross_net_spread", F.col("gross_irr") - F.col("net_irr"))
        .withColumn("multiple_gross_net_spread", F.col("gross_moic") - F.col("net_tvpi"))
        .withColumn("total_carry", F.coalesce("accrued_carried_interest", F.lit(0.0)) + F.coalesce("cumulative_carried_interest_paid", F.lit(0.0)))
        .withColumn("fees_pct_of_commitment", F.col("cumulative_management_fees") / _nz(F.col("fund_size")))
        .withColumn("total_cost_pct_of_paid_in", (F.col("cumulative_management_fees") + F.col("cumulative_fund_expenses") + F.col("total_carry")) / _nz(F.col("net_paid_in")))
    )


# ------------------------------------------------------------------------------------------
# Peer ranking
# ------------------------------------------------------------------------------------------
_PEER_RANK_COLS = [
    ("peer_count", "int"),
    ("peer_irr_upper_quartile", "double"), ("peer_irr_median", "double"), ("peer_irr_lower_quartile", "double"),
    ("peer_tvpi_upper_quartile", "double"), ("peer_tvpi_median", "double"), ("peer_tvpi_lower_quartile", "double"),
    ("peer_dpi_median", "double"),
    ("irr_percentile", "double"), ("tvpi_percentile", "double"), ("dpi_percentile", "double"),
    ("irr_quartile", "int"), ("tvpi_quartile", "int"), ("dpi_quartile", "int"),
]
_PEER_KEYS = ["fund_id", "fund_name", "sub_strategy", "vintage_year", "as_of_date", "irr", "tvpi", "dpi"]


def _peer_rank_group(pdf):
    """One fund x as-of date against its peer set, ranked by pm_analytics.fund_metrics.peer_rank (the single
    convention: mid-rank percentile, linear-interpolated boundaries, quartile consistent with the boundaries)."""
    import pandas as pd

    row = {k: pdf[k].iloc[0] for k in _PEER_KEYS}
    out = {"peer_count": int(len(pdf))}
    for m in ("irr", "tvpi", "dpi"):
        v = row[m]
        r = peer_rank(None if v is None or pd.isna(v) else float(v), pdf[f"p_{m}"].astype(float).tolist())
        out[f"{m}_percentile"] = r["percentile"] if r["quartile"] is not None else None
        out[f"{m}_quartile"] = r["quartile"]
        out[f"peer_{m}_median"] = r["median"]
        if m != "dpi":
            out[f"peer_{m}_upper_quartile"] = r["upper_quartile"]
            out[f"peer_{m}_lower_quartile"] = r["lower_quartile"]
    row.update(out)
    return pd.DataFrame([row]).astype({c: "Int64" for c, t in _PEER_RANK_COLS if t == "int"})


@dp.materialized_view(
    name=cfg.g("fund_peer_ranking"),
    comment=(
        "Quartile and percentile rank of net IRR, TVPI and DPI against peer funds of the same sub-strategy and vintage at each peer as-of date. "
        "Boundaries by linear interpolation, mid-rank percentile, quartile 1 = top (value >= upper-quartile boundary); NULL rank when the fund metric is NULL."
    ),
    table_properties=GOLD_PROPS,
)
def fund_peer_ranking():
    from pyspark.sql import types as T

    fund = spark.read.table(cfg.g("fund_performance_quarterly")).where("currency_basis = 'LOCAL' AND benchmark_code = primary_benchmark").select(*_PEER_KEYS)
    peers = _silver(cfg.s("market_peer_benchmark")).select(
        "sub_strategy", "vintage_year", "as_of_date", "peer_fund_id", F.col("net_irr").alias("p_irr"), F.col("tvpi").alias("p_tvpi"), F.col("dpi").alias("p_dpi")
    )
    j = fund.join(peers, ["sub_strategy", "vintage_year", "as_of_date"])
    tmap = {"int": T.IntegerType(), "double": T.DoubleType()}
    schema = T.StructType([fund.schema[k] for k in _PEER_KEYS] + [T.StructField(c, tmap[t], True) for c, t in _PEER_RANK_COLS])
    ranked = j.groupBy("fund_id", "as_of_date").applyInPandas(_peer_rank_group, schema=schema)
    return ranked.withColumn("irr_vs_median", F.col("irr") - F.col("peer_irr_median")).withColumn("tvpi_vs_median", F.col("tvpi") - F.col("peer_tvpi_median"))


# ------------------------------------------------------------------------------------------
# NAV bridge
# ------------------------------------------------------------------------------------------
@dp.materialized_view(
    name=cfg.g("fund_nav_bridge_quarterly"),
    comment=(
        "Quarterly NAV roll-forward per fund (local ccy): begin NAV + contributions - distributions + gross investment value change "
        "- management fees & expenses - change in carry = end NAV. 'other' is the reconciling residual. Grain: fund_id x as_of_date."
    ),
    table_properties=GOLD_PROPS,
)
def fund_nav_bridge_quarterly():
    nav = _silver(cfg.s("fact_fund_nav")).select(
        "fund_id", F.col("period_end_date").alias("as_of_date"), "net_asset_value", "gross_asset_value", "accrued_carried_interest", "cumulative_carried_interest_paid",
        F.coalesce("cash_and_equivalents", F.lit(0.0)).alias("cash_and_equivalents"),
    ).withColumn("investments_at_value", F.col("gross_asset_value") - F.col("cash_and_equivalents"))  # recycled cash is not investment return
    w = Window.partitionBy("fund_id").orderBy("as_of_date")
    nav = (
        nav.withColumn("begin_nav", F.coalesce(F.lag("net_asset_value").over(w), F.lit(0.0)))
        .withColumn("begin_investments_at_value", F.coalesce(F.lag("investments_at_value").over(w), F.lit(0.0)))
        .withColumn("begin_cash", F.coalesce(F.lag("cash_and_equivalents").over(w), F.lit(0.0)))
        .withColumn("begin_accrued_carry", F.coalesce(F.lag("accrued_carried_interest").over(w), F.lit(0.0)))
        .withColumn("begin_carry_paid", F.coalesce(F.lag("cumulative_carried_interest_paid").over(w), F.lit(0.0)))
        .withColumn("prev_as_of", F.lag("as_of_date").over(w))
    )
    # GIPS day weight of each flow within its calendar quarter: W = (CD - D) / CD = days(flow -> quarter end) / days in quarter
    q_start = F.last_day(F.add_months(F.col("quarter_end"), -3))
    w_day = F.datediff(F.col("quarter_end"), F.col("flow_date")) / F.datediff(F.col("quarter_end"), q_start)
    cf = _fund_flows().groupBy("fund_id", F.col("quarter_end").alias("as_of_date")).agg(
        F.sum("contribution").alias("contributions"),
        F.sum("distribution").alias("distributions"),
        F.sum((F.col("contribution") - F.col("distribution")) * w_day).alias("_weighted_net_flows"),
        F.sum(F.when(F.col("transaction_type") == "MANAGEMENT_FEE", F.col("contribution")).otherwise(0.0)).alias("management_fees"),
        F.sum(F.when(F.col("transaction_type") == "FUND_EXPENSES", F.col("contribution")).otherwise(0.0)).alias("fund_expenses"),
    )
    gross_flows, _ = _gross_flows_and_values()
    gq = gross_flows.withColumn("as_of_date", F.last_day(F.make_date(F.year("flow_date"), F.quarter("flow_date") * 3, F.lit(1)))).groupBy("fund_id", "as_of_date").agg(
        F.sum("contribution").alias("gross_investments"), F.sum("distribution").alias("gross_proceeds")
    )
    return (
        nav.join(cf, ["fund_id", "as_of_date"], "left")
        .join(gq, ["fund_id", "as_of_date"], "left")
        .fillna(0.0, ["contributions", "distributions", "_weighted_net_flows", "management_fees", "fund_expenses", "gross_investments", "gross_proceeds"])
        .withColumn("carry_paid_in_quarter", F.col("cumulative_carried_interest_paid") - F.col("begin_carry_paid"))
        .withColumn("gross_value_change", (F.col("investments_at_value") - F.col("begin_investments_at_value")) - F.col("gross_investments") + F.col("gross_proceeds"))
        .withColumn("fees_and_expenses", -(F.col("management_fees") + F.col("fund_expenses")))
        .withColumn("carried_interest_change", -((F.col("accrued_carried_interest") - F.col("begin_accrued_carry")) + F.col("carry_paid_in_quarter")))
        .withColumn("net_value_change", F.col("net_asset_value") - F.col("begin_nav") - F.col("contributions") + F.col("distributions"))
        .withColumn("other", F.col("net_value_change") - F.col("gross_value_change") - F.col("fees_and_expenses") - F.col("carried_interest_change"))
        .withColumn("other_pct_of_begin_nav", F.col("other") / _nz(F.col("begin_nav")))
        .withColumn("end_nav", F.col("net_asset_value"))
        # GIPS Modified Dietz with actual flow dates (pm_analytics.cashflows.modified_dietz semantics): undefined (NULL) when the
        # average capital is <= 0 or the fund holds no assets at either end of the quarter (fee-only quarters without NAV)
        .withColumn("_dietz_denominator", F.col("begin_nav") + F.col("_weighted_net_flows"))
        .withColumn(
            "quarterly_net_return_modified_dietz",
            F.when(
                (F.col("_dietz_denominator") > 0) & ~((F.col("begin_nav") == 0) & (F.col("net_asset_value") == 0)),
                F.col("net_value_change") / F.col("_dietz_denominator"),
            ),
        )
        .drop("_weighted_net_flows", "_dietz_denominator")
        .join(_fund_attrs().select("fund_id", "fund_name", "strategy", "sub_strategy", "fund_currency"), "fund_id", "left")
    )


# ------------------------------------------------------------------------------------------
# J-curve & AUM
# ------------------------------------------------------------------------------------------
@dp.materialized_view(
    name=cfg.g("fund_cash_flow_jcurve"),
    comment="Cumulative contributions, distributions and net cash flow as % of commitment by fund age in quarters. Grain: fund_id x quarter_end.",
    table_properties=GOLD_PROPS,
)
def fund_cash_flow_jcurve():
    cf = _fund_flows().groupBy("fund_id", "quarter_end").agg(F.sum("contribution").alias("c"), F.sum("distribution").alias("d"))
    f = _fund_attrs()
    w = Window.partitionBy("fund_id").orderBy("quarter_end").rowsBetween(Window.unboundedPreceding, 0)
    return (
        cf.join(f, "fund_id")
        .withColumn("cum_contributions", F.sum("c").over(w))
        .withColumn("cum_distributions", F.sum("d").over(w))
        .withColumn("cum_net_cash_flow", F.col("cum_distributions") - F.col("cum_contributions"))
        .withColumn("cum_contributions_pct", F.col("cum_contributions") / _nz(F.col("fund_size")))
        .withColumn("cum_distributions_pct", F.col("cum_distributions") / _nz(F.col("fund_size")))
        .withColumn("cum_net_cash_flow_pct", F.col("cum_net_cash_flow") / _nz(F.col("fund_size")))
        .withColumn("fund_age_quarters", F.floor(F.months_between("quarter_end", "first_close_date") / 3).cast("int") + 1)
        .withColumnRenamed("c", "contributions")
        .withColumnRenamed("d", "distributions")
    )


@dp.materialized_view(
    name=cfg.g("firm_aum_quarterly"),
    comment="Firm AUM (NAV + unfunded commitments), NAV and dry powder in USD by strategy and sub-strategy. Grain: as_of_date x strategy x sub_strategy.",
    table_properties=GOLD_PROPS,
)
def firm_aum_quarterly():
    p = spark.read.table(cfg.g("fund_performance_quarterly")).where("currency_basis = 'USD' AND benchmark_code = 'GLOBAL_EQUITY_TR'")
    return p.groupBy("as_of_date", "strategy", "sub_strategy").agg(
        F.countDistinct("fund_id").alias("fund_count"),
        F.sum("nav").alias("nav_usd"),
        F.sum("unfunded").alias("dry_powder_usd"),
        F.sum("exposure").alias("aum_usd"),
        F.sum("commitment").alias("commitments_usd"),
        F.sum("paid_in").alias("paid_in_usd"),
        F.sum("distributed").alias("distributed_usd"),
    )


@dp.materialized_view(
    name=cfg.g("nav_restatement_analysis"),
    comment="Reporting-quality analytics: ESTIMATE vs FINAL vs RESTATED NAV per fund quarter, variance %, and reporting lag in days. Grain: fund_id x period_end_date.",
    table_properties=GOLD_PROPS,
)
def nav_restatement_analysis():
    h = _silver(cfg.s("fund_nav_report_history"))
    p = h.groupBy("fund_id", "period_end_date").agg(
        F.max(F.when(F.col("report_status") == "ESTIMATE", F.col("net_asset_value"))).alias("estimate_nav"),
        F.max(F.when(F.col("report_status") == "FINAL", F.col("net_asset_value"))).alias("final_nav"),
        F.max(F.when(F.col("report_status") == "RESTATED", F.col("net_asset_value"))).alias("restated_nav"),
        F.min(F.when(F.col("report_status") == "FINAL", F.col("reported_at"))).alias("final_reported_at"),
        F.count("*").alias("report_versions"),
    )
    return (
        p.withColumn("authoritative_nav", F.coalesce("restated_nav", "final_nav", "estimate_nav"))
        .withColumn("estimate_vs_final_pct", F.col("estimate_nav") / _nz(F.col("final_nav")) - 1)
        .withColumn("restatement_pct", F.col("restated_nav") / _nz(F.col("final_nav")) - 1)
        .withColumn("was_restated", F.col("restated_nav").isNotNull())
        .withColumn("days_to_final", F.datediff(F.to_date("final_reported_at"), "period_end_date"))
        .join(_fund_attrs().select("fund_id", "fund_name", "strategy", "sub_strategy"), "fund_id", "left")
    )

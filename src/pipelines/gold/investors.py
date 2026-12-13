"""GOLD — limited partner (investor) analytics.

Tables
* lp_fund_performance_quarterly   each LP's net IRR / TVPI / DPI / PME in each fund (local ccy)
* lp_portfolio_performance_quarterly  pooled (all-funds) performance per LP in USD, plus
                                  strategy sub-portfolios (PRIVATE_EQUITY / PRIVATE_CREDIT / ALL)
* lp_look_through_exposure        LP's share of underlying company / loan NAV by sector & region
* lp_liquidity_quarterly          calls, distributions, net flows (quarter & LTM), unfunded,
                                  NAV, overcommitment ratio inputs
"""

from pyspark import pipelines as dp
from pyspark.sql import Window
from pyspark.sql import functions as F

from pm_analytics.lakeflow_config import SILVER_AUDIT_COLUMNS, load_config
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
GOLD_PROPS = {"quality": "gold", "delta.enableChangeDataFeed": "true", "contains_investor_data": "true"}


def _funds():
    return _silver(cfg.s("dim_fund")).where("__END_AT IS NULL").select("fund_id", "fund_name", "strategy", "sub_strategy", "vintage_year", "fund_currency", "fund_size", "primary_benchmark")


def _investors():
    return _silver(cfg.s("dim_investor")).where("__END_AT IS NULL").select("investor_id", "investor_name", "investor_type", "region", "relationship_manager")


@dp.materialized_view(
    name=cfg.g("lp_fund_performance_quarterly"),
    comment="Net performance of each LP's interest in each fund, from LP notices and capital account ending balances (local ccy, fund primary benchmark). Grain: investor_id x fund_id x as_of_date.",
    table_properties=GOLD_PROPS,
    cluster_by=["investor_id", "fund_id"],
)
def lp_fund_performance_quarterly():
    # unfunded (ILPA) = statement commitment - statement cumulative contributions (contributions against the commitment,
    # incl. paid-in transferred from a seller, excl. equalisation interest / secondary price) + recallable distributions
    ca = _silver(cfg.s("fact_capital_account")).select(
        "investor_id", "fund_id", F.col("period_end_date").alias("as_of_date"), F.col("ending_balance").alias("nav_at_asof"), F.col("commitment_amount").alias("commitment"),
        F.col("cumulative_contributions").alias("paid_in_against_commitment"),
    )
    liq = _liquidation_dates()
    asof = (
        ca.join(_funds().select("fund_id", F.col("primary_benchmark").alias("benchmark_code")), "fund_id")
        .join(liq, "fund_id", "left")
        # uncalled commitments are released when the fund is wound up (same economic date as the fund level)
        .withColumn("commitment_released", F.coalesce(F.col("as_of_date") >= F.col("liquidated_from"), F.lit(False)))
        .drop("liquidated_from")
    )
    flows = _lp_return_flows().select("investor_id", "fund_id", "flow_date", "contribution", "distribution", "recallable_distribution")
    ex = attach_index_levels(explode_flows_to_asof(asof, flows, ["investor_id", "fund_id"]), _silver(cfg.s("market_index_level_daily")))
    perf = run_performance_engine(ex, ["investor_id", "fund_id", "as_of_date", "benchmark_code"])
    return perf.join(_funds(), "fund_id", "left").join(_investors(), "investor_id", "left")


# Equalisation interest is paid by a later-closing LP outside its commitment; per the ILPA reporting template FAQ it is
# excluded from LP return calculations (IRR, multiples). It stays an LP cash flow (silver, lp_liquidity_quarterly).
LP_RETURN_EXCLUDED_SUBTYPES = ["EQUALIZATION_INTEREST"]


def _lp_return_flows():
    """LP cash flows used for LP returns: silver fact_investor_cash_flow without equalisation interest."""
    return _silver(cfg.s("fact_investor_cash_flow")).where(
        ~F.coalesce(F.col("transaction_subtype").isin(*LP_RETURN_EXCLUDED_SUBTYPES), F.lit(False))
    )


def _liquidation_dates():
    """fund_id -> liquidated_from: economic wind-up date (pm_analytics.spark_udfs.fund_liquidation_dates, as fund level)."""
    return fund_liquidation_dates(
        _silver(cfg.s("dim_fund")), _silver(cfg.s("fact_fund_cash_flow")).select("fund_id", "flow_date", "transaction_subtype"),
        _silver(cfg.s("fact_fund_nav")).select("fund_id", "period_end_date", "net_asset_value"),
    )


def _quarter_spine(df, keys: list[str], date_col: str):
    """Every quarter end from each key's first statement to the latest statement date in the data, so since-inception
    series never skip a quarter in which the LP holds no open position (e.g. between a fund's wind-up and the next
    fund's first call). Returns keys + as_of_date."""
    end = df.agg(F.max(date_col).alias("_end"))
    first = df.groupBy(*keys).agg(F.min(date_col).alias("_start")).crossJoin(end)
    n = F.expr("CAST(months_between(_end, _start) / 3 AS INT)")
    return first.select(*keys, F.explode(F.sequence(F.lit(0), n)).alias("_i")).join(first, keys).select(
        *keys, F.last_day(F.add_months(F.col("_start"), F.col("_i") * 3)).alias("as_of_date")
    )


def _lp_fund_positions():
    """Per LP x fund x quarter on a continuous spine (first statement -> latest statement date in the data), USD:
    nav_usd (0 when the fund has no statement that quarter), commitment_usd (latest stated commitment carried forward,
    converted at the commitment-month spot per the glossary FX rule, blended over closes; first-statement spot if no
    commitment record) and unfunded_usd (ILPA unfunded of gold.lp_fund_performance_quarterly carried forward, at the
    as-of spot: a balance)."""
    keys = ["investor_id", "fund_id"]
    ca = _silver(cfg.s("fact_capital_account")).select(
        *keys, F.col("period_end_date").alias("as_of_date"), "currency", "ending_balance", "commitment_amount"
    )
    lpf = spark.read.table(cfg.g("lp_fund_performance_quarterly")).select(*keys, "as_of_date", F.col("unfunded").alias("_unfunded_local"))
    fx = _silver(cfg.s("market_fx_rate_monthly")).select(F.col("currency").alias("_fx_ccy"), F.col("month_end").alias("_fx_month"), "spot_rate")
    cm = _silver(cfg.s("fact_commitment")).groupBy(*keys).agg(
        (F.sum("commitment_amount_usd") / _nz(F.sum("commitment_amount"))).alias("_commit_fx")
    )
    w = Window.partitionBy(*keys).orderBy("as_of_date").rowsBetween(Window.unboundedPreceding, 0)
    per = (
        _quarter_spine(ca, keys, "as_of_date")
        .join(ca, keys + ["as_of_date"], "left")
        .join(lpf, keys + ["as_of_date"], "left")
        .withColumn("_has_stmt", F.col("ending_balance").isNotNull())
        .withColumn("currency", F.last("currency", ignorenulls=True).over(w))
        .withColumn("_commitment_local", F.last("commitment_amount", ignorenulls=True).over(w))
        .withColumn("_unfunded_local", F.last("_unfunded_local", ignorenulls=True).over(w))
    )
    per = per.join(fx, (per.currency == fx._fx_ccy) & (per.as_of_date == fx._fx_month), "left").drop("_fx_ccy", "_fx_month")
    per = per.withColumn("_first_spot", F.first(F.when(F.col("_has_stmt"), F.col("spot_rate")), ignorenulls=True).over(w)).join(cm, keys, "left")
    # a liquidated fund has released all uncalled commitments, even if its last LP statement predates the wind-up
    per = per.join(_liquidation_dates(), "fund_id", "left").withColumn(
        "_unfunded_local", F.when(F.col("as_of_date") >= F.col("liquidated_from"), F.lit(0.0)).otherwise(F.col("_unfunded_local"))
    )
    return per.select(
        *keys,
        "as_of_date",
        (F.coalesce("ending_balance", F.lit(0.0)) * F.col("spot_rate")).alias("nav_usd"),
        (F.col("_commitment_local") * F.coalesce("_commit_fx", "_first_spot")).alias("commitment_usd"),
        (F.coalesce("_unfunded_local", F.lit(0.0)) * F.col("spot_rate")).alias("unfunded_usd"),
    )


@dp.materialized_view(
    name=cfg.g("lp_portfolio_performance_quarterly"),
    comment=(
        "Pooled since-inception performance of each LP's private markets programme in USD, for ALL funds and per strategy, vs GLOBAL_EQUITY_TR. "
        "Commitment and unfunded are pooled per fund (each fund's latest commitment carried forward; unfunded = sum of per-fund ILPA unfunded). "
        "Grain: investor_id x portfolio_scope x as_of_date."
    ),
    table_properties=GOLD_PROPS,
)
def lp_portfolio_performance_quarterly():
    f = _funds().select("fund_id", "strategy")
    per = _lp_fund_positions().join(f, "fund_id")
    scoped = per.select("*", F.explode(F.array(F.lit("ALL"), F.col("strategy"))).alias("portfolio_scope"))
    keys = ["investor_id", "portfolio_scope", "as_of_date"]
    # every fund is on a continuous spine to the latest statement date, so pooled scopes are continuous too
    asof = scoped.groupBy(*keys).agg(
        F.sum("nav_usd").alias("nav_at_asof"), F.sum("commitment_usd").alias("commitment"), F.sum("unfunded_usd").alias("_unfunded_usd")
    ).withColumn("benchmark_code", F.lit("GLOBAL_EQUITY_TR"))
    flows = _lp_return_flows().join(f, "fund_id")
    flows = flows.select("investor_id", F.explode(F.array(F.lit("ALL"), F.col("strategy"))).alias("portfolio_scope"), "flow_date", F.col("contribution_usd").alias("contribution"), F.col("distribution_usd").alias("distribution"))
    ex = attach_index_levels(explode_flows_to_asof(asof.drop("_unfunded_usd"), flows, ["investor_id", "portfolio_scope"]), _silver(cfg.s("market_index_level_daily")))
    perf = run_performance_engine(ex, ["investor_id", "portfolio_scope", "as_of_date", "benchmark_code"])
    # unfunded is not netted across funds: an over-called fund cannot offset another fund's undrawn commitment
    return (
        perf.join(asof.select(*keys, "_unfunded_usd"), keys, "left")
        .withColumn("unfunded", F.col("_unfunded_usd"))
        .withColumn("exposure", F.col("nav") + F.coalesce("unfunded", F.lit(0.0)))
        .drop("_unfunded_usd")
        .join(_investors(), "investor_id", "left")
    )


@dp.materialized_view(
    name=cfg.g("lp_look_through_exposure"),
    comment="LP look-through exposure: LP economic share of each fund (LP capital-account NAV / fund NAV at the as-of date, as the knowledge graph's HAS_STAKE_IN share) x fund exposure by sector / region / country / instrument, USD. Grain: investor_id x as_of_date x dimension x value.",
    table_properties=GOLD_PROPS,
)
def lp_look_through_exposure():
    # economic share = LP capital-account NAV / fund NAV (both fund currency) at the as-of date: reflects closes, fee
    # discounts, transfers and equalisation, unlike commitment / fund size
    lpf = spark.read.table(cfg.g("lp_fund_performance_quarterly")).select("investor_id", "fund_id", "as_of_date", F.col("nav").alias("_lp_nav"))
    fnav = spark.read.table(cfg.g("fund_performance_quarterly")).where(
        (F.col("currency_basis") == "LOCAL") & (F.col("benchmark_code") == F.col("primary_benchmark"))
    ).select("fund_id", "as_of_date", F.col("nav").alias("_fund_nav"))
    stake = lpf.join(fnav, ["fund_id", "as_of_date"]).where("_fund_nav > 0").select(
        "investor_id", "fund_id", "as_of_date", (F.col("_lp_nav") / F.col("_fund_nav")).alias("ownership_share")
    )
    ex = spark.read.table(cfg.g("fund_exposure_quarterly"))
    return (
        ex.join(stake, ["fund_id", "as_of_date"])
        .groupBy("investor_id", "as_of_date", "dimension", "dimension_value")
        .agg(F.sum(F.col("fair_value_usd") * F.col("ownership_share")).alias("look_through_value_usd"))
        .withColumn("weight", F.col("look_through_value_usd") / _nz(F.sum("look_through_value_usd").over(Window.partitionBy("investor_id", "as_of_date", "dimension"))))
        .join(_investors().select("investor_id", "investor_name", "investor_type"), "investor_id", "left")
    )


@dp.materialized_view(
    name=cfg.g("lp_liquidity_quarterly"),
    comment="LP liquidity profile in USD: quarterly & LTM calls/distributions, net cash flow, NAV, unfunded commitments, distribution-to-call ratio. Grain: investor_id x as_of_date.",
    table_properties=GOLD_PROPS,
)
def lp_liquidity_quarterly():
    # unfunded: ILPA unfunded per fund (gold.lp_fund_performance_quarterly: statement commitment - contributions + recallable
    # distributions) at the statement spot
    stated = (
        _silver(cfg.s("fact_capital_account"))
        .groupBy("investor_id", F.col("period_end_date").alias("as_of_date"))
        .agg(F.sum("ending_balance_usd").alias("nav_usd"), F.countDistinct("fund_id").alias("active_funds"))
    )
    # programme unfunded is defined ONCE (_lp_fund_positions, as lp_portfolio_performance_quarterly ALL): each fund's ILPA
    # unfunded carried forward from its latest statement (0 once the fund is liquidated) at the as-of spot
    unf = _lp_fund_positions().groupBy("investor_id", "as_of_date").agg(F.sum("unfunded_usd").alias("unfunded_usd"))
    stated = stated.join(unf, ["investor_id", "as_of_date"], "full")
    # continuous quarters so the 4-row LTM window is always exactly the last 4 quarters
    ca = _quarter_spine(stated, ["investor_id"], "as_of_date").join(stated, ["investor_id", "as_of_date"], "left").fillna(
        0.0, ["nav_usd", "unfunded_usd"]
    ).fillna(0, ["active_funds"])
    cf = (
        _silver(cfg.s("fact_investor_cash_flow"))
        .withColumn("as_of_date", F.last_day(F.make_date(F.year("flow_date"), F.quarter("flow_date") * 3, F.lit(1))))
        .groupBy("investor_id", "as_of_date")
        .agg(F.sum("contribution_usd").alias("calls_usd"), F.sum("distribution_usd").alias("distributions_usd"))
    )
    w4 = Window.partitionBy("investor_id").orderBy("as_of_date").rowsBetween(-3, 0)
    return (
        ca.join(cf, ["investor_id", "as_of_date"], "left")
        .fillna(0.0, ["calls_usd", "distributions_usd"])
        .withColumn("net_cash_flow_usd", F.col("distributions_usd") - F.col("calls_usd"))
        .withColumn("calls_ltm_usd", F.sum("calls_usd").over(w4))
        .withColumn("distributions_ltm_usd", F.sum("distributions_usd").over(w4))
        .withColumn("net_cash_flow_ltm_usd", F.col("distributions_ltm_usd") - F.col("calls_ltm_usd"))
        .withColumn("distribution_to_call_ratio_ltm", F.col("distributions_ltm_usd") / F.nullif(F.col("calls_ltm_usd"), F.lit(0.0)))
        .withColumn("total_exposure_usd", F.col("nav_usd") + F.col("unfunded_usd"))
        .withColumn("unfunded_to_nav_ratio", F.col("unfunded_usd") / F.nullif(F.col("nav_usd"), F.lit(0.0)))
        .join(_investors(), "investor_id", "left")
    )

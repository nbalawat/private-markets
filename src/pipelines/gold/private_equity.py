"""GOLD — private equity deal, portfolio-company and portfolio-construction analytics.

Tables
* investment_performance_quarterly  gross IRR / MOIC / PME per deal at every quarter it was held
* investment_performance_current    latest snapshot per deal: realised status, hold period,
                                    cost, proceeds, FV, MOIC, IRR, value-creation bridge
* portfolio_company_kpis_quarterly  LTM revenue/EBITDA, growth, margin, leverage, multiples,
                                    rule of 40, CAGR since entry
* fund_portfolio_risk               loss ratio, batting average, dispersion, concentration
* fund_exposure_quarterly           NAV by sector / region / country (long format)
"""

from pyspark import pipelines as dp
from pyspark.sql import Window
from pyspark.sql import functions as F
from pyspark.sql import types as T

from pm_analytics.lakeflow_config import SILVER_AUDIT_COLUMNS, load_config
from pm_analytics.spark_udfs import attach_index_levels, explode_flows_to_asof, run_performance_engine
from pm_analytics.value_creation import value_creation_bridge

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


def _funds():
    return _silver(cfg.s("dim_fund")).where("__END_AT IS NULL").select("fund_id", "fund_name", "strategy", "sub_strategy", "vintage_year", "fund_currency", "primary_benchmark")


@dp.materialized_view(
    name=cfg.g("investment_performance_quarterly"),
    comment="Gross deal-level performance (local ccy) at each quarter end the deal was held or realised. Grain: investment_id x as_of_date.",
    table_properties=GOLD_PROPS,
    cluster_by=["investment_id", "as_of_date"],
)
def investment_performance_quarterly():
    tx = _silver(cfg.s("fact_investment_transaction"))
    val = _silver(cfg.s("fact_valuation")).select("investment_id", F.col("valuation_date").alias("as_of_date"), F.col("fair_value").alias("nav_at_asof"))
    exit_q = tx.where("is_realization_event").select("investment_id", F.last_day(F.make_date(F.year("flow_date"), F.quarter("flow_date") * 3, F.lit(1))).alias("as_of_date"))
    spine = val.select("investment_id", "as_of_date").unionByName(exit_q).distinct()
    asof = spine.join(val, ["investment_id", "as_of_date"], "left").fillna(0.0, ["nav_at_asof"])
    inv = _silver(cfg.s("fact_investment")).select("investment_id", "fund_id")
    asof = asof.join(inv, "investment_id").join(_funds().select("fund_id", F.col("primary_benchmark").alias("benchmark_code")), "fund_id")
    exploded = attach_index_levels(
        explode_flows_to_asof(asof, tx.select("investment_id", "flow_date", "contribution", "distribution"), ["investment_id"]),
        _silver(cfg.s("market_index_level_daily")),
    )
    perf = run_performance_engine(exploded, ["investment_id", "fund_id", "as_of_date", "benchmark_code"])
    return perf.withColumnRenamed("paid_in", "invested_capital").withColumnRenamed("distributed", "realized_proceeds").withColumnRenamed(
        "nav", "unrealized_value"
    ).withColumnRenamed("tvpi", "gross_moic").withColumnRenamed("irr", "gross_irr").withColumnRenamed("irr_has_multiple_roots", "gross_irr_has_multiple_roots").drop(
        # fund-commitment concepts from the shared performance schema; undefined for a single deal (were always NULL)
        "commitment", "pic", "unfunded"
    )


_VC_SCHEMA = T.StructType(
    [T.StructField("investment_id", T.StringType())]
    + [T.StructField(c, T.DoubleType()) for c in ("vc_revenue_growth", "vc_margin_expansion", "vc_multiple_expansion", "vc_deleveraging", "vc_other", "vc_total")]
)


def _bridge(pdf):
    import pandas as pd

    rows = []
    for r in pdf.itertuples(index=False):
        b = value_creation_bridge(
            r.ownership,
            r.entry_revenue_ltm,
            r.entry_ebitda_ltm,
            r.entry_multiple,
            r.entry_net_debt,
            r.revenue_ltm,
            r.ebitda_ltm,
            r.valuation_multiple,
            r.net_debt,
            r.valuation_basis or "EBITDA",
            r.actual_value_change,
        )
        rows.append({"investment_id": r.investment_id, **{k: float(v) for k, v in b.items()}})
    return pd.DataFrame(rows, columns=[f.name for f in _VC_SCHEMA.fields])


@dp.materialized_view(
    name=cfg.g("investment_performance_current"),
    comment="Latest deal snapshot with realisation status, hold period, gross MOIC/IRR, PME and value-creation bridge (revenue growth, margin expansion, multiple expansion, deleveraging, other). Grain: investment_id.",
    table_properties=GOLD_PROPS,
)
def investment_performance_current():
    q = spark.read.table(cfg.g("investment_performance_quarterly"))
    w = Window.partitionBy("investment_id").orderBy(F.col("as_of_date").desc())
    latest = q.withColumn("_rn", F.row_number().over(w)).where("_rn = 1").drop("_rn")
    inv = _silver(cfg.s("fact_investment"))
    comp = _silver(cfg.s("dim_company")).select("company_id", "company_name", "sector", "sector_group", "country_code", "country_name", "region")
    tx = _silver(cfg.s("fact_investment_transaction"))
    status = tx.groupBy("investment_id").agg(
        F.max(F.when(F.col("transaction_type").isin("FULL_REALIZATION", "WRITE_OFF"), F.col("flow_date"))).alias("exit_date"),
        F.max(F.when(F.col("transaction_type") == "WRITE_OFF", F.lit(1)).otherwise(0)).alias("_wo"),
        F.max(F.when(F.col("transaction_type") == "PARTIAL_REALIZATION", F.lit(1)).otherwise(0)).alias("_partial"),
        F.max(F.when(F.col("transaction_type") == "FOLLOW_ON_INVESTMENT", F.lit(1)).otherwise(0)).alias("_follow"),
    )
    # last valuation (operating metrics) for the bridge: for exited deals the last mark before exit
    val = _silver(cfg.s("fact_valuation"))
    wv = Window.partitionBy("investment_id").orderBy(F.col("valuation_date").desc())
    last_val = val.withColumn("_rn", F.row_number().over(wv)).where("_rn = 1").select(
        "investment_id", "valuation_date", "ownership_pct", "valuation_multiple", "net_debt", "enterprise_value", "valuation_method", "was_restated"
    )
    fin = _silver(cfg.s("fact_company_financials")).select("company_id", F.col("period_end_date").alias("valuation_date"), "revenue_ltm", "ebitda_ltm")
    base = (
        latest.join(inv.drop("fund_id"), "investment_id")
        .join(comp, "company_id", "left")
        .join(status, "investment_id", "left")
        .join(last_val, "investment_id", "left")
        .join(fin, ["company_id", "valuation_date"], "left")
        .join(_funds().drop("primary_benchmark"), "fund_id", "left")
    )
    base = (
        base.withColumn(
            "realization_status",
            F.when(F.col("_wo") == 1, "WRITTEN_OFF").when(F.col("exit_date").isNotNull(), "REALIZED").when(F.col("_partial") == 1, "PARTIALLY_REALIZED").otherwise("UNREALIZED"),
        )
        .withColumn("had_follow_on", F.col("_follow") == 1)
        .withColumn("holding_period_years", F.months_between(F.coalesce("exit_date", "as_of_date"), "investment_date") / 12)
        .withColumn("total_value", F.col("realized_proceeds") + F.col("unrealized_value"))
        .withColumn("value_gain", F.col("total_value") - F.col("invested_capital"))
        .withColumn("is_loss", F.col("total_value") < F.col("invested_capital"))
        .withColumn(
            "moic_bucket",
            F.when(F.col("gross_moic") < 0.5, "<0.5x").when(F.col("gross_moic") < 1, "0.5-1.0x").when(F.col("gross_moic") < 2, "1.0-2.0x").when(F.col("gross_moic") < 3, "2.0-3.0x").when(F.col("gross_moic") < 5, "3.0-5.0x").otherwise(">5.0x"),
        )
        .withColumn("ownership", F.coalesce("ownership_pct", "initial_ownership_pct"))
        .withColumn("actual_value_change", F.col("value_gain"))
        .drop("_wo", "_partial", "_follow")
    )
    bridge_in = base.select(
        "investment_id",
        "ownership",
        "entry_revenue_ltm",
        "entry_ebitda_ltm",
        "entry_multiple",
        "entry_net_debt",
        "revenue_ltm",
        "ebitda_ltm",
        "valuation_multiple",
        "net_debt",
        "valuation_basis",
        "actual_value_change",
    ).where("revenue_ltm IS NOT NULL AND ebitda_ltm IS NOT NULL AND valuation_multiple IS NOT NULL")
    bridge = bridge_in.groupBy("investment_id").applyInPandas(_bridge, schema=_VC_SCHEMA)
    return base.join(bridge, "investment_id", "left")


@dp.materialized_view(
    name=cfg.g("portfolio_company_kpis_quarterly"),
    comment=(
        "Operating KPIs per portfolio company: LTM revenue/EBITDA, YoY growth, margins, leverage, EV/EBITDA, rule of 40, CAGR since entry. "
        "Grain: company_id x investment_id x period_end_date (a company held by several funds has one row per investment, each with that investment's own valuation)."
    ),
    table_properties=GOLD_PROPS,
    cluster_by=["company_id", "period_end_date"],
)
def portfolio_company_kpis_quarterly():
    f = _silver(cfg.s("fact_company_financials"))
    w = Window.partitionBy("company_id").orderBy("period_end_date")
    inv = _silver(cfg.s("fact_investment")).select("company_id", "investment_id", "fund_id", "investment_date", "entry_revenue_ltm", "entry_ebitda_ltm", "entry_multiple", "valuation_basis")
    val = _silver(cfg.s("fact_valuation")).select("investment_id", F.col("valuation_date").alias("period_end_date"), "enterprise_value", "valuation_multiple", "fair_value", "valuation_method")
    comp = _silver(cfg.s("dim_company")).select("company_id", "company_name", "sector", "region")
    years = F.months_between("period_end_date", "investment_date") / 12
    return (
        f.withColumn("revenue_ltm_prior_year", F.lag("revenue_ltm", 4).over(w))
        .withColumn("ebitda_ltm_prior_year", F.lag("ebitda_ltm", 4).over(w))
        .withColumn("revenue_growth_yoy", F.col("revenue_ltm") / _nz(F.col("revenue_ltm_prior_year")) - 1)
        .withColumn("ebitda_growth_yoy", F.when(F.col("ebitda_ltm_prior_year") > 0, F.col("ebitda_ltm") / F.col("ebitda_ltm_prior_year") - 1))
        .withColumn("ebitda_margin", F.col("ebitda_ltm") / _nz(F.col("revenue_ltm")))
        .withColumn("ebitda_margin_change_yoy_bps", (F.col("ebitda_margin") - F.col("ebitda_ltm_prior_year") / _nz(F.col("revenue_ltm_prior_year"))) * 1e4)
        .withColumn("net_leverage", F.when(F.col("ebitda_ltm") > 0, F.col("net_debt") / F.col("ebitda_ltm")))
        .withColumn("capex_intensity", F.col("capex_ltm") / _nz(F.col("revenue_ltm")))
        .withColumn("rule_of_40", (F.col("revenue_growth_yoy") + F.col("ebitda_margin")) * 100)
        .withColumn("revenue_per_employee", F.col("revenue_ltm") / F.nullif(F.col("employees"), F.lit(0)))
        .join(inv, "company_id", "left")
        .join(val, ["investment_id", "period_end_date"], "left")
        .join(comp, "company_id", "left")
        .withColumn("ev_to_ebitda", F.when(F.col("ebitda_ltm") > 0, F.col("enterprise_value") / F.col("ebitda_ltm")))
        .withColumn("ev_to_revenue", F.col("enterprise_value") / _nz(F.col("revenue_ltm")))
        .withColumn("revenue_cagr_since_entry", F.when(years >= 1, F.pow(F.col("revenue_ltm") / _nz(F.col("entry_revenue_ltm")), 1 / years) - 1))
        .withColumn("ebitda_cagr_since_entry", F.when((years >= 1) & (F.col("entry_ebitda_ltm") > 0) & (F.col("ebitda_ltm") > 0), F.pow(F.col("ebitda_ltm") / F.col("entry_ebitda_ltm"), 1 / years) - 1))
        .withColumn("multiple_change_since_entry", F.col("valuation_multiple") - F.col("entry_multiple"))
        .withColumn("is_held", F.col("fair_value").isNotNull())
    )


@dp.materialized_view(
    name=cfg.g("fund_portfolio_risk"),
    comment="Per fund: deal count, realised/unrealised split, capital-weighted loss ratio, batting average, home-run rate, MOIC dispersion, top-5 and HHI concentration of current NAV. Grain: fund_id.",
    table_properties=GOLD_PROPS,
)
def fund_portfolio_risk():
    d = spark.read.table(cfg.g("investment_performance_current"))
    w = Window.partitionBy("fund_id").orderBy(F.col("unrealized_value").desc())
    ranked = d.withColumn("_r", F.row_number().over(w)).withColumn("_nav_tot", F.sum("unrealized_value").over(Window.partitionBy("fund_id")))
    return ranked.groupBy("fund_id", "fund_name", "strategy", "sub_strategy", "vintage_year").agg(
        F.count("*").alias("deal_count"),
        F.sum(F.when(F.col("realization_status").isin("REALIZED", "WRITTEN_OFF"), 1).otherwise(0)).alias("realized_deal_count"),
        F.sum("invested_capital").alias("total_invested"),
        F.sum("total_value").alias("total_value"),
        (F.sum(F.when(F.col("is_loss"), F.col("invested_capital") - F.col("total_value")).otherwise(0.0)) / _nz(F.sum("invested_capital"))).alias("loss_ratio"),
        (F.sum(F.when(F.col("is_loss"), F.col("invested_capital")).otherwise(0.0)) / _nz(F.sum("invested_capital"))).alias("impaired_capital_share"),
        F.avg(F.when(F.col("is_loss"), 0.0).when(~F.col("is_loss"), 1.0)).alias("batting_average"),  # unknown outcome excluded
        F.avg(F.when(F.col("gross_moic") >= 3, 1.0).otherwise(0.0)).alias("home_run_rate"),
        F.sum(F.when(F.col("realization_status") == "WRITTEN_OFF", 1).otherwise(0)).alias("write_off_count"),
        F.percentile_approx("gross_moic", 0.5).alias("median_deal_moic"),
        F.stddev("gross_moic").alias("deal_moic_stddev"),
        F.percentile_approx("gross_moic", 0.9).alias("p90_deal_moic"),
        F.avg("holding_period_years").alias("avg_holding_period_years"),
        (F.sum(F.when(F.col("_r") <= 5, F.col("unrealized_value")).otherwise(0.0)) / _nz(F.max("_nav_tot"))).alias("top5_nav_concentration"),
        F.sum(F.pow(F.col("unrealized_value") / _nz(F.col("_nav_tot")), 2)).alias("nav_hhi"),
        F.sum("vc_revenue_growth").alias("vc_revenue_growth"),
        F.sum("vc_margin_expansion").alias("vc_margin_expansion"),
        F.sum("vc_multiple_expansion").alias("vc_multiple_expansion"),
        F.sum("vc_deleveraging").alias("vc_deleveraging"),
        F.sum("vc_other").alias("vc_other"),
    )


@dp.materialized_view(
    name=cfg.g("fund_exposure_quarterly"),
    comment="Fund NAV exposure in USD by dimension (SECTOR, REGION, COUNTRY, VALUATION_METHOD) for PE (deal FV) and credit (loan FV). Grain: fund_id x as_of_date x dimension x value.",
    table_properties=GOLD_PROPS,
)
def fund_exposure_quarterly():
    v = _silver(cfg.s("fact_valuation")).select("fund_id", "company_id", F.col("valuation_date").alias("as_of_date"), "fair_value_usd", "valuation_method")
    c = _silver(cfg.s("dim_company")).select("company_id", "sector", "region", "country_code")
    pe = v.join(c, "company_id").select("fund_id", "as_of_date", "fair_value_usd", "sector", "region", "country_code", "valuation_method")
    p = _silver(cfg.s("fact_loan_position")).where("is_open").select("fund_id", "loan_id", "as_of_date", "fair_value_usd")
    lf = _silver(cfg.s("dim_loan_facility")).select("loan_id", "borrower_id", "seniority")
    b = _silver(cfg.s("dim_borrower")).select("borrower_id", "sector", "region", "country_code")
    cr = p.join(lf, "loan_id").join(b, "borrower_id").select(
        "fund_id", "as_of_date", "fair_value_usd", "sector", "region", "country_code", F.col("seniority").alias("valuation_method")
    )
    allx = pe.unionByName(cr)
    stack = F.expr("stack(4, 'SECTOR', sector, 'REGION', region, 'COUNTRY', country_code, 'INSTRUMENT_OR_METHOD', valuation_method) AS (dimension, dimension_value)")
    long = allx.select("fund_id", "as_of_date", "fair_value_usd", stack)
    agg = long.groupBy("fund_id", "as_of_date", "dimension", "dimension_value").agg(F.sum("fair_value_usd").alias("fair_value_usd"))
    tot = Window.partitionBy("fund_id", "as_of_date", "dimension")
    return agg.withColumn("weight", F.col("fair_value_usd") / _nz(F.sum("fair_value_usd").over(tot))).join(_funds().select("fund_id", "fund_name", "strategy", "sub_strategy"), "fund_id", "left")

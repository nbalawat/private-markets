"""SILVER — private equity portfolio monitoring (companies, deals, KPIs, valuations, documents).

* dim_company / fact_investment: conformed master and deal-entry terms.
* fact_investment_transaction: deal-level cash flows with LP-style sign split
  (investment = contribution, proceeds = distribution) feeding *gross* returns.
* fact_company_financials: typed LTM KPIs with anomaly detection: a value
  jumping >= 100x quarter-on-quarter is treated as a units error (thousands vs
  units) and corrected, with the original kept for audit.
* fact_valuation: latest version per investment & quarter (restatements win),
  converted to USD at quarter-end spot.
"""

from pyspark import pipelines as dp
from pyspark.sql import Window
from pyspark.sql import functions as F

from pm_analytics.lakeflow_config import dbl, int_, lineage, load_config, parse_date, parse_ts

try:
    spark  # noqa: B018
except NameError:  # pragma: no cover
    from pyspark.sql import SparkSession

    spark = SparkSession.getActiveSession()

cfg = load_config(spark)


def _nz(c):
    """NULL-if-zero denominator guard (ANSI mode raises on division by zero)."""
    return F.nullif(c, F.lit(0))
SILVER_PROPS = {"quality": "silver", "delta.enableChangeDataFeed": "true"}


def _fx():
    return spark.read.table(cfg.s("market_fx_rate_monthly"))


@dp.materialized_view(name=cfg.s("dim_company"), comment="Portfolio company master with sector & region. Grain: company_id.", table_properties=SILVER_PROPS)
@dp.expect_or_drop("valid_company", "company_id IS NOT NULL")
def dim_company():
    c = spark.read.table(cfg.c("portfolio_company")).dropDuplicates(["company_id"])
    countries = spark.read.table(cfg.s("ref_country"))
    sectors = spark.read.table(cfg.s("ref_sector")).select("sector", "sector_group")
    return (
        c.select("company_id", "company_name", "sector", "sector_code", "country_code", "region", "currency", int_("founded_year").alias("founded_year"), "business_description", "website", *lineage())
        .join(countries.select("country_code", "country_name"), "country_code", "left")
        .join(sectors, "sector", "left")
    )


@dp.materialized_view(name=cfg.s("fact_investment"), comment="Deal entry terms per fund investment. Grain: investment_id.", table_properties=SILVER_PROPS)
@dp.expect_all_or_drop({"valid_ids": "investment_id IS NOT NULL AND fund_id IS NOT NULL AND company_id IS NOT NULL", "valid_date": "investment_date IS NOT NULL"})
def fact_investment():
    return spark.read.table(cfg.c("investment")).dropDuplicates(["investment_id"]).select(
        "investment_id",
        "fund_id",
        "company_id",
        parse_date("investment_date").alias("investment_date"),
        "security_type",
        "deal_type",
        dbl("initial_ownership_pct").alias("initial_ownership_pct"),
        dbl("entry_enterprise_value").alias("entry_enterprise_value"),
        dbl("entry_equity_value").alias("entry_equity_value"),
        dbl("entry_net_debt").alias("entry_net_debt"),
        dbl("entry_revenue_ltm").alias("entry_revenue_ltm"),
        dbl("entry_ebitda_ltm").alias("entry_ebitda_ltm"),
        dbl("entry_multiple").alias("entry_multiple"),
        "valuation_basis",
        "deal_lead",
        "currency",
        *lineage(),
    )


@dp.materialized_view(
    name=cfg.s("fact_investment_transaction"),
    comment="Deal-level cash flows (fund perspective): investments are contributions, realisations/dividends are distributions. Grain: transaction_id.",
    table_properties=SILVER_PROPS,
    cluster_by=["fund_id", "investment_id"],
)
@dp.expect_all_or_drop({"amount_valid": "amount IS NOT NULL AND amount >= 0", "date_valid": "flow_date IS NOT NULL"})
def fact_investment_transaction():
    t = spark.read.table(cfg.c("investment_transaction")).dropDuplicates(["transaction_id"]).select(
        "transaction_id", "investment_id", "fund_id", parse_date("transaction_date").alias("flow_date"), "transaction_type", dbl("amount").alias("amount"), "currency", "note", *lineage()
    )
    fx = _fx()
    is_inv = F.col("transaction_type").isin("INITIAL_INVESTMENT", "FOLLOW_ON_INVESTMENT")
    return (
        t.join(fx, (t.currency == fx.currency) & (F.last_day(t.flow_date) == fx.month_end), "left")
        .select(t["*"], fx.average_rate.alias("fx_rate_to_usd"))
        .withColumn("contribution", F.when(is_inv, F.col("amount")).otherwise(0.0))
        .withColumn("distribution", F.when(~is_inv, F.col("amount")).otherwise(0.0))
        .withColumn("contribution_usd", F.col("contribution") * F.col("fx_rate_to_usd"))
        .withColumn("distribution_usd", F.col("distribution") * F.col("fx_rate_to_usd"))
        .withColumn("is_realization_event", F.col("transaction_type").isin("PARTIAL_REALIZATION", "FULL_REALIZATION", "WRITE_OFF"))
    )


@dp.materialized_view(
    name=cfg.s("fact_company_financials"),
    comment="Quarterly LTM KPIs per company; units errors auto-corrected (flagged), missing EBITDA kept as NULL. Grain: company_id x period_end_date.",
    table_properties=SILVER_PROPS,
    cluster_by=["company_id", "period_end_date"],
)
@dp.expect("ebitda_reported", "ebitda_ltm IS NOT NULL")
@dp.expect_or_drop("revenue_positive", "revenue_ltm > 0")
def fact_company_financials():
    f = spark.read.table(cfg.c("company_financials")).select(
        "company_id",
        parse_date("period_end_date").alias("period_end_date"),
        parse_date("reported_date").alias("reported_date"),
        dbl("revenue_ltm").alias("revenue_ltm_reported"),
        dbl("ebitda_ltm").alias("ebitda_ltm"),
        dbl("net_debt").alias("net_debt"),
        dbl("cash_balance").alias("cash_balance"),
        dbl("capex_ltm").alias("capex_ltm"),
        int_("employees").alias("employees"),
        "currency",
        *lineage(),
    ).dropDuplicates(["company_id", "period_end_date"])
    w = Window.partitionBy("company_id").orderBy("period_end_date")
    f = f.withColumn("_prev", F.lag("revenue_ltm_reported").over(w)).withColumn("_next", F.lead("revenue_ltm_reported").over(w))
    neighbour = F.coalesce(F.col("_prev"), F.col("_next"))
    units_error = (neighbour.isNotNull()) & (F.col("revenue_ltm_reported") / _nz(neighbour) >= 100)
    f = (
        f.withColumn("dq_units_error_corrected", units_error)
        .withColumn("revenue_ltm", F.when(units_error, F.col("revenue_ltm_reported") / 1000).otherwise(F.col("revenue_ltm_reported")))
        .drop("_prev", "_next")
    )
    fx = _fx()
    return f.join(fx, (f.currency == fx.currency) & (f.period_end_date == fx.month_end), "left").select(
        f["*"],
        fx.spot_rate.alias("fx_spot_to_usd"),
        (f.revenue_ltm * fx.spot_rate).alias("revenue_ltm_usd"),
        (f.ebitda_ltm * fx.spot_rate).alias("ebitda_ltm_usd"),
        (f.net_debt * fx.spot_rate).alias("net_debt_usd"),
    )


@dp.materialized_view(
    name=cfg.s("fact_valuation"),
    comment="Quarterly fair value per investment, latest version wins (restatements supersede). Grain: investment_id x valuation_date.",
    table_properties=SILVER_PROPS,
    cluster_by=["investment_id", "valuation_date"],
)
@dp.expect_or_drop("fair_value_non_negative", "fair_value >= 0")
def fact_valuation():
    v = spark.read.table(cfg.c("valuation")).select(
        "investment_id",
        parse_date("valuation_date").alias("valuation_date"),
        dbl("fair_value").alias("fair_value"),
        dbl("cost_basis").alias("cost_basis"),
        dbl("ownership_pct").alias("ownership_pct"),
        dbl("enterprise_value").alias("enterprise_value"),
        dbl("net_debt").alias("net_debt"),
        dbl("equity_value").alias("equity_value"),
        dbl("valuation_multiple").alias("valuation_multiple"),
        "valuation_metric",
        "valuation_method",
        "currency",
        int_("version").alias("version"),
        parse_ts("reported_at").alias("reported_at"),
        *lineage(),
    )
    w = Window.partitionBy("investment_id", "valuation_date").orderBy(F.col("version").desc(), F.col("reported_at").desc())
    v = (
        v.withColumn("_rn", F.row_number().over(w))
        .withColumn("version_count", F.count("*").over(Window.partitionBy("investment_id", "valuation_date")))
        .where("_rn = 1")
        .drop("_rn")
        .withColumn("was_restated", F.col("version_count") > 1)
    )
    inv = spark.read.table(cfg.s("fact_investment")).select("investment_id", "fund_id", "company_id")
    fx = _fx()
    return (
        v.join(inv, "investment_id", "left")
        .join(fx, (v.currency == fx.currency) & (v.valuation_date == fx.month_end), "left")
        .select(v["*"], "fund_id", "company_id", fx.spot_rate.alias("fx_spot_to_usd"), (v.fair_value * fx.spot_rate).alias("fair_value_usd"), (v.cost_basis * fx.spot_rate).alias("cost_basis_usd"))
    )


@dp.materialized_view(name=cfg.s("fact_board_commentary"), comment="Unstructured board-update text per company-year (input to AI functions / vector search). Grain: document_id.", table_properties=SILVER_PROPS)
def fact_board_commentary():
    return spark.read.table(cfg.c("board_document")).dropDuplicates(["document_id"]).select(
        "document_id", "company_id", "investment_id", "document_type", parse_date("period_end_date").alias("period_end_date"), "author", "title", "body", *lineage()
    )

"""SILVER — market & reference data, conformed for joins from every domain.

* index levels: typed, de-duplicated, and gap-filled onto a *calendar-day* grid
  (forward fill) so any cash-flow date can be joined exactly for PME.
* reference rates / FX: typed monthly series, with an explicit USD->USD = 1
  series so currency conversion is a plain join.
* peer benchmarks: typed peer universe for quartile ranking.
"""

from pyspark import pipelines as dp
from pyspark.sql import Window
from pyspark.sql import functions as F

from pm_analytics.lakeflow_config import LINEAGE_COLUMNS, dbl, int_, lineage, load_config, parse_date

try:
    spark  # noqa: B018
except NameError:  # pragma: no cover
    from pyspark.sql import SparkSession

    spark = SparkSession.getActiveSession()

cfg = load_config(spark)
SILVER_PROPS = {"quality": "silver", "delta.enableChangeDataFeed": "true"}


@dp.materialized_view(name=cfg.s("ref_sector"), comment="Sector taxonomy", table_properties=SILVER_PROPS)
def ref_sector():
    return spark.read.table(cfg.c("sector")).select("sector", "sector_code", "sector_group", *lineage()).dropDuplicates(["sector"])


@dp.materialized_view(name=cfg.s("ref_country"), comment="Country to region mapping", table_properties=SILVER_PROPS)
def ref_country():
    return spark.read.table(cfg.c("country")).select("country_code", "country_name", "region", *lineage()).dropDuplicates(["country_code"])


@dp.materialized_view(name=cfg.s("ref_index"), comment="Public market benchmark indices", table_properties=SILVER_PROPS)
def ref_index():
    return spark.read.table(cfg.c("market_index")).select("index_code", "index_name", "currency", "asset_class", "return_type", "provider", *lineage()).dropDuplicates(["index_code"])


@dp.materialized_view(
    name=cfg.s("market_index_level_daily"),
    comment="Daily index levels on a calendar-day grid (forward-filled over weekends / holidays / missing days). Grain: index_code x calendar_date.",
    table_properties=SILVER_PROPS,
    cluster_by=["index_code", "calendar_date"],
)
@dp.expect_or_fail("positive_level", "index_level > 0")
def market_index_level_daily():
    raw = (
        spark.read.table(cfg.c("index_level"))
        .select("index_code", parse_date("price_date").alias("price_date"), dbl("index_level").alias("index_level"), *lineage())
        .where("price_date IS NOT NULL AND index_level IS NOT NULL")
        .dropDuplicates(["index_code", "price_date"])
    )
    bounds = raw.groupBy("index_code").agg(F.min("price_date").alias("d0"), F.max("price_date").alias("d1"))
    grid = bounds.select("index_code", F.explode(F.sequence("d0", F.date_add("d1", 120))).alias("calendar_date"))
    obs = raw.select(
        "index_code", F.col("price_date").alias("calendar_date"), F.col("index_level").alias("observed_level"), *[F.col(c).alias(f"_obs{c}") for c in LINEAGE_COLUMNS]
    )
    w = Window.partitionBy("index_code").orderBy("calendar_date").rowsBetween(Window.unboundedPreceding, 0)
    out = (
        grid.join(obs, ["index_code", "calendar_date"], "left")
        .withColumn("index_level", F.last("observed_level", ignorenulls=True).over(w))
        .withColumn("is_filled", F.col("observed_level").isNull())
    )
    # a forward-filled day carries the lineage of the observation it was filled from
    for c in LINEAGE_COLUMNS:
        out = out.withColumn(c, F.last(f"_obs{c}", ignorenulls=True).over(w))
    return out.drop("observed_level", *[f"_obs{c}" for c in LINEAGE_COLUMNS])


@dp.materialized_view(name=cfg.s("market_reference_rate_monthly"), comment="Monthly 3M base rates. Grain: currency x month_end.", table_properties=SILVER_PROPS)
def market_reference_rate_monthly():
    return (
        spark.read.table(cfg.c("reference_rate"))
        .select(
            "rate_code",
            "currency",
            "tenor",
            F.last_day(parse_date("rate_date")).alias("month_end"),
            dbl("rate").alias("rate"),
            *lineage(),
        )
        .dropDuplicates(["rate_code", "month_end"])
    )


@dp.materialized_view(
    name=cfg.s("market_fx_rate_monthly"),
    comment="Monthly FX to USD (spot at month end for balances, monthly average for flows); includes USD=1. Grain: currency x month_end.",
    table_properties=SILVER_PROPS,
)
@dp.expect_or_drop("positive_rates", "spot_rate > 0 AND average_rate > 0")
def market_fx_rate_monthly():
    fx = spark.read.table(cfg.c("fx_rate")).select(
        F.col("from_currency").alias("currency"),
        F.last_day(parse_date("rate_date")).alias("month_end"),
        dbl("spot_rate").alias("spot_rate"),
        dbl("average_rate").alias("average_rate"),
        *lineage(),
    ).dropDuplicates(["currency", "month_end"])
    # USD=1 parity rows are platform-derived, not delivered by a feed
    usd = fx.select(
        F.lit("USD").alias("currency"), "month_end", F.lit(1.0).alias("spot_rate"), F.lit(1.0).alias("average_rate"),
        F.lit("platform:usd_parity").alias("_source_feed"), F.lit(None).cast("string").alias("_source_file"), F.lit(None).cast("string").alias("_mapping_version"),
    ).distinct()
    return fx.unionByName(usd)


@dp.materialized_view(name=cfg.s("market_peer_benchmark"), comment="Peer universe fund metrics for quartile ranking. Grain: peer_fund_id x as_of_date.", table_properties=SILVER_PROPS)
@dp.expect_or_drop("valid_tvpi", "tvpi >= 0")
def market_peer_benchmark():
    return (
        spark.read.table(cfg.c("peer_benchmark"))
        .select(
            parse_date("as_of_date").alias("as_of_date"),
            "strategy",
            "sub_strategy",
            int_("vintage_year").alias("vintage_year"),
            "peer_fund_id",
            dbl("net_irr").alias("net_irr"),
            dbl("tvpi").alias("tvpi"),
            dbl("dpi").alias("dpi"),
            dbl("rvpi").alias("rvpi"),
            "source",
            *lineage(),
        )
        .dropDuplicates(["peer_fund_id", "as_of_date"])
    )


@dp.materialized_view(name=cfg.s("dim_calendar_quarter"), comment="Quarter-end calendar used as the as-of spine for all time-series metrics.", table_properties=SILVER_PROPS)
def dim_calendar_quarter():
    return (
        spark.range(1)
        .select(F.explode(F.sequence(F.to_date(F.lit("2012-03-31")), F.last_day(F.current_date()), F.expr("INTERVAL 1 MONTH"))).alias("d"))
        .select(F.last_day("d").alias("quarter_end"))
        .where(F.month("quarter_end").isin(3, 6, 9, 12))
        .distinct()
        .withColumn("year", F.year("quarter_end"))
        .withColumn("quarter", F.quarter("quarter_end"))
        .withColumn("quarter_label", F.concat(F.year("quarter_end"), F.lit("Q"), F.quarter("quarter_end")))
        .withColumn("is_year_end", F.month("quarter_end") == 12)
    )

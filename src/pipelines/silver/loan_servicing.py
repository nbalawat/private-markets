"""SILVER — private credit / loan servicing domain.

* dim_borrower, dim_loan_facility: conformed masters (terms, pricing, covenants).
* fact_loan_position: quarterly positions; sign errors on principal corrected
  and flagged; status normalised into lifecycle buckets.
* fact_loan_transaction: cash vs non-cash classification (PIK capitalisation and
  write-offs are non-cash) and fund-perspective contribution / distribution
  split feeding loan-level and gross credit fund returns.
* fact_borrower_financials / fact_covenant_test: typed credit KPIs and tests.
"""

from pyspark import pipelines as dp
from pyspark.sql import Window
from pyspark.sql import functions as F

from pm_analytics.lakeflow_config import bool_, dbl, int_, lineage, load_config, parse_date, parse_ts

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


@dp.materialized_view(name=cfg.s("dim_borrower"), comment="Borrower master. Grain: borrower_id.", table_properties=SILVER_PROPS)
def dim_borrower():
    b = spark.read.table(cfg.c("borrower")).dropDuplicates(["borrower_id"])
    return b.select(
        "borrower_id", "borrower_name", "sector", "sector_code", "country_code", "sponsor_name", bool_("sponsor_backed").alias("sponsor_backed"), dbl("ebitda_at_close").alias("ebitda_at_close"), "currency",
        *lineage(),
    ).join(spark.read.table(cfg.s("ref_country")).select("country_code", "country_name", "region"), "country_code", "left")


FACILITY_RULES = {"valid_loan": "loan_id IS NOT NULL AND fund_id IS NOT NULL", "valid_commitment": "commitment_amount > 0", "maturity_after_origination": "maturity_date > origination_date"}


def _facility_versions():
    """Every version of every loan facility record (one row per loan_id x last_modified), typed."""
    return spark.read.table(cfg.c("loan_facility")).select(
        "loan_id",
        "fund_id",
        "borrower_id",
        "facility_type",
        "seniority",
        "currency",
        dbl("commitment_amount").alias("commitment_amount"),
        parse_date("origination_date").alias("origination_date"),
        parse_date("maturity_date").alias("maturity_date"),
        "rate_type",
        "reference_rate",
        dbl("spread_bps").alias("spread_bps"),
        dbl("floor_bps").alias("floor_bps"),
        dbl("fixed_coupon").alias("fixed_coupon"),
        dbl("pik_rate").alias("pik_rate"),
        dbl("oid_price").alias("oid_price"),
        dbl("upfront_fee_pct").alias("upfront_fee_pct"),
        dbl("amortization_pct_annual").alias("amortization_pct_annual"),
        "call_protection",
        bool_("covenant_lite").alias("covenant_lite"),
        dbl("max_net_leverage_covenant").alias("max_net_leverage_covenant"),
        dbl("min_interest_coverage_covenant").alias("min_interest_coverage_covenant"),
        dbl("entry_senior_leverage").alias("entry_senior_leverage"),
        dbl("entry_total_leverage").alias("entry_total_leverage"),
        dbl("entry_ltv").alias("entry_ltv"),
        dbl("entry_ev_multiple").alias("entry_ev_multiple"),
        int_("internal_rating_at_close").alias("internal_rating_at_close"),
        parse_ts("last_modified").alias("last_modified"),
        *lineage(),
    ).dropDuplicates(["loan_id", "last_modified"])


def _facility_derived(df):
    return df.withColumn("origination_vintage", F.year("origination_date")).withColumn(
        "original_tenor_years", F.months_between("maturity_date", "origination_date") / 12
    )


@dp.materialized_view(
    name=cfg.s("dim_loan_facility"),
    comment="Current loan terms (latest facility version by last_modified, SCD1): pricing, OID/fees, amortisation, call protection, covenants. Grain: loan_id.",
    table_properties=SILVER_PROPS,
)
@dp.expect_all_or_drop(FACILITY_RULES)
def dim_loan_facility():
    w = Window.partitionBy("loan_id").orderBy(F.col("last_modified").desc_nulls_last())
    return _facility_derived(_facility_versions().withColumn("_rn", F.row_number().over(w)).where("_rn = 1").drop("_rn"))


def _amendments():
    try:
        a = spark.read.table(cfg.c("facility_amendment"))
    except Exception:  # optional feed: a client without amendments
        return None
    return a.select(
        "loan_id",
        "amendment_id",
        parse_date("effective_date").alias("effective_date"),
        dbl("old_spread_bps").alias("old_spread_bps"),
        dbl("new_spread_bps").alias("new_spread_bps"),
        parse_date("old_maturity_date").alias("old_maturity_date"),
        parse_date("new_maturity_date").alias("new_maturity_date"),
        bool_("pik_toggle").alias("pik_toggle"),
    ).where("loan_id IS NOT NULL AND effective_date IS NOT NULL")


@dp.materialized_view(
    name=cfg.s("dim_loan_facility_history"),
    comment=(
        "Point-in-time loan terms: the facility terms in force on each day, valid_from <= date < valid_to. The facility version in force is "
        "the latest with last_modified <= date (before the first version: the first version); spread, maturity and PIK changed by amendments "
        "dated after the date but reflected in that version are rolled back to the pre-amendment values (old_spread_bps, old_maturity_date, "
        "no PIK before a PIK toggle). Grain: loan_id x valid_from."
    ),
    table_properties=SILVER_PROPS,
)
@dp.expect_all_or_drop(FACILITY_RULES)
def dim_loan_facility_history():
    v = _facility_versions().withColumn("_eff", F.to_date("last_modified"))
    am = _amendments()
    bp = v.select("loan_id", F.col("_eff").alias("valid_from")).unionByName(v.select("loan_id", F.to_date(F.lit("1900-01-01")).alias("valid_from")))
    if am is not None:
        bp = bp.unionByName(am.select("loan_id", F.col("effective_date").alias("valid_from")))
    bp = bp.where("valid_from IS NOT NULL").distinct()
    # version in force at each breakpoint
    cand = bp.join(v, "loan_id").withColumn("_after", F.coalesce(F.col("_eff") > F.col("valid_from"), F.lit(True)))
    wr = Window.partitionBy("loan_id", "valid_from").orderBy(
        F.col("_after").asc(), F.when(~F.col("_after"), F.col("last_modified")).desc_nulls_last(), F.col("last_modified").asc_nulls_last()
    )
    t = cand.withColumn("_rn", F.row_number().over(wr)).where("_rn = 1").drop("_rn", "_after")
    if am is not None:
        # amendments after the date that the chosen version already reflects -> roll back to the earliest one's old values
        # same-day amendments chain (e.g. a reset 685 -> 735 then a PIK toggle 735 -> 385): the pre-amendment value is the old value
        # that no other amendment of that day produced; if that is still ambiguous, the first amendment by amendment_id (booking order)
        nxt = am.select(
            "loan_id", "effective_date", F.col("new_spread_bps").alias("_n_sp"), F.col("new_maturity_date").alias("_n_mt")
        )
        am_c = (
            am.alias("a")
            .join(nxt.alias("b"), ["loan_id", "effective_date"], "left")
            .groupBy(*[F.col(f"a.{c}") for c in am.columns])
            .agg(
                F.max(F.coalesce(F.col("b._n_sp") == F.col("a.old_spread_bps"), F.lit(False))).alias("_sp_chained"),
                F.max(F.coalesce(F.col("b._n_mt") == F.col("a.old_maturity_date"), F.lit(False))).alias("_mt_chained"),
            )
        )
        pend = t.select("loan_id", "valid_from", "_eff").join(am_c, "loan_id").where(
            (F.col("effective_date") > F.col("valid_from")) & (F.col("effective_date") <= F.coalesce(F.col("_eff"), F.to_date(F.lit("9999-12-31"))))
        )
        sp_ok = F.col("old_spread_bps").isNotNull() & F.col("new_spread_bps").isNotNull()
        mt_ok = F.col("old_maturity_date").isNotNull() & F.col("new_maturity_date").isNotNull()
        rb = pend.groupBy("loan_id", "valid_from").agg(
            F.min_by("old_spread_bps", F.when(sp_ok, F.struct("effective_date", "_sp_chained", "amendment_id"))).alias("_old_spread"),
            F.min_by("old_maturity_date", F.when(mt_ok, F.struct("effective_date", "_mt_chained", "amendment_id"))).alias("_old_maturity"),
            F.max(F.coalesce(F.col("pik_toggle"), F.lit(False))).alias("_pik_pending"),
        )
        t = (
            t.join(rb, ["loan_id", "valid_from"], "left")
            .withColumn("spread_bps", F.coalesce("_old_spread", "spread_bps"))
            .withColumn("maturity_date", F.coalesce("_old_maturity", "maturity_date"))
            .withColumn("pik_rate", F.when(F.coalesce("_pik_pending", F.lit(False)), F.lit(0.0)).otherwise(F.col("pik_rate")))
            .drop("_old_spread", "_old_maturity", "_pik_pending")
        )
    wl = Window.partitionBy("loan_id").orderBy("valid_from")
    t = t.withColumn("valid_to", F.coalesce(F.lead("valid_from").over(wl), F.to_date(F.lit("9999-12-31")))).drop("_eff")
    return _facility_derived(t)


@dp.materialized_view(
    name=cfg.s("fact_loan_position"),
    comment="Quarterly loan positions & marks; principal sign errors corrected (flagged); lifecycle bucket. Grain: loan_id x as_of_date.",
    table_properties=SILVER_PROPS,
    cluster_by=["fund_id", "as_of_date"],
)
@dp.expect_all_or_drop({"valid_keys": "loan_id IS NOT NULL AND as_of_date IS NOT NULL", "price_in_range": "fair_value_price BETWEEN 0 AND 150"})
@dp.expect("rating_present_when_open", "is_open = false OR internal_risk_rating IS NOT NULL")
def fact_loan_position():
    p = spark.read.table(cfg.c("loan_position")).select(
        "loan_id",
        "fund_id",
        parse_date("as_of_date").alias("as_of_date"),
        dbl("principal_outstanding").alias("principal_reported"),
        dbl("unfunded_commitment").alias("unfunded_commitment"),
        dbl("amortized_cost").alias("amortized_cost"),
        dbl("accrued_interest").alias("accrued_interest"),
        dbl("fair_value_price").alias("fair_value_price"),
        dbl("fair_value").alias("fair_value"),
        int_("internal_risk_rating").alias("internal_risk_rating"),
        "loan_status",
        bool_("non_accrual_flag").alias("non_accrual_flag"),
        int_("days_past_due").alias("days_past_due"),
        "currency",
        *lineage(),
    ).dropDuplicates(["loan_id", "as_of_date"])
    p = (
        p.withColumn("dq_sign_corrected", F.col("principal_reported") < 0)
        .withColumn("principal_outstanding", F.abs("principal_reported"))
        .withColumn("is_open", F.col("loan_status").isin("PERFORMING", "WATCHLIST", "NON_ACCRUAL"))
        .withColumn(
            "lifecycle_bucket",
            F.when(F.col("loan_status") == "PERFORMING", "PERFORMING")
            .when(F.col("loan_status") == "WATCHLIST", "WATCHLIST")
            .when(F.col("loan_status") == "NON_ACCRUAL", "NON_PERFORMING")
            .when(F.col("loan_status").startswith("RESOLVED"), "RESOLVED")
            .otherwise("REALIZED"),
        )
    )
    fx = _fx()
    return p.join(fx, (p.currency == fx.currency) & (p.as_of_date == fx.month_end), "left").select(
        p["*"],
        fx.spot_rate.alias("fx_spot_to_usd"),
        (p.principal_outstanding * fx.spot_rate).alias("principal_outstanding_usd"),
        (p.fair_value * fx.spot_rate).alias("fair_value_usd"),
        (p.unfunded_commitment * fx.spot_rate).alias("unfunded_commitment_usd"),
    )


CASH_IN = ["FUNDING", "PURCHASE", "REVOLVER_DRAW"]
INCOME = ["INTEREST", "UPFRONT_FEE_AND_OID", "COMMITMENT_FEE", "AMENDMENT_FEE", "PREPAYMENT_PREMIUM"]
PRINCIPAL_BACK = ["SCHEDULED_AMORTIZATION", "PREPAYMENT", "REPAYMENT_AT_MATURITY", "REVOLVER_REPAYMENT", "RECOVERY"]
NON_CASH = ["PIK_CAPITALIZATION", "WRITE_OFF"]


@dp.materialized_view(
    name=cfg.s("fact_loan_transaction"),
    comment="Loan cash flows classified as funding / income / principal / non-cash, with fund-perspective contribution & distribution. Grain: transaction_id.",
    table_properties=SILVER_PROPS,
    cluster_by=["fund_id", "loan_id"],
)
@dp.expect_all_or_drop({"amount_valid": "amount IS NOT NULL AND amount >= 0", "date_valid": "flow_date IS NOT NULL", "known_type": "cash_flow_class IS NOT NULL"})
def fact_loan_transaction():
    t = spark.read.table(cfg.c("loan_transaction")).dropDuplicates(["transaction_id"]).select(
        "transaction_id", "loan_id", "fund_id", parse_date("transaction_date").alias("flow_date"), "transaction_type", dbl("amount").alias("amount"), "currency",
        *lineage(),
    )
    tt = F.col("transaction_type")
    cls = (
        F.when(tt.isin(CASH_IN), "FUNDING")
        .when(tt.isin(INCOME), "INCOME")
        .when(tt.isin(PRINCIPAL_BACK), "PRINCIPAL")
        .when(tt.isin(NON_CASH), "NON_CASH")
    )
    fx = _fx()
    return (
        t.withColumn("cash_flow_class", cls)
        .join(fx, (t.currency == fx.currency) & (F.last_day(t.flow_date) == fx.month_end), "left")
        .select(t["*"], "cash_flow_class", fx.average_rate.alias("fx_rate_to_usd"))
        .withColumn("contribution", F.when(F.col("cash_flow_class") == "FUNDING", F.col("amount")).otherwise(0.0))
        .withColumn("distribution", F.when(F.col("cash_flow_class").isin("INCOME", "PRINCIPAL"), F.col("amount")).otherwise(0.0))
        .withColumn("contribution_usd", F.col("contribution") * F.col("fx_rate_to_usd"))
        .withColumn("distribution_usd", F.col("distribution") * F.col("fx_rate_to_usd"))
        .withColumn("quarter_end", F.last_day(F.make_date(F.year("flow_date"), F.quarter("flow_date") * 3, F.lit(1))))
    )


@dp.materialized_view(name=cfg.s("fact_borrower_financials"), comment="Borrower quarterly financials (compliance certificates). Grain: borrower_id x period_end_date.", table_properties=SILVER_PROPS)
@dp.expect("ebitda_positive", "ebitda_ltm > 0")
def fact_borrower_financials():
    return (
        spark.read.table(cfg.c("borrower_financials"))
        .select(
            "borrower_id",
            parse_date("period_end_date").alias("period_end_date"),
            parse_date("reported_date").alias("reported_date"),
            dbl("revenue_ltm").alias("revenue_ltm"),
            dbl("ebitda_ltm").alias("ebitda_ltm"),
            dbl("total_debt").alias("total_debt"),
            dbl("senior_debt").alias("senior_debt"),
            dbl("cash_balance").alias("cash_balance"),
            dbl("interest_expense_ltm").alias("interest_expense_ltm"),
            dbl("capex_ltm").alias("capex_ltm"),
            dbl("enterprise_value_estimate").alias("enterprise_value_estimate"),
            "currency",
            *lineage(),
        )
        .dropDuplicates(["borrower_id", "period_end_date"])
        .withColumn("net_debt", F.col("total_debt") - F.col("cash_balance"))
        .withColumn("net_leverage", F.col("net_debt") / F.nullif(F.col("ebitda_ltm"), F.lit(0)))
        .withColumn("senior_leverage", F.col("senior_debt") / F.nullif(F.col("ebitda_ltm"), F.lit(0)))
        .withColumn("interest_coverage", F.col("ebitda_ltm") / F.nullif(F.col("interest_expense_ltm"), F.lit(0)))
        .withColumn("fixed_charge_coverage", (F.col("ebitda_ltm") - F.col("capex_ltm")) / F.nullif(F.col("interest_expense_ltm"), F.lit(0)))
        .withColumn("loan_to_value", F.col("total_debt") / F.nullif(F.col("enterprise_value_estimate"), F.lit(0)))
    )


@dp.materialized_view(name=cfg.s("fact_covenant_test"), comment="Quarterly covenant tests with headroom. Grain: test_id.", table_properties=SILVER_PROPS)
def fact_covenant_test():
    c = spark.read.table(cfg.c("covenant_test")).dropDuplicates(["test_id"]).select(
        "test_id",
        "loan_id",
        parse_date("test_date").alias("test_date"),
        "covenant_type",
        dbl("threshold").alias("threshold"),
        dbl("actual_value").alias("actual_value"),
        "direction",
        "test_result",
        bool_("waiver_granted").alias("waiver_granted"),
        parse_date("reported_date").alias("reported_date"),
        *lineage(),
    )
    return c.withColumn(
        "headroom_pct",
        F.when(F.col("direction") == "MAX", (F.col("threshold") - F.col("actual_value")) / _nz(F.col("threshold"))).otherwise(
            (F.col("actual_value") - F.col("threshold")) / _nz(F.col("threshold"))
        ),
    ).withColumn("is_breach", F.col("test_result") == "BREACH")

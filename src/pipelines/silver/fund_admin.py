"""SILVER — fund administration domain (funds, LPs, commitments, cash flows, NAV, capital accounts).

Patterns demonstrated
* SCD Type 2 dimensions with AUTO CDC (dim_fund, dim_investor) — full history of
  fund terms / status and LP attributes.
* "Latest version wins" with AUTO CDC SCD Type 1 sequenced by (reported_at,
  status rank) — NAV estimates are superseded by finals, finals by restatements.
* Expectations + quarantine twins: rows failing data-quality rules are dropped
  from the clean table AND captured with the failing reason in *_quarantine.
* Conformed sign convention (LP perspective) and dual currency (local + USD).
* Reconciliation of investor-level notices to fund-level transactions.
"""

from pyspark import pipelines as dp
from pyspark.sql import Window
from pyspark.sql import functions as F

from pm_analytics.lakeflow_config import LINEAGE_COLUMNS, bool_, dbl, int_, lineage, load_config, parse_date, parse_ts

try:
    spark  # noqa: B018
except NameError:  # pragma: no cover
    from pyspark.sql import SparkSession

    spark = SparkSession.getActiveSession()

cfg = load_config(spark)
SILVER_PROPS = {"quality": "silver", "delta.enableChangeDataFeed": "true"}


# ----------------------------------------------------------------------------------------
# Dimensions (SCD2 via AUTO CDC)
# ----------------------------------------------------------------------------------------
@dp.temporary_view(name="v_fund_changes")
def v_fund_changes():
    return spark.readStream.table(cfg.c("fund")).select(
        "fund_id",
        "fund_name",
        "general_partner",
        "strategy",
        "sub_strategy",
        int_("vintage_year").alias("vintage_year"),
        "fund_currency",
        dbl("target_size").alias("target_size"),
        dbl("fund_size").alias("fund_size"),
        parse_date("first_close_date").alias("first_close_date"),
        parse_date("final_close_date").alias("final_close_date"),
        parse_date("investment_period_end_date").alias("investment_period_end_date"),
        parse_date("term_end_date").alias("term_end_date"),
        dbl("management_fee_rate").alias("management_fee_rate"),
        dbl("post_ip_management_fee_rate").alias("post_ip_management_fee_rate"),
        "fee_basis_investment_period",
        dbl("carried_interest_rate").alias("carried_interest_rate"),
        dbl("preferred_return_rate").alias("preferred_return_rate"),
        dbl("catch_up_rate").alias("catch_up_rate"),
        "waterfall_type",
        bool_("recycling_allowed").alias("recycling_allowed"),
        "primary_region",
        "primary_benchmark",
        "domicile",
        "legal_structure",
        "fund_status",
        parse_ts("updated_at").alias("updated_at"),
        *lineage(),
    )


dp.create_streaming_table(
    name=cfg.s("dim_fund"),
    comment="Fund master with full history (SCD Type 2): terms, status, benchmark. Current row: __END_AT IS NULL.",
    table_properties=SILVER_PROPS,
    expect_all_or_drop={"valid_fund_id": "fund_id IS NOT NULL", "valid_size": "fund_size > 0"},
)
dp.create_auto_cdc_flow(
    target=cfg.s("dim_fund"),
    source="v_fund_changes",
    keys=["fund_id"],
    sequence_by=F.col("updated_at"),
    stored_as_scd_type=2,
    track_history_except_column_list=list(LINEAGE_COLUMNS),  # lineage of the latest delivery, not a new version
)


@dp.temporary_view(name="v_investor_changes")
def v_investor_changes():
    return spark.readStream.table(cfg.c("investor")).select(
        "investor_id",
        "investor_name",
        "investor_type",
        "domicile_country",
        "region",
        "tax_id",
        "contact_email",
        "relationship_manager",
        "aum_band",
        "kyc_status",
        parse_ts("updated_at").alias("updated_at"),
        *lineage(),
    )


dp.create_streaming_table(
    name=cfg.s("dim_investor"),
    comment="Limited partners (SCD Type 2). Contains PII (tax_id, contact_email) - masked in consumption views.",
    table_properties={**SILVER_PROPS, "contains_pii": "true"},
    expect_all_or_drop={"valid_investor_id": "investor_id IS NOT NULL"},
)
dp.create_auto_cdc_flow(
    target=cfg.s("dim_investor"),
    source="v_investor_changes",
    keys=["investor_id"],
    sequence_by=F.col("updated_at"),
    stored_as_scd_type=2,
    track_history_except_column_list=list(LINEAGE_COLUMNS),
)


def _current_funds():
    return spark.read.table(cfg.s("dim_fund")).where("__END_AT IS NULL")


def _fx():
    return spark.read.table(cfg.s("market_fx_rate_monthly"))


# ----------------------------------------------------------------------------------------
# Commitments
# ----------------------------------------------------------------------------------------
@dp.materialized_view(name=cfg.s("fact_commitment"), comment="LP commitments per fund in local currency and USD (spot at commitment month). Grain: commitment_id.", table_properties=SILVER_PROPS)
@dp.expect_or_drop("positive_commitment", "commitment_amount > 0")
def fact_commitment():
    c = spark.read.table(cfg.c("commitment")).select(
        "commitment_id",
        "investor_id",
        "fund_id",
        parse_date("commitment_date").alias("commitment_date"),
        dbl("commitment_amount").alias("commitment_amount"),
        "currency",
        int_("close_number").alias("close_number"),
        dbl("fee_discount_pct").alias("fee_discount_pct"),
        bool_("is_gp_commitment").alias("is_gp_commitment"),
        *lineage(),
    ).dropDuplicates(["commitment_id"])
    fx = _fx()
    return (
        c.join(fx, (c.currency == fx.currency) & (F.last_day(c.commitment_date) == fx.month_end), "left")
        .select(c["*"], (c.commitment_amount * fx.spot_rate).alias("commitment_amount_usd"))
    )


# ----------------------------------------------------------------------------------------
# Fund cash flows (+ quarantine)
# ----------------------------------------------------------------------------------------
CF_RULES = {
    "amount_present": "amount IS NOT NULL",
    "amount_positive": "amount > 0",
    "date_parseable": "flow_date IS NOT NULL",
    "known_fund": "fund_known",
    "valid_direction": "direction IN ('CALL','DISTRIBUTION')",
}


def _fund_cf_base():
    raw = spark.read.table(cfg.c("fund_transaction")).dropDuplicates(
        ["transaction_id", "fund_id", "transaction_date", "amount", "transaction_subtype"]
    )
    funds = spark.read.table(cfg.c("fund")).select("fund_id").distinct().withColumn("fund_known", F.lit(True))
    return (
        raw.join(funds, "fund_id", "left")
        .select(
            "transaction_id",
            "fund_id",
            parse_date("transaction_date").alias("flow_date"),
            parse_date("notice_date").alias("notice_date"),
            F.col("_source_record").alias("source_record"),
            "direction",
            "transaction_type",
            "transaction_subtype",
            dbl("amount").alias("amount"),
            "currency",
            bool_("recallable").alias("recallable"),
            "description",
            F.coalesce("fund_known", F.lit(False)).alias("fund_known"),
            "_source_feed",
            "_source_file",
            "_mapping_version",
            "_ingested_at",
        )
    )


@dp.materialized_view(
    name=cfg.s("fact_fund_cash_flow"),
    comment="Fund-level capital calls & distributions, de-duplicated, typed; LP-perspective signs and USD. Grain: transaction_id.",
    table_properties=SILVER_PROPS,
    cluster_by=["fund_id", "flow_date"],
)
@dp.expect_all_or_drop(CF_RULES)
def fact_fund_cash_flow():
    b = _fund_cf_base()
    w = Window.partitionBy("transaction_id").orderBy(F.col("_ingested_at").desc())
    b = b.withColumn("_rn", F.row_number().over(w)).where("_rn = 1").drop("_rn")
    fx = _fx()
    out = (
        b.join(fx, (b.currency == fx.currency) & (F.last_day(b.flow_date) == fx.month_end), "left")
        .select(b["*"], fx.average_rate.alias("fx_rate_to_usd"))
        .withColumn("contribution", F.when(F.col("direction") == "CALL", F.col("amount")).otherwise(F.lit(0.0)))
        .withColumn("distribution", F.when(F.col("direction") == "DISTRIBUTION", F.col("amount")).otherwise(F.lit(0.0)))
        .withColumn("net_cash_flow", F.col("distribution") - F.col("contribution"))
        .withColumn("contribution_usd", F.col("contribution") * F.col("fx_rate_to_usd"))
        .withColumn("distribution_usd", F.col("distribution") * F.col("fx_rate_to_usd"))
        .withColumn("net_cash_flow_usd", F.col("net_cash_flow") * F.col("fx_rate_to_usd"))
        .withColumn("quarter_end", F.last_day(F.make_date(F.year("flow_date"), F.quarter("flow_date") * 3, F.lit(1))))
        .withColumn("is_fee_or_expense", F.col("transaction_type").isin("MANAGEMENT_FEE", "FUND_EXPENSES"))
    )
    return out


@dp.materialized_view(
    name=cfg.s("fact_fund_cash_flow_quarantine"),
    comment="Fund cash-flow rows rejected by silver data-quality rules, with the failing rule names (for data stewards).",
    table_properties={**SILVER_PROPS, "quality": "quarantine"},
)
def fact_fund_cash_flow_quarantine():
    b = _fund_cf_base()
    failures = [F.when(~F.expr(f"coalesce({rule}, false)"), F.lit(name)) for name, rule in CF_RULES.items()]
    return (
        b.withColumn("failed_rules", F.array_compact(F.array(*failures)))
        .where(F.size("failed_rules") > 0)
        .withColumn("quarantined_at", F.current_timestamp())
    )


# ----------------------------------------------------------------------------------------
# Investor (LP) cash flows + reconciliation
# ----------------------------------------------------------------------------------------
@dp.materialized_view(
    name=cfg.s("fact_investor_cash_flow"),
    comment="LP-level call and distribution notices, de-duplicated; LP-perspective signs and USD. Grain: investor_transaction_id.",
    table_properties=SILVER_PROPS,
    cluster_by=["investor_id", "fund_id"],
)
@dp.expect_all_or_drop(
    {
        "amount_valid": "amount IS NOT NULL AND amount >= 0",
        "date_valid": "flow_date IS NOT NULL",
        # an LP allocation must allocate a fund transaction that passed silver DQ (not quarantined / unknown fund);
        # LP-to-LP secondary transfers have no fund transaction by design and are kept
        "allocates_valid_fund_transaction": "fund_transaction_known OR transaction_subtype IN ('TRANSFER_IN', 'TRANSFER_OUT')",
    }
)
def fact_investor_cash_flow():
    b = (
        spark.read.table(cfg.c("investor_transaction"))
        .dropDuplicates(["investor_transaction_id"])
        .select(
            "investor_transaction_id",
            "fund_transaction_id",
            "investor_id",
            "fund_id",
            parse_date("transaction_date").alias("flow_date"),
            "direction",
            "transaction_type",
            "transaction_subtype",
            dbl("amount").alias("amount"),
            "currency",
            *lineage(),
        )
    )
    fx = _fx()
    fund_tx = spark.read.table(cfg.s("fact_fund_cash_flow")).select(
        F.col("transaction_id").alias("_fund_tx_id"), F.col("recallable").alias("_fund_tx_recallable")
    )
    b = (
        b.join(fund_tx, b.fund_transaction_id == fund_tx._fund_tx_id, "left")
        .withColumn("fund_transaction_known", F.col("_fund_tx_id").isNotNull())
        # recallable (ILPA unfunded add-back): recallable fund distributions and equalisation returns to existing LPs
        .withColumn(
            "recallable",
            (F.col("direction") == "DISTRIBUTION")
            & (F.coalesce(F.col("_fund_tx_recallable"), F.lit(False)) | (F.col("transaction_subtype") == "EQUALIZATION_RETURN")),
        )
        .drop("_fund_tx_id", "_fund_tx_recallable")
    )
    return (
        b.join(fx, (b.currency == fx.currency) & (F.last_day(b.flow_date) == fx.month_end), "left")
        .select(b["*"], fx.average_rate.alias("fx_rate_to_usd"))
        .withColumn("contribution", F.when(F.col("direction") == "CALL", F.col("amount")).otherwise(0.0))
        .withColumn("distribution", F.when(F.col("direction") == "DISTRIBUTION", F.col("amount")).otherwise(0.0))
        .withColumn("contribution_usd", F.col("contribution") * F.col("fx_rate_to_usd"))
        .withColumn("distribution_usd", F.col("distribution") * F.col("fx_rate_to_usd"))
        .withColumn("recallable_distribution", F.when(F.col("recallable"), F.col("distribution")).otherwise(0.0))
    )


@dp.materialized_view(
    name=cfg.s("dq_investor_allocation_reconciliation"),
    comment="Control: sum of LP notices vs the fund-level transaction they allocate. Breaks > 1.00 flagged.",
    table_properties={**SILVER_PROPS, "quality": "control"},
)
def dq_investor_allocation_reconciliation():
    lp = spark.read.table(cfg.s("fact_investor_cash_flow")).groupBy("fund_transaction_id").agg(
        F.sum("amount").alias("lp_allocated_amount"), F.countDistinct("investor_id").alias("lp_count")
    )
    fund = spark.read.table(cfg.s("fact_fund_cash_flow")).select("transaction_id", "fund_id", "flow_date", "amount")
    return (
        fund.join(lp, fund.transaction_id == lp.fund_transaction_id, "full_outer")
        .select(
            F.coalesce(fund.transaction_id, lp.fund_transaction_id).alias("transaction_id"),
            "fund_id",
            "flow_date",
            F.col("amount").alias("fund_amount"),
            "lp_allocated_amount",
            "lp_count",
            (F.coalesce(F.col("amount"), F.lit(0.0)) - F.coalesce(F.col("lp_allocated_amount"), F.lit(0.0))).alias("difference"),
        )
        .withColumn("is_break", F.abs("difference") > 1.0)
    )


# ----------------------------------------------------------------------------------------
# NAV: full report history + latest-wins current view via AUTO CDC (SCD1)
# ----------------------------------------------------------------------------------------
STATUS_RANK = F.when(F.col("report_status") == "ESTIMATE", 1).when(F.col("report_status") == "FINAL", 2).when(F.col("report_status") == "RESTATED", 3).otherwise(0)


def _nav_typed(df):
    return df.select(
        "fund_id",
        parse_date("period_end_date").alias("period_end_date"),
        "currency",
        dbl("net_asset_value").alias("net_asset_value"),
        dbl("gross_asset_value").alias("gross_asset_value"),
        dbl("accrued_carried_interest").alias("accrued_carried_interest"),
        dbl("cumulative_carried_interest_paid").alias("cumulative_carried_interest_paid"),
        dbl("cash_and_equivalents").alias("cash_and_equivalents"),
        "report_status",
        parse_ts("reported_at").alias("reported_at"),
        *lineage(),
    ).withColumn("status_rank", STATUS_RANK)


@dp.materialized_view(name=cfg.s("fund_nav_report_history"), comment="Every NAV report version received (estimates, finals, restatements). Grain: fund x period x version.", table_properties=SILVER_PROPS)
def fund_nav_report_history():
    return _nav_typed(spark.read.table(cfg.c("fund_nav_report"))).dropDuplicates(["fund_id", "period_end_date", "report_status", "reported_at"])


@dp.temporary_view(name="v_nav_stream")
@dp.expect_or_drop("nav_not_negative", "net_asset_value >= 0")
def v_nav_stream():
    return _nav_typed(spark.readStream.table(cfg.c("fund_nav_report"))).where("period_end_date IS NOT NULL")


dp.create_streaming_table(
    name=cfg.s("fact_fund_nav"),
    comment="Authoritative quarterly NAV per fund: latest report wins (RESTATED > FINAL > ESTIMATE, then latest reported_at). Grain: fund_id x period_end_date.",
    table_properties=SILVER_PROPS,
)
dp.create_auto_cdc_flow(
    target=cfg.s("fact_fund_nav"),
    source="v_nav_stream",
    keys=["fund_id", "period_end_date"],
    sequence_by=F.struct("status_rank", "reported_at"),
    stored_as_scd_type=1,
)


# ----------------------------------------------------------------------------------------
# Capital account statements (nested JSON -> flat)
# ----------------------------------------------------------------------------------------
@dp.materialized_view(
    name=cfg.s("fact_capital_account"),
    comment="LP capital account statements flattened from nested JSON. Grain: investor x fund x quarter.",
    table_properties=SILVER_PROPS,
    cluster_by=["investor_id", "fund_id"],
)
@dp.expect("balance_rolls_forward", "abs(beginning_balance + contributions_total - distributions + net_investment_income_and_gains - ending_balance) < 1.0")
def fact_capital_account():
    raw = spark.read.table(cfg.c("capital_account_statement")).dropDuplicates(["statement_id"])

    # canonical capital_account_statement is already flat (client adapters flatten nested statements)
    def bal(k):
        return dbl(k).alias(k)

    cmt = bal

    df = raw.select(
        "statement_id",
        "investor_id",
        "fund_id",
        parse_date("period_start_date").alias("period_start_date"),
        parse_date("period_end_date").alias("period_end_date"),
        "currency",
        bal("beginning_balance"),
        bal("contributions_investments"),
        bal("contributions_management_fees"),
        bal("contributions_expenses"),
        bal("distributions"),
        bal("net_investment_income_and_gains"),
        bal("ending_balance"),
        cmt("commitment_amount"),
        cmt("cumulative_contributions"),
        cmt("unfunded_commitment"),
        parse_date("issued_date").alias("issued_date"),
        *lineage(),
    ).withColumn(
        "contributions_total", F.col("contributions_investments") + F.col("contributions_management_fees") + F.col("contributions_expenses")
    )
    fx = _fx()
    return df.join(fx, (df.currency == fx.currency) & (df.period_end_date == fx.month_end), "left").select(
        df["*"],
        fx.spot_rate.alias("fx_spot_to_usd"),
        (df.ending_balance * fx.spot_rate).alias("ending_balance_usd"),
        (df.unfunded_commitment * fx.spot_rate).alias("unfunded_commitment_usd"),
    )


@dp.materialized_view(name=cfg.s("fact_carried_interest_payment"), comment="Carried interest paid to the GP. Grain: fund x payment date.", table_properties=SILVER_PROPS)
def fact_carried_interest_payment():
    return spark.read.table(cfg.c("carried_interest_payment")).select(
        "fund_id", parse_date("payment_date").alias("payment_date"), dbl("carried_interest_paid").alias("carried_interest_paid"), "currency", *lineage()
    ).dropDuplicates(["fund_id", "payment_date"])

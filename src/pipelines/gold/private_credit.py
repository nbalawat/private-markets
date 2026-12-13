"""GOLD — private credit analytics.

Tables
* loan_metrics_quarterly        per loan x quarter: coupon build-up, all-in yield, YTM / YTW /
                                yield-to-3yr, duration, WAL, leverage, ICR, LTV, covenant headroom,
                                rating & migration, PD / LGD / EAD / expected loss
* loan_performance_quarterly    loan-level IRR / MOIC from loan cash flows and marks
* credit_default_events         one row per default: par at default, recovery, loss, time to resolve
* credit_portfolio_quarterly    fund-level portfolio KPIs (yield, spread, leverage, LTV, mix,
                                non-accruals, LTM default & loss rates, concentration, EL)
* credit_return_attribution_quarterly  income return vs capital (price) return per fund x quarter
* credit_vintage_loss_curve     cumulative default / loss rate by origination vintage and age
* credit_rating_migration       1-year transition matrix of internal ratings (incl. default/repaid)
* covenant_monitoring           latest covenant headroom per loan with trend & breach history
"""

from pyspark import pipelines as dp
from pyspark.sql import Window
from pyspark.sql import functions as F
from pyspark.sql import types as T

from pm_analytics.credit import RATING_PD, SENIORITY_LGD, credit_yield_frame
from pm_analytics.lakeflow_config import SILVER_AUDIT_COLUMNS, load_config
from pm_canonical import load_client
from pm_analytics.spark_udfs import attach_index_levels, explode_flows_to_asof, run_performance_engine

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
DEFAULT_UNDRAWN_CCF = 0.40  # Basel III standardised / F-IRB CCF for commitments (CRE20, CRE32.33); 0.10 if unconditionally cancellable


def _undrawn_ccf() -> float:
    """Credit conversion factor on undrawn commitments (revolvers, delayed-draw term loans): client parameter undrawn_ccf
    (clients/<client>/client.yaml; legacy name revolver_ccf), default 40%. A client whose undrawn lines are unconditionally
    cancellable by the lender sets 0.10."""
    try:
        p = load_client(cfg.client_path).parameters
    except Exception:  # noqa: BLE001 - no client config available (e.g. unit tests): product default
        p = {}
    return float(p.get("undrawn_ccf", p.get("revolver_ccf", DEFAULT_UNDRAWN_CCF)))


UNDRAWN_CCF = _undrawn_ccf()


def _quarter_index(c):
    """Calendar-quarter ordinal (year*4 + quarter-1): LTM windows range over four calendar quarters, not four rows."""
    return F.year(c) * 4 + F.quarter(c) - 1


def _fixed_rate_benchmark(df):
    """Same-tenor reference rate for fixed-rate loans: the loan-currency reference rates of the month (silver
    market_reference_rate_monthly, tenor '<n>M' / '<n>Y'; quotes at the same tenor averaged) interpolated linearly in tenor
    at the remaining maturity, flat beyond the shortest / longest tenor. NULL when the currency has no quotes that month."""
    rr = _silver(cfg.s("market_reference_rate_monthly"))
    n = F.regexp_extract(F.upper("tenor"), r"^(\d+(?:\.\d+)?)([MY])$", 1)
    u = F.regexp_extract(F.upper("tenor"), r"^(\d+(?:\.\d+)?)([MY])$", 2)
    curve = (
        rr.where(F.length(n) > 0)
        .select(F.col("currency").alias("_c_ccy"), F.col("month_end").alias("_c_month"), "rate",
                (n.cast("double") / F.when(u == "M", 12.0).otherwise(1.0)).alias("_tenor"))
        .groupBy("_c_ccy", "_c_month", "_tenor").agg(F.avg("rate").alias("_rate"))
    )
    fx = df.where(~F.col("is_floating")).select("loan_id", "as_of_date", "currency", "years_to_maturity")
    j = fx.join(curve, (fx.currency == curve._c_ccy) & (fx.as_of_date == curve._c_month))
    T_ = F.col("years_to_maturity")
    agg = j.groupBy("loan_id", "as_of_date").agg(
        F.max(F.when(F.col("_tenor") <= T_, F.struct("_tenor", "_rate"))).alias("_lo"),
        F.min(F.when(F.col("_tenor") >= T_, F.struct("_tenor", "_rate"))).alias("_hi"),
        F.first(T_).alias("_T"),
    )
    lo_t, lo_r, hi_t, hi_r = F.col("_lo._tenor"), F.col("_lo._rate"), F.col("_hi._tenor"), F.col("_hi._rate")
    bench = (
        F.when(F.col("_lo").isNull(), hi_r)
        .when(F.col("_hi").isNull() | (hi_t == lo_t), lo_r)
        .otherwise(lo_r + (hi_r - lo_r) * (F.col("_T") - lo_t) / (hi_t - lo_t))
    )
    return agg.select("loan_id", "as_of_date", bench.alias("_fixed_benchmark_rate"))


def _map_expr(d: dict, col: str, default):
    expr = F.create_map(*[x for k, v in d.items() for x in (F.lit(k), F.lit(float(v)))])
    return F.coalesce(expr[F.col(col)], F.lit(default))


def _funds():
    return _silver(cfg.s("dim_fund")).where("__END_AT IS NULL").select("fund_id", "fund_name", "sub_strategy", "vintage_year", "primary_benchmark")


YIELD_COLS = ["ytm", "ytw", "yield_to_3yr", "macaulay_duration", "modified_duration", "wal_years"]


def _yields(iterator):
    for pdf in iterator:
        yield credit_yield_frame(pdf)


@dp.materialized_view(
    name=cfg.g("loan_metrics_quarterly"),
    comment="Loan-level credit analytics per quarter (see module docstring). Yields from fair value price; PD from internal rating; LGD by seniority. Grain: loan_id x as_of_date.",
    table_properties=GOLD_PROPS,
    cluster_by=["fund_id", "as_of_date"],
)
def loan_metrics_quarterly():
    p = _silver(cfg.s("fact_loan_position"))
    # point-in-time loan terms: the facility terms in force at each position date (amendments, PIK toggles, repricings)
    lf = _silver(cfg.s("dim_loan_facility_history")).drop("fund_id", "currency")
    b = _silver(cfg.s("dim_borrower")).select("borrower_id", "borrower_name", "sector", "region", "sponsor_backed", "sponsor_name")
    rr = _silver(cfg.s("market_reference_rate_monthly")).select(F.col("rate_code").alias("reference_rate"), F.col("month_end").alias("as_of_date"), F.col("rate").alias("base_rate"))
    bf = _silver(cfg.s("fact_borrower_financials")).select(
        "borrower_id", F.col("period_end_date").alias("as_of_date"), "ebitda_ltm", "net_leverage", "senior_leverage", "interest_coverage", "fixed_charge_coverage", "loan_to_value", "enterprise_value_estimate"
    )
    cov = _silver(cfg.s("fact_covenant_test")).groupBy("loan_id", F.col("test_date").alias("as_of_date")).agg(
        F.min("headroom_pct").alias("min_covenant_headroom"),
        F.max(F.col("is_breach").cast("int")).alias("covenant_breach_flag"),
        F.max(F.col("waiver_granted").cast("int")).alias("covenant_waiver_flag"),
    )
    w = Window.partitionBy("loan_id").orderBy("as_of_date")
    p = p.join(lf, (p.loan_id == lf.loan_id) & (p.as_of_date >= lf.valid_from) & (p.as_of_date < lf.valid_to)).drop(lf.loan_id).drop("valid_from", "valid_to")
    df = (
        p.join(b, "borrower_id", "left")
        .join(rr, ["reference_rate", "as_of_date"], "left")
        .join(bf, ["borrower_id", "as_of_date"], "left")
        .join(cov, ["loan_id", "as_of_date"], "left")
        .withColumn("is_floating", F.col("rate_type") == "FLOATING")
        .withColumn("effective_base_rate", F.when(F.col("is_floating"), F.greatest(F.coalesce("base_rate", F.lit(0.0)), F.coalesce("floor_bps", F.lit(0.0)) / 1e4)))
        .withColumn("floor_in_the_money", F.col("is_floating") & (F.coalesce("floor_bps", F.lit(0.0)) / 1e4 > F.coalesce("base_rate", F.lit(0.0))))
        .withColumn("cash_coupon", F.when(F.col("is_floating"), F.col("effective_base_rate") + F.col("spread_bps") / 1e4).otherwise(F.col("fixed_coupon")))
        .withColumn("pik_coupon", F.coalesce("pik_rate", F.lit(0.0)))
        .withColumn("total_coupon", F.col("cash_coupon") + F.col("pik_coupon"))
        .withColumn("pik_share_of_coupon", F.col("pik_coupon") / _nz(F.col("total_coupon")))
        .withColumn("all_in_yield_at_par", F.col("total_coupon") + ((100 - F.col("oid_price")) / 100 + F.col("upfront_fee_pct")) / 3)
        # current yield = annual CASH coupon / price (PIK is non-cash income, so it is excluded)
        .withColumn("current_yield", F.col("cash_coupon") * 100 / F.nullif(F.col("fair_value_price"), F.lit(0.0)))
        .withColumn("years_to_maturity", F.months_between("maturity_date", "as_of_date") / 12)
        .withColumn("years_since_origination", F.months_between("as_of_date", "origination_date") / 12)
        .withColumn("price_pct", F.when(F.col("is_open") & (F.col("loan_status") != "NON_ACCRUAL") & (F.col("fair_value_price") > 0), F.col("fair_value_price")))
        .withColumn("amort_rate", F.coalesce("amortization_pct_annual", F.lit(0.0)))
        .withColumn("prev_rating", F.lag("internal_risk_rating").over(w))
        .withColumn("rating_4q_ago", F.lag("internal_risk_rating", 4).over(w))
        .withColumn("rating_change_qoq", F.col("internal_risk_rating") - F.col("prev_rating"))
        .withColumn("is_downgrade", F.col("rating_change_qoq") > 0)
        .withColumn("prev_status", F.lag("loan_status").over(w))
        .withColumn("defaulted_this_quarter", (F.col("loan_status") == "NON_ACCRUAL") & (F.coalesce("prev_status", F.lit("")) != "NON_ACCRUAL"))
        .withColumn("leverage_change_vs_entry", F.col("net_leverage") - F.col("entry_total_leverage"))
        .withColumn("lgd", _map_expr(SENIORITY_LGD, "seniority", 0.45))
        .withColumn("ead", F.when(F.col("is_open"), F.col("principal_outstanding") + UNDRAWN_CCF * F.coalesce("unfunded_commitment", F.lit(0.0))).otherwise(0.0))
    )
    # PD: 100% once on non-accrual, else through-the-cycle PD by internal rating (pm_analytics.credit.RATING_PD)
    df = df.withColumn("pd_1y", F.when(F.col("loan_status") == "NON_ACCRUAL", F.lit(1.0)).otherwise(
        F.coalesce(F.create_map(*[x for k, v in RATING_PD.items() for x in (F.lit(int(k)), F.lit(float(v)))])[F.col("internal_risk_rating")], F.lit(0.04))
    )).withColumn("expected_loss_1y", F.col("pd_1y") * F.col("lgd") * F.col("ead")).withColumn("expected_loss_pct", F.col("expected_loss_1y") / F.nullif(F.col("ead"), F.lit(0.0)))
    schema = T.StructType(df.schema.fields + [T.StructField(c, T.DoubleType()) for c in YIELD_COLS])
    df = df.mapInPandas(_yields, schema=schema)
    # spread to maturity: over the loan's floating base rate, or for fixed-rate loans over the same-tenor reference rate
    df = df.join(_fixed_rate_benchmark(df), ["loan_id", "as_of_date"], "left")
    spread_base = F.when(F.col("is_floating"), F.coalesce("base_rate", F.lit(0.0))).otherwise(F.col("_fixed_benchmark_rate"))
    return df.withColumn("spread_to_maturity_bps", (F.col("ytm") - spread_base) * 1e4).drop("_fixed_benchmark_rate").join(_funds(), "fund_id", "left")


@dp.materialized_view(
    name=cfg.g("loan_performance_quarterly"),
    comment="Loan-level IRR and MOIC from loan cash flows (funding, interest, fees, principal, recoveries) and fair value + accrued interest. Grain: loan_id x as_of_date.",
    table_properties=GOLD_PROPS,
)
def loan_performance_quarterly():
    tx = _silver(cfg.s("fact_loan_transaction")).select("loan_id", "fund_id", "flow_date", "contribution", "distribution")
    pos = _silver(cfg.s("fact_loan_position")).select(
        "loan_id", "fund_id", "as_of_date", (F.col("fair_value") + F.coalesce("accrued_interest", F.lit(0.0))).alias("nav_at_asof")
    )
    asof = pos.join(_funds().select("fund_id", F.col("primary_benchmark").alias("benchmark_code")), "fund_id")
    ex = attach_index_levels(explode_flows_to_asof(asof, tx.drop("fund_id"), ["loan_id"]), _silver(cfg.s("market_index_level_daily")))
    perf = run_performance_engine(ex, ["loan_id", "fund_id", "as_of_date", "benchmark_code"])
    return perf.select(
        "loan_id", "fund_id", "as_of_date", "benchmark_code", F.col("paid_in").alias("funded_amount"), F.col("distributed").alias("cash_received"),
        F.col("nav").alias("fair_value_incl_accrued"), F.col("tvpi").alias("moic"), F.col("irr").alias("loan_irr"),
        F.col("irr_has_multiple_roots").alias("loan_irr_has_multiple_roots"), F.col("ks_pme").alias("ks_pme"), "direct_alpha"
    )


@dp.materialized_view(
    name=cfg.g("credit_default_events"),
    comment="One row per loan default (first non-accrual quarter) with par at default, recovery cash, write-off, recovery rate and months to resolution. Grain: loan_id.",
    table_properties=GOLD_PROPS,
)
def credit_default_events():
    m = spark.read.table(cfg.g("loan_metrics_quarterly"))
    first = m.where("defaulted_this_quarter").groupBy("loan_id").agg(F.min("as_of_date").alias("as_of_date"))
    at_def = m.join(first, ["loan_id", "as_of_date"]).withColumnRenamed("as_of_date", "default_date").select(
        "loan_id", "default_date", "fund_id", "fund_name", "sub_strategy", "borrower_name", "sector", "seniority", "facility_type", "origination_date",
        F.col("principal_outstanding").alias("par_at_default"), F.col("net_leverage").alias("leverage_at_default"), F.col("interest_coverage").alias("icr_at_default"),
        F.col("prev_rating").alias("rating_before_default"), F.col("lgd").alias("modelled_lgd"),
    )
    tx = _silver(cfg.s("fact_loan_transaction"))
    res = tx.where(F.col("transaction_type").isin("RECOVERY", "WRITE_OFF")).groupBy("loan_id").agg(
        F.sum(F.when(F.col("transaction_type") == "RECOVERY", F.col("amount")).otherwise(0.0)).alias("recovery_amount"),
        F.sum(F.when(F.col("transaction_type") == "WRITE_OFF", F.col("amount")).otherwise(0.0)).alias("write_off_amount"),
        F.max("flow_date").alias("resolution_date"),
    )
    return (
        at_def.join(res, "loan_id", "left")
        .withColumn("is_resolved", F.col("resolution_date").isNotNull())
        .withColumn("recovery_rate", F.when(F.col("is_resolved"), F.col("recovery_amount") / _nz(F.col("par_at_default"))))
        .withColumn("realized_lgd", 1 - F.col("recovery_rate"))
        .withColumn("months_to_resolution", F.months_between("resolution_date", "default_date"))
        .withColumn("months_from_origination_to_default", F.months_between("default_date", "origination_date"))
    )


@dp.materialized_view(
    name=cfg.g("credit_portfolio_quarterly"),
    comment="Fund-level credit portfolio KPIs per quarter: size, weighted yields/spreads/coupons, leverage, ICR, LTV, seniority & rate mix, PIK, non-accrual & watchlist, LTM default/loss rates, concentration, expected loss. Grain: fund_id x as_of_date.",
    table_properties=GOLD_PROPS,
)
def credit_portfolio_quarterly():
    m = spark.read.table(cfg.g("loan_metrics_quarterly"))
    o = m.where("is_open")
    par = F.col("principal_outstanding")
    fv = F.col("fair_value")

    def wavg(col, weight=par):
        return F.sum(F.when(F.col(col).isNotNull(), F.col(col) * weight)) / _nz(F.sum(F.when(F.col(col).isNotNull(), weight)))

    ow = Window.partitionBy("fund_id", "as_of_date")
    # concentration is measured per OBLIGOR (borrower), not per loan: a borrower with several facilities counts once
    bw = Window.partitionBy("fund_id", "as_of_date", "borrower_id")
    o = o.withColumn("_par_tot", F.sum(par).over(ow)).withColumn("_obl_par", F.sum(par).over(bw))
    o = o.withColumn("_obl_rank", F.dense_rank().over(ow.orderBy(F.col("_obl_par").desc(), F.col("borrower_id"))))
    port = o.groupBy("fund_id", "fund_name", "sub_strategy", "vintage_year", "as_of_date").agg(
        F.count("*").alias("open_loan_count"),
        F.countDistinct("borrower_id").alias("borrower_count"),
        F.sum(par).alias("par_outstanding"),
        F.sum("amortized_cost").alias("amortized_cost"),
        F.sum(fv).alias("fair_value"),
        F.sum("unfunded_commitment").alias("unfunded_commitments"),
        F.sum("fair_value_usd").alias("fair_value_usd"),
        (F.sum(fv) / _nz(F.sum(par)) * 100).alias("wa_price"),
        wavg("spread_bps").alias("wa_spread_bps"),
        wavg("cash_coupon").alias("wa_cash_coupon"),
        wavg("total_coupon").alias("wa_total_coupon"),
        wavg("all_in_yield_at_par").alias("wa_all_in_yield_at_par"),
        wavg("ytm", fv).alias("wa_ytm"),
        wavg("ytw", fv).alias("wa_ytw"),
        wavg("yield_to_3yr", fv).alias("wa_yield_to_3yr"),
        wavg("modified_duration", fv).alias("wa_spread_duration"),
        wavg("wal_years").alias("wa_wal_years"),
        wavg("years_to_maturity").alias("wa_remaining_life_years"),
        wavg("net_leverage").alias("wa_net_leverage"),
        wavg("senior_leverage").alias("wa_senior_leverage"),
        wavg("interest_coverage").alias("wa_interest_coverage"),
        wavg("fixed_charge_coverage").alias("wa_fixed_charge_coverage"),
        wavg("loan_to_value").alias("wa_ltv"),
        wavg("internal_risk_rating").alias("wa_risk_rating"),
        (F.sum(F.when(F.col("seniority").isin("FIRST_LIEN", "UNITRANCHE", "REVOLVER"), par).otherwise(0)) / _nz(F.sum(par))).alias("pct_first_lien"),
        (F.sum(F.when(F.col("is_floating"), par).otherwise(0)) / _nz(F.sum(par))).alias("pct_floating_rate"),
        (F.sum(F.when(F.col("covenant_lite"), par).otherwise(0)) / _nz(F.sum(par))).alias("pct_covenant_lite"),
        (F.sum(F.when(F.col("sponsor_backed"), par).otherwise(0)) / _nz(F.sum(par))).alias("pct_sponsor_backed"),
        (F.sum(F.when(F.col("pik_coupon") > 0, par).otherwise(0)) / _nz(F.sum(par))).alias("pct_par_with_pik"),
        (F.sum(par * F.col("pik_coupon")) / _nz(F.sum(par * F.col("total_coupon")))).alias("pik_income_share"),
        (F.sum(F.when(F.col("floor_in_the_money"), par).otherwise(0)) / _nz(F.sum(F.when(F.col("is_floating"), par)))).alias("pct_floors_in_the_money"),
        (F.sum(F.when(F.col("loan_status") == "NON_ACCRUAL", F.col("amortized_cost")).otherwise(0)) / _nz(F.sum("amortized_cost"))).alias("non_accrual_rate_cost"),
        (F.sum(F.when(F.col("loan_status") == "NON_ACCRUAL", fv).otherwise(0)) / _nz(F.sum(fv))).alias("non_accrual_rate_fv"),
        (F.sum(F.when(F.col("loan_status") == "WATCHLIST", par).otherwise(0)) / _nz(F.sum(par))).alias("watchlist_rate"),
        (F.sum(F.when(F.col("internal_risk_rating") >= 4, par).otherwise(0)) / _nz(F.sum(par))).alias("pct_rated_4_or_5"),
        (F.sum(F.when(F.col("covenant_breach_flag") == 1, par).otherwise(0)) / _nz(F.sum(par))).alias("pct_in_covenant_breach"),
        (F.sum(F.when(F.col("is_downgrade"), par).otherwise(0)) / _nz(F.sum(par))).alias("pct_downgraded_qoq"),
        F.sum(F.when(F.col("defaulted_this_quarter"), par).otherwise(0.0)).alias("defaulted_par_in_quarter"),
        F.sum("expected_loss_1y").alias("expected_loss_1y"),
        (F.sum("expected_loss_1y") / _nz(F.sum("ead"))).alias("expected_loss_rate"),
        (F.sum(F.when(F.col("_obl_rank") <= 10, par).otherwise(0)) / _nz(F.max("_par_tot"))).alias("top10_obligor_concentration"),
        # sum over obligors of share^2, written loan-wise: sum(loan_share * obligor_share)
        F.sum((par / _nz(F.col("_par_tot"))) * (F.col("_obl_par") / _nz(F.col("_par_tot")))).alias("obligor_hhi"),
    )
    # realised losses & recoveries in quarter from transactions
    tx = _silver(cfg.s("fact_loan_transaction")).groupBy("fund_id", F.col("quarter_end").alias("as_of_date")).agg(
        F.sum(F.when(F.col("transaction_type") == "WRITE_OFF", F.col("amount")).otherwise(0.0)).alias("realized_losses_in_quarter"),
        F.sum(F.when(F.col("transaction_type") == "RECOVERY", F.col("amount")).otherwise(0.0)).alias("recoveries_in_quarter"),
        F.sum(F.when(F.col("cash_flow_class") == "INCOME", F.col("amount")).otherwise(0.0)).alias("income_received_in_quarter"),
        F.sum(F.when(F.col("cash_flow_class") == "FUNDING", F.col("amount")).otherwise(0.0)).alias("new_fundings_in_quarter"),
        F.sum(F.when(F.col("transaction_type") == "PREPAYMENT", F.col("amount")).otherwise(0.0)).alias("prepayments_in_quarter"),
    )
    w4 = Window.partitionBy("fund_id").orderBy(_quarter_index(F.col("as_of_date"))).rangeBetween(-3, 0)  # four calendar quarters
    sector_hhi = (
        o.groupBy("fund_id", "as_of_date", "sector").agg(F.sum(par).alias("sp"))
        .withColumn("w", F.col("sp") / _nz(F.sum("sp").over(Window.partitionBy("fund_id", "as_of_date"))))
        .groupBy("fund_id", "as_of_date").agg(F.sum(F.col("w") * F.col("w")).alias("sector_hhi"), F.max("w").alias("largest_sector_weight"))
    )
    return (
        port.join(tx, ["fund_id", "as_of_date"], "left")
        .join(sector_hhi, ["fund_id", "as_of_date"], "left")
        .fillna(0.0, ["realized_losses_in_quarter", "recoveries_in_quarter", "income_received_in_quarter", "new_fundings_in_quarter", "prepayments_in_quarter"])
        .withColumn("avg_par_ltm", F.avg("par_outstanding").over(w4))
        .withColumn("default_rate_ltm", F.sum("defaulted_par_in_quarter").over(w4) / _nz(F.col("avg_par_ltm")))
        .withColumn("net_loss_rate_ltm", F.sum("realized_losses_in_quarter").over(w4) / _nz(F.col("avg_par_ltm")))
        .withColumn("prepayment_rate_ltm", F.sum("prepayments_in_quarter").over(w4) / _nz(F.col("avg_par_ltm")))
        .withColumn("unrealized_gain_loss", F.col("fair_value") - F.col("amortized_cost"))
    )


@dp.materialized_view(
    name=cfg.g("credit_return_attribution_quarterly"),
    comment=(
        "Quarterly gross return decomposition per credit fund: income return (cash interest + fees + PIK interest capitalised, GAAP/ILPA: PIK is "
        "non-cash income) and capital return (change in fair value net of fundings, principal received and capitalised PIK), Modified-Dietz on "
        "beginning fair value. Grain: fund_id x as_of_date."
    ),
    table_properties=GOLD_PROPS,
)
def credit_return_attribution_quarterly():
    pos = _silver(cfg.s("fact_loan_position")).groupBy("fund_id", "as_of_date").agg(F.sum("fair_value").alias("fv"), F.sum("amortized_cost").alias("cost"))
    tx = _silver(cfg.s("fact_loan_transaction")).groupBy("fund_id", F.col("quarter_end").alias("as_of_date")).agg(
        F.sum(F.when(F.col("cash_flow_class") == "INCOME", F.col("amount")).otherwise(0.0)).alias("income"),
        F.sum(F.when(F.col("cash_flow_class") == "FUNDING", F.col("amount")).otherwise(0.0)).alias("fundings"),
        F.sum(F.when(F.col("cash_flow_class") == "PRINCIPAL", F.col("amount")).otherwise(0.0)).alias("principal_back"),
        F.sum(F.when(F.col("transaction_type") == "PIK_CAPITALIZATION", F.col("amount")).otherwise(0.0)).alias("pik_income"),
    )
    # GIPS day weights (as the fund NAV bridge): W = days from the flow to the quarter end / days in the quarter
    ltx = _silver(cfg.s("fact_loan_transaction"))
    qdays = F.datediff(F.col("quarter_end"), F.last_day(F.add_months(F.col("quarter_end"), -3)))
    wf = ltx.groupBy("fund_id", F.col("quarter_end").alias("as_of_date")).agg(
        F.sum(
            F.datediff(F.col("quarter_end"), F.col("flow_date")) / qdays
            * (F.when(F.col("cash_flow_class") == "FUNDING", F.col("amount")).when(F.col("cash_flow_class") == "PRINCIPAL", -F.col("amount")).otherwise(0.0))
        ).alias("_weighted_net_flows")
    )
    w = Window.partitionBy("fund_id").orderBy("as_of_date")
    df = (
        pos.join(tx, ["fund_id", "as_of_date"], "left").join(wf, ["fund_id", "as_of_date"], "left").fillna(0.0)
        .withColumn("begin_fv", F.lag("fv").over(w))
        .withColumn("avg_capital", F.col("begin_fv") + F.col("_weighted_net_flows"))
        .drop("_weighted_net_flows")
        # capitalised PIK raises fair value without cash: it is income, so it is taken out of the capital gain
        .withColumn("capital_gain_loss", F.col("fv") - F.col("begin_fv") - F.col("fundings") + F.col("principal_back") - F.col("pik_income"))
        .withColumn("income_return", (F.col("income") + F.col("pik_income")) / F.nullif(F.col("avg_capital"), F.lit(0.0)))
        .withColumn("capital_return", F.col("capital_gain_loss") / F.nullif(F.col("avg_capital"), F.lit(0.0)))
        .withColumn("total_gross_return", F.col("income_return") + F.col("capital_return"))
        .where("begin_fv IS NOT NULL AND begin_fv > 0")
    )
    w4 = Window.partitionBy("fund_id").orderBy(_quarter_index(F.col("as_of_date"))).rangeBetween(-3, 0)  # four calendar quarters
    return (
        df.withColumn("income_return_ltm", F.exp(F.sum(F.log1p("income_return")).over(w4)) - 1)
        .withColumn("capital_return_ltm", F.exp(F.sum(F.log1p("capital_return")).over(w4)) - 1)
        .withColumn("total_gross_return_ltm", F.exp(F.sum(F.log1p("total_gross_return")).over(w4)) - 1)
        .join(_funds().select("fund_id", "fund_name", "sub_strategy"), "fund_id", "left")
    )


@dp.materialized_view(
    name=cfg.g("credit_vintage_loss_curve"),
    comment="Cumulative default and net loss rates by origination vintage and quarters since origination (as % of originated commitment). Grain: sub_strategy x origination_vintage x quarters_since_origination.",
    table_properties=GOLD_PROPS,
)
def credit_vintage_loss_curve():
    lf = _silver(cfg.s("dim_loan_facility")).join(_funds().select("fund_id", "sub_strategy"), "fund_id")
    orig = lf.groupBy("sub_strategy", "origination_vintage").agg(F.sum("commitment_amount").alias("originated_commitment"), F.count("*").alias("loans_originated"))
    ev = spark.read.table(cfg.g("credit_default_events")).join(lf.select("loan_id", "origination_vintage"), "loan_id")
    ev = ev.withColumn("q_since", F.ceil(F.col("months_from_origination_to_default") / 3).cast("int"))
    grid = orig.select("sub_strategy", "origination_vintage", F.explode(F.sequence(F.lit(1), F.lit(40))).alias("quarters_since_origination"))
    inc = ev.groupBy("sub_strategy", "origination_vintage", F.col("q_since").alias("quarters_since_origination")).agg(
        F.sum("par_at_default").alias("defaulted_par"), F.sum(F.coalesce("write_off_amount", F.lit(0.0))).alias("net_loss"), F.count("*").alias("defaults")
    )
    w = Window.partitionBy("sub_strategy", "origination_vintage").orderBy("quarters_since_origination").rowsBetween(Window.unboundedPreceding, 0)
    data_asof = _silver(cfg.s("fact_loan_position")).agg(F.max("as_of_date").alias("data_as_of"))
    # Age buckets use the same convention as the default events (ceil: bucket q = ages in (3(q-1), 3q] months). The curve runs to
    # the oldest age any loan of the vintage can have reached (origination on 1 January), so no observed default is cut off;
    # the last buckets are only partially observed for loans originated later in the year.
    max_age = F.ceil(F.months_between(F.col("data_as_of"), F.make_date(F.col("origination_vintage"), F.lit(1), F.lit(1))) / 3)
    return (
        grid.join(inc, ["sub_strategy", "origination_vintage", "quarters_since_origination"], "left")
        .join(orig, ["sub_strategy", "origination_vintage"])
        .crossJoin(data_asof)
        .fillna(0.0, ["defaulted_par", "net_loss"])
        .fillna(0, ["defaults"])
        .withColumn("cumulative_defaults", F.sum("defaults").over(w))
        .withColumn("cumulative_default_rate", F.sum("defaulted_par").over(w) / _nz(F.col("originated_commitment")))
        .withColumn("cumulative_net_loss_rate", F.sum("net_loss").over(w) / _nz(F.col("originated_commitment")))
        .where(F.col("quarters_since_origination") <= max_age)
    )


@dp.materialized_view(
    name=cfg.g("credit_rating_migration"),
    comment="One-year internal rating transition matrix (counts, par and probabilities) incl. transitions to DEFAULT and REPAID. Grain: from_rating x to_state (and as_of_year).",
    table_properties=GOLD_PROPS,
)
def credit_rating_migration():
    p = _silver(cfg.s("fact_loan_position")).select("loan_id", "as_of_date", "internal_risk_rating", "loan_status", "principal_outstanding")
    w = Window.partitionBy("loan_id").orderBy("as_of_date")
    s = p.withColumn("state", F.when(F.col("loan_status").isin("NON_ACCRUAL", "RESOLVED_LOSS", "RESOLVED_RESTRUCTURED"), "DEFAULT").when(F.col("loan_status") == "REPAID", "REPAID").otherwise(F.col("internal_risk_rating").cast("string")))
    # terminal state carried forward: state 4 quarters later, else last known state
    s = s.withColumn("state_4q_later", F.coalesce(F.lead("state", 4).over(w), F.last("state").over(w.rowsBetween(0, Window.unboundedFollowing))))
    s = s.where(F.col("state").isin("1", "2", "3", "4", "5")).where(F.month("as_of_date") == 12)
    agg = s.groupBy(F.year("as_of_date").alias("from_year"), F.col("state").alias("from_rating"), F.col("state_4q_later").alias("to_state")).agg(
        F.count("*").alias("loan_count"), F.sum("principal_outstanding").alias("par")
    )
    tot = Window.partitionBy("from_year", "from_rating")
    all_years = agg.groupBy("from_rating", "to_state").agg(F.sum("loan_count").alias("loan_count"), F.sum("par").alias("par")).withColumn("from_year", F.lit(None).cast("int"))
    out = agg.unionByName(all_years)
    return out.withColumn("transition_probability", F.col("loan_count") / _nz(F.sum("loan_count").over(tot))).withColumn("is_pooled_all_years", F.col("from_year").isNull())


@dp.materialized_view(
    name=cfg.g("covenant_monitoring"),
    comment="Latest covenant position per loan & covenant: threshold, actual, headroom, change vs prior quarter, breaches and waivers in last 4 tests, early-warning flag (headroom < 10%). Grain: loan_id x covenant_type.",
    table_properties=GOLD_PROPS,
)
def covenant_monitoring():
    c = _silver(cfg.s("fact_covenant_test"))
    w = Window.partitionBy("loan_id", "covenant_type").orderBy("test_date")
    c = (
        c.withColumn("prev_headroom", F.lag("headroom_pct").over(w))
        .withColumn("breaches_last_4", F.sum(F.col("is_breach").cast("int")).over(w.rowsBetween(-3, 0)))
        .withColumn("waivers_last_4", F.sum(F.col("waiver_granted").cast("int")).over(w.rowsBetween(-3, 0)))
        .withColumn("_rn", F.row_number().over(Window.partitionBy("loan_id", "covenant_type").orderBy(F.col("test_date").desc())))
        .where("_rn = 1")
        .drop("_rn")
    )
    lf = _silver(cfg.s("dim_loan_facility")).select("loan_id", "fund_id", "borrower_id", "facility_type", "seniority")
    b = _silver(cfg.s("dim_borrower")).select("borrower_id", "borrower_name", "sector", "sponsor_name")
    return (
        c.join(lf, "loan_id")
        .join(b, "borrower_id", "left")
        .withColumn("headroom_change", F.col("headroom_pct") - F.col("prev_headroom"))
        .withColumn("early_warning", (F.col("headroom_pct") < 0.10) & ~F.col("is_breach"))
        .withColumn("deteriorating", F.col("headroom_change") < -0.05)
    )

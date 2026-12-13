# Databricks notebook source
# MAGIC %md
# MAGIC # 30 · Cash-flow forecasting (Takahashi-Alexander) with MLflow + UC model registry
# MAGIC * Calibrates one TA parameter set per sub-strategy on the firm's own fund histories
# MAGIC * Logs parameters / fit RMSE to MLflow, registers a **pyfunc** model in Unity Catalog
# MAGIC * Forecasts the next 12 quarters of calls, distributions and NAV for every active fund
# MAGIC   → `gold.fund_cash_flow_forecast`, and allocates to LPs → `gold.lp_cash_flow_forecast`
# MAGIC   (commitment pacing & liquidity planning).

# COMMAND ----------

# MAGIC %pip install -q "mlflow>=2.16"
# MAGIC %restart_python

# COMMAND ----------

import json
import os
import sys

import mlflow
import pandas as pd

dbutils.widgets.text("catalog", "private_markets_dev")
C = dbutils.widgets.get("catalog")
sys.path.insert(0, os.path.abspath(os.path.join(os.getcwd(), "..", "src")))
from pm_analytics.forecasting import TAParams, project  # noqa: E402
from pm_analytics.ml import calibrate_by_strategy, forecast_funds, ta_history_from_jcurve  # noqa: E402

mlflow.set_registry_uri("databricks-uc")
MODEL_NAME = f"{C}.ml.ta_cash_flow_model"

# COMMAND ----------

jc = spark.table(f"{C}.gold.fund_cash_flow_jcurve").toPandas()
nav = spark.sql(f"SELECT fund_id, period_end_date AS quarter_end, net_asset_value AS nav FROM {C}.silver.fact_fund_nav").toPandas()
funds = spark.sql(f"SELECT * FROM {C}.silver.dim_fund WHERE __END_AT IS NULL").toPandas()
for df, col in ((jc, "quarter_end"), (nav, "quarter_end")):
    df[col] = pd.to_datetime(df[col])
history = ta_history_from_jcurve(jc, nav, funds)
display(history.head())

# COMMAND ----------


class TACashFlowModel(mlflow.pyfunc.PythonModel):
    """Input: fund_id, sub_strategy, fund_size, age_quarters, paid_in, nav, as_of_date, horizon_quarters"""

    def load_context(self, context):
        with open(context.artifacts["params"]) as fh:
            raw = json.load(fh)
        self.params = {k: (TAParams(**v["params"]), v["rmse"]) for k, v in raw.items()}

    def predict(self, context, model_input: pd.DataFrame) -> pd.DataFrame:
        horizon = int(model_input.get("horizon_quarters", pd.Series([12])).iloc[0])
        return forecast_funds(self.params, model_input, horizon)


mlflow.set_experiment(f"/Users/{spark.sql('select current_user()').first()[0]}/pm_cash_flow_forecasting")
with mlflow.start_run(run_name="ta_calibration") as run:
    params = calibrate_by_strategy(history)
    serial = {k: {"params": p.as_dict(), "rmse": r} for k, (p, r) in params.items()}
    for k, (p, r) in params.items():
        mlflow.log_metric(f"rmse_{k}", r)
        mlflow.log_params({f"{k}.growth": p.growth, f"{k}.bow": p.bow, f"{k}.life": p.life_years, f"{k}.rc": str(p.rate_of_contribution)})
    path = "/tmp/ta_params.json"
    with open(path, "w") as fh:
        json.dump(serial, fh)
    example = pd.DataFrame([{"fund_id": "F999", "sub_strategy": "BUYOUT", "fund_size": 1e9, "age_quarters": 8, "paid_in": 4e8, "nav": 4.2e8, "as_of_date": "2026-09-30", "horizon_quarters": 4}])
    info = mlflow.pyfunc.log_model(
        artifact_path="model",
        python_model=TACashFlowModel(),
        artifacts={"params": path},
        code_paths=[os.path.abspath(os.path.join(os.getcwd(), "..", "src", "pm_analytics"))],
        input_example=example,
        registered_model_name=MODEL_NAME,
    )
display(pd.DataFrame([{"segment": k, "rmse": r, **p.as_dict()} for k, (p, r) in params.items()]))

# COMMAND ----------

from mlflow import MlflowClient  # noqa: E402

client = MlflowClient()
latest = max(client.search_model_versions(f"name='{MODEL_NAME}'"), key=lambda v: int(v.version))
client.set_registered_model_alias(MODEL_NAME, "champion", latest.version)

# COMMAND ----------

# MAGIC %md ### Forecast active funds and allocate to LPs

# COMMAND ----------

state = spark.sql(f"""
WITH latest AS (
  SELECT p.*, row_number() OVER (PARTITION BY fund_id ORDER BY as_of_date DESC) rn
  FROM {C}.gold.fund_performance_quarterly p WHERE currency_basis = 'LOCAL' AND benchmark_code = primary_benchmark)
SELECT fund_id, sub_strategy, fund_size, CAST(floor(months_between(as_of_date, first_close_date) / 3) + 1 AS INT) AS age_quarters,
       paid_in, nav, as_of_date
FROM latest WHERE rn = 1 AND nav > 0
""").toPandas()
model = mlflow.pyfunc.load_model(f"models:/{MODEL_NAME}@champion")
fc = model.predict(state.assign(horizon_quarters=12))
fc["model_version"] = latest.version
sdf = spark.createDataFrame(fc)
sdf.write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{C}.gold.fund_cash_flow_forecast")
spark.sql(f"COMMENT ON TABLE {C}.gold.fund_cash_flow_forecast IS 'Takahashi-Alexander 12-quarter forecast of contributions, distributions, NAV and unfunded per active fund (local ccy). Grain: fund_id x forecast_quarter_end.'")

spark.sql(f"""
CREATE OR REPLACE TABLE {C}.gold.lp_cash_flow_forecast
COMMENT 'Projected LP calls / distributions / NAV (USD at latest spot) = fund forecast x LP share of fund. Grain: investor_id x fund_id x forecast_quarter_end.'
AS
SELECT c.investor_id, f.fund_id, f.forecast_quarter_end, f.horizon_q,
       f.contribution  * c.commitment_amount / d.fund_size * fx.spot_rate AS projected_call_usd,
       f.distribution  * c.commitment_amount / d.fund_size * fx.spot_rate AS projected_distribution_usd,
       f.nav           * c.commitment_amount / d.fund_size * fx.spot_rate AS projected_nav_usd,
       f.unfunded      * c.commitment_amount / d.fund_size * fx.spot_rate AS projected_unfunded_usd
FROM {C}.gold.fund_cash_flow_forecast f
JOIN {C}.silver.fact_commitment c ON c.fund_id = f.fund_id
JOIN (SELECT * FROM {C}.silver.dim_fund WHERE __END_AT IS NULL) d ON d.fund_id = f.fund_id
JOIN (SELECT currency, spot_rate FROM {C}.silver.market_fx_rate_monthly
      QUALIFY row_number() OVER (PARTITION BY currency ORDER BY month_end DESC) = 1) fx ON fx.currency = d.fund_currency
""")
display(spark.sql(f"SELECT forecast_quarter_end, sum(contribution) calls, sum(distribution) dists FROM {C}.gold.fund_cash_flow_forecast GROUP BY 1 ORDER BY 1"))

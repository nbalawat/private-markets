# Databricks notebook source
# MAGIC %md
# MAGIC # 31 · Credit default model – P(non-accrual within 4 quarters)
# MAGIC * Features from `gold.loan_metrics_quarterly` (leverage, coverage, LTV, covenant headroom,
# MAGIC   rating momentum, pricing, seniority, sector …)
# MAGIC * Out-of-time validation (train < 2023, test ≥ 2023), MLflow tracking, UC registry with
# MAGIC   `champion` alias
# MAGIC * Scores every open loan → `gold.loan_pd_predictions` with model PD, rating-based PD and
# MAGIC   model expected loss (PD × LGD × EAD). The table doubles as an **inference table** for
# MAGIC   Lakehouse Monitoring (drift + realised-label performance).

# COMMAND ----------

# MAGIC %pip install -q "mlflow>=2.16" "scikit-learn>=1.4"
# MAGIC %restart_python

# COMMAND ----------

import os
import sys

import mlflow
import pandas as pd
from mlflow.models import infer_signature

dbutils.widgets.text("catalog", "private_markets_dev")
dbutils.widgets.text("test_from", "2023-01-01")
C = dbutils.widgets.get("catalog")
TEST_FROM = dbutils.widgets.get("test_from")
sys.path.insert(0, os.path.abspath(os.path.join(os.getcwd(), "..", "src")))
from pm_analytics.ml import PD_FEATURES_CAT, PD_FEATURES_NUM, PD_TARGET, build_pd_dataset, evaluate_pd_model, time_split, train_pd_model  # noqa: E402

mlflow.set_registry_uri("databricks-uc")
MODEL_NAME = f"{C}.ml.loan_default_pd_model"
FEATURES = PD_FEATURES_NUM + PD_FEATURES_CAT

# COMMAND ----------

lm = spark.table(f"{C}.gold.loan_metrics_quarterly").select("loan_id", "fund_id", "as_of_date", "loan_status", "is_open", "lgd", "ead", "pd_1y", *FEATURES).toPandas()
data = build_pd_dataset(lm)
labelled = data[data["is_labelled"]]
train, test = time_split(labelled, TEST_FROM)
print(f"train={len(train)} (defaults {train[PD_TARGET].sum()}), test={len(test)} (defaults {test[PD_TARGET].sum()})")

# COMMAND ----------

mlflow.set_experiment(f"/Users/{spark.sql('select current_user()').first()[0]}/pm_credit_default_model")
with mlflow.start_run(run_name="hgb_pd_4q") as run:
    model = train_pd_model(train)
    metrics = evaluate_pd_model(model, test)
    mlflow.log_metrics({k: v for k, v in metrics.items() if isinstance(v, float)})
    mlflow.log_params({"test_from": TEST_FROM, "features": ",".join(FEATURES), "algorithm": "HistGradientBoostingClassifier"})
    X = train[FEATURES].head(50)
    mlflow.sklearn.log_model(model, "model", signature=infer_signature(X, model.predict_proba(X)[:, 1]), input_example=X.head(3), registered_model_name=MODEL_NAME)
print(metrics)

from mlflow import MlflowClient  # noqa: E402

client = MlflowClient()
latest = max(client.search_model_versions(f"name='{MODEL_NAME}'"), key=lambda v: int(v.version))
client.set_registered_model_alias(MODEL_NAME, "champion", latest.version)

# COMMAND ----------

# MAGIC %md ### Score every open performing loan-quarter (latest quarter = current book)

# COMMAND ----------

champion = mlflow.sklearn.load_model(f"models:/{MODEL_NAME}@champion")
scope = data.copy()
scope["model_pd_4q"] = champion.predict_proba(scope[FEATURES])[:, 1]
scope["model_expected_loss"] = scope["model_pd_4q"] * scope["lgd"] * scope["ead"]
scope["rating_based_pd_1y"] = scope["pd_1y"]
scope["model_version"] = int(latest.version)
scope["scored_at"] = pd.Timestamp.utcnow()
out = scope[["loan_id", "fund_id", "as_of_date", "loan_status", "model_pd_4q", "rating_based_pd_1y", "lgd", "ead", "model_expected_loss", PD_TARGET, "is_labelled", "model_version", "scored_at", *FEATURES]]
(spark.createDataFrame(out).write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{C}.gold.loan_pd_predictions"))
spark.sql(f"COMMENT ON TABLE {C}.gold.loan_pd_predictions IS 'ML probability of default within 4 quarters per open loan-quarter, with realised label when known (inference table). Grain: loan_id x as_of_date.'")

display(spark.sql(f"""
SELECT fund_id, round(avg(model_pd_4q), 4) avg_model_pd, round(avg(rating_based_pd_1y), 4) avg_rating_pd, round(sum(model_expected_loss)/1e6, 2) model_el_mm
FROM {C}.gold.loan_pd_predictions WHERE as_of_date = (SELECT max(as_of_date) FROM {C}.gold.loan_pd_predictions) GROUP BY 1 ORDER BY 1"""))

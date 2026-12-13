# Databricks notebook source
# MAGIC %md
# MAGIC # 80 · Lakebase setup for the LP portal & GP workbench
# MAGIC The apps keep operational, transactional state (capital-call batches, four-eyes approvals, LP notices &
# MAGIC acknowledgements, LP requests, quarter-close sign-offs, credit actions, audit log) in **Lakebase** (managed
# MAGIC Postgres). The bundle creates the instance (`database_instances.pm_ops_db`) and registers it in Unity
# MAGIC Catalog (`database_catalogs.pm_ops_catalog`); this notebook:
# MAGIC
# MAGIC 1. applies the schema (`src/apps/pm_platform/pmapp/ops_schema.sql`, the same DDL the apps migrate locally),
# MAGIC 2. grants the two app service principals least-privilege access (DML on `pm_ops`, no DDL),
# MAGIC 3. verifies the UC database catalog exposes the tables for governed analytics (e.g. approval cycle times
# MAGIC    in dashboards / Genie) without copying data.
# MAGIC
# MAGIC The same DDL and SQL run against local Postgres in `docker compose` - no rework when promoting.

# COMMAND ----------

# MAGIC %pip install "psycopg[binary]>=3.2" "databricks-sdk>=0.60"
# MAGIC %restart_python

# COMMAND ----------

import os
import uuid

from databricks.sdk import WorkspaceClient

dbutils.widgets.text("catalog", "private_markets_dev")
dbutils.widgets.text("instance_name", "pm-ops-dev")
dbutils.widgets.text("database", "pm_ops")
dbutils.widgets.text("schema", "pm_ops")
dbutils.widgets.text("app_names", "pm-lp-portal-dev,pm-gp-workbench-dev")
C = dbutils.widgets.get("catalog")
INSTANCE, DB, SCHEMA = dbutils.widgets.get("instance_name"), dbutils.widgets.get("database"), dbutils.widgets.get("schema")
APPS = [a.strip() for a in dbutils.widgets.get("app_names").split(",") if a.strip()]

w = WorkspaceClient()
inst = w.database.get_database_instance(name=INSTANCE)
cred = w.database.generate_database_credential(request_id=str(uuid.uuid4()), instance_names=[INSTANCE])
me = w.current_user.me().user_name
print(f"Lakebase instance {INSTANCE}: {inst.state}, host {inst.read_write_dns}")

# COMMAND ----------

import psycopg  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.getcwd(), ".."))
ddl = open(os.path.join(ROOT, "src", "apps", "pm_platform", "pmapp", "ops_schema.sql")).read().replace("{s}", SCHEMA)
statements = [s.strip() for s in ddl.split(";") if s.strip() and not s.strip().startswith("--")]

with psycopg.connect(host=inst.read_write_dns, dbname=DB, user=me, password=cred.token, sslmode="require") as conn:
    with conn.cursor() as cur:
        cur.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
        for s in statements:
            cur.execute(s)
    conn.commit()
print(f"applied {len(statements)} DDL statements to {DB}.{SCHEMA}")

# COMMAND ----------

# MAGIC %md ### Least-privilege roles for the app service principals

# COMMAND ----------

with psycopg.connect(host=inst.read_write_dns, dbname=DB, user=me, password=cred.token, sslmode="require") as conn:
    with conn.cursor() as cur:
        for app_name in APPS:
            try:
                sp = w.apps.get(app_name).service_principal_client_id
            except Exception as e:  # noqa: BLE001
                print(f"[skipped] {app_name}: {str(e).splitlines()[0][:120]} (deploy the bundle first)")
                continue
            # the database resource already creates the Postgres role for the app's service principal
            cur.execute(f'GRANT USAGE ON SCHEMA {SCHEMA} TO "{sp}"')
            cur.execute(f'GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA {SCHEMA} TO "{sp}"')
            cur.execute(f'ALTER DEFAULT PRIVILEGES IN SCHEMA {SCHEMA} GRANT SELECT, INSERT, UPDATE ON TABLES TO "{sp}"')
            # audit log is append-only for the apps
            cur.execute(f'REVOKE UPDATE ON {SCHEMA}.audit_log FROM "{sp}"')
            print(f"granted DML on {SCHEMA} to {app_name} ({sp})")
    conn.commit()

# COMMAND ----------

# MAGIC %md ### Governed access from the lakehouse (UC database catalog)

# COMMAND ----------

display(spark.sql(f"SHOW TABLES IN {C}_ops.{SCHEMA}"))
display(spark.sql(f"""
SELECT notice_type, status, count(*) AS batches,
       avg(timestampdiff(HOUR, created_at, approved_at)) AS avg_hours_to_approval
FROM {C}_ops.{SCHEMA}.notice_batches GROUP BY ALL"""))

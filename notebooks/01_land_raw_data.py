# Databricks notebook source
# MAGIC %md
# MAGIC # 01 · Land raw data into the UC Volume
# MAGIC * `mode = copy_bundled` copies the synthetic raw files shipped with the bundle (`data/raw`)
# MAGIC * `mode = regenerate` re-runs the generator (`pm_datagen`) straight into the volume
# MAGIC * `through_quarter = 2024Q4` lands only history up to that quarter. Re-run later with a
# MAGIC   later quarter (or blank) to watch **Auto Loader pick up only the new files** incrementally.

# COMMAND ----------

import os
import re
import shutil
import sys

dbutils.widgets.text("catalog", "private_markets_dev")
dbutils.widgets.dropdown("mode", "copy_bundled", ["copy_bundled", "regenerate"])
dbutils.widgets.text("through_quarter", "")
C = dbutils.widgets.get("catalog")
MODE = dbutils.widgets.get("mode")
THROUGH = dbutils.widgets.get("through_quarter").strip().upper()
DEST = f"/Volumes/{C}/landing/raw"
BUNDLE_ROOT = os.path.abspath(os.path.join(os.getcwd(), ".."))
sys.path.insert(0, os.path.join(BUNDLE_ROOT, "src"))

# COMMAND ----------

def include(fname: str) -> bool:
    """Quarterly files end in _YYYYQn, yearly files in _YYYY; static files are always landed."""
    if not THROUGH:
        return True
    ty, tq = int(THROUGH[:4]), int(THROUGH[-1])
    m = re.search(r"_(\d{4})Q(\d)\.", fname)
    if m:
        return (int(m.group(1)), int(m.group(2))) <= (ty, tq)
    m = re.search(r"_(\d{4})\.", fname)
    if m:
        return int(m.group(1)) <= ty
    return True


if MODE == "regenerate":
    from pm_datagen.generate import generate

    staging = "/tmp/pm_raw"
    shutil.rmtree(staging, ignore_errors=True)
    print(generate(staging))
    SRC = staging
else:
    SRC = os.path.join(BUNDLE_ROOT, "data", "raw")

copied = skipped = 0
for root, _, files in os.walk(SRC):
    rel = os.path.relpath(root, SRC)
    for f in files:
        if not include(f):
            skipped += 1
            continue
        target_dir = os.path.join(DEST, rel)
        os.makedirs(target_dir, exist_ok=True)
        target = os.path.join(target_dir, f)
        if not os.path.exists(target):
            shutil.copyfile(os.path.join(root, f), target)
            copied += 1
print(f"landed {copied} new files into {DEST} ({skipped} held back by through_quarter={THROUGH or 'ALL'})")

# COMMAND ----------

display(dbutils.fs.ls(DEST))

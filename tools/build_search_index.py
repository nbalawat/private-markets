"""Build the semantic search index, locally: gold.search_documents (+ embeddings) and gold.search_vocabulary.

On Databricks notebook 17 builds the same tables with the same code (src/pm_search) and the same encoder.

Prerequisite: python tools/run_pipeline_locally.py (the knowledge graph and gold marts)
Usage:        python tools/build_search_index.py      (env PM_LOCAL_WAREHOUSE, default .local_warehouse)
"""

from __future__ import annotations

import glob
import os
import sys
import time

import duckdb
import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "src", "apps", "pm_platform"))
from pm_search.documents import build_documents, build_vocabulary  # noqa: E402
from pmapp.embeddings import get_encoder  # noqa: E402

WH = os.environ.get("PM_LOCAL_WAREHOUSE", os.path.join(ROOT, ".local_warehouse"))


def read(table: str) -> pd.DataFrame:
    schema, name = table.split(".")
    files = glob.glob(os.path.join(WH, f"{schema}.db", name, "**", "*.parquet"), recursive=True)
    if not files:
        raise FileNotFoundError(f"{table} not found in {WH}")
    return duckdb.connect().sql(f"SELECT * FROM read_parquet({files!r}, union_by_name=true)").df()


def write(df: pd.DataFrame, name: str) -> None:
    path = os.path.join(WH, "gold.db", name)
    os.makedirs(path, exist_ok=True)
    for f in glob.glob(os.path.join(path, "*")):
        os.remove(f)
    df.to_parquet(os.path.join(path, "part-0.parquet"), index=False)
    print(f"wrote gold.{name}: {len(df)} rows")


def main() -> None:
    t = time.time()
    docs = build_documents(read, ROOT)
    enc = get_encoder()
    if enc is None:
        raise SystemExit("no embedding runtime: pip install fastembed (or set PM_EMBEDDING_ENDPOINT)")
    vecs = enc.passages(docs["text"].tolist())
    docs["embedding"] = [v.astype("float32").tolist() for v in vecs]
    docs["embedding_model"] = enc.name
    write(docs, "search_documents")
    write(build_vocabulary(ROOT), "search_vocabulary")
    print(f"search index: {len(docs)} documents, {vecs.shape[1]}-d {enc.name}, {time.time() - t:.0f}s")


if __name__ == "__main__":
    main()

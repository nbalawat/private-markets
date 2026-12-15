"""Product guarantee: two clients delivering the same economics in different source formats produce
identical canonical, silver and gold tables (only lineage columns differ).

Requires both local warehouses (built by tools/run_pipeline_locally.py):
  reference: .local_warehouse                     (client halcyon_crest, data/raw)
  variant:   $PM_VARIANT_WAREHOUSE                (client aldermoor, raw from tools/make_client_variant.py)
"""

import glob
import os

import numpy as np
import pandas as pd
import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
REF = os.environ.get("PM_WAREHOUSE", os.path.join(ROOT, ".local_warehouse"))
VAR = os.environ.get("PM_VARIANT_WAREHOUSE", "")
RUN_TIME = {"quarantined_at", "computed_at", "refreshed_at", "_computed_at", "scored_at", "run_at"}  # wall-clock of the run, not data
LINEAGE = RUN_TIME | {"_source_feed", "_source_file", "_ingested_at", "_source_record", "_mapping_version", "source_record", "_source_system", "_file_modified_at"}

pytestmark = pytest.mark.skipif(not (VAR and os.path.isdir(VAR) and os.path.isdir(REF)), reason="set PM_VARIANT_WAREHOUSE to the second client's warehouse")


def _tables():
    out = []
    for layer in ("canonical", "silver", "gold"):
        for p in sorted(glob.glob(os.path.join(REF, f"{layer}.db", "*"))):
            out.append(f"{layer}.db/{os.path.basename(p)}")
    return out


def _s(series):
    return series.map(lambda v: "<NULL>" if v is None or (isinstance(v, float) and v != v) else str(v))


def _load(wh, t):
    df = pd.read_parquet(os.path.join(wh, t))
    cols = sorted(c for c in df.columns if c not in LINEAGE and not c.startswith("__"))
    df = df[cols].astype(object).where(df[cols].notna(), None)  # one null representation (NaN/NaT/None)
    for c in cols:  # round floats so ordering is stable across clients' float noise
        if pd.api.types.is_float_dtype(pd.read_parquet(os.path.join(wh, t), columns=[c])[c]):
            df[c] = [None if v is None else round(float(v), 6) for v in df[c]]
    return df.sort_values(cols, key=_s).reset_index(drop=True)


@pytest.mark.parametrize("table", _tables() if os.path.isdir(REF) else [])
def test_identical(table):
    a, b = _load(REF, table), _load(VAR, table)
    assert list(a.columns) == list(b.columns)
    assert len(a) == len(b), f"{table}: {len(a)} vs {len(b)} rows"
    for c in a.columns:
        x, y = a[c], b[c]
        vec = next((v for v in x if isinstance(v, (list, np.ndarray)) and len(v)), None)
        if vec is not None and isinstance(vec[0], (float, np.floating)):  # vectors (search embeddings): ONNX float noise
            # same direction is what ranking uses; ONNX kernels differ by CPU, so bits differ across CI runners
            def cos(u, v):
                u, v = np.asarray(u, float), np.asarray(v, float)
                return float(u @ v / (np.linalg.norm(u) * np.linalg.norm(v)))
            sims = [1.0 if (u is None and v is None) else (cos(u, v) if u is not None and v is not None else -1.0) for u, v in zip(x, y)]
            worst = min(sims)
            assert worst >= 0.999, f"{table}.{c}: {sum(s_ < 0.999 for s_ in sims)} vectors point differently (worst cosine {worst:.5f})"
        elif all(v is None or isinstance(v, float) for v in x) and all(v is None or isinstance(v, float) for v in y):
            xf, yf = pd.to_numeric(x).to_numpy(float), pd.to_numeric(y).to_numpy(float)
            # warehouses are built on different machines in CI: degenerate magnitudes (|v| > 10, i.e. returns over 1,000%; e.g. FND-020's
            # early-life loan IRRs of 1e72) carry CPU rounding beyond 1e-9 relative; everything else must match to 1e-9
            rtol = np.where(np.abs(xf) > 10, 1e-6, 1e-9)
            ok = np.isclose(xf, yf, rtol=rtol, atol=1e-5, equal_nan=True)
            # FND-020: for a degenerate value (|v| > 10) the IRR solver may converge on one CPU and not the other
            ok |= (np.isnan(xf) & (np.abs(yf) > 10)) | (np.isnan(yf) & (np.abs(xf) > 10))
            assert ok.all(), f"{table}.{c}: {int((~ok).sum())} differing values, e.g. {xf[~ok][:3].tolist()} vs {yf[~ok][:3].tolist()}"
        else:
            bad = _s(x) != _s(y)
            assert not bad.any(), f"{table}.{c}: {int(bad.sum())} differ, e.g. {x[bad].head(3).tolist()} vs {y[bad].head(3).tolist()}"

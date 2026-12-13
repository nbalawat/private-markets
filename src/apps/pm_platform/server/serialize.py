"""DataFrame / numpy / date values -> JSON-safe Python (NaN -> null, dates -> ISO strings)."""

from __future__ import annotations

import datetime as dt
import math

import numpy as np
import pandas as pd


def value(v):
    if v is None:
        return None
    if isinstance(v, (pd.Timestamp, dt.datetime)):
        return None if pd.isna(v) else v.isoformat()[:19] if (v.hour or v.minute or v.second) else v.date().isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating, float)):
        f = float(v)
        return None if math.isnan(f) or math.isinf(f) else f
    if isinstance(v, (np.bool_,)):
        return bool(v)
    if isinstance(v, np.ndarray):
        return [value(x) for x in v.tolist()]
    if isinstance(v, (list, tuple)):
        return [value(x) for x in v]
    if isinstance(v, dict):
        return {str(k): value(x) for k, x in v.items()}
    if v is pd.NaT:
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return v


def records(df: pd.DataFrame | None) -> list[dict]:
    if df is None or df.empty:
        return []
    cols = list(df.columns)
    return [{c: value(r[i]) for i, c in enumerate(cols)} for r in df.itertuples(index=False, name=None)]


def first(df: pd.DataFrame | None) -> dict | None:
    rows = records(df.head(1) if df is not None else None)
    return rows[0] if rows else None

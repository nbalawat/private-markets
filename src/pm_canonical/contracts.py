"""Data-quality expectations generated from the canonical model (one source of truth for every client).

Canonical tables record conformance (warn); the conformed silver layer decides drop / quarantine.
"""

from __future__ import annotations

from .model import CanonicalModel, Entity


def _quote(v: str) -> str:
    return "'" + str(v).replace("'", "''") + "'"


def expectations_for(entity: Entity, model: CanonicalModel) -> dict[str, str]:
    """name -> SQL boolean condition that a conforming row satisfies."""
    out: dict[str, str] = {}
    for k in entity.primary_key:
        out[f"pk_{k}_not_null"] = f"{k} IS NOT NULL"
    for c in entity.columns:
        if c.required and c.name not in entity.primary_key:
            out[f"required_{c.name}"] = f"{c.name} IS NOT NULL"
        if c.vocabulary and model.vocabularies[c.vocabulary].get("closed"):
            values = ", ".join(_quote(v) for v in model.vocabulary_values(c.vocabulary))
            out[f"vocab_{c.name}"] = f"{c.name} IS NULL OR {c.name} IN ({values})"
        if c.rule:
            out[f"rule_{c.name}"] = f"{c.name} IS NULL OR ({c.rule})"
    return out

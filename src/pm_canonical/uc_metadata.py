"""Unity Catalog semantic metadata: turn the model (glossary, vocabularies, canonical entities) into
column/table comments, governed tags, key constraints and dictionary rows.

Pure Python (no Spark), so the same plan is unit-tested locally and executed on Databricks by
notebooks/15_apply_semantic_metadata.py. Nothing here is hand-maintained per table: every column of
every table in every layer is resolved against the glossary, so a new gold column without a
definition shows up as a coverage gap (and fails tests/test_model_contracts.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .model import CanonicalModel

LAYERS = ("bronze", "canonical", "silver", "gold", "consumption", "semantic", "kg", "ml")
MAX_COMMENT = 1024


@dataclass
class ColumnMeta:
    schema: str
    table: str
    column: str
    resolved: bool
    definition: str
    unit: str | None
    formula: str | None
    vocabulary: str | None
    pii: bool

    @property
    def comment(self) -> str:
        parts = [self.definition.strip()]
        if self.unit:
            parts.append(f"Unit: {self.unit}.")
        if self.formula:
            parts.append(f"Formula: {self.formula}.")
        if self.vocabulary:
            parts.append(f"Codes: vocabulary '{self.vocabulary}'.")
        text = " ".join(p for p in parts if p)
        return text if len(text) <= MAX_COMMENT else text[: MAX_COMMENT - 3] + "..."

    @property
    def tags(self) -> dict[str, str]:
        t = {"pm_layer": self.schema}
        if self.unit:
            t["pm_unit"] = self.unit
        if self.vocabulary:
            t["pm_vocabulary"] = self.vocabulary
        if self.pii:
            t["pm_pii"] = "true"
        if not self.resolved:
            t["pm_undefined"] = "true"
        return t


def _pii_columns(model: CanonicalModel) -> set[str]:
    return {c.name for e in model.entities.values() for c in e.columns if c.pii}


def column_meta(model: CanonicalModel, schema: str, table: str, column: str) -> ColumnMeta:
    d = model.define(column) or model.define(column.lstrip("_"))
    pii = column in _pii_columns(model)
    if d is None:
        return ColumnMeta(schema, table, column, False, "Definition missing from model/glossary.yaml.", None, None, None, pii)
    return ColumnMeta(schema, table, column, True, str(d.get("definition", "")), d.get("unit"), d.get("formula"), d.get("vocabulary"), pii)


def plan_columns(model: CanonicalModel, columns: list[tuple[str, str, str]]) -> list[ColumnMeta]:
    """columns: (schema, table, column) as listed by information_schema.columns."""
    return [column_meta(model, s, t, c) for s, t, c in columns if not c.startswith("__")]


def coverage(metas: list[ColumnMeta]) -> dict:
    total = len(metas)
    ok = sum(m.resolved for m in metas)
    by_layer: dict[str, list[int]] = {}
    for m in metas:
        v = by_layer.setdefault(m.schema, [0, 0])
        v[0] += 1
        v[1] += m.resolved
    return {
        "columns": total,
        "defined": ok,
        "coverage": ok / total if total else 1.0,
        "by_layer": {k: {"columns": a, "defined": b, "coverage": b / a} for k, (a, b) in sorted(by_layer.items())},
        "undefined": sorted({f"{m.schema}.{m.table}.{m.column}" for m in metas if not m.resolved}),
    }


# ---- SQL generation (Databricks SQL) ---------------------------------------------------------------
def _q(s: str) -> str:
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _ident(*parts: str) -> str:
    return ".".join(f"`{p}`" for p in parts)


def comment_sql(catalog: str, m: ColumnMeta) -> str:
    return f"COMMENT ON COLUMN {_ident(catalog, m.schema, m.table, m.column)} IS {_q(m.comment)}"


def comment_sql_alter(catalog: str, m: ColumnMeta, kind: str = "TABLE") -> str:
    return f"ALTER {kind} {_ident(catalog, m.schema, m.table)} ALTER COLUMN `{m.column}` COMMENT {_q(m.comment)}"


def column_tags_sql(catalog: str, m: ColumnMeta, kind: str = "TABLE") -> str:
    tags = ", ".join(f"{_q(k)} = {_q(v)}" for k, v in m.tags.items())
    return f"ALTER {kind} {_ident(catalog, m.schema, m.table)} ALTER COLUMN `{m.column}` SET TAGS ({tags})"


def table_comment_sql(catalog: str, schema: str, table: str, comment: str) -> str:
    return f"COMMENT ON TABLE {_ident(catalog, schema, table)} IS {_q(comment[:MAX_COMMENT])}"


def table_tags_sql(catalog: str, schema: str, table: str, tags: dict[str, str], kind: str = "TABLE") -> str:
    t = ", ".join(f"{_q(k)} = {_q(v)}" for k, v in tags.items())
    return f"ALTER {kind} {_ident(catalog, schema, table)} SET TAGS ({t})"


# ---- canonical entities: table docs, keys, relationships ----------------------------------------
def canonical_table_comment(model: CanonicalModel, entity: str) -> str:
    e = model.entity(entity)
    return f"PM-CDM {model.version} {e.domain}.{e.name}: {e.description} Grain: {e.grain}. Primary key: {', '.join(e.primary_key)}. Conformed as {e.conformed_as}."


def relationships(model: CanonicalModel) -> list[dict]:
    out = []
    for e in model.entities.values():
        for c in e.columns:
            if c.references:
                tgt = model.entity(c.references)
                out.append({"from_entity": e.name, "from_column": c.name, "to_entity": tgt.name, "to_column": tgt.primary_key[-1] if len(tgt.primary_key) == 1 else ",".join(tgt.primary_key)})
    return out


def conformed_tables(model: CanonicalModel) -> dict[str, tuple[str, str]]:
    """canonical entity -> (schema, table) of the conformed table it lands in (from conformed_as)."""
    out = {}
    for e in model.entities.values():
        parts = (e.conformed_as or "").split(" ")[0].split(".")  # "silver.fact_valuation (latest version)"
        if len(parts) == 2 and parts[0] != "canonical":
            out[e.name] = (parts[0], parts[1])
    return out


def _is_scd2(e) -> bool:
    return (e.change_tracking or "").startswith("scd2")


def key_constraint_sql(catalog: str, model: CanonicalModel, entity: str, table_of: dict[str, tuple[str, str]] | None = None) -> list[str]:
    """Informational PK/FK constraints (RELY lets the optimizer use them) on an entity's table.

    table_of maps entities to (schema, table); default: the conformed silver tables. Keys must be NOT NULL.
    """
    table_of = table_of if table_of is not None else conformed_tables(model)
    e = model.entity(entity)
    if e.name not in table_of:
        return []
    schema, table = table_of[e.name]
    t = _ident(catalog, schema, table)
    # SCD2 dimensions keep every version: the key is (business key, __START_AT)
    pk = list(e.conformed_primary_key or e.primary_key) + (["__START_AT"] if _is_scd2(e) else [])
    stmts = [f"ALTER TABLE {t} ALTER COLUMN `{k}` SET NOT NULL" for k in pk]
    stmts.append(f"ALTER TABLE {t} DROP CONSTRAINT IF EXISTS pk_{table}")
    stmts.append(f"ALTER TABLE {t} ADD CONSTRAINT pk_{table} PRIMARY KEY ({', '.join(f'`{k}`' for k in pk)}) RELY")
    for r in relationships(model):
        # an FK must reference the full PK, so references to versioned (SCD2) dimensions stay documented in
        # semantic.canonical_relationships and the knowledge graph instead of as UC constraints
        if r["from_entity"] == e.name and "," not in r["to_column"] and r["to_entity"] in table_of and not _is_scd2(model.entity(r["to_entity"])):
            ts, tt = table_of[r["to_entity"]]
            name = f"fk_{table}_{r['from_column']}"
            stmts.append(f"ALTER TABLE {t} DROP CONSTRAINT IF EXISTS {name}")
            stmts.append(f"ALTER TABLE {t} ADD CONSTRAINT {name} FOREIGN KEY (`{r['from_column']}`) REFERENCES {_ident(catalog, ts, tt)} (`{r['to_column']}`)")
    return stmts


# ---- dictionary rows -----------------------------------------------------------------------------
def glossary_rows(model: CanonicalModel) -> list[dict]:
    rows = [{"term": k, "kind": "term", "pattern": None, "definition": v.get("definition"), "unit": v.get("unit"), "formula": v.get("formula"), "vocabulary": v.get("vocabulary")}
            for k, v in model.glossary.get("terms", {}).items()]
    rows += [{"term": None, "kind": "pattern", "pattern": p["match"], "definition": p.get("definition"), "unit": p.get("unit"), "formula": p.get("formula"), "vocabulary": p.get("vocabulary")}
             for p in model.glossary.get("patterns", [])]
    return rows


def vocabulary_rows(model: CanonicalModel) -> list[dict]:
    rows = []
    for name, v in model.vocabularies.items():
        values = v["values"]
        items = values.items() if isinstance(values, dict) else ((x, None) for x in values)
        for code, desc in items:
            rows.append({"vocabulary": name, "code": str(code), "description": desc if isinstance(desc, str) else (desc or {}).get("description") if isinstance(desc, dict) else None,
                         "closed": bool(v.get("closed")), "vocabulary_description": v.get("description")})
    return rows


def entity_rows(model: CanonicalModel) -> list[dict]:
    return [{"entity": e.name, "domain": e.domain, "description": e.description, "grain": e.grain, "primary_key": ",".join(e.primary_key), "status": e.status,
             "conformed_as": e.conformed_as, "change_tracking": e.change_tracking, "column_count": len(e.columns)} for e in model.entities.values()]


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "_", s.lower()).strip("_")

"""Load and query the canonical model, vocabularies and glossary."""

from __future__ import annotations

import glob
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache

import yaml

DEFAULT_MODEL_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "model"))
SPARK_TYPES = {"string": "STRING", "double": "DOUBLE", "integer": "INT", "boolean": "BOOLEAN", "date": "DATE", "timestamp": "TIMESTAMP"}


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    required: bool = False
    vocabulary: str | None = None
    references: str | None = None
    pii: bool = False
    rule: str | None = None


@dataclass(frozen=True)
class Entity:
    name: str
    domain: str
    description: str
    grain: str
    primary_key: tuple[str, ...]
    status: str
    reference_feed: str | None
    conformed_as: str
    change_tracking: str
    columns: tuple[Column, ...]
    graph: dict | None = None
    conformed_primary_key: tuple[str, ...] | None = None  # when silver renames / re-grains the key

    def column(self, name: str) -> Column:
        return next(c for c in self.columns if c.name == name)

    @property
    def column_names(self) -> list[str]:
        return [c.name for c in self.columns]

    def ddl(self) -> str:
        return ", ".join(f"{c.name} {SPARK_TYPES[c.type]}" for c in self.columns)


@dataclass
class CanonicalModel:
    version: str
    entities: dict[str, Entity]
    domains: dict[str, str]
    vocabularies: dict[str, dict]
    glossary: dict
    model_dir: str = field(default=DEFAULT_MODEL_DIR)

    def entity(self, name: str) -> Entity:
        if name not in self.entities:
            raise KeyError(f"'{name}' is not a canonical entity. Known: {', '.join(sorted(self.entities))}")
        return self.entities[name]

    def vocabulary_values(self, name: str) -> list[str]:
        return list(self.vocabularies[name]["values"])

    def relationships(self) -> list[tuple[str, str, str]]:
        """(entity, column, referenced entity) for every foreign key."""
        return [(e.name, c.name, c.references) for e in self.entities.values() for c in e.columns if c.references]

    # ---- glossary resolution (exact term, else first pattern whose stem resolves) -------------
    def define(self, column: str, depth: int = 0) -> dict | None:
        terms = self.glossary.get("terms", {})
        if column in terms:
            return terms[column]
        if depth > 4:
            return None
        for p in self.glossary.get("patterns", []):
            m = re.match(p["match"], column)
            if not m:
                continue
            base = m.groupdict().get("base")
            base_def = self.define(base, depth + 1) if base else {"definition": ""}
            if base_def is None:
                continue
            out = {k: v for k, v in p.items() if k != "match"}
            for k in ("definition", "formula"):
                if k in out and isinstance(out[k], str):
                    out[k] = out[k].replace("{base_definition}", str(base_def.get("definition", "")).rstrip(".")).replace("{base}", base or "")
            out.setdefault("unit", base_def.get("unit"))
            if "vocabulary" not in out and base_def.get("vocabulary"):
                out["vocabulary"] = base_def["vocabulary"]
            return out
        return None


def _entity(name: str, domain: str, spec: dict) -> Entity:
    cols = tuple(
        Column(name=c, type=s.get("type", "string"), required=bool(s.get("required")), vocabulary=s.get("vocabulary"),
               references=s.get("references"), pii=bool(s.get("pii")), rule=s.get("rule"))
        for c, s in spec["columns"].items()
    )
    return Entity(name=name, domain=domain, description=spec["description"], grain=spec["grain"], primary_key=tuple(spec["primary_key"]),
                  status=spec.get("status", "core"), reference_feed=spec.get("reference_feed"), conformed_as=spec.get("conformed_as", ""),
                  change_tracking=spec.get("change_tracking", ""), columns=cols, graph=spec.get("graph"),
                  conformed_primary_key=tuple(spec["conformed_primary_key"]) if spec.get("conformed_primary_key") else None)


@lru_cache(maxsize=8)
def load_model(model_dir: str = DEFAULT_MODEL_DIR) -> CanonicalModel:
    entities, domains, version = {}, {}, None
    for path in sorted(glob.glob(os.path.join(model_dir, "canonical", "*.yaml"))):
        doc = yaml.safe_load(open(path))
        version = version or doc.get("version")
        domains[doc["domain"]] = doc.get("title", doc["domain"])
        for name, spec in doc["entities"].items():
            if name in entities:
                raise ValueError(f"Duplicate canonical entity {name} in {path}")
            entities[name] = _entity(name, doc["domain"], spec)
    vocab = yaml.safe_load(open(os.path.join(model_dir, "vocabularies.yaml")))["vocabularies"]
    gpath = os.path.join(model_dir, "glossary.yaml")
    glossary = yaml.safe_load(open(gpath)) if os.path.exists(gpath) else {"terms": {}, "patterns": []}
    model = CanonicalModel(version=version or "0", entities=entities, domains=domains, vocabularies=vocab, glossary=glossary, model_dir=model_dir)
    _validate(model)
    return model


def _validate(m: CanonicalModel) -> None:
    errors = []
    for e in m.entities.values():
        names = e.column_names
        for k in e.primary_key:
            if k not in names:
                errors.append(f"{e.name}: primary key column {k} missing")
        for c in e.columns:
            if c.type not in SPARK_TYPES:
                errors.append(f"{e.name}.{c.name}: unknown type {c.type}")
            if c.vocabulary and c.vocabulary not in m.vocabularies:
                errors.append(f"{e.name}.{c.name}: unknown vocabulary {c.vocabulary}")
            if c.references and c.references not in m.entities:
                errors.append(f"{e.name}.{c.name}: references unknown entity {c.references}")
    if errors:
        raise ValueError("Invalid canonical model:\n  " + "\n  ".join(errors))

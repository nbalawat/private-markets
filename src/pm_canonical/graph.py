"""Knowledge-graph hydration from the declarative ontology (model/ontology.yaml).

Produces two Delta tables with a fixed, client-independent schema:

kg.nodes  node_id, node_type, node_key, label, properties map<string,string>, layer,
          source, method, confidence
kg.edges  edge_id, edge_type, src_id, src_type, dst_id, dst_type, valid_from, valid_to, as_of_date,
          amount_usd, share, properties map<string,string>, layer, source, method, confidence

* node_id = '<Class>:<key>'; edge_id = sha2 of (type, src, dst, as_of_date, a discriminating property)
* provenance on every element: source (tables the SQL reads), method (sql_mapping | model | name_match |
  ai_extraction | curated), confidence (1.0 for deterministic mappings)
* the semantic layer (entities, attributes, glossary terms, vocabularies) is hydrated from the model
"""

from __future__ import annotations

import os
import re
from functools import lru_cache

import yaml

from .model import DEFAULT_MODEL_DIR, CanonicalModel

NODE_COLS = ["node_id", "node_type", "node_key", "label", "properties", "layer", "source", "method", "confidence"]
EDGE_COLS = ["edge_id", "edge_type", "src_id", "src_type", "dst_id", "dst_type", "valid_from", "valid_to", "as_of_date",
             "amount_usd", "share", "properties", "layer", "source", "method", "confidence"]


@lru_cache(maxsize=4)
def load_ontology(model_dir: str = DEFAULT_MODEL_DIR) -> dict:
    ont = yaml.safe_load(open(os.path.join(model_dir, "ontology.yaml")))
    classes, relations = ont["classes"], ont["relations"]
    for r, spec in relations.items():
        domains = spec["domain"] if isinstance(spec["domain"], list) else [spec["domain"]]
        for c in domains + [spec["range"]]:
            if c not in classes:
                raise ValueError(f"relation {r} uses unknown class {c}")
        if isinstance(spec.get("sql"), dict) and set(spec["sql"]) != set(domains):
            raise ValueError(f"relation {r}: one SQL per domain class required")
    return ont


def _render(sql: str, ont: dict, silver: str, gold: str) -> str:
    norm = ont["normalize_sql"]

    def n(m):
        return "(" + norm.replace("{x}", m.group(1)) + ")"

    sql = re.sub(r"\{norm\}\(([^()]*(?:\([^()]*\))?[^()]*)\)", n, sql)
    # typed empty maps (an untyped map() is MAP<VOID,VOID>); duplicates are removed by node_id / edge_id
    sql = sql.replace("map() AS properties", "CAST(map() AS MAP<STRING,STRING>) AS properties")
    return sql.replace("{silver}", silver).replace("{gold}", gold)


def _sources(sql: str) -> str:
    return ",".join(sorted(set(re.findall(r"\b(?:FROM|JOIN)\s+([\w.`]+)", sql, flags=re.I))))


def node_queries(ont: dict, silver: str, gold: str) -> list[tuple[str, str]]:
    """(class, SQL returning the standard node columns) for every SQL-hydrated class."""
    out = []
    for cls, spec in ont["classes"].items():
        if not spec.get("sql"):
            continue
        body = _render(spec["sql"], ont, silver, gold)
        out.append((cls, f"""
SELECT concat('{cls}:', node_key) AS node_id, '{cls}' AS node_type, CAST(node_key AS STRING) AS node_key, CAST(label AS STRING) AS label,
       CAST(properties AS MAP<STRING,STRING>) AS properties, '{spec.get("layer", "business")}' AS layer,
       '{_sources(body)}' AS source, 'sql_mapping' AS method, CAST(1.0 AS DOUBLE) AS confidence
FROM ({body}) WHERE node_key IS NOT NULL"""))
    return out


def edge_queries(ont: dict, silver: str, gold: str) -> list[tuple[str, str]]:
    out = []
    for rel, spec in ont["relations"].items():
        if not spec.get("sql"):
            continue
        sqls = spec["sql"] if isinstance(spec["sql"], dict) else {spec["domain"]: spec["sql"]}
        for dom, sql in sqls.items():
            body = _render(sql, ont, silver, gold)
            method = (spec.get("method") or ("name_match" if rel.startswith("SAME_") else "sql_mapping"))
            rng = spec["range"]
            out.append((rel, f"""
SELECT sha2(concat_ws('|', '{rel}', src_key, dst_key, coalesce(CAST(as_of_date AS STRING), ''),
                      coalesce(properties['commitment_id'], properties['investment_id'], '')), 256) AS edge_id,
       '{rel}' AS edge_type, concat('{dom}:', src_key) AS src_id, '{dom}' AS src_type, concat('{rng}:', dst_key) AS dst_id, '{rng}' AS dst_type,
       CAST(valid_from AS DATE) AS valid_from, CAST(valid_to AS DATE) AS valid_to, CAST(as_of_date AS DATE) AS as_of_date,
       CAST(amount_usd AS DOUBLE) AS amount_usd, CAST(share AS DOUBLE) AS share, CAST(properties AS MAP<STRING,STRING>) AS properties,
       'business' AS layer, '{_sources(body)}' AS source, '{method}' AS method,
       CAST({'0.8' if method == 'name_match' else '1.0'} AS DOUBLE) AS confidence
FROM ({body}) WHERE src_key IS NOT NULL AND dst_key IS NOT NULL"""))
    return out


# ---- semantic layer from the model ----------------------------------------------------------------
def semantic_elements(model: CanonicalModel) -> tuple[list[dict], list[dict]]:
    nodes, edges = [], []

    def node(cls, key, label, props=None):
        nodes.append({"node_id": f"{cls}:{key}", "node_type": cls, "node_key": key, "label": label, "properties": props or {},
                      "layer": "semantic", "source": "model", "method": "model", "confidence": 1.0})

    def edge(rel, s_cls, s, d_cls, d, props=None):
        edges.append({"edge_id": f"{rel}|{s_cls}:{s}|{d_cls}:{d}", "edge_type": rel, "src_id": f"{s_cls}:{s}", "src_type": s_cls,
                      "dst_id": f"{d_cls}:{d}", "dst_type": d_cls, "valid_from": None, "valid_to": None, "as_of_date": None,
                      "amount_usd": None, "share": None, "properties": props or {}, "layer": "semantic", "source": "model",
                      "method": "model", "confidence": 1.0})

    terms_seen = set()
    for v, spec in model.vocabularies.items():
        node("Vocabulary", v, v, {"description": str(spec.get("description", "")), "closed": str(bool(spec.get("closed")))})
    for e in model.entities.values():
        node("Entity", e.name, e.name, {"domain": e.domain, "description": e.description, "grain": e.grain, "status": e.status})
        target = (e.conformed_as or "").split(" ")[0]
        if target:
            node("ConformedTable", target, target)
            edge("CONFORMS_TO", "Entity", e.name, "ConformedTable", target)
        for c in e.columns:
            aid = f"{e.name}.{c.name}"
            node("Attribute", aid, c.name, {"type": c.type, "required": str(c.required), "pii": str(c.pii)})
            edge("HAS_ATTRIBUTE", "Entity", e.name, "Attribute", aid)
            d = model.define(c.name)
            if d is not None:
                if c.name not in terms_seen:
                    node("Term", c.name, c.name, {"definition": str(d.get("definition", "")), "unit": str(d.get("unit") or ""), "formula": str(d.get("formula") or "")})
                    terms_seen.add(c.name)
                edge("DEFINED_BY", "Attribute", aid, "Term", c.name)
            if c.vocabulary:
                edge("CODED_BY", "Attribute", aid, "Vocabulary", c.vocabulary)
            if c.references:
                edge("REFERENCES", "Entity", e.name, "Entity", c.references, {"via": c.name})
    # de-duplicate REFERENCES edges with the same endpoints but different columns
    seen, uniq = set(), []
    for x in edges:
        k = (x["edge_id"], tuple(sorted(x["properties"].items())))
        if k not in seen:
            seen.add(k)
            if x["edge_type"] == "REFERENCES":
                x["edge_id"] += "|" + x["properties"]["via"]
            uniq.append(x)
    return nodes, uniq


def ontology_rows(ont: dict) -> tuple[list[dict], list[dict]]:
    classes = [{"class": c, "description": s.get("description"), "layer": s.get("layer", "business"), "fibo_ref": s.get("fibo_ref"), "fibo_match": s.get("fibo_match")}
               for c, s in ont["classes"].items()]
    rels = []
    for r, s in ont["relations"].items():
        for d in (s["domain"] if isinstance(s["domain"], list) else [s["domain"]]):
            rels.append({"relation": r, "domain": d, "range": s["range"], "description": s.get("description"), "measured": s.get("measured", "static")})
    return classes, rels

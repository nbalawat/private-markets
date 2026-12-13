"""Graph traversal functions over kg.nodes / kg.edges.

Each function is defined ONCE here and
* deployed to Unity Catalog as a SQL table function by notebooks/16_knowledge_graph.py
  (``CREATE FUNCTION <catalog>.kg.<name>(...) RETURNS TABLE ... RETURN <body>``) - governed, lineage-tracked,
  callable from SQL, Genie, dashboards and as Mosaic AI agent tools (UC function tools);
* executed locally by tests/test_knowledge_graph.py with the parameters bound as literals.

Security: function bodies read {kg}.nodes_secured / {kg}.edges_secured - views that apply the same LP
entitlement as consumption.lp_* (governance.investor_row_visible) to every investor node and every edge touching
an investor - never the raw kg tables, so an agent tool cannot reveal another LP's commitments or stakes.

Parameters are referenced as p_<name> in the body. Measured edges are taken at the latest as_of_date
<= p_as_of (so any quarter can be asked); static edges are valid when valid_from <= p_as_of.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GraphFunction:
    name: str
    description: str
    params: tuple[tuple[str, str, str], ...]  # (name, type, description)
    returns: str
    body: str
    competency_questions: tuple[str, ...] = ()

    def create_sql(self, kg: str) -> str:
        params = ", ".join(f"p_{n} {t} COMMENT '{d}'" for n, t, d in self.params)
        desc = self.description.replace("'", "''")
        return f"CREATE OR REPLACE FUNCTION {kg}.{self.name}({params})\nRETURNS TABLE ({self.returns})\nCOMMENT '{desc}'\nRETURN\n{self.render(kg)}"

    def render(self, kg: str, secured: bool = True) -> str:
        sql = self.body.replace("{kg}.edges", "{kg}.edges_secured").replace("{kg}.nodes", "{kg}.nodes_secured") if secured else self.body
        return sql.replace("{kg}", kg)

    def bind(self, kg: str, secured: bool = False, **values) -> str:
        sql = self.render(kg, secured)
        for n, t, _ in sorted(self.params, key=lambda p: -len(p[0])):
            v = values[n]
            lit = f"DATE'{v}'" if t == "DATE" else (str(v) if t in ("INT", "DOUBLE") else "'" + str(v).replace("'", "''") + "'")
            sql = sql.replace(f"p_{n}", lit)
        return sql


# latest measured snapshot per edge type at or before p_as_of
_SNAP = """(SELECT * FROM {kg}.edges e WHERE e.as_of_date = (
            SELECT max(x.as_of_date) FROM {kg}.edges x WHERE x.edge_type = e.edge_type AND x.as_of_date <= p_as_of))"""

FUNCTIONS = [
    GraphFunction(
        name="neighbors",
        description="All nodes directly connected to a node (both directions) as of a date, with the relation, direction and edge measures.",
        params=(("node_id", "STRING", "node id, e.g. Fund:F001"), ("as_of", "DATE", "as-of date")),
        returns="direction STRING, edge_type STRING, neighbor_id STRING, neighbor_type STRING, neighbor_label STRING, as_of_date DATE, amount_usd DOUBLE, share DOUBLE, properties MAP<STRING,STRING>",
        body=f"""
WITH e AS (
  SELECT * FROM {{kg}}.edges WHERE as_of_date IS NULL AND coalesce(valid_from, DATE'1900-01-01') <= p_as_of
  UNION ALL SELECT * FROM {_SNAP})
SELECT 'out' AS direction, e.edge_type, e.dst_id AS neighbor_id, e.dst_type AS neighbor_type, n.label AS neighbor_label, e.as_of_date, e.amount_usd, e.share, e.properties
FROM e JOIN {{kg}}.nodes n ON n.node_id = e.dst_id WHERE e.src_id = p_node_id
UNION ALL
SELECT 'in', e.edge_type, e.src_id, e.src_type, n.label, e.as_of_date, e.amount_usd, e.share, e.properties
FROM e JOIN {{kg}}.nodes n ON n.node_id = e.src_id WHERE e.dst_id = p_node_id""",
        competency_questions=("What is connected to fund F001?", "Which funds lend to borrower B0010?"),
    ),
    GraphFunction(
        name="lp_look_through",
        description="An investor's look-through exposure: investor -> fund (stake) -> portfolio company or borrower, with the investor's share of each asset in USD, plus sector, country and sponsor of the asset.",
        params=(("investor_id", "STRING", "investor id, e.g. LP001"), ("as_of", "DATE", "as-of date")),
        returns="investor_id STRING, fund_id STRING, fund_name STRING, stake_share DOUBLE, asset_id STRING, asset_type STRING, asset_name STRING, relation STRING, asset_value_usd DOUBLE, look_through_usd DOUBLE, sector STRING, country_code STRING, sponsor STRING",
        body=f"""
WITH snap AS {_SNAP},
stake AS (SELECT src_id, dst_id AS fund_node, share FROM snap WHERE edge_type = 'HAS_STAKE_IN' AND src_id = concat('Investor:', p_investor_id)),
asset AS (SELECT src_id AS fund_node, dst_id AS asset_node, edge_type, amount_usd FROM snap WHERE edge_type IN ('INVESTED_IN', 'LENDS_TO')),
attr AS (
  SELECT src_id, max(CASE WHEN edge_type = 'IN_SECTOR' THEN dst_id END) AS sector_node,
         max(CASE WHEN edge_type = 'LOCATED_IN' THEN dst_id END) AS country_node,
         max(CASE WHEN edge_type = 'SPONSORED_BY' THEN dst_id END) AS sponsor_node
  FROM {{kg}}.edges WHERE edge_type IN ('IN_SECTOR', 'LOCATED_IN', 'SPONSORED_BY') GROUP BY src_id)
SELECT p_investor_id AS investor_id, f.node_key AS fund_id, f.label AS fund_name, s.share AS stake_share,
       a.node_key AS asset_id, a.node_type AS asset_type, a.label AS asset_name, x.edge_type AS relation,
       x.amount_usd AS asset_value_usd, x.amount_usd * s.share AS look_through_usd,
       substring_index(t.sector_node, ':', -1) AS sector, substring_index(t.country_node, ':', -1) AS country_code, sp.label AS sponsor
FROM stake s
JOIN asset x ON x.fund_node = s.fund_node
JOIN {{kg}}.nodes f ON f.node_id = s.fund_node
JOIN {{kg}}.nodes a ON a.node_id = x.asset_node
LEFT JOIN attr t ON t.src_id = x.asset_node
LEFT JOIN {{kg}}.nodes sp ON sp.node_id = t.sponsor_node""",
        competency_questions=("What is LP001's look-through exposure by sector?", "Which borrowers does LP002 indirectly lend to and through which funds?"),
    ),
    GraphFunction(
        name="sponsor_exposure",
        description="Credit exposure by private equity sponsor across all credit funds as of a date: borrowers, funds, fair value in USD, worst internal rating, and whether the sponsor is also one of our GPs (cross-strategy relationship).",
        params=(("as_of", "DATE", "as-of date"),),
        returns="sponsor STRING, borrowers BIGINT, funds BIGINT, exposure_usd DOUBLE, worst_rating INT, also_our_gp BOOLEAN",
        body=f"""
WITH snap AS {_SNAP},
lend AS (SELECT src_id AS fund_node, dst_id AS borrower_node, amount_usd, CAST(properties['worst_rating'] AS INT) AS worst_rating FROM snap WHERE edge_type = 'LENDS_TO'),
sp AS (SELECT src_id AS borrower_node, dst_id AS sponsor_node FROM {{kg}}.edges WHERE edge_type = 'SPONSORED_BY'),
gp AS (SELECT DISTINCT src_id AS sponsor_node FROM {{kg}}.edges WHERE edge_type = 'SAME_FIRM_AS')
SELECT n.label AS sponsor, count(DISTINCT l.borrower_node) AS borrowers, count(DISTINCT l.fund_node) AS funds,
       sum(l.amount_usd) AS exposure_usd, max(l.worst_rating) AS worst_rating, max(gp.sponsor_node IS NOT NULL) AS also_our_gp
FROM lend l JOIN sp ON sp.borrower_node = l.borrower_node
JOIN {{kg}}.nodes n ON n.node_id = sp.sponsor_node
LEFT JOIN gp ON gp.sponsor_node = sp.sponsor_node
GROUP BY n.label""",
        competency_questions=("Which sponsors are we most exposed to across credit funds?", "Is any sponsor of our borrowers also one of our GPs?"),
    ),
    GraphFunction(
        name="obligor_overlap",
        description="Obligors financed by more than one of our funds, and portfolio companies that are also borrowers (PE/credit overlap), as of a date.",
        params=(("as_of", "DATE", "as-of date"),),
        returns="overlap_type STRING, entity_id STRING, entity_name STRING, funds ARRAY<STRING>, exposure_usd DOUBLE",
        body=f"""
WITH snap AS {_SNAP},
lend AS (SELECT src_id, dst_id, amount_usd FROM snap WHERE edge_type = 'LENDS_TO'),
eq AS (SELECT src_id, dst_id, amount_usd FROM snap WHERE edge_type = 'INVESTED_IN')
SELECT 'MULTI_FUND_OBLIGOR' AS overlap_type, n.node_key AS entity_id, n.label AS entity_name,
       sort_array(collect_set(substring_index(l.src_id, ':', -1))) AS funds, sum(l.amount_usd) AS exposure_usd
FROM lend l JOIN {{kg}}.nodes n ON n.node_id = l.dst_id
GROUP BY n.node_key, n.label HAVING count(DISTINCT l.src_id) > 1
UNION ALL
SELECT 'EQUITY_AND_DEBT', c.node_key, c.label,
       sort_array(array_union(collect_set(substring_index(q.src_id, ':', -1)), collect_set(substring_index(l.src_id, ':', -1)))),
       sum(coalesce(q.amount_usd, 0)) + sum(coalesce(l.amount_usd, 0))
FROM {{kg}}.edges s
JOIN {{kg}}.nodes c ON c.node_id = s.src_id
LEFT JOIN eq q ON q.dst_id = s.src_id
LEFT JOIN lend l ON l.dst_id = s.dst_id
WHERE s.edge_type = 'SAME_ENTITY_AS'
GROUP BY c.node_key, c.label""",
        competency_questions=("Which obligors are financed by more than one fund?", "Do we hold equity and debt in the same company?"),
    ),
    GraphFunction(
        name="sector_exposure_by_lp",
        description="Look-through exposure of every investor to one sector (equity and credit) as of a date, ranked - e.g. which LPs are most affected by a shock to a sector.",
        params=(("sector", "STRING", "sector name, e.g. Technology"), ("as_of", "DATE", "as-of date")),
        returns="investor_id STRING, investor_name STRING, equity_usd DOUBLE, credit_usd DOUBLE, total_usd DOUBLE",
        body=f"""
WITH snap AS {_SNAP},
stake AS (SELECT src_id AS inv_node, dst_id AS fund_node, share FROM snap WHERE edge_type = 'HAS_STAKE_IN'),
asset AS (SELECT src_id AS fund_node, dst_id AS asset_node, edge_type, amount_usd FROM snap WHERE edge_type IN ('INVESTED_IN', 'LENDS_TO')),
sec AS (SELECT src_id AS asset_node FROM {{kg}}.edges WHERE edge_type = 'IN_SECTOR' AND dst_id = concat('Sector:', p_sector))
SELECT i.node_key AS investor_id, i.label AS investor_name,
       sum(CASE WHEN a.edge_type = 'INVESTED_IN' THEN a.amount_usd * s.share ELSE 0 END) AS equity_usd,
       sum(CASE WHEN a.edge_type = 'LENDS_TO' THEN a.amount_usd * s.share ELSE 0 END) AS credit_usd,
       sum(a.amount_usd * s.share) AS total_usd
FROM stake s JOIN asset a ON a.fund_node = s.fund_node JOIN sec ON sec.asset_node = a.asset_node
JOIN {{kg}}.nodes i ON i.node_id = s.inv_node
GROUP BY i.node_key, i.label""",
        competency_questions=("Which LPs are most exposed to Technology through all funds?",),
    ),
    GraphFunction(
        name="explain_column",
        description="Semantic lookup for agents: where a column / attribute appears in the canonical model, its glossary definition, unit, formula and code list.",
        params=(("column_name", "STRING", "column name, e.g. tvpi or seniority"),),
        returns="entity STRING, attribute STRING, definition STRING, unit STRING, formula STRING, vocabulary STRING, conformed_table STRING",
        body="""
SELECT substring_index(ha.src_id, ':', -1) AS entity, a.label AS attribute,
       t.properties['definition'] AS definition, t.properties['unit'] AS unit, t.properties['formula'] AS formula,
       substring_index(cb.dst_id, ':', -1) AS vocabulary, substring_index(ct.dst_id, ':', -1) AS conformed_table
FROM {kg}.nodes a
JOIN {kg}.edges ha ON ha.dst_id = a.node_id AND ha.edge_type = 'HAS_ATTRIBUTE'
LEFT JOIN {kg}.edges db ON db.src_id = a.node_id AND db.edge_type = 'DEFINED_BY'
LEFT JOIN {kg}.nodes t ON t.node_id = db.dst_id
LEFT JOIN {kg}.edges cb ON cb.src_id = a.node_id AND cb.edge_type = 'CODED_BY'
LEFT JOIN {kg}.edges ct ON ct.src_id = ha.src_id AND ct.edge_type = 'CONFORMS_TO'
WHERE a.node_type = 'Attribute' AND a.label = lower(p_column_name)""",
        competency_questions=("What does 'unfunded_commitment' mean and where is it stored?",),
    ),
]


def function(name: str) -> GraphFunction:
    return next(f for f in FUNCTIONS if f.name == name)


GP_INTERNAL_NODE_TYPES = ("Document",)  # board commentary / monitoring notes: GP staff only, never LPs


def secured_view_sql(kg: str, governance: str) -> list[str]:
    """Row-secured graph views used by every traversal function and agent tool.

    Two rules: investor nodes / edges only for entitled users (LP row security), and GP-internal node classes
    (board documents) only for GP staff (governance.gp_role() IS NOT NULL)."""
    vis = f"{governance}.investor_row_visible"
    internal = ", ".join(f"'{t}'" for t in GP_INTERNAL_NODE_TYPES)
    gp = f"{governance}.gp_role() IS NOT NULL"
    return [
        f"""CREATE OR REPLACE VIEW {kg}.nodes_secured
COMMENT 'Knowledge graph nodes with entitlements applied: investor nodes only for entitled users; GP-internal documents only for GP staff.'
AS SELECT * FROM {kg}.nodes
WHERE (node_type <> 'Investor' OR {vis}(node_key))
  AND (node_type NOT IN ({internal}) OR {gp})""",
        f"""CREATE OR REPLACE VIEW {kg}.edges_secured
COMMENT 'Knowledge graph edges with entitlements applied: edges touching an investor only for entitled users; edges touching GP-internal documents only for GP staff.'
AS SELECT * FROM {kg}.edges
WHERE (src_type <> 'Investor' OR {vis}(substring_index(src_id, ':', -1)))
  AND (dst_type <> 'Investor' OR {vis}(substring_index(dst_id, ':', -1)))
  AND ((src_type NOT IN ({internal}) AND dst_type NOT IN ({internal})) OR {gp})""",
    ]

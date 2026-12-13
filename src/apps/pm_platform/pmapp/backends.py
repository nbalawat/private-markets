"""Analytics backends: the same SQL runs on a Databricks SQL warehouse or on local DuckDB.

SQL is written against logical names ``{cons}.<view>`` / ``{sem}.<metric view>`` (and, for the explain API,
``{gold}.<mart>`` / ``{silver}.<table>``) and uses named
parameters ``:name`` (native parameters in the Databricks SQL connector, ``$name`` in DuckDB) -
never string-concatenated user input.
"""

from __future__ import annotations

import glob
import os
import re

import pandas as pd

from .config import Settings

_PARAM = re.compile(r"(?<![:\w]):([A-Za-z_]\w*)")


def in_clause(prefix: str, values) -> tuple[str, dict]:
    """``IN (:p0, :p1, ...)`` fragment + params for a list of values (empty list -> matches nothing)."""
    values = list(values)
    if not values:
        return "(NULL)", {}
    names = {f"{prefix}{i}": v for i, v in enumerate(values)}
    return "(" + ", ".join(f":{k}" for k in names) + ")", names


class AnalyticsBackend:
    name = "abstract"

    def __init__(self, s: Settings):
        self.s = s

    def render(self, sql: str) -> str:
        return (sql.replace("{cons}", self.s.consumption).replace("{sem}", self.s.semantic).replace("{gov}", self.s.governance)
                .replace("{kg}", self.s.kg).replace("{gold}", self.s.gold).replace("{silver}", self.s.silver))

    def query(self, sql: str, params: dict | None = None) -> pd.DataFrame:  # pragma: no cover - interface
        raise NotImplementedError

    def exists(self, logical_name: str) -> bool:
        try:
            self.query(f"SELECT 1 FROM {logical_name} LIMIT 1")
            return True
        except Exception:  # noqa: BLE001
            return False


class DatabricksSQLBackend(AnalyticsBackend):
    """SQL warehouse via databricks-sql-connector. With a user token (Databricks Apps on-behalf-of-user
    authorization) every query runs as the viewer, so Unity Catalog row filters / masks apply."""

    name = "databricks"

    def __init__(self, s: Settings, user_token: str | None):
        super().__init__(s)
        self.user_token = user_token

    def _connect(self):
        from databricks import sql
        from databricks.sdk.core import Config

        cfg = Config()
        kw = dict(server_hostname=cfg.host, http_path=f"/sql/1.0/warehouses/{self.s.warehouse_id}")
        if self.user_token:
            return sql.connect(access_token=self.user_token, **kw)
        return sql.connect(credentials_provider=lambda: cfg.authenticate, **kw)

    def query(self, sql: str, params: dict | None = None) -> pd.DataFrame:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(self.render(sql), parameters=params or None)
            return cur.fetchall_arrow().to_pandas()


# consumption / semantic object -> local parquet table (mirrors notebooks 10, 20, 30, 31, 40, 50)
LOCAL_TABLES = {
    "fund_performance": "gold.fund_performance_quarterly",
    "fund_gross_to_net": "gold.fund_gross_to_net",
    "fund_peer_ranking": "gold.fund_peer_ranking",
    "fund_nav_bridge": "gold.fund_nav_bridge_quarterly",
    "fund_jcurve": "gold.fund_cash_flow_jcurve",
    "firm_aum": "gold.firm_aum_quarterly",
    "deal_performance": "gold.investment_performance_current",
    "portfolio_company_kpis": "gold.portfolio_company_kpis_quarterly",
    "fund_portfolio_risk": "gold.fund_portfolio_risk",
    "fund_exposure": "gold.fund_exposure_quarterly",
    "loan_metrics": "gold.loan_metrics_quarterly",
    "credit_portfolio": "gold.credit_portfolio_quarterly",
    "credit_default_events": "gold.credit_default_events",
    "credit_vintage_loss_curve": "gold.credit_vintage_loss_curve",
    "credit_rating_migration": "gold.credit_rating_migration",
    "covenant_monitoring": "gold.covenant_monitoring",
    "credit_return_attribution": "gold.credit_return_attribution_quarterly",
    "nav_restatements": "gold.nav_restatement_analysis",
    "lp_fund_performance": "gold.lp_fund_performance_quarterly",
    "lp_portfolio_performance": "gold.lp_portfolio_performance_quarterly",
    "lp_look_through_exposure": "gold.lp_look_through_exposure",
    "lp_liquidity": "gold.lp_liquidity_quarterly",
    "lp_capital_account": "silver.fact_capital_account",
    "fund_cash_flow_forecast": "gold.fund_cash_flow_forecast",
    "lp_cash_flow_forecast": "gold.lp_cash_flow_forecast",
    "loan_pd_predictions": "gold.loan_pd_predictions",
    "dq_scorecard": "gold.dq_scorecard",
    "fund_commentary_drafts": "gold.fund_quarterly_commentary",
}
# knowledge graph (local: no UC row filter - the app scopes LP graph queries to the caller's investors)
LOCAL_KG = {"nodes": "kg.nodes", "edges": "kg.edges", "nodes_secured": "kg.nodes", "edges_secured": "kg.edges",
            "ontology_classes": "kg.ontology_classes", "ontology_relations": "kg.ontology_relations", "graph_quality": "kg.graph_quality"}
LOCAL_SOURCES = {"dim_investor": "silver.dim_investor", "dim_fund": "silver.dim_fund", "fact_commitment": "silver.fact_commitment",
                 "fact_investor_cash_flow": "silver.fact_investor_cash_flow"}
# derived consumption views, same definitions as notebooks/10_governance_and_consumption.py
LOCAL_VIEWS = {
    "investors": """SELECT investor_id, investor_name, investor_type, domicile_country, region, aum_band, relationship_manager,
                           tax_id, contact_email FROM src.dim_investor WHERE "__END_AT" IS NULL""",
    "lp_commitments": """SELECT c.investor_id, i.investor_name, c.fund_id, f.fund_name, f.strategy, f.sub_strategy, f.fund_currency,
                                c.commitment_date, c.commitment_amount, c.commitment_amount_usd, c.fee_discount_pct, c.is_gp_commitment
                         FROM src.fact_commitment c
                         JOIN (SELECT * FROM src.dim_fund WHERE "__END_AT" IS NULL) f ON f.fund_id = c.fund_id
                         JOIN (SELECT * FROM src.dim_investor WHERE "__END_AT" IS NULL) i ON i.investor_id = c.investor_id""",
    "lp_cash_flows": """SELECT investor_transaction_id, investor_id, fund_id, flow_date, direction, transaction_type, transaction_subtype,
                               amount, currency, contribution, distribution, contribution_usd, distribution_usd
                        FROM src.fact_investor_cash_flow""",
}


class LocalDuckDBBackend(AnalyticsBackend):
    name = "local"

    def __init__(self, s: Settings):
        super().__init__(s)
        import duckdb

        self.con = duckdb.connect()
        for schema in ("consumption", "semantic", "src", "kg", "gold", "silver"):
            self.con.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
        # Spark SQL functions used by shared SQL (knowledge-graph functions) that DuckDB names differently
        for macro in ("substring_index(s, d, n) AS CASE WHEN n < 0 THEN split_part(s, d, len(string_split(s, d))) ELSE split_part(s, d, 1) END",
                      "collect_set(x) AS list_distinct(list(x))", "sort_array(x) AS list_sort(x)", "array_union(a, b) AS list_distinct(list_concat(a, b))"):
            self.con.execute(f"CREATE OR REPLACE MACRO {macro}")
        self.available: set[str] = set()
        for name, table in {**LOCAL_TABLES, **{f"__src_{k}": v for k, v in LOCAL_SOURCES.items()}}.items():
            schema, t = table.split(".")
            files = glob.glob(os.path.join(s.local_warehouse, f"{schema}.db", t, "**", "*.parquet"), recursive=True)
            if not files:
                continue
            target = f"src.{name[6:]}" if name.startswith("__src_") else f"consumption.{name}"
            self.con.execute(f"CREATE OR REPLACE VIEW {target} AS SELECT * FROM read_parquet({files!r}, union_by_name=true)")
            self.available.add(target)
        for name, table in LOCAL_KG.items():
            schema, t = table.split(".")
            files = glob.glob(os.path.join(s.local_warehouse, f"{schema}.db", t, "**", "*.parquet"), recursive=True)
            if files:
                self.con.execute(f"CREATE OR REPLACE VIEW kg.{name} AS SELECT * FROM read_parquet({files!r}, union_by_name=true)")
                self.available.add(f"kg.{name}")
        # every gold mart and silver table as gold.<t> / silver.<t> (the explain API reads them like UC tables)
        for schema in ("gold", "silver"):
            for d in sorted(glob.glob(os.path.join(s.local_warehouse, f"{schema}.db", "*"))):
                files = glob.glob(os.path.join(d, "**", "*.parquet"), recursive=True)
                if files and os.path.isdir(d):
                    t = os.path.basename(d)
                    self.con.execute(f"CREATE OR REPLACE VIEW {schema}.{t} AS SELECT * FROM read_parquet({files!r}, union_by_name=true)")
                    self.available.add(f"{schema}.{t}")
        for name, sql in LOCAL_VIEWS.items():
            try:
                self.con.execute(f"CREATE OR REPLACE VIEW consumption.{name} AS {sql}")
                self.available.add(f"consumption.{name}")
            except Exception:  # noqa: BLE001
                pass

    def query(self, sql: str, params: dict | None = None) -> pd.DataFrame:
        rendered = _PARAM.sub(r"$\1", self.render(sql))
        cur = self.con.cursor()
        return cur.execute(rendered, params or {}).df() if params else cur.execute(rendered).df()

    def exists(self, logical_name: str) -> bool:
        return self.render(logical_name) in self.available


_LOCAL: dict[str, LocalDuckDBBackend] = {}


def make_backend(s: Settings, user_token: str | None = None) -> AnalyticsBackend:
    """Databricks: a backend per request (on behalf of the signed-in user). Local: one shared DuckDB catalog."""
    if not s.is_local:
        return DatabricksSQLBackend(s, user_token)
    if s.local_warehouse not in _LOCAL:
        _LOCAL[s.local_warehouse] = LocalDuckDBBackend(s)
    return _LOCAL[s.local_warehouse]

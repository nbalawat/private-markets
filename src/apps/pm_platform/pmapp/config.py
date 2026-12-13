"""Runtime settings for the Private Markets platform apps (LP portal + GP workbench).

The same code runs in two modes:
* ``databricks`` - deployed as Databricks Apps (FastAPI + React): analytics from a SQL warehouse (on behalf of the
  signed-in user), workflows in Lakebase Postgres, Genie and AI Functions available.
* ``local`` - developer / demo mode: analytics from the locally built lakehouse
  (``.local_warehouse`` parquet via DuckDB), workflows in SQLite, demo users in the sidebar.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache

_REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))


@dataclass(frozen=True)
class Settings:
    mode: str
    catalog: str
    warehouse_id: str | None
    genie_space_id: str | None
    serving_model: str
    ops_schema: str
    local_warehouse: str
    local_ops_db: str
    use_lakebase_snapshot: bool
    experience: str  # lp | gp | all - which experience this deployment serves

    @property
    def is_local(self) -> bool:
        return self.mode == "local"

    @property
    def consumption(self) -> str:
        return "consumption" if self.is_local else f"{self.catalog}.consumption"

    @property
    def semantic(self) -> str:
        return "semantic" if self.is_local else f"{self.catalog}.semantic"

    @property
    def kg(self) -> str:
        return "kg" if self.is_local else f"{self.catalog}.kg"

    @property
    def gold(self) -> str:
        """Gold marts (read by the explain API to show the exact stored value)."""
        return "gold" if self.is_local else f"{self.catalog}.{os.getenv('PM_GOLD_SCHEMA', 'gold')}"

    @property
    def silver(self) -> str:
        """Conformed silver (read by the explain API for the input rows and their canonical lineage)."""
        return "silver" if self.is_local else f"{self.catalog}.{os.getenv('PM_SILVER_SCHEMA', 'silver')}"

    @property
    def governance(self) -> str:
        return f"{self.catalog}.governance"


@lru_cache(maxsize=1)
def settings() -> Settings:
    mode = os.getenv("PM_APP_MODE") or ("databricks" if os.getenv("DATABRICKS_APP_NAME") else "local")
    return Settings(
        mode=mode,
        catalog=os.getenv("PM_CATALOG", "private_markets_dev"),
        warehouse_id=os.getenv("DATABRICKS_WAREHOUSE_ID"),
        genie_space_id=os.getenv("PM_GENIE_SPACE_ID") or None,
        serving_model=os.getenv("PM_SERVING_MODEL", "databricks-claude-sonnet-4-5"),
        ops_schema=os.getenv("PM_OPS_SCHEMA", "pm_ops"),
        local_warehouse=os.getenv("PM_LOCAL_WAREHOUSE", os.path.join(_REPO, ".local_warehouse")),
        local_ops_db=os.getenv("PM_LOCAL_OPS_DB", os.path.join(_REPO, ".local_warehouse", "pm_ops.sqlite")),
        use_lakebase_snapshot=os.getenv("PM_USE_LAKEBASE_SNAPSHOT", "false").lower() == "true",
        experience=os.getenv("PM_EXPERIENCE", "all").lower(),
    )

"""Copy the calculation engine modules the explain API recomputes with into the app bundle.

The Databricks App bundle (src/apps/pm_platform) does not ship src/pm_analytics, so the modules whose
formulas produce the gold metrics are vendored *verbatim* into ``server/engine``. tests/test_explain.py
fails when a copy differs from its original; run this tool after changing pm_analytics:

    python tools/sync_app_engine.py
"""

from __future__ import annotations

import os
import shutil

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SRC = os.path.join(ROOT, "src", "pm_analytics")
DST = os.path.join(ROOT, "src", "apps", "pm_platform", "server", "engine")
MODULES = ("cashflows.py", "pme.py", "fund_metrics.py", "credit.py", "value_creation.py")
INIT = '"""Verbatim copies of pm_analytics engine modules (synced by tools/sync_app_engine.py; do not edit here)."""\n'


def main() -> None:
    os.makedirs(DST, exist_ok=True)
    with open(os.path.join(DST, "__init__.py"), "w") as fh:
        fh.write(INIT)
    for m in MODULES:
        shutil.copyfile(os.path.join(SRC, m), os.path.join(DST, m))
        print("synced", m)


if __name__ == "__main__":
    main()

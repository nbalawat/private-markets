"""Build / refresh the metric registry: model/metrics.yaml.

The registry is the product's catalogue of calculations ("the secret sauce"): one entry per metric with its
definition / unit / formula (from the glossary - never duplicated), the gold tables and grains that carry it,
the industry standard it follows, its tier, the automated tests that verify it, and the LP / GP surfaces
that show it.

    python tools/build_metric_registry.py [--warehouse .local_warehouse]

Derived fields (tables, kind, definition, surfaces, tests) are recomputed on every run. Curated fields
(tier, notes, owner, standard_override) survive re-runs: edit them in model/metrics.yaml. tests/test_metric_registry.py
fails when a gold metric is unregistered or a headline metric has no verification test.
"""

from __future__ import annotations

import argparse
import glob
import os
import re
import sys

import duckdb
import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from pm_canonical import load_model  # noqa: E402

OUT = os.path.join(ROOT, "model", "metrics.yaml")
NUMERIC = ("DOUBLE", "FLOAT", "DECIMAL", "BIGINT", "INTEGER", "BOOLEAN", "SMALLINT", "TINYINT")
NOT_METRICS = {"vintage_year", "origination_vintage", "from_year", "model_version", "horizon_q", "fund_size"}
CURATED = ("tier", "notes", "owner", "standard_override")  # standard is derived; set standard_override to pin one by hand

FAMILY = {
    "fund_performance_quarterly": "Fund net performance", "fund_gross_performance_quarterly": "Gross vs net",
    "fund_gross_to_net": "Gross vs net", "fund_peer_ranking": "Peer benchmarking", "fund_nav_bridge_quarterly": "NAV bridge",
    "fund_cash_flow_jcurve": "J-curve", "firm_aum_quarterly": "Firm AUM", "fund_portfolio_risk": "Portfolio risk & value creation",
    "fund_exposure_quarterly": "Exposure", "investment_performance_current": "Deal performance", "investment_performance_quarterly": "Deal performance",
    "portfolio_company_kpis_quarterly": "Portfolio company KPIs", "nav_restatement_analysis": "Valuation quality",
    "lp_fund_performance_quarterly": "LP performance", "lp_portfolio_performance_quarterly": "LP performance",
    "lp_liquidity_quarterly": "LP liquidity", "lp_look_through_exposure": "LP look-through", "lp_cash_flow_forecast": "Forecasting",
    "fund_cash_flow_forecast": "Forecasting", "loan_metrics_quarterly": "Loan analytics", "loan_performance_quarterly": "Loan analytics",
    "credit_portfolio_quarterly": "Credit portfolio", "credit_default_events": "Defaults & recoveries", "credit_vintage_loss_curve": "Defaults & recoveries",
    "credit_rating_migration": "Rating migration", "credit_return_attribution_quarterly": "Credit return attribution",
    "covenant_monitoring": "Covenant monitoring", "loan_pd_predictions": "Credit risk models", "dq_scorecard": "Data quality",
}

STANDARDS = [  # (regex on metric name, standard) - FIRST match wins, so specific rules precede generic ones
    (r"ks_pme", "Kaplan & Schoar (2005) public market equivalent"),
    (r"direct_alpha", "Gredil, Griffiths & Stucke (2014) Direct Alpha"),
    (r"ln_pme|irr_excess_vs_ln_pme", "Long & Nickels (1996) index comparison method"),
    (r"pme_plus", "Rouvinez (2003) PME+ (reported only when the scaling factor is within [0, 10])"),
    (r"index_irr_equivalent", "Contributions-only index IRR (platform-specific; not comparable with fund IRR after distributions)"),
    (r"percentile|quartile|vs_median|^peer_", "Vintage / strategy peer ranking: mid-rank percentile, linearly interpolated quartile boundaries"),
    (r"capital_duration", "Capital-weighted holding duration of the cash-flow stream (private markets 'duration', not fixed-income duration)"),
    (r"^(gross_)?(tvpi|dpi|rvpi|pic|moic|gross_moic|gross_dpi)$|^(paid_in|distributed|nav|total_value|commitment)$", "ILPA Performance Template; GIPS 2020 private market investments (multiples)"),
    (r"^unfunded", "ILPA remaining commitment: commitment - contributions + recallable distributions"),
    (r"(^|_)irr$|^irr_|realized_irr", "GIPS 2020 since-inception money-weighted return (XIRR, ACT/365); ILPA Performance Template"),
    (r"management_fees|fund_expenses|carr(y|ied)|fees_|total_cost", "ILPA Reporting Template (fees, expenses & carried interest)"),
    (r"modified_dietz", "GIPS 2020 day-weighted Modified Dietz time-weighted return"),
    (r"^(ytm|ytw|yield_to_3yr|all_in_yield|wa_ytm|wa_ytw|wa_yield)", "Fixed-income yield conventions (actual cash flows, quarterly compounding)"),
    (r"^current_yield", "Current yield: annual cash coupon / price"),
    (r"duration|wal", "Fixed-income duration / weighted-average life"),
    (r"^(pd_1y|lgd|ead|expected_loss|model_expected_loss|rating_based_pd)", "Expected loss EL = PD x LGD x EAD (Basel IRB structure; platform PD/LGD/CCF parameters per client)"),
    (r"non_accrual|default_rate|net_loss_rate|recovery|realized_lgd|cumulative_default|cumulative_net_loss", "Private credit loss reporting (cost / par basis; nominal, undiscounted recoveries)"),
    (r"leverage|interest_coverage|fixed_charge|ltv|loan_to_value", "Leveraged-finance credit statistics (EBITDA-based; credit-agreement definitions vary)"),
    (r"headroom|breach|waiver|early_warning", "Covenant compliance monitoring (credit agreement definitions)"),
    (r"hhi|concentration", "Herfindahl-Hirschman concentration index"),
    (r"^vc_", "EBITDA value-creation bridge (revenue growth, margin, multiple, deleveraging)"),
    (r"transition_probability", "Cohort rating-transition matrix"),
    (r"income_return|capital_return|total_gross_return", "Income / capital return attribution (PIK as non-cash income per GAAP / ILPA)"),
    (r"projected_|^contribution$|^distribution$", "Takahashi & Alexander (2002) cash-flow model"),
    (r"^(aum_usd|dry_powder_usd)$", "Platform AUM = NAV + unfunded commitments (management convention; NOT SEC Form ADV regulatory AUM, which uses gross assets)"),
    (r"^(loss_ratio|batting_average|home_run_rate|impaired_capital_share)$", "Deal dispersion statistics (cost-weighted loss ratio, hit rate)"),
    (r"distribution_to_call|unfunded_to_nav|net_cash_flow", "LP liquidity / pacing analysis (ILPA capital-call and distribution reporting)"),
    (r"look_through", "Look-through exposure: LP share of fund x holding value (ILPA portfolio company metrics template)"),
    (r"ebitda_margin|revenue_growth|ebitda_growth|rule_of_40|cagr|multiple_change|ev_to_|capex_intensity|revenue_per_employee", "Portfolio company operating KPIs (ILPA portfolio company metrics template)"),
    (r"^value_gain$|^net_gain$", "Unrealised + realised gain on cost (ILPA Performance Template)"),
    (r"model_pd_4q", "Gradient-boosted 4-quarter default model, calibrated probability (MLflow champion)"),
    (r"^wa_|^pct_", "Par-weighted portfolio average of loan-level metrics"),
]

HEADLINE = {
    "irr", "tvpi", "dpi", "rvpi", "pic", "paid_in", "distributed", "nav", "unfunded", "total_value", "ks_pme", "direct_alpha",
    "ln_pme_irr", "pme_plus_irr", "gross_irr", "gross_moic", "irr_gross_net_spread", "irr_quartile", "tvpi_quartile",
    "quarterly_net_return_modified_dietz", "loss_ratio", "batting_average", "nav_hhi", "value_gain",
    "wa_all_in_yield_at_par", "wa_ytm", "wa_spread_bps", "wa_net_leverage", "wa_interest_coverage", "non_accrual_rate_cost",
    "default_rate_ltm", "net_loss_rate_ltm", "expected_loss_rate", "top10_obligor_concentration", "obligor_hhi", "ytm", "ytw",
    "expected_loss_1y", "min_covenant_headroom", "headroom_pct", "recovery_rate", "transition_probability", "total_gross_return",
    "distribution_to_call_ratio_ltm", "unfunded_to_nav_ratio", "look_through_value_usd", "aum_usd", "dry_powder_usd",
    "revenue_growth_yoy", "ebitda_margin", "multiple_change_since_entry", "model_pd_4q", "cumulative_default_rate",
}


TIME_SERIES_TABLES = re.compile(r"_quarterly$|jcurve|loss_curve|forecast|nav_bridge|rating_migration|restatement")
COMPARISONS = [  # (regex, comparison basis)
    (r"peer|percentile|quartile|vs_median", "vs peers"),
    (r"pme|direct_alpha|index_irr|excess_vs", "vs public markets"),
    (r"gross_net|gross_|^net_irr$|^net_tvpi$|fees_pct|total_cost_pct", "gross vs net"),
    (r"qoq|yoy|_change|change_|prev_|_4q_ago|downgrade|since_entry|vs_entry|_prior_year|growth|cagr|expansion", "over time"),
    (r"headroom|breach|early_warning|covenant", "vs covenant"),
    (r"estimate_vs|restat|days_to_final", "estimate vs final"),
    (r"spread_to|spread_bps|spread_duration", "vs reference rate"),
    (r"transition_probability|migration", "rating transition"),
    (r"concentration|hhi|largest_|weight$", "vs portfolio total"),
    (r"^vc_", "value-creation attribution"),
]


def gold_columns(wh: str) -> dict[str, list[tuple[str, str]]]:
    con = duckdb.connect()
    out = {}
    for d in sorted(glob.glob(os.path.join(wh, "gold.db", "*"))):
        cols = con.sql(f"DESCRIBE SELECT * FROM read_parquet('{d}/**/*.parquet')").fetchall()
        out[os.path.basename(d)] = [(c[0], c[1]) for c in cols]
    return out


def _token(name: str) -> re.Pattern:
    return re.compile(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])")


def test_evidence(test_files: list[str], golden_files: list[str]) -> dict[str, str]:
    """Map each test function ("tests/test_x.py::test_f") to the text it asserts on: its own source, its decorators
    (parametrize tables) and the module-level constants it references. Golden-dataset expectations are attributed to
    the golden test functions that load them."""
    import ast

    golden_text = "\n".join(open(g).read() for g in golden_files)
    out = {}
    for path in test_files:
        src = open(path).read()
        tree = ast.parse(src)
        consts = {}
        for node in tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for t in targets:
                    if isinstance(t, ast.Name):
                        consts[t.id] = ast.get_source_segment(src, node) or ""
        funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
        for cls in (n for n in tree.body if isinstance(n, ast.ClassDef)):
            funcs += [m for m in cls.body if isinstance(m, ast.FunctionDef)]
        for fn in funcs:
            if not fn.name.startswith("test_"):
                continue
            text = "\n".join(ast.get_source_segment(src, d) or "" for d in fn.decorator_list) + "\n" + (ast.get_source_segment(src, fn) or "")
            used = {n.id for n in ast.walk(fn) for n in [n] if isinstance(n, ast.Name)} | {
                n.id for d in fn.decorator_list for n in ast.walk(d) if isinstance(n, ast.Name)}
            text += "\n".join(consts[u] for u in used if u in consts)
            if "golden" in os.path.basename(path) and "expected" in text:
                text += "\n" + golden_text
            out[f"{os.path.relpath(path, ROOT)}::{fn.name}"] = text
    return out


def junit_results(path: str | None) -> dict[str, list[tuple[str, bool]]]:
    """function key -> [(case id, passed)]; xfail / skip / failure / error are not passes."""
    import xml.etree.ElementTree as ET

    res: dict[str, list[tuple[str, bool]]] = {}
    if not path or not os.path.exists(path):
        return res
    for tc in ET.parse(path).getroot().iter("testcase"):
        mod = tc.get("classname", "").split(".")
        file = "/".join(m for m in mod if m.startswith("test") or m == "tests")
        file = file if file.endswith(".py") else file + ".py"
        name = tc.get("name", "")
        fn, _, case = name.partition("[")
        passed = not any(ch.tag in ("failure", "error", "skipped") for ch in tc)
        res.setdefault(f"{file}::{fn}", []).append((case.rstrip("]"), passed))
    return res


def verified_by(name: str, evidence: dict[str, str], results: dict, all_metrics: set[str]) -> list[str]:
    """Tests that name the metric and PASSED in the recorded run. For parametrized tests whose case ids carry metric
    names, only the cases for this metric count."""
    pat, out = _token(name), []
    for key, text in evidence.items():
        if not pat.search(text) or key not in results:
            continue
        cases = results[key]
        tagged = [(c, ok) for c, ok in cases if any(_token(m).search(c) for m in all_metrics)]
        relevant = [(c, ok) for c, ok in tagged if pat.search(c)] if tagged else cases
        if relevant and all(ok for _, ok in relevant):
            out.append(key)
    return sorted(out)


def word_hits(name: str, paths: list[str]) -> list[str]:
    pat = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])")
    return sorted({os.path.relpath(p, ROOT) for p in paths if pat.search(open(p, errors="ignore").read())})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--warehouse", default=os.environ.get("PM_WAREHOUSE", os.path.join(ROOT, ".local_warehouse")))
    ap.add_argument("--junit", default=os.environ.get("PM_JUNIT"), help="pytest --junitxml of the latest full run; a metric is verified only by tests that passed in it")
    a = ap.parse_args()
    model = load_model()
    canonical_cols = {c.name for e in model.entities.values() for c in e.columns}
    existing = {}
    if os.path.exists(OUT):
        existing = {m["metric"]: m for m in (yaml.safe_load(open(OUT)) or {}).get("metrics", [])}

    # verification evidence: test modules, reference helpers and golden-dataset expectations
    tests = sorted(glob.glob(os.path.join(ROOT, "tests", "test_*.py")) + glob.glob(os.path.join(ROOT, "tests", "golden", "expected*.yaml")))
    api = sorted(glob.glob(os.path.join(ROOT, "src/apps/pm_platform/server/*.py")))
    ui = sorted(glob.glob(os.path.join(ROOT, "src/apps/pm_platform/frontend/src/**/*.ts*"), recursive=True))
    sql = sorted(glob.glob(os.path.join(ROOT, "notebooks/20_*.py")) + glob.glob(os.path.join(ROOT, "src/genie/*")))

    evidence = test_evidence(sorted(glob.glob(os.path.join(ROOT, "tests", "test_*.py"))), sorted(glob.glob(os.path.join(ROOT, "tests", "golden", "expected*.yaml"))))
    results = junit_results(a.junit)
    if not results:
        print("WARNING: no --junit results: every metric will be unverified (verification requires a recorded passing test)")
    metrics: dict[str, dict] = {}
    for table, cols in gold_columns(a.warehouse).items():
        for col, typ in cols:
            if typ.split("(")[0] not in NUMERIC or col.endswith("_id") or col in NOT_METRICS or col.startswith("_"):
                continue
            m = metrics.setdefault(col, {"metric": col, "tables": [], "families": set()})
            m["tables"].append(table)
            m["families"].add(FAMILY.get(table, "Other"))

    entries = []
    for col, m in sorted(metrics.items()):
        d = model.define(col) or {}
        std = next((s for rx, s in STANDARDS if re.search(rx, col)), None)
        if col.startswith(("is_", "had_")) or col.endswith("_flag"):
            kind = "flag"
        elif col in canonical_cols:
            kind = "input"  # carried from the canonical model, not calculated in gold
        else:
            kind = "analytic" if (d.get("formula") or std) else "aggregate"  # aggregate = sum / count / balance roll-forward
        e = {
            "metric": col,
            "family": sorted(m["families"])[0] if len(m["families"]) == 1 else sorted(m["families"]),
            "kind": kind,
            "tier": "headline" if col in HEADLINE else ("supporting" if kind in ("analytic", "aggregate") else "context"),
            "definition": d.get("definition"),
            "unit": d.get("unit"),
            "formula": d.get("formula"),
            "standard": std,
            "gold_tables": sorted(m["tables"]),
            "temporal": "time_series" if any(TIME_SERIES_TABLES.search(t) for t in m["tables"]) else "point_in_time",
            "comparison": next((b for rx, b in COMPARISONS if re.search(rx, col)), None),
            "verified_by": verified_by(col, evidence, results, set(metrics)),
            "surfaces": {"api": word_hits(col, api), "ui": word_hits(col, ui), "semantic": word_hits(col, sql)},
        }
        if existing.get(col, {}).get("standard_override"):
            e["standard"] = existing[col]["standard_override"]
        for k in CURATED:  # human edits win
            if k in existing.get(col, {}) and existing[col][k] is not None and existing[col].get(f"_{k}_curated", True):
                if existing[col][k] != e.get(k):
                    e[k] = existing[col][k]
        entries.append(e)

    summary = {
        "metrics": len(entries),
        "analytic": sum(e["kind"] == "analytic" for e in entries),
        "aggregate": sum(e["kind"] == "aggregate" for e in entries),
        "headline": sum(e["tier"] == "headline" for e in entries),
        "headline_verified": sum(e["tier"] == "headline" and bool(e["verified_by"]) for e in entries),
        "analytic_verified": sum(e["kind"] == "analytic" and bool(e["verified_by"]) for e in entries),
        "on_api": sum(bool(e["surfaces"]["api"]) for e in entries),
        "on_ui": sum(bool(e["surfaces"]["ui"]) for e in entries),
        "gold_tables": len({t for e in entries for t in e["gold_tables"]}),
        "time_series": sum(e["temporal"] == "time_series" for e in entries),
        "comparison": sum(bool(e["comparison"]) for e in entries),
        "by_family": dict(sorted(__import__("collections").Counter(e["family"] if isinstance(e["family"], str) else e["family"][0] for e in entries).items())),
    }
    header = ("# Metric registry - generated by tools/build_metric_registry.py from gold schemas + model/glossary.yaml.\n"
              "# Edit only curated fields (tier, notes, owner, standard_override); everything else is recomputed.\n"
              "# verified_by = test functions that assert on the metric AND passed in the recorded run (--junit).\n")
    with open(OUT, "w") as f:
        f.write(header)
        yaml.safe_dump({"version": 1, "summary": summary, "metrics": entries}, f, sort_keys=False, width=140, allow_unicode=True)
    print(summary)


if __name__ == "__main__":
    main()

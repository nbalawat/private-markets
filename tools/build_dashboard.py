"""Generate the AI/BI (Lakeview) dashboard definition from a compact Python spec.

    python tools/build_dashboard.py  ->  src/dashboards/private_markets_performance.lvdash.json

Datasets use schema-qualified names (``consumption.*``); the bundle's dashboard resource sets
``dataset_catalog`` per target, so the same file works in dev and prod.
"""

from __future__ import annotations

import json
import os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
OUT = os.path.join(ROOT, "src/dashboards/private_markets_performance.lvdash.json")



def latest_per_fund(sql: str) -> str:
    """Portable 'latest row per fund' (no QUALIFY, so the SQL is also testable on OSS Spark)."""
    select, rest = sql.split(" FROM ", 1)
    return f"SELECT * FROM ({select}, row_number() OVER (PARTITION BY fund_id ORDER BY as_of_date DESC) AS _rn FROM {rest}) t WHERE _rn = 1"

DATASETS = {
    "aum": ("Firm AUM by strategy", "SELECT as_of_date, strategy, sub_strategy, nav_usd, dry_powder_usd, aum_usd, commitments_usd, fund_count FROM consumption.firm_aum"),
    "fund_latest": (
        "Latest fund performance",
        "SELECT fund_id, fund_name, strategy, sub_strategy, vintage_year, fund_status, as_of_date, commitment, paid_in, distributed, nav, unfunded, "
        "irr * 100 AS net_irr_pct, tvpi, dpi, rvpi, ks_pme, direct_alpha * 100 AS direct_alpha_pct, pme_plus_irr * 100 AS pme_plus_irr_pct "
        f"FROM consumption.fund_performance WHERE currency_basis = 'LOCAL' AND benchmark_code = primary_benchmark",
    ),
    "firm_latest_usd": (
        "Latest fund position in USD",
        "SELECT fund_id, nav, unfunded, paid_in, distributed FROM consumption.fund_performance "
        f"WHERE currency_basis = 'USD' AND benchmark_code = 'GLOBAL_EQUITY_TR'",
    ),
    "fund_ts": (
        "Fund performance time series",
        "SELECT fund_name, sub_strategy, as_of_date, irr * 100 AS net_irr_pct, tvpi, dpi, ks_pme FROM consumption.fund_performance "
        "WHERE currency_basis = 'LOCAL' AND benchmark_code = primary_benchmark",
    ),
    "g2n": (
        "Gross to net",
        f"SELECT fund_id, fund_name, as_of_date, gross_irr * 100 AS gross_irr_pct, net_irr * 100 AS net_irr_pct, irr_gross_net_spread * 100 AS spread_pct, gross_moic, net_tvpi, total_carry, cumulative_management_fees FROM consumption.fund_gross_to_net",
    ),
    "peers": ("Peer ranking", f"SELECT fund_id, fund_name, as_of_date, irr * 100 AS irr_pct, peer_irr_median * 100 AS peer_median_pct, peer_irr_upper_quartile * 100 AS peer_uq_pct, irr_quartile, tvpi_quartile FROM consumption.fund_peer_ranking"),
    "jcurve": ("J-curves", "SELECT fund_name, fund_age_quarters, cum_net_cash_flow_pct * 100 AS cum_net_cash_flow_pct FROM consumption.fund_jcurve"),
    "deals": (
        "Deal performance",
        "SELECT fund_name, company_name, sector, region, realization_status, investment_date, holding_period_years, invested_capital, total_value, gross_moic, gross_irr * 100 AS gross_irr_pct, "
        "vc_revenue_growth, vc_margin_expansion, vc_multiple_expansion, vc_deleveraging, vc_other FROM consumption.deal_performance",
    ),
    "vc_bridge": (
        "Value creation bridge (all deals)",
        "SELECT driver, sum(amount) / 1e6 AS amount_mm FROM consumption.deal_performance "
        "LATERAL VIEW stack(5, 'Revenue growth', vc_revenue_growth, 'Margin expansion', vc_margin_expansion, 'Multiple expansion', vc_multiple_expansion, 'Deleveraging', vc_deleveraging, 'Other', vc_other) s AS driver, amount GROUP BY driver",
    ),
    "credit": (
        "Credit portfolio",
        "SELECT fund_name, as_of_date, open_loan_count, par_outstanding, fair_value, wa_spread_bps, wa_ytm * 100 AS wa_ytm_pct, wa_net_leverage, wa_interest_coverage, wa_ltv * 100 AS wa_ltv_pct, "
        "non_accrual_rate_cost * 100 AS non_accrual_pct, watchlist_rate * 100 AS watchlist_pct, default_rate_ltm * 100 AS default_rate_ltm_pct, expected_loss_rate * 100 AS el_rate_pct FROM consumption.credit_portfolio",
    ),
    "covenants": (
        "Covenant early warning",
        "SELECT borrower_name, fund_id, covenant_type, threshold, actual_value, headroom_pct * 100 AS headroom_pct, headroom_change * 100 AS headroom_change_pct, breaches_last_4, waivers_last_4, early_warning, test_date "
        "FROM consumption.covenant_monitoring WHERE early_warning OR is_breach ORDER BY headroom_pct",
    ),
    "loss_curve": ("Vintage loss curves", "SELECT concat(sub_strategy, ' ', origination_vintage) AS cohort, quarters_since_origination, cumulative_default_rate * 100 AS cumulative_default_rate_pct FROM consumption.credit_vintage_loss_curve"),
}

LATEST_DATASETS = {"fund_latest", "firm_latest_usd", "g2n", "peers"}


def q(dataset, fields, disaggregated=False):
    return [{"name": "main_query", "query": {"datasetName": dataset, "fields": [{"name": n, "expression": e} for n, e in fields], "disaggregated": disaggregated}}]


def counter(name, dataset, expr, title, x, y, w=2, h=3):
    return {
        "widget": {
            "name": name,
            "queries": q(dataset, [("value", expr)]),
            "spec": {"version": 2, "widgetType": "counter", "encodings": {"value": {"fieldName": "value", "displayName": title}}, "frame": {"showTitle": True, "title": title}},
        },
        "position": {"x": x, "y": y, "width": w, "height": h},
    }


def chart(name, kind, dataset, xf, yf, title, x, y, w=3, h=6, color=None, x_type="categorical", y_agg=None):
    fields = [(xf, f"`{xf}`")]
    yname = yf if not y_agg else f"{y_agg}({yf})"
    fields.append((yname, f"{y_agg.upper()}(`{yf}`)" if y_agg else f"`{yf}`"))
    enc = {"x": {"fieldName": xf, "scale": {"type": x_type}, "displayName": xf}, "y": {"fieldName": yname, "scale": {"type": "quantitative"}, "displayName": yf}}
    if color:
        fields.append((color, f"`{color}`"))
        enc["color"] = {"fieldName": color, "scale": {"type": "categorical"}, "displayName": color}
    return {
        "widget": {
            "name": name,
            "queries": q(dataset, fields, disaggregated=y_agg is None),
            "spec": {"version": 3, "widgetType": kind, "encodings": enc, "frame": {"showTitle": True, "title": title}},
        },
        "position": {"x": x, "y": y, "width": w, "height": h},
    }


def table(name, dataset, cols, title, x, y, w=6, h=7):
    return {
        "widget": {
            "name": name,
            "queries": q(dataset, [(c, f"`{c}`") for c in cols], disaggregated=True),
            "spec": {
                "version": 1,
                "widgetType": "table",
                "encodings": {"columns": [{"fieldName": c, "displayName": c, "type": "string" if c.endswith("name") or c in ("sector", "region") else "float", "displayAs": "string" if c.endswith("name") else "number", "visible": True, "order": i} for i, c in enumerate(cols)]},
                "frame": {"showTitle": True, "title": title},
            },
        },
        "position": {"x": x, "y": y, "width": w, "height": h},
    }


def text(name, md, x, y, w=6, h=2):
    return {"widget": {"name": name, "multilineTextboxSpec": {"lines": [md]}}, "position": {"x": x, "y": y, "width": w, "height": h}}


PAGES = [
    (
        "overview",
        "Firm overview",
        [
            text("t0", "# Private Markets Performance\nFirm-wide AUM, NAV and dry powder (USD). All metrics computed in the gold layer by the `pm_analytics` engine.", 0, 0),
            counter("c_aum", "firm_latest_usd", "SUM(`nav`)", "NAV (USD, latest)", 0, 2),
            counter("c_unf", "firm_latest_usd", "SUM(`unfunded`)", "Unfunded commitments (USD)", 2, 2),
            counter("c_tvpi", "firm_latest_usd", "(SUM(`distributed`) + SUM(`nav`)) / SUM(`paid_in`)", "Pooled TVPI", 4, 2),
            chart("b_aum", "bar", "aum", "as_of_date", "aum_usd", "AUM (NAV + dry powder) by strategy, USD", 0, 5, w=6, color="strategy", x_type="temporal", y_agg="sum"),
            chart("b_nav_sub", "bar", "aum", "sub_strategy", "nav_usd", "NAV by sub-strategy (all quarters summed - filter a date)", 0, 11, w=6, y_agg="sum"),
        ],
    ),
    (
        "funds",
        "Fund performance",
        [
            table("t_funds", "fund_latest", ["fund_name", "sub_strategy", "vintage_year", "as_of_date", "net_irr_pct", "tvpi", "dpi", "rvpi", "ks_pme", "direct_alpha_pct", "pme_plus_irr_pct"], "Latest net performance & PME", 0, 0),
            chart("l_irr", "line", "fund_ts", "as_of_date", "net_irr_pct", "Net IRR since inception (%)", 0, 7, w=3, color="fund_name", x_type="temporal"),
            chart("l_tvpi", "line", "fund_ts", "as_of_date", "tvpi", "TVPI over time", 3, 7, w=3, color="fund_name", x_type="temporal"),
            chart("l_j", "line", "jcurve", "fund_age_quarters", "cum_net_cash_flow_pct", "J-curve: cumulative net cash flow % of commitment", 0, 13, w=6, color="fund_name", x_type="quantitative"),
            table("t_g2n", "g2n", ["fund_name", "gross_irr_pct", "net_irr_pct", "spread_pct", "gross_moic", "net_tvpi", "total_carry", "cumulative_management_fees"], "Gross-to-net", 0, 19, h=6),
            table("t_peer", "peers", ["fund_name", "as_of_date", "irr_pct", "peer_median_pct", "peer_uq_pct", "irr_quartile", "tvpi_quartile"], "Peer quartiles", 0, 25, h=6),
        ],
    ),
    (
        "deals",
        "Deals & value creation",
        [
            chart("b_vc", "bar", "vc_bridge", "driver", "amount_mm", "Equity value creation by driver (USD/EUR mm, all deals)", 0, 0, w=3),
            chart("b_moic_sector", "bar", "deals", "sector", "gross_moic", "Average gross MOIC by sector", 3, 0, w=3, y_agg="avg"),
            table("t_deals", "deals", ["fund_name", "company_name", "sector", "realization_status", "holding_period_years", "invested_capital", "total_value", "gross_moic", "gross_irr_pct"], "Deal ledger", 0, 6, h=9),
        ],
    ),
    (
        "credit",
        "Private credit",
        [
            chart("l_na", "line", "credit", "as_of_date", "non_accrual_pct", "Non-accrual rate (% of cost)", 0, 0, w=3, color="fund_name", x_type="temporal"),
            chart("l_spread", "line", "credit", "as_of_date", "wa_spread_bps", "Weighted average spread (bps)", 3, 0, w=3, color="fund_name", x_type="temporal"),
            chart("l_lev", "line", "credit", "as_of_date", "wa_net_leverage", "Weighted average net leverage (x)", 0, 6, w=3, color="fund_name", x_type="temporal"),
            chart("l_loss", "line", "loss_curve", "quarters_since_origination", "cumulative_default_rate_pct", "Vintage cumulative default rate (%)", 3, 6, w=3, color="cohort", x_type="quantitative"),
            table("t_cov", "covenants", ["borrower_name", "fund_id", "covenant_type", "threshold", "actual_value", "headroom_pct", "headroom_change_pct", "breaches_last_4"], "Covenant early warning", 0, 12, h=7),
        ],
    ),
]


def build() -> dict:
    return {
        "datasets": [{"name": k, "displayName": v[0], "queryLines": [latest_per_fund(v[1]) if k in LATEST_DATASETS else v[1]]} for k, v in DATASETS.items()],
        "pages": [{"name": n, "displayName": d, "pageType": "PAGE_TYPE_CANVAS", "layout": layout} for n, d, layout in PAGES],
    }


if __name__ == "__main__":
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as fh:
        json.dump(build(), fh, indent=2)
    print("wrote", OUT)

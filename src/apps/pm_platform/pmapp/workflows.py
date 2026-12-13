"""Business rules for GP <-> LP workflows (pure functions; unit-tested).

* Pro-rata allocation of capital calls / distributions to LPs, exact to the cent.
* Four-eyes control: whoever drafts a notice batch or commentary cannot approve it.
* Notice and quarterly-report text.
* Template fund commentary (used when AI Functions are unavailable).
"""

from __future__ import annotations

import math
from datetime import date

import numpy as np
import pandas as pd

NOTICE_TYPES = {"CAPITAL_CALL": "Capital call", "DISTRIBUTION": "Distribution", "QUARTERLY_REPORT": "Quarterly report"}
ALLOCATION_BASES = {"COMMITMENT": "commitment", "UNFUNDED": "unfunded", "PAID_IN": "paid_in"}
REQUEST_CATEGORIES = ["Reporting question", "Capital call / distribution", "Capital account", "Tax documents (K-1 etc.)",
                      "Transfer / secondary", "Banking or contact details change", "ESG / data request", "Other"]
REQUEST_STATUSES = ["OPEN", "IN_PROGRESS", "AWAITING_LP", "RESOLVED"]
CLOSE_STEPS = {"NAV_REVIEWED": "NAV reviewed & final", "DQ_REVIEWED": "Data quality controls reviewed",
               "COMMENTARY_APPROVED": "Commentary approved (four-eyes)", "REPORT_PUBLISHED": "Quarterly report published to LPs"}
CREDIT_ACTION_TYPES = {"NOTE": "Credit note", "ADD_TO_WATCHLIST": "Add to watchlist",
                       "RATING_OVERRIDE_PROPOSAL": "Propose rating override", "WAIVER_DECISION": "Covenant waiver decision"}


class WorkflowError(ValueError):
    """A business rule was violated; the message is safe to show to the user."""


def quarter_label(d) -> str:
    d = pd.Timestamp(d)
    return f"Q{(d.month - 1) // 3 + 1} {d.year}"


def allocate(total: float, lps: pd.DataFrame, basis: str, notice_type: str) -> tuple[pd.DataFrame, list[str]]:
    """Split ``total`` across LPs pro rata to ``basis`` using the largest-remainder method, so
    allocations are whole cents and sum *exactly* to the total.

    ``lps`` columns: investor_id, investor_name, commitment, paid_in, unfunded.
    Returns (allocations, warnings). Raises WorkflowError for invalid input.
    """
    if notice_type not in ("CAPITAL_CALL", "DISTRIBUTION"):
        raise WorkflowError("Only capital calls and distributions are allocated")
    if basis not in ALLOCATION_BASES:
        raise WorkflowError(f"Unknown allocation basis {basis}")
    if not (total and total > 0 and math.isfinite(total)):
        raise WorkflowError("Amount must be a positive number")
    col = ALLOCATION_BASES[basis]
    df = lps.copy()
    df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)
    df = df[df[col] > 0].reset_index(drop=True)
    if df.empty:
        raise WorkflowError(f"No LPs have a positive {col.replace('_', ' ')} in this fund")
    cents = int(round(total * 100))
    raw = df[col].to_numpy() / df[col].sum() * cents
    base = np.floor(raw).astype(np.int64)
    remainder = cents - int(base.sum())
    if remainder:
        frac = raw - base
        # largest fractional part first; ties broken deterministically by investor id
        order = np.lexsort((df["investor_id"].to_numpy(), -frac))
        base[order[:remainder]] += 1
    df["basis_amount"] = df[col]
    df["amount"] = base / 100.0
    df["share_of_total"] = df["amount"] / total
    df["unfunded_before"] = pd.to_numeric(df.get("unfunded", 0.0), errors="coerce").fillna(0.0)
    warnings: list[str] = []
    if notice_type == "CAPITAL_CALL":
        df["unfunded_after"] = df["unfunded_before"] - df["amount"]
        if total > df["unfunded_before"].sum() + 0.005:
            warnings.append(f"Call of {total:,.2f} exceeds total unfunded commitments of {df['unfunded_before'].sum():,.2f}.")
        for r in df[df["unfunded_after"] < -0.005].itertuples():
            warnings.append(f"{r.investor_name}: call {r.amount:,.2f} exceeds remaining unfunded {r.unfunded_before:,.2f}.")
    else:
        df["unfunded_after"] = df["unfunded_before"]
    keep = ["investor_id", "investor_name", "basis_amount", "unfunded_before", "amount", "share_of_total", "unfunded_after"]
    return df[keep].sort_values(["amount", "investor_id"], ascending=[False, True]).reset_index(drop=True), warnings


def require_four_eyes(creator: str, approver: str, what: str = "item") -> None:
    if (creator or "").strip().lower() == (approver or "").strip().lower():
        raise WorkflowError(f"Four-eyes control: the person who prepared this {what} cannot approve it.")


def require_status(current: str, allowed: tuple[str, ...], action: str) -> None:
    if current not in allowed:
        raise WorkflowError(f"Cannot {action} when status is {current} (allowed: {', '.join(allowed)}).")


def require_approver(can_approve: bool) -> None:
    if not can_approve:
        raise WorkflowError("Only Investor Relations or Admin users can approve or publish.")


def _money(x, ccy) -> str:
    return f"{ccy} {x:,.2f}"


def render_notice(batch: dict, alloc: dict, lp_metrics: dict | None = None) -> tuple[str, str]:
    """Title and body of the notice one LP receives."""
    t, fund, ccy = batch["notice_type"], batch["fund_name"], batch.get("currency") or ""
    eff = str(batch.get("effective_date") or "")[:10]
    due = str(batch.get("due_date") or "")[:10]
    if t == "CAPITAL_CALL":
        title = f"Capital call notice - {fund} - due {due}"
        body = (
            f"Dear {alloc['investor_name']},\n\nIn accordance with the Limited Partnership Agreement, {fund} is calling capital.\n\n"
            f"Your contribution: {_money(alloc['amount'], ccy)} (fund total {_money(batch['total_amount'], ccy)})\n"
            f"Due date: {due}\nPurpose: {batch.get('purpose') or '-'}\n"
            f"Unfunded commitment after this call: {_money(alloc.get('unfunded_before', 0) - alloc['amount'], ccy)}\n\n"
            "Please remit using the fund's standing payment instructions on file. We will never change payment "
            "instructions by email or through this portal - contact Investor Relations by phone to verify any change."
        )
    elif t == "DISTRIBUTION":
        title = f"Distribution notice - {fund} - {eff}"
        body = (
            f"Dear {alloc['investor_name']},\n\n{fund} is making a distribution.\n\n"
            f"Your distribution: {_money(alloc['amount'], ccy)} (fund total {_money(batch['total_amount'], ccy)})\n"
            f"Payment date: {eff}\nSource: {batch.get('purpose') or '-'}\n\n"
            "Proceeds will be paid to the bank account on file."
        )
    else:
        q = quarter_label(batch.get("as_of_date"))
        title = f"{q} quarterly report - {fund}"
        lines = [batch.get("body") or ""]
        if lp_metrics:
            lines += [
                "",
                f"Your position as of {str(batch.get('as_of_date'))[:10]}:",
                f"  Commitment {_money(lp_metrics.get('commitment', 0), ccy)} | Paid-in {_money(lp_metrics.get('paid_in', 0), ccy)} | "
                f"Distributions {_money(lp_metrics.get('distributed', 0), ccy)} | NAV {_money(lp_metrics.get('nav', 0), ccy)}",
                f"  Net IRR {fmt_pct(lp_metrics.get('irr'))} | TVPI {fmt_mult(lp_metrics.get('tvpi'))} | DPI {fmt_mult(lp_metrics.get('dpi'))}",
            ]
        body = "\n".join(lines)
    return title, body


def fmt_pct(x, digits: int = 1) -> str:
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x * 100:,.{digits}f}%"


def fmt_mult(x) -> str:
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:,.2f}x"


def template_commentary(m: dict) -> str:
    """Deterministic draft used when AI Functions are not available. ``m`` = one fund_performance row
    (+ optional gross_irr, irr_quartile, net_value_change, q_contributions, q_distributions)."""
    q = quarter_label(m["as_of_date"])
    parts = [
        f"{m['fund_name']} ({str(m.get('sub_strategy', '')).replace('_', ' ').title()}, {m.get('vintage_year')} vintage) "
        f"ended {q} with a net IRR of {fmt_pct(m.get('irr'))}, a TVPI of {fmt_mult(m.get('tvpi'))} and a DPI of {fmt_mult(m.get('dpi'))}."
    ]
    if m.get("gross_irr") is not None and not pd.isna(m.get("gross_irr")):
        parts.append(f"Gross IRR was {fmt_pct(m['gross_irr'])}.")
    if m.get("ks_pme") is not None and not pd.isna(m.get("ks_pme")):
        verdict = "ahead of" if m["ks_pme"] > 1 else "behind"
        parts.append(f"Against {m.get('benchmark_code', 'its benchmark')}, the fund's KS-PME of {m['ks_pme']:.2f} places it {verdict} the public market equivalent.")
    if m.get("net_value_change") is not None and not pd.isna(m.get("net_value_change")):
        direction = "increased" if m["net_value_change"] >= 0 else "decreased"
        parts.append(f"During the quarter, net asset value {direction} by {abs(m['net_value_change']) / 1e6:,.1f}m from investment performance net of fees and carry.")
    if m.get("irr_quartile") is not None and not pd.isna(m.get("irr_quartile")):
        parts.append(f"Relative to peers of the same strategy and vintage, the fund ranks in quartile {int(m['irr_quartile'])} on net IRR.")
    parts.append("Past performance is not indicative of future results.")
    return " ".join(parts)


def commentary_prompt(m: dict) -> str:
    return (
        "You are writing the performance paragraph of a quarterly letter to limited partners. Be factual, concise "
        "(about 120 words) and professional; do not promise future returns; use only these figures. "
        f"Fund {m['fund_name']} ({m.get('sub_strategy')}, vintage {m.get('vintage_year')}), as of {str(m['as_of_date'])[:10]}. "
        f"Net IRR {fmt_pct(m.get('irr'))}, TVPI {fmt_mult(m.get('tvpi'))}, DPI {fmt_mult(m.get('dpi'))}, "
        f"KS-PME {m.get('ks_pme'):.2f} vs {m.get('benchmark_code')}. "
        + (f"Gross IRR {fmt_pct(m.get('gross_irr'))}. " if m.get("gross_irr") is not None else "")
        + (f"Peer IRR quartile {int(m['irr_quartile'])}. " if m.get("irr_quartile") is not None and not pd.isna(m.get("irr_quartile")) else "")
    )


def days_open(created_at, now: date | None = None) -> int:
    created = pd.Timestamp(created_at)
    if created.tzinfo is not None:
        created = created.tz_convert(None)
    return int((pd.Timestamp(now or pd.Timestamp.utcnow().tz_localize(None)) - created).days)

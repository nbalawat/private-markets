/**
 * Explicit, data-driven reasons for metrics that are deliberately not shown. Every "missing" number in the UI must
 * say why (integrity tests enforce this); reasons are derived from the API row, never invented values.
 */
import { humanize } from "./format";

type Row = Record<string, unknown>;
const n = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : null);

export function peerReason(f: { as_of_date: string; vintage_year: number; sub_strategy?: string | null }): string {
  const age = Number(String(f.as_of_date).slice(0, 4)) - f.vintage_year;
  if (age < 3) return `Vintage ${f.vintage_year} is too young to rank against peers`;
  return `No ${humanize(f.sub_strategy ?? "").toLowerCase()} ${f.vintage_year} cohort in the peer set`;
}

export function irrReason(r: Row): string {
  const held = n(r.holding_period_years) ?? n(r.years_since_first_flow) ?? n(r.fund_age_years);
  if (held !== null && held < 1) return "Not meaningful: held less than 1 year";
  const value = (n(r.realized_proceeds) ?? n(r.distributed) ?? 0) + (n(r.unrealized_value) ?? n(r.nav) ?? 0);
  if (value === 0) return "Not meaningful: no value returned or remaining (written off)";
  return "No IRR solution: the cash flows do not change sign";
}

export function headroomReason(l: Row): string {
  if (l.covenant_lite === true || l.covenant_lite === "true") return "Covenant-lite facility: no maintenance covenants";
  return "No covenant test reported for this loan";
}

export function yieldReason(l: Row): string {
  if (l.non_accrual_flag === true || /default|non.?accrual|written/i.test(String(l.loan_status ?? ""))) return `Not meaningful for a ${humanize(String(l.loan_status ?? "non-accrual")).toLowerCase()} loan`;
  if (n(l.fair_value_price) === null) return "No yield: no price for this loan";
  return "No yield: cash-flow schedule unavailable";
}

/** PME+ is withheld (NULL) when it cannot be computed reliably: no distributions yet, or a scaling factor outside [0, 10]. */
export function pmePlusReason(r: Row): string {
  const lambda = n(r.pme_plus_lambda);
  if (lambda === null) return "Not meaningful: no distributions yet, so PME+ has nothing to scale";
  return `Not reliable: scaling factor λ = ${lambda.toFixed(1)} is outside 0–10`;
}

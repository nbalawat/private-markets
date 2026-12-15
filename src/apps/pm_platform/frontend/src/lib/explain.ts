import { SNAPSHOT } from "./snapshot";
/**
 * Typed client for GET /api/explain (number-level explanation: data used, formula with the real numbers, check,
 * worked example, lineage). The endpoint is being built; the UI feature-flags itself on its availability.
 */
import { useQuery } from "@tanstack/react-query";
import { useSession } from "@/app/session";
import { apiGet } from "./api";

/** What every explainable number must be able to supply: which metric, from which gold table, at which row grain. */
export interface ExplainRef {
  metric: string;
  table: string;
  key: Record<string, string | number | boolean | null>;
  /** optional display label for the drawer title (e.g. "TVPI · Halcyon Crest Buyout Fund IV") */
  label?: string;
}

export interface ExplainSource {
  table?: string | null;
  feed?: string | null;
  file?: string | null;
}
export interface ExplainInput {
  label: string;
  value: number | string | null;
  unit?: string | null;
  source?: ExplainSource | null;
}
export interface ExplainRows {
  columns: string[];
  rows: (string | number | boolean | null)[][] | Record<string, unknown>[];
  truncated?: boolean;
  source?: ExplainSource | string | null;
}
export interface ExplainStep {
  label: string;
  expression_with_numbers: string;
  result: number | string | null;
}
export interface ExplainResult {
  metric: string;
  value: number | string | null;
  definition?: string | null;
  unit?: string | null;
  standard?: string | null;
  formula?: string | null;
  inputs: ExplainInput[];
  input_rows?: Record<string, ExplainRows>;
  steps: ExplainStep[];
  recomputed?: number | string | null;
  matches?: boolean | null;
  example?: { inputs?: ExplainInput[] | Record<string, unknown>; steps?: ExplainStep[]; result?: number | string | null } | null;
  lineage?: (string | { layer?: string; name?: string; table?: string; feed?: string; file?: string })[];
  notes?: string | string[] | null;
}

export const explainPath = (r: ExplainRef) =>
  `/api/explain?metric=${encodeURIComponent(r.metric)}&table=${encodeURIComponent(r.table)}&key=${encodeURIComponent(JSON.stringify(r.key))}`;

/**
 * Feature flag: is /api/explain deployed? Read once per session from the API's own OpenAPI document (no 404 noise
 * in the console); the per-number action additionally waits for that number's explanation to return 200.
 */
export function useExplainAvailable(): boolean {
  const q = useQuery({
    queryKey: ["explain-available"],
    queryFn: async ({ signal }) => {
      if (SNAPSHOT) return true;
      const res = await fetch("/api/openapi.json", { signal });
      if (!res.ok) return false;
      const doc = (await res.json()) as { paths?: Record<string, unknown> };
      return Object.prototype.hasOwnProperty.call(doc.paths ?? {}, "/api/explain");
    },
    staleTime: Infinity,
    gcTime: Infinity,
    retry: false,
  });
  return q.data === true;
}

/** One number's explanation, cached per (persona, investor, metric, table, key). Enabled only when the flag is on. */
export function useExplain(ref: ExplainRef | null, enabled = true) {
  const { persona, investor } = useSession();
  const available = useExplainAvailable();
  return useQuery({
    queryKey: ["explain-number", persona, investor, ref && explainPath(ref)],
    queryFn: ({ signal }) => apiGet<ExplainResult>(explainPath(ref!), signal),
    enabled: !!ref && enabled && available,
    staleTime: 5 * 60_000,
    retry: false,
  });
}

/** Normalise input_rows (array-of-arrays or array-of-objects) to a header + string[][] table. */
export function tableOf(r: ExplainRows): { columns: string[]; rows: unknown[][] } {
  const cols = r.columns?.length ? r.columns : Object.keys((r.rows[0] as Record<string, unknown>) ?? {});
  const rows = (r.rows as unknown[]).map((row) => (Array.isArray(row) ? row : cols.map((c) => (row as Record<string, unknown>)[c])));
  return { columns: cols, rows };
}

/* ------------------------------------------------------------------ grain builders (gold table + row keys) */
type Grain = ExplainRef["key"];
const ref = (metric: string, table: string, key: Grain, label?: string): ExplainRef => ({ metric, table, key, label });
const d10 = (v: unknown) => String(v ?? "").slice(0, 10);

export const src = {
  lpPortfolio: (metric: string, investor_id: string, as_of_date: string, portfolio_scope = "ALL") =>
    ref(metric, "lp_portfolio_performance_quarterly", { investor_id, portfolio_scope, as_of_date: d10(as_of_date) }),
  lpFund: (metric: string, investor_id: string, fund_id: string, as_of_date: string, label?: string) =>
    ref(metric, "lp_fund_performance_quarterly", { investor_id, fund_id, as_of_date: d10(as_of_date) }, label),
  fund: (metric: string, row: { fund_id: string; as_of_date: string; currency_basis?: string | null; benchmark_code?: string | null; fund_name?: string }) =>
    ref(metric, "fund_performance_quarterly", {
      fund_id: row.fund_id, as_of_date: d10(row.as_of_date), currency_basis: row.currency_basis ?? "LOCAL",
      ...(row.benchmark_code ? { benchmark_code: row.benchmark_code } : {}),
    }, row.fund_name),
  peer: (metric: string, row: { fund_id: string; as_of_date: string }) => ref(metric, "fund_peer_ranking", { fund_id: row.fund_id, as_of_date: d10(row.as_of_date) }),
  loan: (metric: string, row: { loan_id: string; as_of_date: string; borrower_name?: string }) => ref(metric, "loan_metrics_quarterly", { loan_id: row.loan_id, as_of_date: d10(row.as_of_date) }, row.borrower_name),
  deal: (metric: string, row: { investment_id: string; company_name?: string }) => ref(metric, "investment_performance_current", { investment_id: row.investment_id }, row.company_name),
  covenant: (row: { test_id: string; borrower_name?: string }) => ref("headroom_pct", "covenant_monitoring", { test_id: row.test_id }, row.borrower_name),
  lookThrough: (row: { investor_id: string; fund_id: string; asset_id: string; asset_name?: string }) =>
    ref("look_through_usd", "lp_look_through_exposure", { investor_id: row.investor_id, fund_id: row.fund_id, asset_id: row.asset_id }, row.asset_name),
};

/** Attach explain sources to the listed metric columns of a DataTable column set. */
export function withExplain<T, C extends { key: string; explain?: (row: T) => ExplainRef | null }>(cols: C[], metrics: string[], make: (metric: string, row: T) => ExplainRef | null): C[] {
  return cols.map((c) => (metrics.includes(c.key) ? { ...c, explain: (r: T) => make(c.key, r) } : c));
}

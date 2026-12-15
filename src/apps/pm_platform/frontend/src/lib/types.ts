/* Response shapes of the FastAPI backend (server/api_lp.py, api_gp.py, main.py). Columns not listed are still
   present at runtime; tables render any column generically. */

export type Severity = "action" | "warning" | "positive" | "info";

export interface Persona {
  email: string;
  name: string;
}

export interface Session {
  mode: string;
  experience: "all" | "lp" | "gp";
  user: { email: string; name: string };
  personas: { lp: Persona[]; gp: Persona[] } | null;
  data_as_of: string | null;
  capabilities: {
    unity_catalog: boolean;
    genie: boolean;
    genie_reason?: string;
    lakebase: boolean;
    ai_functions: boolean;
    knowledge_graph: boolean;
    metric_views: boolean;
    backend: string;
    ops_store: string;
  };
}

export interface Insight {
  id: string;
  severity: Severity;
  materiality: number;
  title: string;
  text: string;
  link: string;
  metric: string | null;
  values: Record<string, unknown>;
}

export interface FundLatest {
  fund_id: string;
  fund_name: string;
  strategy: string;
  sub_strategy: string;
  vintage_year: number;
  fund_currency: string;
  as_of_date: string;
  commitment: number | null;
  paid_in: number | null;
  distributed: number | null;
  nav: number | null;
  unfunded: number | null;
  irr: number | null;
  tvpi: number | null;
  dpi: number | null;
  rvpi?: number | null;
  ks_pme: number | null;
  direct_alpha?: number | null;
  benchmark_code?: string | null;
  // GP extras
  fund_status?: string;
  fund_size?: number;
  nav_usd?: number | null;
  commitment_usd?: number | null;
  unfunded_usd?: number | null;
  paid_in_usd?: number | null;
  distributed_usd?: number | null;
  tvpi_quartile?: number | null;
  irr_quartile?: number | null;
  dpi_quartile?: number | null;
  tvpi_percentile?: number | null;
  irr_percentile?: number | null;
  fund_age_years?: number | null;
  primary_benchmark?: string;
  primary_region?: string;
  [k: string]: unknown;
}

export interface HistoryPoint {
  as_of_date: string;
  tvpi: number | null;
  dpi: number | null;
  irr: number | null;
}

export interface LpHeadline {
  as_of_date?: string;
  tvpi?: number | null;
  irr?: number | null;
  dpi?: number | null;
  ks_pme?: number | null;
  nav?: number | null;
  unfunded?: number | null;
  commitment?: number | null;
  paid_in?: number | null;
  distributed?: number | null;
  benchmark?: string | null;
  tvpi_prev?: number | null;
  irr_prev?: number | null;
  dpi_prev?: number | null;
  history?: HistoryPoint[];
}

export interface LpBriefing {
  investor_id: string;
  investor_name: string;
  headline: LpHeadline;
  insights: Insight[];
  by_strategy: { portfolio_scope: string; nav: number; tvpi: number; irr: number; dpi: number; unfunded: number }[];
  funds: FundLatest[];
}

export interface ProgrammePoint {
  as_of_date: string;
  portfolio_scope: string;
  commitment: number | null;
  paid_in: number | null;
  distributed: number | null;
  nav: number | null;
  unfunded: number | null;
  irr: number | null;
  tvpi: number | null;
  dpi: number | null;
  rvpi: number | null;
  ks_pme: number | null;
  direct_alpha: number | null;
}

export interface NavBridgeRow {
  fund_id: string;
  as_of_date: string;
  prev_as_of: string;
  begin_nav: number;
  end_nav: number;
  contributions: number;
  distributions: number;
  gross_value_change: number;
  fees_and_expenses: number;
  carried_interest_change: number;
  other: number;
  net_value_change: number;
  management_fees: number;
  fund_expenses: number;
  quarterly_net_return_modified_dietz: number | null;
  fund_currency: string;
  fund_name: string;
}

export interface Restatement {
  fund_id: string;
  period_end_date: string;
  estimate_nav: number | null;
  final_nav: number | null;
  restated_nav: number | null;
  authoritative_nav: number | null;
  estimate_vs_final_pct: number | null;
  restatement_pct: number | null;
  was_restated: boolean;
  report_versions: number;
  final_reported_at: string | null;
  days_to_final: number | null;
  fund_name: string;
}

export interface CapitalAccount {
  period_start_date: string;
  period_end_date: string;
  currency: string;
  beginning_balance: number;
  contributions_total: number;
  contributions_investments: number;
  contributions_management_fees: number;
  contributions_expenses: number;
  distributions: number;
  net_investment_income_and_gains: number;
  ending_balance: number;
  commitment_amount: number;
  cumulative_contributions: number;
  unfunded_commitment: number;
  issued_date: string | null;
}

export interface CashFlow {
  flow_date: string;
  fund_id: string;
  direction: string;
  transaction_type: string;
  transaction_subtype: string | null;
  amount: number;
  currency: string;
  contribution_usd: number;
  distribution_usd: number;
}

export interface LpFundDetail {
  error?: string;
  fund: { fund_id: string; fund_name?: string; strategy?: string; sub_strategy?: string; vintage_year?: number; fund_currency?: string; primary_benchmark?: string; fund_size?: number };
  history: (HistoryPoint & { paid_in: number; distributed: number; nav: number; unfunded: number; ks_pme: number | null })[];
  nav_bridge: NavBridgeRow[];
  capital_accounts: CapitalAccount[];
  cash_flows: CashFlow[];
  restatements: Restatement[];
}

export interface Notice {
  notice_id: string;
  batch_id: string;
  investor_id: string;
  fund_id: string;
  fund_name: string;
  notice_type: "CAPITAL_CALL" | "DISTRIBUTION" | "QUARTERLY_REPORT" | string;
  title: string;
  body: string;
  amount: number | null;
  currency: string;
  effective_date: string | null;
  due_date: string | null;
  published_at?: string | null;
  acknowledged_at?: string | null;
  acknowledged_by?: string | null;
}

export interface LiquidityRow {
  as_of_date: string;
  nav_usd: number;
  unfunded_usd: number;
  calls_usd: number;
  distributions_usd: number;
  net_cash_flow_usd: number;
  calls_ltm_usd: number;
  distributions_ltm_usd: number;
  net_cash_flow_ltm_usd: number;
  distribution_to_call_ratio_ltm: number | null;
  total_exposure_usd: number;
  unfunded_to_nav_ratio: number | null;
}

export interface ForecastRow {
  forecast_quarter_end: string;
  calls: number;
  distributions: number;
  nav: number;
  unfunded: number;
}

export interface LpCash {
  liquidity: LiquidityRow[];
  forecast: ForecastRow[];
  recent_flows: CashFlow[];
  notices: Notice[];
}

export interface ExposureRow {
  dimension_value: string;
  look_through_value_usd: number;
  weight: number;
}

export interface LookThroughRow {
  investor_id: string;
  fund_id: string;
  fund_name: string;
  stake_share: number;
  asset_id: string;
  asset_type: string;
  asset_name: string;
  relation: string;
  asset_value_usd: number;
  look_through_usd: number;
  sector: string | null;
  country_code: string | null;
  sponsor: string | null;
}

export interface LpExposure {
  sector: ExposureRow[];
  region: ExposureRow[];
  country: ExposureRow[];
  instrument_or_method: ExposureRow[];
  look_through: LookThroughRow[];
  graph_sql?: string;
  graph_error?: string;
}

export interface LpRequest {
  request_id: string;
  investor_id: string;
  fund_id: string | null;
  category: string;
  subject: string;
  priority: string;
  status: string;
  created_by: string;
  created_at: string;
  assigned_to: string | null;
  updated_at: string;
  resolved_at: string | null;
}

export interface Message {
  message_id: string;
  request_id: string;
  author: string;
  author_side: "LP" | "GP";
  body: string;
  created_at: string;
}

export interface AskResult {
  answer: string | null;
  tools: { name: string | null; sql: string | null }[];
  table: { columns: string[]; rows: Record<string, unknown>[] } | null;
  path: string[];
  definitions: Definition[];
  chart: { type: string; x: string; y: string } | null;
  suggestions?: string[];
  conversation_id?: string;
}

export interface Definition {
  term: string;
  definition: string | null;
  unit?: string | null;
  formula?: string | null;
  vocabulary?: unknown;
  /** present when the term is a registered metric */
  standard?: string | null;
  tier?: MetricTier | null;
  family?: string | string[] | null;
  verification_count?: number | null;
  verified_by?: string[];
  gold_tables?: string[] | string | null;
}

export type MetricTier = "headline" | "supporting" | "context";

export interface MetricSummary {
  metric: string;
  family: string | string[] | null;
  kind: string | null;
  tier: MetricTier;
  unit: string | null;
  standard: string | null;
  verification_count: number;
}

export interface MetricInfo extends MetricSummary {
  definition: string | null;
  formula: string | null;
  gold_tables: string[] | string | null;
  verified_by: string[];
}

export interface SearchHit {
  node_id: string;
  node_type: string;
  node_key: string;
  label: string;
}

/** /api/search/semantic: hybrid keyword + meaning + knowledge-graph search (pmapp/search.py). */
export interface SemanticReason {
  kind: "name" | "concept" | "graph" | "keyword" | "synonym" | "meaning";
  text: string;
  path?: [string, string, string][];
  similarity?: number;
}

export interface SemanticHit {
  doc_id: string;
  doc_type: string;
  title: string;
  subtitle: string | null;
  snippet: string;
  node_id: string | null;
  route: string | null;
  as_of_date: string | null;
  source: string;
  score: number;
  reasons: SemanticReason[];
  detail: string | null;
}

export interface SemanticResult {
  query: string;
  interpretation: {
    synonyms: { phrase: string; means: string; group: string[] }[];
    types: string[];
    entities: { doc_id: string; title: string; type: string }[];
    residual: string[];
  };
  modes: string[];
  note: string | null;
  model: string | null;
  counts: Record<string, number>;
  total: number;
  results: SemanticHit[];
  took_ms: number;
}

export interface Neighbor {
  direction: "in" | "out";
  edge_type: string;
  neighbor_id: string;
  neighbor_type: string;
  neighbor_label: string;
  as_of_date: string | null;
  amount_usd: number | null;
  share: number | null;
  properties: Record<string, string>;
}

export interface GpBriefing {
  role: string;
  headline: { nav_usd: number | null; unfunded_usd: number | null; funds: number; as_of_date: string | null };
  insights: Insight[];
  funds: FundLatest[];
  aum: { as_of_date: string; strategy: string; nav_usd: number; dry_powder_usd: number; aum_usd: number }[];
}

export interface WatchRow {
  loan_id: string;
  borrower_id: string;
  borrower_name: string;
  sector: string;
  fund_id: string;
  seniority: string;
  covenant_type: string;
  threshold: number;
  actual_value: number;
  headroom_pct: number;
  headroom_change: number | null;
  breaches_last_4: number;
  waivers_last_4: number;
  is_breach: boolean;
  early_warning: boolean;
  deteriorating: boolean;
  test_date: string;
}

export interface CreditPortfolioRow {
  fund_id: string;
  as_of_date: string;
  fund_name: string;
  sub_strategy: string;
  open_loan_count: number;
  borrower_count: number;
  par_outstanding: number;
  fair_value_usd: number;
  wa_price: number;
  wa_spread_bps: number;
  wa_ytm: number;
  wa_net_leverage: number;
  wa_interest_coverage: number;
  wa_ltv: number;
  wa_risk_rating: number;
  non_accrual_rate_cost: number;
  watchlist_rate: number;
  pct_in_covenant_breach: number;
  pct_downgraded_qoq: number;
  expected_loss_rate: number;
  top10_obligor_concentration: number;
  default_rate_ltm: number;
  [k: string]: unknown;
}

export interface SponsorRow {
  sponsor: string;
  borrowers: number;
  funds: number;
  exposure_usd: number;
  worst_rating: number;
  also_our_gp: boolean;
}

export interface GpCredit {
  portfolio: CreditPortfolioRow[];
  watchlist: WatchRow[];
  sponsor_exposure: SponsorRow[];
  obligor_overlap: Record<string, unknown>[];
  sponsor_exposure_error?: string;
  obligor_overlap_error?: string;
}

export interface Batch {
  batch_id: string;
  fund_id: string;
  fund_name: string;
  notice_type: string;
  effective_date: string | null;
  due_date: string | null;
  currency: string;
  total_amount: number;
  allocation_basis: string;
  purpose: string | null;
  status: "DRAFT" | "APPROVED" | "PUBLISHED" | "CANCELLED" | string;
  created_by: string;
  created_at: string;
  approved_by: string | null;
  approved_at: string | null;
  published_by: string | null;
  published_at: string | null;
}

export interface Allocation {
  investor_id: string;
  investor_name: string | null;
  basis_amount: number;
  unfunded_before: number;
  amount: number;
  share_of_total?: number;
  unfunded_after?: number;
}

export interface AuditEvent {
  event_id: string;
  actor: string;
  app: string;
  action: string;
  entity: string;
  entity_id: string;
  detail: string;
  created_at: string;
}

export interface CreditAction {
  action_id: string;
  loan_id: string;
  fund_id: string;
  borrower_name: string;
  action_type: string;
  body: string;
  proposed_rating: number | null;
  created_by: string;
  created_at: string;
  [k: string]: unknown;
}

export interface GpOps {
  batches: Batch[];
  requests: LpRequest[];
  credit_actions: CreditAction[];
  audit: AuditEvent[];
  can_approve: boolean;
  notice_types: Record<string, string>;
  allocation_bases: Record<string, string>;
  close_steps: Record<string, string>;
  request_statuses: string[];
}

/** Number formatting: units on every figure. Money $1.2m / €340k / $3.95bn, multiples 1.62x, percentages 12.3%. */

export type Num = number | null | undefined;

const SYM: Record<string, string> = { USD: "$", EUR: "€", GBP: "£", JPY: "¥", CHF: "CHF ", CAD: "C$", AUD: "A$" };

export function isNum(v: unknown): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

export function sym(ccy?: string | null): string {
  if (!ccy) return "$";
  return SYM[ccy] ?? `${ccy} `;
}

export function money(v: Num, ccy: string | null = "USD", digits?: number): string {
  if (!isNum(v)) return "—";
  const a = Math.abs(v);
  const s = sym(ccy);
  let body: string;
  if (a >= 1e9) body = `${(a / 1e9).toFixed(digits ?? 2)}bn`;
  else if (a >= 1e6) body = `${(a / 1e6).toFixed(digits ?? 1)}m`;
  else if (a >= 1e3) body = `${(a / 1e3).toFixed(digits ?? 0)}k`;
  else body = a.toFixed(digits ?? 0);
  return `${v < 0 ? "−" : ""}${s}${body}`;
}

/** Signed money for deltas / bridge components. */
export function moneySigned(v: Num, ccy: string | null = "USD"): string {
  if (!isNum(v)) return "—";
  return `${v > 0 ? "+" : ""}${money(v, ccy)}`;
}

/** Full precision money for statements (USD 1,234,567.89). */
export function moneyFull(v: Num, ccy: string | null = "USD"): string {
  if (!isNum(v)) return "—";
  const s = Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return `${v < 0 ? "−" : ""}${sym(ccy)}${s}`;
}

export function mult(v: Num, d = 2): string {
  return isNum(v) ? `${v.toFixed(d)}x` : "—";
}

export function multDelta(v: Num, d = 2): string {
  if (!isNum(v)) return "—";
  const t = Math.abs(v).toFixed(d);
  return Number(t) === 0 ? `${t}x` : `${v > 0 ? "+" : "−"}${t}x`;
}

export function pct(v: Num, d = 1): string {
  return isNum(v) ? `${(v * 100).toFixed(d)}%` : "—";
}

export function pctDelta(v: Num, d = 1): string {
  if (!isNum(v)) return "—";
  const t = Math.abs(v * 100).toFixed(d);
  return Number(t) === 0 ? `${t}pp` : `${v > 0 ? "+" : "−"}${t}pp`;
}

export function bps(v: Num): string {
  return isNum(v) ? `${Math.round(v)} bps` : "—";
}

export function num(v: Num, d = 0): string {
  return isNum(v) ? v.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d }) : "—";
}

export function ratio(v: Num, d = 2): string {
  return isNum(v) ? `${v.toFixed(d)}x` : "—";
}

export function years(v: Num): string {
  return isNum(v) ? `${v.toFixed(1)} yrs` : "—";
}

export function price(v: Num): string {
  return isNum(v) ? v.toFixed(2) : "—";
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function date(v?: string | null): string {
  if (!v) return "—";
  const d = v.slice(0, 10).split("-");
  if (d.length < 3) return v;
  return `${Number(d[2])} ${MONTHS[Number(d[1]) - 1]} ${d[0]}`;
}

export function dateTime(v?: string | null): string {
  if (!v) return "—";
  const t = v.slice(11, 16);
  return `${date(v)}${t ? ` · ${t}` : ""}`;
}

export function quarter(v?: string | null): string {
  if (!v) return "—";
  const [y, m] = v.slice(0, 7).split("-").map(Number);
  return `Q${Math.ceil(m / 3)} ${y}`;
}

export function quarterShort(v?: string | null): string {
  if (!v) return "";
  const [y, m] = v.slice(0, 7).split("-").map(Number);
  return `Q${Math.ceil(m / 3)} '${String(y).slice(2)}`;
}

export function relDays(v?: string | null): string {
  if (!v) return "";
  const d = new Date(v.slice(0, 10) + "T00:00:00");
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const n = Math.round((d.getTime() - today.getTime()) / 86400000);
  if (n === 0) return "today";
  if (n > 0) return `in ${n} day${n === 1 ? "" : "s"}`;
  return `${-n} day${n === -1 ? "" : "s"} ago`;
}

const ACRONYMS = new Set(["lp", "lps", "gp", "nav", "irr", "pme", "ks", "tvpi", "dpi", "rvpi", "usd", "eur", "gbp", "fx", "dq", "kg", "ltm", "ytm", "ytw", "pd", "lgd", "ead", "ebitda", "hhi", "ai", "id", "uc", "aum", "pic", "wal", "ltv", "oid", "pik", "irb", "sql"]);

/** Sentence case that keeps finance acronyms upper-case: "lp_allocation_breaks" -> "LP allocation breaks". */
export function humanize(s?: string | null): string {
  if (!s) return "—";
  const words = s.replace(/_/g, " ").toLowerCase().split(/\s+/).map((w) => (ACRONYMS.has(w) ? (w === "lps" ? "LPs" : w.toUpperCase()) : w));
  const t = words.join(" ");
  return t.charAt(0).toUpperCase() + t.slice(1);
}

/** Human labels for data-quality control ids (fallback: acronym-aware sentence case). */
const CONTROL_LABEL: Record<string, string> = {
  lp_allocation_reconciliation_breaks: "LP allocation reconciliation breaks",
  company_financials_units_corrected: "Company financials: unit corrections",
  fund_cash_flow_quarantined_rows: "Fund cash flows quarantined",
  loan_position_sign_corrected: "Loan positions: sign corrections",
  max_abs_estimate_vs_final_nav_pct: "Largest estimate-vs-final NAV deviation",
  nav_bridge_unexplained_pct_max: "Largest unexplained NAV bridge residual",
  nav_restatement_rate: "NAV restatement rate",
};
export const controlLabel = (id: string) => CONTROL_LABEL[id] ?? humanize(id);

export function initials(name?: string | null): string {
  if (!name) return "?";
  const parts = name.replace(/\(.*\)/, "").split(/[\s-]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "") + (parts[1]?.[0] ?? "")).toUpperCase();
}

export function personName(email?: string | null): string {
  if (!email) return "—";
  const local = email.split("@")[0];
  return local
    .split(/[._]/)
    .map((p) => p.charAt(0).toUpperCase() + p.slice(1))
    .join(" ");
}

/** Axis tick formatters (compact, one style per axis). */
export const axisMoney = (ccy = "USD") => (v: number) => money(v, ccy, Math.abs(v) >= 1e9 ? 1 : 0);
export const axisMult = (v: number) => `${v.toFixed(1)}x`;
export const axisPct = (v: number) => `${Math.round(v * 100)}%`;

/** Generic value formatter keyed by a column name, so tables and Ask results format units consistently. */
export function formatByKey(key: string, v: unknown, ccy?: string | null): string {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (typeof v !== "number") {
    if (typeof v === "string" && /^\d{4}-\d{2}-\d{2}/.test(v)) return /_at$/.test(key) ? dateTime(v) : date(v);
    return String(v);
  }
  const k = key.toLowerCase();
  if (/(^|_)(tvpi|dpi|rvpi|moic|ks_pme|pme|multiple|gross_moic|net_tvpi|gross_dpi)($|_)/.test(k) && !/irr/.test(k)) return mult(v);
  if (/(irr|yield|ytm|ytw|rate|pct|share|weight|coupon|alpha|ltv|headroom|percent|_ratio_ltm)/.test(k) && !/rating/.test(k)) return pct(v);
  if (/bps/.test(k)) return bps(v);
  if (/(leverage|coverage)/.test(k)) return ratio(v);
  if (/(usd|nav|amount|value|commitment|paid_in|distributed|unfunded|exposure|balance|proceeds|invested|par|cost|calls|distributions|contribution|fees|_size|ebitda|revenue)/.test(k))
    return money(v, /usd/.test(k) ? "USD" : ccy ?? "USD");
  if (/year|vintage|count|borrowers|funds|edges|versions|rating|days/.test(k)) return Number.isInteger(v) ? String(v) : num(v, 1);
  return Math.abs(v) >= 1000 ? num(v) : num(v, 2);
}

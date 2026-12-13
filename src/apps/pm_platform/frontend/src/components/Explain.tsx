import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { BookOpen, Calculator, Info, Library, MessageSquareText, Scale, ShieldCheck } from "lucide-react";
import { useExplain, type ExplainRef } from "@/lib/explain";
import { useExplainDrawer } from "./ExplainDrawer";
import { apiGet, ApiError } from "@/lib/api";
import { humanize } from "@/lib/format";
import type { Definition, MetricInfo } from "@/lib/types";
import { useUi } from "@/app/ui-state";
import { useSession } from "@/app/session";
import { Floating } from "./overlay";
import { cx, Spinner } from "./ui";

/**
 * One lookup per term for the whole session: the governed glossary (/api/define, UC column comments) merged with the
 * metric registry (/api/metrics/{metric}: standard, tier, family, verifying tests). Either source may be missing.
 */
async function fetchExplain(term: string, signal?: AbortSignal): Promise<Definition> {
  const soft = <T,>(p: Promise<T>) => p.catch((e) => (e instanceof ApiError && e.status === 404 ? null : Promise.reject(e)));
  const [d, m] = await Promise.all([
    soft(apiGet<Definition>(`/api/define?term=${encodeURIComponent(term)}`, signal)),
    soft(apiGet<MetricInfo>(`/api/metrics/${encodeURIComponent(term)}`, signal)),
  ]);
  return {
    term,
    definition: d?.definition ?? m?.definition ?? null,
    unit: d?.unit ?? m?.unit ?? null,
    formula: d?.formula ?? m?.formula ?? null,
    vocabulary: d?.vocabulary,
    standard: m?.standard ?? d?.standard ?? null,
    tier: m?.tier ?? d?.tier ?? null,
    family: m?.family ?? d?.family ?? null,
    verification_count: m?.verification_count ?? d?.verification_count ?? null,
    verified_by: m?.verified_by ?? [],
    gold_tables: m?.gold_tables ?? null,
  };
}

const explainQuery = (term: string) => ({
  queryKey: ["explain", term],
  queryFn: ({ signal }: { signal?: AbortSignal }) => fetchExplain(term, signal),
  staleTime: Infinity,
  gcTime: Infinity,
});

export function useDefinition(term: string | null | undefined, enabled = true) {
  return useQuery({ ...explainQuery(term ?? ""), enabled: !!term && enabled });
}

export function prefetchExplain(qc: QueryClient, term: string) {
  void qc.prefetchQuery(explainQuery(term));
}

const LABEL_OVERRIDE: Record<string, string> = {
  ks_pme: "KS-PME", tvpi: "TVPI", dpi: "DPI", irr: "IRR", rvpi: "RVPI", nav: "NAV", ytw: "YTW", ytm: "YTM", pic: "PIC",
  pme_plus_irr: "PME+ IRR", ln_pme_irr: "Long-Nickels PME IRR", gross_moic: "Gross MOIC", nav_hhi: "NAV HHI", obligor_hhi: "Obligor HHI",
};
export const metricLabel = (term: string) =>
  LABEL_OVERRIDE[term] ??
  humanize(term.replace(/_usd$/, ""))
    .replace(/\bKS PME\b/g, "KS-PME")
    .replace(/\bln PME\b/gi, "LN-PME")
    .replace(/\bmoic\b/gi, "MOIC")
    .replace(/\bqoq\b/gi, "QoQ")
    .replace(/\byoy\b/gi, "YoY")
    .replace(/\bwa\b/gi, "WA") + (term.endsWith("_usd") ? " (USD)" : "");

const UNIT_LABEL: Record<string, string> = {
  currency_amount: "currency", rate: "% rate", ratio: "ratio", multiple: "multiple (x)", basis_points: "bps", count: "count", code: "code", flag: "yes / no",
  index_level: "index level", score: "score", days: "days", months: "months", quarters: "quarters", years: "years",
};
export const unitLabel = (u?: string | null) => (u ? UNIT_LABEL[u] ?? u.replace(/_/g, " ") : null);

export function TrustMarker({ count, tests, compact }: { count?: number | null; tests?: string[]; compact?: boolean }) {
  if (count == null) return null;
  return count > 0 ? (
    <span className="inline-flex items-center gap-1 text-good-fg" title={tests?.length ? `Verified by: ${tests.join(", ")}` : undefined} data-testid="trust-marker">
      <ShieldCheck className="size-3.5" />
      {compact ? `${count} test${count === 1 ? "" : "s"}` : `Verified by ${count} automated test${count === 1 ? "" : "s"}`}
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 text-fg-3" data-testid="trust-marker">
      <ShieldCheck className="size-3.5" />
      {compact ? "registry" : "In the metric registry · no dedicated test yet"}
    </span>
  );
}

/** The explanation body, shared by the popover and the Metric library drawer. */
export function ExplainBody({ data, term }: { data: Definition; term: string }) {
  if (!data.definition && !data.formula) return <p className="text-fg-3">No glossary or registry entry for “{term}” yet.</p>;
  return (
    <>
      {data.definition && <p>{data.definition}</p>}
      {data.formula && (
        <div className="mt-2.5">
          <div className="mb-1 text-[11px] font-medium tracking-wider text-fg-3 uppercase">Formula</div>
          <code className="block rounded-md bg-subtle px-2 py-1.5 font-mono text-[11.5px] break-words whitespace-pre-wrap text-fg">{data.formula}</code>
        </div>
      )}
      {data.standard && (
        <div className="mt-2.5 flex gap-2" data-testid="metric-standard">
          <Scale className="mt-0.5 size-3.5 shrink-0 text-fg-3" />
          <div>
            <div className="text-[11px] font-medium tracking-wider text-fg-3 uppercase">Industry standard</div>
            <div className="text-fg">{data.standard}</div>
          </div>
        </div>
      )}
    </>
  );
}

/**
 * Every number explains itself (principle 4): hover, focus or click a metric label -> definition, formula, standard and
 * how it is verified, without leaving the page. "Ask about this" hands off to the Ask panel for lineage and source rows.
 */
export function Explain({ term, children, className, as = "span", icon, source }: { term: string; children: ReactNode; className?: string; as?: "span" | "div"; icon?: boolean; source?: ExplainRef | null }) {
  const anchor = useRef<HTMLElement>(null);
  const [open, setOpen] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  const qc = useQueryClient();
  const { data, isLoading } = useDefinition(term, open);
  const { openAsk } = useUi();
  const { side } = useSession();
  const popId = useId();
  // level 2: the number-level explanation; the action appears only once /api/explain answered 200 for this number
  const num = useExplain(source ?? null, open);
  const { openExplain } = useExplainDrawer();

  // only one explanation open at a time (hover → keyboard focus elsewhere closes the previous one)
  useEffect(() => {
    if (!open) return;
    window.dispatchEvent(new CustomEvent("pm:explain-open", { detail: popId }));
    const h = (e: Event) => (e as CustomEvent<string>).detail !== popId && setOpen(false);
    window.addEventListener("pm:explain-open", h);
    return () => window.removeEventListener("pm:explain-open", h);
  }, [open, popId]);

  const show = () => {
    prefetchExplain(qc, term);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setOpen(true), 250);
  };
  const hide = () => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setOpen(false), 160);
  };
  const Tag = as;
  const label = metricLabel(term);

  return (
    <>
      <Tag
        ref={anchor as never}
        tabIndex={0}
        role="button"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? popId : undefined}
        aria-label={typeof children === "string" ? `${children}: explain this metric` : `Explain ${label}`}
        data-explain={term}
        onMouseEnter={show}
        onMouseLeave={hide}
        onFocus={() => {
          prefetchExplain(qc, term);
          setOpen(true);
        }}
        onBlur={hide}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            setOpen((o) => !o);
          }
        }}
        onClick={(e) => {
          e.stopPropagation();
          setOpen(true);
        }}
        className={cx("cursor-help decoration-fg-3/50 decoration-dotted underline-offset-[3px] outline-none hover:underline focus-visible:underline focus-visible:ring-2 focus-visible:ring-accent/30 rounded-sm", icon && "inline-flex items-center gap-1", className)}
      >
        {children}
        {icon && <Info aria-hidden className="size-3 shrink-0 opacity-50 group-hover:opacity-90" />}
      </Tag>
      <Floating anchor={anchor} open={open} onClose={() => setOpen(false)} className="w-[340px] p-0" interactive>
        <div id={popId} role="dialog" aria-label={`${label} definition`} data-testid="definition-popover" onMouseEnter={() => window.clearTimeout(timer.current)} onMouseLeave={hide} onClick={(e) => e.stopPropagation()}>
          <div className="flex items-center gap-2 border-b border-line px-3.5 py-2.5">
            <BookOpen className="size-3.5 text-accent" />
            <span className="text-[12.5px] font-semibold text-fg">{label}</span>
            {data?.tier === "headline" && <span className="rounded bg-accent-soft px-1.5 py-0.5 text-[10.5px] font-medium text-accent">Headline</span>}
            {data?.unit && <span className="ml-auto rounded bg-subtle px-1.5 py-0.5 text-[11px] text-fg-2">{unitLabel(data.unit)}</span>}
          </div>
          <div className="px-3.5 py-3 text-[12.5px] leading-relaxed text-fg-2">
            {isLoading || !data ? (
              <div className="flex items-center gap-2 text-fg-3">
                <Spinner className="size-3.5" /> Looking up definition…
              </div>
            ) : (
              <ExplainBody data={data} term={term} />
            )}
          </div>
          {source && num.isSuccess && (
            <button
              data-testid="explain-number"
              className="flex w-full items-center gap-2 border-t border-line px-3.5 py-2 text-left text-[12px] font-medium text-accent hover:bg-hover focus-visible:bg-hover focus-visible:outline-none"
              onClick={() => {
                setOpen(false);
                openExplain(source);
              }}
            >
              <Calculator className="size-3.5" /> Explain this number
              <span className="ml-auto font-normal text-fg-3">data · steps · check</span>
            </button>
          )}
          <div className="flex items-center gap-3 border-t border-line px-3.5 py-2 text-[11.5px] text-fg-3">
            {data && <TrustMarker count={data.verification_count} tests={data.verified_by} />}
            <span className="ml-auto flex items-center gap-3">
              {data?.tier && (
                <Link to={`/${side}/metrics?m=${encodeURIComponent(term)}`} onClick={() => setOpen(false)} className="inline-flex items-center gap-1 hover:text-fg" title="Open in the metric library">
                  <Library className="size-3.5" /> Library
                </Link>
              )}
              <button
                className="inline-flex items-center gap-1 font-medium text-accent hover:underline"
                onClick={() => {
                  setOpen(false);
                  openAsk(`What does ${label} mean and how is it calculated?`);
                }}
              >
                <MessageSquareText className="size-3.5" /> Ask
              </button>
            </span>
          </div>
        </div>
      </Floating>
    </>
  );
}

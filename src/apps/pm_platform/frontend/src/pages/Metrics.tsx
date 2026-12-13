import { useMemo, useRef } from "react";
import { Database, Library, Search, Sparkles } from "lucide-react";
import { useApi, useSession } from "@/app/session";
import { useUi } from "@/app/ui-state";
import { ExplainBody, metricLabel, TrustMarker, unitLabel, useDefinition } from "@/components/Explain";
import { Drawer } from "@/components/overlay";
import { Button, Chip, cx, EmptyState, ErrorState, Input, PageHeader, Segmented, Skeleton, Spinner, useUrlState } from "@/components/ui";
import type { MetricSummary, MetricTier } from "@/lib/types";

const TIER_ORDER: Record<MetricTier, number> = { headline: 0, supporting: 1, context: 2 };
const TIER_LABEL: Record<MetricTier, string> = { headline: "Headline", supporting: "Supporting", context: "Context" };
const families = (f: MetricSummary["family"]) => (Array.isArray(f) ? f : f ? [f] : ["Other"]);

/** LP-relevant families first for LPs, firm/credit first for GPs; anything else alphabetical after. */
const FAMILY_ORDER: Record<"lp" | "gp", string[]> = {
  lp: ["LP performance", "Fund net performance", "LP liquidity", "LP look-through", "Peer benchmarking", "NAV bridge", "Gross vs net"],
  gp: ["Fund net performance", "Firm AUM", "Peer benchmarking", "Credit portfolio", "Covenant monitoring", "Loan analytics", "Deal performance", "LP performance"],
};

function MetricDrawer({ metric, onClose }: { metric: string | null; onClose: () => void }) {
  const q = useDefinition(metric);
  const { openAsk } = useUi();
  const d = q.data;
  const tables = d?.gold_tables ? (Array.isArray(d.gold_tables) ? d.gold_tables : String(d.gold_tables).split(",")) : [];
  return (
    <Drawer open={!!metric} onClose={onClose} title={metric ? metricLabel(metric) : ""} width={520}>
      {!metric ? null : q.isLoading || !d ? (
        <div className="flex items-center gap-2 p-5 text-fg-3">
          <Spinner className="size-4" /> Loading…
        </div>
      ) : (
        <div className="space-y-5 p-5 text-[13px] leading-relaxed text-fg-2" data-testid="metric-drawer">
          <div className="flex flex-wrap items-center gap-1.5">
            <code className="rounded bg-subtle px-1.5 py-0.5 text-[12px] text-fg">{metric}</code>
            {d.tier && <Chip tone={d.tier === "headline" ? "accent" : undefined}>{TIER_LABEL[d.tier]}</Chip>}
            {d.unit && <Chip>{unitLabel(d.unit)}</Chip>}
            {families(d.family ?? null).map((f) => (
              <Chip key={f}>{f}</Chip>
            ))}
          </div>
          <ExplainBody data={d} term={metric} />
          <div>
            <div className="mb-1 text-[11px] font-medium tracking-wider text-fg-3 uppercase">How it is verified</div>
            <TrustMarker count={d.verification_count} tests={d.verified_by} />
            {!!d.verified_by?.length && (
              <ul className="mt-1.5 space-y-0.5">
                {d.verified_by.map((t) => (
                  <li key={t}>
                    <code className="text-[11.5px] text-fg-2">{t}</code>
                  </li>
                ))}
              </ul>
            )}
          </div>
          {tables.length > 0 && (
            <div>
              <div className="mb-1 text-[11px] font-medium tracking-wider text-fg-3 uppercase">Computed in</div>
              <div className="flex flex-wrap gap-1.5">
                {tables.map((t) => (
                  <span key={t} className="inline-flex items-center gap-1 rounded-md border border-line px-1.5 py-0.5 text-[11.5px]">
                    <Database className="size-3 text-fg-3" /> gold.{t.trim()}
                  </span>
                ))}
              </div>
            </div>
          )}
          <Button icon={Sparkles} onClick={() => openAsk(`Explain ${metricLabel(metric)} for my portfolio`)}>
            Ask about {metricLabel(metric)}
          </Button>
        </div>
      )}
    </Drawer>
  );
}

export default function Metrics() {
  const { side } = useSession();
  const q = useApi<MetricSummary[]>("/api/metrics");
  const [search, setSearch] = useUrlState<string>("q", "");
  const [tier, setTier] = useUrlState<string>("tier", "all");
  const [open, setOpen] = useUrlState<string>("m", "");
  const input = useRef<HTMLInputElement>(null);

  const groups = useMemo(() => {
    const s = search.trim().toLowerCase();
    const rows = (q.data ?? []).filter(
      (m) =>
        (tier === "all" || m.tier === tier) &&
        (!s || [m.metric, metricLabel(m.metric), m.standard ?? "", m.unit ?? "", ...families(m.family)].some((x) => x.toLowerCase().includes(s))),
    );
    const by = new Map<string, MetricSummary[]>();
    for (const m of rows) {
      const f = families(m.family)[0];
      by.set(f, [...(by.get(f) ?? []), m]);
    }
    const pref = FAMILY_ORDER[side];
    return [...by.entries()]
      .map(([f, ms]) => [f, ms.sort((a, b) => TIER_ORDER[a.tier] - TIER_ORDER[b.tier] || a.metric.localeCompare(b.metric))] as const)
      .sort(([a, am], [b, bm]) => {
        const ia = pref.indexOf(a) < 0 ? 99 : pref.indexOf(a);
        const ib = pref.indexOf(b) < 0 ? 99 : pref.indexOf(b);
        const ha = am.filter((m) => m.tier === "headline").length;
        const hb = bm.filter((m) => m.tier === "headline").length;
        return ia - ib || hb - ha || a.localeCompare(b);
      });
  }, [q.data, search, tier, side]);

  const all = q.data ?? [];
  const count = groups.reduce((a, [, ms]) => a + ms.length, 0);
  const tested = all.filter((m) => m.verification_count > 0).length;

  return (
    <div className="anim-fade">
      <PageHeader
        eyebrow={
          <span className="inline-flex items-center gap-1.5">
            <Library className="size-3.5" /> Metric library
          </span>
        }
        title="How every number is calculated"
        sub="The governed metric registry: plain-English definition, formula, the industry standard it follows and the automated tests that verify it. The same definitions appear when you hover any number."
        chips={
          q.data && (
            <>
              <Chip>{all.length} metrics</Chip>
              <Chip tone="accent">{all.filter((m) => m.tier === "headline").length} headline</Chip>
              <Chip tone="good">{tested} with automated tests</Chip>
            </>
          )
        }
      />
      <div className="sticky top-14 z-10 -mx-1 mb-4 flex flex-wrap items-center gap-2 bg-canvas/90 px-1 py-2 backdrop-blur">
        <div className="relative w-full max-w-sm">
          <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-fg-3" />
          <Input ref={input} value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search metrics, families or standards (e.g. pme)…" className="w-full pl-8" data-testid="metric-search" aria-label="Search metrics" autoFocus />
        </div>
        <Segmented<string>
          value={tier}
          onChange={setTier}
          options={[
            { id: "all", label: "All" },
            { id: "headline", label: "Headline" },
            { id: "supporting", label: "Supporting" },
            { id: "context", label: "Context" },
          ]}
        />
        <span className="ml-auto text-[12px] text-fg-3 tnum">{count} shown</span>
      </div>
      {q.isLoading ? (
        <div className="space-y-2">
          {Array.from({ length: 8 }).map((_, i) => (
            <Skeleton key={i} className="h-10" />
          ))}
        </div>
      ) : q.error ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !count ? (
        <EmptyState icon={Search} title={`No metric matches “${search}”`} body="Try a family (e.g. “credit”), a standard (e.g. “GIPS”) or a short name (e.g. “irr”)." action={<Button onClick={() => setSearch("")}>Clear search</Button>} />
      ) : (
        <div className="space-y-6" data-testid="metric-library">
          {groups.map(([fam, ms]) => (
            <section key={fam} data-testid="metric-family">
              <h2 className="mb-2 flex items-baseline gap-2 text-[13px] font-semibold text-fg">
                {fam} <span className="text-[12px] font-normal text-fg-3">{ms.length}</span>
              </h2>
              <div className="divide-y divide-line overflow-hidden rounded-xl border border-line bg-surface">
                {ms.map((m) => (
                  <button
                    key={m.metric}
                    onClick={() => setOpen(m.metric)}
                    data-testid="metric-row"
                    data-metric={m.metric}
                    className={cx("grid w-full grid-cols-[minmax(0,14rem)_minmax(0,1fr)_auto] items-center gap-4 px-3.5 py-2.5 text-left hover:bg-hover focus-visible:bg-hover focus-visible:outline-none", open === m.metric && "bg-hover")}
                  >
                    <span className="min-w-0">
                      <span className="flex items-center gap-1.5">
                        <span className="truncate text-[13px] font-medium text-fg">{metricLabel(m.metric)}</span>
                        {m.tier === "headline" && <span className="rounded bg-accent-soft px-1 py-px text-[10px] font-medium text-accent">Headline</span>}
                      </span>
                      <code className="text-[11px] text-fg-3">{m.metric}</code>
                    </span>
                    <span className="min-w-0 truncate text-[12.5px] text-fg-2" title={m.standard ?? undefined}>
                      {m.standard ?? <span className="text-fg-3">Platform definition</span>}
                    </span>
                    <span className="flex items-center gap-3 text-[11.5px]">
                      <span className="hidden text-fg-3 md:inline">{unitLabel(m.unit)}</span>
                      <TrustMarker count={m.verification_count} compact />
                    </span>
                  </button>
                ))}
              </div>
            </section>
          ))}
        </div>
      )}
      <MetricDrawer metric={open || null} onClose={() => setOpen("")} />
    </div>
  );
}

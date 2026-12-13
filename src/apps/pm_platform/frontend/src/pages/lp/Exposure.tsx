import { Fragment, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ChevronDown, ChevronRight, Code2, Network, Search, Sparkles, X } from "lucide-react";
import { useApi } from "@/app/session";
import { useUi } from "@/app/ui-state";
import { BarList, ChartFrame } from "@/components/charts";
import { SectionTitle } from "@/components/domain";
import { KpiGrid, KpiTile } from "@/components/KpiTile";
import { Button, Card, Chip, cx, EmptyState, ErrorState, Input, PageHeader, PageSkeleton, Segmented, useUrlState } from "@/components/ui";
import { humanize, money, pct } from "@/lib/format";
import type { LookThroughRow, LpExposure } from "@/lib/types";

type Dim = "sector" | "region" | "country" | "instrument_or_method";

export default function Exposure() {
  const q = useApi<LpExposure>("/api/lp/exposure");
  const { openAsk } = useUi();
  const [dim, setDim] = useUrlState<Dim>("dim", "sector");
  const [sector, setSector] = useUrlState<string>("sector", "");
  const [filter, setFilter] = useUrlState<string>("q", "");
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());

  const lt = q.data?.look_through ?? [];
  const rows = useMemo(() => {
    const f = filter.toLowerCase();
    return lt.filter((r) => (!sector || r.sector === sector) && (!f || `${r.asset_name} ${r.fund_name} ${r.sector ?? ""} ${r.sponsor ?? ""} ${r.country_code ?? ""}`.toLowerCase().includes(f)));
  }, [lt, sector, filter]);
  const groups = useMemo(() => {
    const m = new Map<string, { fund_id: string; fund_name: string; stake: number; total: number; rows: LookThroughRow[] }>();
    for (const r of rows) {
      const g = m.get(r.fund_id) ?? { fund_id: r.fund_id, fund_name: r.fund_name, stake: r.stake_share, total: 0, rows: [] };
      g.total += r.look_through_usd;
      g.rows.push(r);
      m.set(r.fund_id, g);
    }
    return [...m.values()].sort((a, b) => b.total - a.total);
  }, [rows]);

  if (q.isLoading) return <PageSkeleton />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const d = q.data!;
  const dimRows = d[dim] ?? [];
  const total = lt.reduce((a, r) => a + r.look_through_usd, 0);
  const sponsors = new Set(lt.map((r) => r.sponsor).filter(Boolean));
  const top = d.sector[0];

  return (
    <div className="anim-fade">
      <PageHeader
        title="Exposure"
        sub="Look-through exposure: your share of every company and borrower, traversed through the knowledge graph (Investor → Fund → Company / Borrower)."
        right={
          <Button icon={Sparkles} onClick={() => openAsk(sector ? `What is my look-through exposure to ${sector}?` : "Which borrowers am I exposed to through my credit funds?")}>
            Ask about exposure
          </Button>
        }
      />
      <KpiGrid cols={5}>
        <KpiTile label="Look-through value" term="look_through_value_usd" value={money(total)} foot={<span>{lt.length} positions</span>} />
        <KpiTile label="Funds" value={String(new Set(lt.map((r) => r.fund_id)).size)} foot={<span>with current holdings</span>} />
        <KpiTile label="Companies & borrowers" value={String(new Set(lt.map((r) => r.asset_id)).size)} />
        <KpiTile label="Largest sector" term="weight" value={top ? pct(top.weight, 0) : "—"} foot={<span className="truncate">{top?.dimension_value}</span>} />
        <KpiTile label="Sponsors (credit)" value={String(sponsors.size)} foot={<span>behind your credit funds</span>} />
      </KpiGrid>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.6fr)]">
        <ChartFrame
          title="Breakdown"
          sub="Share of look-through value — click a sector to filter the holdings"
          table={{ columns: [{ key: "dimension_value", label: humanize(dim) }, { key: "look_through_value_usd", label: "Value", fmt: (v) => money(v as number) }, { key: "weight", label: "Share", fmt: (v) => pct(v as number) }], rows: dimRows }}
          testId="exposure-breakdown"
        >
          <div className="mb-3">
            <Segmented<Dim>
              size="sm"
              value={dim}
              onChange={setDim}
              options={[
                { id: "sector", label: "Sector" },
                { id: "region", label: "Region" },
                { id: "country", label: "Country" },
                { id: "instrument_or_method", label: "Valuation method" },
              ]}
            />
          </div>
          <BarList
            items={dimRows.map((r) => ({ key: r.dimension_value, label: dim === "instrument_or_method" ? humanize(r.dimension_value) : r.dimension_value, value: r.look_through_value_usd, share: r.weight }))}
            format={(v) => money(v)}
            onSelect={dim === "sector" ? (k) => setSector(sector === k ? null : k) : undefined}
          />
        </ChartFrame>

        <Card>
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <h3 className="mr-auto text-[13.5px] font-semibold">Holdings by fund</h3>
            {sector && (
              <Chip tone="accent">
                {sector}
                <button aria-label="Clear sector filter" onClick={() => setSector(null)}>
                  <X className="size-3" />
                </button>
              </Chip>
            )}
            <div className="relative w-56">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-fg-3" />
              <Input value={filter} onChange={(e) => setFilter(e.target.value || null)} placeholder="Company, sponsor, country…" className="pl-8" aria-label="Filter holdings" />
            </div>
          </div>
          {groups.length ? (
            <div className="max-h-[520px] overflow-auto rounded-lg border border-line" data-testid="look-through">
              <table className="w-full text-[12.75px]">
                <thead className="sticky top-0 z-[1] bg-subtle text-[11.5px] text-fg-3">
                  <tr>
                    <th className="px-3 py-2 text-left font-medium">Company / borrower</th>
                    <th className="px-3 py-2 text-left font-medium max-md:hidden">Sector</th>
                    <th className="px-3 py-2 text-left font-medium max-lg:hidden">Sponsor</th>
                    <th className="px-3 py-2 text-right font-medium whitespace-nowrap">Asset value</th>
                    <th className="px-3 py-2 text-right font-medium whitespace-nowrap">Look-through</th>
                  </tr>
                </thead>
                <tbody>
                  {groups.map((g) => {
                    const isOpen = !collapsed.has(g.fund_id);
                    return (
                      <Fragment key={g.fund_id}>
                        <tr
                          className="cursor-pointer border-t border-line bg-surface hover:bg-hover"
                          onClick={() => setCollapsed((s) => { const n = new Set(s); if (n.has(g.fund_id)) n.delete(g.fund_id); else n.add(g.fund_id); return n; })}
                        >
                          <td className="px-3 py-2 font-semibold" colSpan={3}>
                            <span className="inline-flex items-center gap-1.5">
                              {isOpen ? <ChevronDown className="size-3.5 text-fg-3" /> : <ChevronRight className="size-3.5 text-fg-3" />}
                              <Link to={`/lp/funds/${g.fund_id}`} onClick={(e) => e.stopPropagation()} className="hover:text-accent hover:underline">
                                {g.fund_name}
                              </Link>
                              <span className="font-normal text-fg-3">· {g.rows.length}</span>
                            </span>
                          </td>
                          <td className="px-3 py-2 text-right text-[12px] whitespace-nowrap text-fg-2 tnum">your share {pct(g.stake, 2)}</td>
                          <td className="px-3 py-2 text-right font-semibold tnum">{money(g.total)}</td>
                        </tr>
                        {isOpen &&
                          g.rows.map((r) => (
                            <tr key={`${g.fund_id}-${r.asset_id}`} className="border-t border-line/60">
                              <td className="py-1.5 pr-3 pl-9">
                                <Link to={`/lp/graph/${encodeURIComponent(`${r.asset_type}:${r.asset_id}`)}`} className="font-medium hover:text-accent hover:underline">
                                  {r.asset_name}
                                </Link>
                                <span className="block text-[11.5px] text-fg-3">
                                  {r.asset_type} · {r.relation === "LENDS_TO" ? "credit" : "equity"} · {r.country_code}
                                </span>
                              </td>
                              <td className="px-3 py-1.5 text-fg-2 max-md:hidden">{r.sector ?? "—"}</td>
                              <td className="px-3 py-1.5 text-fg-2 max-lg:hidden">{r.sponsor ?? "—"}</td>
                              <td className="px-3 py-1.5 text-right text-fg-3 tnum">{money(r.asset_value_usd)}</td>
                              <td className="px-3 py-1.5 text-right tnum">{money(r.look_through_usd)}</td>
                            </tr>
                          ))}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <EmptyState title="No holdings match" body={d.graph_error ? `Graph unavailable: ${d.graph_error}` : "Clear the filters to see all look-through holdings."} />
          )}
          <p className="mt-2 text-[11.5px] text-fg-3">Asset value column shows the whole position; look-through = asset value × your share of the fund.</p>
        </Card>
      </div>

      <SectionTitle>How this was computed</SectionTitle>
      <Card>
        <div className="mb-2 flex flex-wrap items-center gap-1.5 text-[12px]">
          <Network className="size-3.5 text-fg-3" />
          {["Investor", "HAS_STAKE_IN → Fund", "INVESTED_IN / LENDS_TO → Company / Borrower", "IN_SECTOR → Sector", "SPONSORED_BY → Sponsor"].map((p, i) => (
            <span key={p} className="inline-flex items-center gap-1.5">
              {i > 0 && <ChevronRight className="size-3 text-fg-3" />}
              <span className="rounded-md border border-line bg-subtle px-1.5 py-0.5 text-fg-2">{p}</span>
            </span>
          ))}
        </div>
        <details className="group">
          <summary className={cx("flex cursor-pointer list-none items-center gap-1.5 text-[12px] font-medium text-fg-2 hover:text-fg")}>
            <Code2 className="size-3.5" /> Show the governed graph query (kg.lp_look_through)
          </summary>
          <pre className="mt-2 max-h-72 overflow-auto rounded-md bg-subtle p-3 font-mono text-[11px] leading-snug whitespace-pre-wrap text-fg-2">{d.graph_sql?.trim() ?? "—"}</pre>
        </details>
      </Card>
    </div>
  );
}

import { useMemo } from "react";
import { Link, useNavigate } from "react-router-dom";
import { GitMerge, Sparkles } from "lucide-react";
import { useApi } from "@/app/session";
import { useUi } from "@/app/ui-state";
import { BarList, ChartFrame, HeadroomBullet, SERIES, TimeSeries } from "@/components/charts";
import { DataTable } from "@/components/DataTable";
import { InsightList, SectionTitle } from "@/components/domain";
import { KpiGrid, KpiTile } from "@/components/KpiTile";
import { Button, Card, Chip, EmptyState, ErrorState, PageHeader, PageSkeleton, Segmented, StatusChip, Tabs, useUrlState } from "@/components/ui";
import { axisPct, bps, date, humanize, money, pct, pctDelta, price, quarterShort, ratio } from "@/lib/format";
import type { CreditPortfolioRow, GpBriefing, GpCredit, WatchRow } from "@/lib/types";

type Tab = "overview" | "watchlist" | "sponsors" | "overlap";
type Metric = "non_accrual_rate_cost" | "watchlist_rate" | "pct_in_covenant_breach" | "wa_net_leverage" | "wa_interest_coverage" | "wa_ytm" | "expected_loss_rate";
const METRICS: { id: Metric; label: string; fmt: (v: number) => string; axis: (v: number) => string }[] = [
  { id: "non_accrual_rate_cost", label: "Non-accrual", fmt: (v) => pct(v), axis: axisPct },
  { id: "watchlist_rate", label: "Watchlist", fmt: (v) => pct(v), axis: axisPct },
  { id: "pct_in_covenant_breach", label: "Covenant breach", fmt: (v) => pct(v), axis: axisPct },
  { id: "wa_net_leverage", label: "Net leverage", fmt: (v) => ratio(v, 2), axis: (v) => `${v.toFixed(1)}x` },
  { id: "wa_interest_coverage", label: "Interest cover", fmt: (v) => ratio(v, 2), axis: (v) => `${v.toFixed(1)}x` },
  { id: "wa_ytm", label: "YTM", fmt: (v) => pct(v), axis: axisPct },
  { id: "expected_loss_rate", label: "Expected loss", fmt: (v) => pct(v, 2), axis: (v) => `${(v * 100).toFixed(1)}%` },
];
type WFilter = "all" | "breach" | "early" | "deteriorating";

export function sponsorNode(name: string) {
  return `Sponsor:${name.toLowerCase().replace(/[^a-z0-9]/g, "")}`;
}

export default function Credit() {
  const q = useApi<GpCredit>("/api/gp/credit");
  const brief = useApi<GpBriefing>("/api/gp/briefing");
  const [tab, setTab] = useUrlState<Tab>("tab", "overview");
  const [metric, setMetric] = useUrlState<Metric>("metric", "non_accrual_rate_cost");
  const [wf, setWf] = useUrlState<WFilter>("show", "all");
  const nav = useNavigate();
  const { openAsk } = useUi();

  const portfolio = q.data?.portfolio ?? [];
  const funds = useMemo(() => [...new Map(portfolio.map((p) => [p.fund_id, p.fund_name])).entries()], [portfolio]);
  const latestDate = portfolio.reduce((m, p) => (p.as_of_date > m ? p.as_of_date : m), "");
  const prevDate = useMemo(() => [...new Set(portfolio.map((p) => p.as_of_date))].sort().slice(-2)[0], [portfolio]);
  const latest = portfolio.filter((p) => p.as_of_date === latestDate);
  const prev = portfolio.filter((p) => p.as_of_date === prevDate);
  const series = useMemo(() => {
    const m = new Map<string, Record<string, unknown>>();
    for (const p of portfolio) {
      const r = m.get(p.as_of_date) ?? { as_of_date: p.as_of_date };
      r[p.fund_id] = p[metric];
      m.set(p.as_of_date, r);
    }
    return [...m.values()].sort((a, b) => String(a.as_of_date).localeCompare(String(b.as_of_date))).slice(-24);
  }, [portfolio, metric]);

  if (q.isLoading) return <PageSkeleton />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const d = q.data!;
  const par = (rows: CreditPortfolioRow[]) => rows.reduce((a, r) => a + (r.par_outstanding ?? 0), 0);
  const wavg = (rows: CreditPortfolioRow[], k: keyof CreditPortfolioRow) => {
    const w = par(rows) || 1;
    return rows.reduce((a, r) => a + Number(r[k] ?? 0) * (r.par_outstanding ?? 0), 0) / w;
  };
  const breaches = d.watchlist.filter((w) => w.is_breach);
  const early = d.watchlist.filter((w) => w.early_warning && !w.is_breach);
  const wl = d.watchlist.filter((w) => (wf === "breach" ? w.is_breach : wf === "early" ? w.early_warning && !w.is_breach : wf === "deteriorating" ? w.deteriorating : true));
  const creditInsights = (brief.data?.insights ?? []).filter((i) => /credit|non-accrual|covenant|breach/i.test(`${i.link} ${i.title}`) || funds.some(([f]) => i.link.endsWith(f)));
  const m = METRICS.find((x) => x.id === metric)!;
  const fundName = (id: string) => funds.find(([f]) => f === id)?.[1]?.replace("Halcyon Crest ", "") ?? id;

  return (
    <div className="anim-fade">
      <PageHeader
        title="Private credit"
        sub={`Loan book across ${funds.length} credit funds, quarter ending ${date(latestDate)}.`}
        right={
          <Button icon={Sparkles} onClick={() => openAsk("Which sponsors are we most exposed to?")}>
            Ask about sponsors
          </Button>
        }
      />
      <KpiGrid>
        <KpiTile label="Par outstanding" term="par_outstanding" value={money(par(latest))} delta={par(prev) ? par(latest) / par(prev) - 1 : null} deltaText={par(prev) ? pct(par(latest) / par(prev) - 1) : ""} foot={<span>{latest.reduce((a, r) => a + r.open_loan_count, 0)} loans</span>} />
        <KpiTile label="Loans in breach" term="is_breach" value={<span className={breaches.length ? "text-bad-fg" : ""}>{new Set(breaches.map((b) => b.loan_id)).size} loans</span>} foot={<span title={`${new Set(early.map((b) => b.loan_id)).size} more loans in early warning`}>{breaches.length} covenant tests in breach</span>} to="/gp/credit?tab=watchlist&show=breach" />
        <KpiTile label="Non-accrual" term="non_accrual_rate_cost" value={pct(wavg(latest, "non_accrual_rate_cost"))} delta={wavg(latest, "non_accrual_rate_cost") - wavg(prev, "non_accrual_rate_cost")} deltaText={pctDelta(wavg(latest, "non_accrual_rate_cost") - wavg(prev, "non_accrual_rate_cost"), 2)} upIsGood={false} />
        <KpiTile label="Downgraded QoQ" term="pct_downgraded_qoq" value={pct(wavg(latest, "pct_downgraded_qoq"))} foot={<span>share of par</span>} />
        <KpiTile label="WA net leverage" term="wa_net_leverage" value={ratio(wavg(latest, "wa_net_leverage"), 2)} delta={wavg(latest, "wa_net_leverage") - wavg(prev, "wa_net_leverage")} deltaText={`${(wavg(latest, "wa_net_leverage") - wavg(prev, "wa_net_leverage")).toFixed(2)}x`} upIsGood={false} />
        <KpiTile label="WA yield to maturity" term="wa_ytm" value={pct(wavg(latest, "wa_ytm"))} foot={<span>spread {bps(wavg(latest, "wa_spread_bps"))}</span>} />
      </KpiGrid>

      <Tabs<Tab>
        className="mb-4"
        value={tab}
        onChange={setTab}
        tabs={[
          { id: "overview", label: "Portfolio" },
          { id: "watchlist", label: "Covenant watchlist", count: new Set(d.watchlist.map((w) => w.loan_id)).size },
          { id: "sponsors", label: "Sponsor exposure", count: d.sponsor_exposure.length },
          { id: "overlap", label: "Obligor overlap", count: d.obligor_overlap.length },
        ]}
      />

      {tab === "overview" && (
        <>
          {creditInsights.length > 0 && (
            <>
              <SectionTitle>What changed this quarter</SectionTitle>
              <InsightList insights={creditInsights} testId="credit-insights" />
            </>
          )}
          <SectionTitle right={<Segmented<Metric> size="sm" value={metric} onChange={setMetric} options={METRICS.map((x) => ({ id: x.id, label: x.label }))} />}>Portfolio metrics over time</SectionTitle>
          <ChartFrame
            title={`${m.label} by fund`}
            sub="Last 24 quarters; each fund keeps its colour across metrics"
            legend={funds.map(([id], i) => ({ label: fundName(id), color: SERIES[i % 8] }))}
            table={{ columns: [{ key: "as_of_date", label: "Quarter", fmt: (v) => quarterShort(String(v)) }, ...funds.map(([id]) => ({ key: id, label: fundName(id), fmt: (v: unknown) => (typeof v === "number" ? m.fmt(v) : "—") }))], rows: series }}
            testId="credit-metric-chart"
          >
            <TimeSeries data={series} series={funds.map(([id], i) => ({ key: id, label: fundName(id), color: SERIES[i % 8] }))} yFormat={m.axis} height={260} />
          </ChartFrame>
          <SectionTitle>Funds at {quarterShort(latestDate)}</SectionTitle>
          <DataTable
            rows={latest}
            rowKey={(r) => r.fund_id}
            onRowClick={(r) => nav(`/gp/funds/${r.fund_id}?tab=portfolio`)}
            exportName="credit-portfolio"
            initialSort={{ key: "par_outstanding", dir: "desc" }}
            columns={[
              { key: "fund_name", label: "Fund", render: (r) => <span className="font-medium">{r.fund_name}</span> },
              { key: "open_loan_count", label: "Loans", align: "right" },
              { key: "par_outstanding", label: "Par", align: "right", render: (r) => money(r.par_outstanding) },
              { key: "wa_price", label: "WA price", align: "right", render: (r) => price(r.wa_price), hideBelow: "lg" },
              { key: "wa_spread_bps", label: "Spread", align: "right", render: (r) => bps(r.wa_spread_bps), hideBelow: "lg" },
              { key: "wa_ytm", label: "YTM", term: "wa_ytm", align: "right", render: (r) => pct(r.wa_ytm) },
              { key: "wa_net_leverage", label: "Net lev.", term: "wa_net_leverage", align: "right", render: (r) => ratio(r.wa_net_leverage, 2) },
              { key: "wa_interest_coverage", label: "ICR", term: "wa_interest_coverage", align: "right", render: (r) => ratio(r.wa_interest_coverage, 2), hideBelow: "xl" },
              { key: "non_accrual_rate_cost", label: "Non-accrual", term: "non_accrual_rate_cost", align: "right", render: (r) => pct(r.non_accrual_rate_cost) },
              { key: "watchlist_rate", label: "Watchlist", term: "watchlist_rate", align: "right", render: (r) => pct(r.watchlist_rate) },
              { key: "top10_obligor_concentration", label: "Top-10 conc.", term: "top10_obligor_concentration", align: "right", render: (r) => pct(r.top10_obligor_concentration), hideBelow: "xl" },
            ]}
          />
        </>
      )}

      {tab === "watchlist" && (
        <DataTable<WatchRow>
          testId="watchlist"
          rows={wl}
          rowKey={(w, i) => `${w.loan_id}-${w.covenant_type}-${i}`}
          onRowClick={(w) => nav(`/gp/credit/loans/${w.loan_id}`)}
          filterable
          filterPlaceholder="Borrower, sector, covenant…"
          urlKey="wl"
          initialSort={{ key: "headroom_pct", dir: "asc" }}
          exportName="covenant-watchlist"
          toolbar={
            <Segmented<WFilter>
              value={wf}
              onChange={setWf}
              options={[
                { id: "all", label: `All tests (${d.watchlist.length})` },
                { id: "breach", label: `Tests in breach (${breaches.length})` },
                { id: "early", label: `Early warning (${early.length})` },
                { id: "deteriorating", label: "Deteriorating" },
              ]}
            />
          }
          columns={[
            { key: "borrower_name", label: "Borrower", render: (w) => <div><div className="font-medium">{w.borrower_name}</div><div className="text-[11.5px] text-fg-3">{w.loan_id} · {w.sector}</div></div> },
            { key: "fund_id", label: "Fund", render: (w) => <span className="text-fg-2">{fundName(w.fund_id)}</span>, hideBelow: "lg" },
            { key: "covenant_type", label: "Covenant", render: (w) => humanize(w.covenant_type) },
            { key: "threshold", label: "Threshold", align: "right", render: (w) => ratio(w.threshold, 2), hideBelow: "md" },
            { key: "actual_value", label: "Actual", align: "right", render: (w) => ratio(w.actual_value, 2) },
            { key: "headroom_pct", label: "Headroom", term: "headroom_pct", render: (w) => <HeadroomBullet value={w.headroom_pct} /> },
            { key: "headroom_change", label: "Δ QoQ", align: "right", render: (w) => <span className={(w.headroom_change ?? 0) < 0 ? "text-bad-fg" : "text-fg-2"}>{pctDelta(w.headroom_change)}</span>, hideBelow: "xl" },
            { key: "breaches_last_4", label: "Breaches (4Q)", align: "right", hideBelow: "lg" },
            { key: "is_breach", label: "State", render: (w) => (w.is_breach ? <StatusChip status="BREACH" label="Breach" /> : w.early_warning ? <StatusChip status="WARN" label="Early warning" /> : w.deteriorating ? <Chip tone="warn">Deteriorating</Chip> : <Chip>Watch</Chip>) },
          ]}
        />
      )}

      {tab === "sponsors" && (
        <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
          <ChartFrame title="Exposure by sponsor" sub="Fund → LENDS_TO → Borrower → SPONSORED_BY → Sponsor (knowledge graph)" table={{ columns: [{ key: "sponsor", label: "Sponsor" }, { key: "exposure_usd", label: "Exposure", fmt: (v) => money(v as number) }], rows: d.sponsor_exposure }} testId="sponsor-chart">
            {d.sponsor_exposure.length ? (
              <BarList items={d.sponsor_exposure.map((s) => ({ key: s.sponsor, label: s.sponsor, value: s.exposure_usd }))} format={(v) => money(v)} onSelect={(k) => nav(`/gp/graph/${encodeURIComponent(sponsorNode(k))}`)} />
            ) : (
              <EmptyState title="No sponsor exposure" body={d.sponsor_exposure_error ?? "No sponsor-backed borrowers at the latest quarter."} />
            )}
          </ChartFrame>
          <DataTable
            rows={d.sponsor_exposure}
            rowKey={(s) => s.sponsor}
            onRowClick={(s) => nav(`/gp/graph/${encodeURIComponent(sponsorNode(s.sponsor))}`)}
            initialSort={{ key: "exposure_usd", dir: "desc" }}
            columns={[
              { key: "sponsor", label: "Sponsor", render: (s) => <span className="font-medium">{s.sponsor}</span> },
              { key: "borrowers", label: "Borrowers", align: "right" },
              { key: "funds", label: "Funds", align: "right" },
              { key: "exposure_usd", label: "Exposure", term: "exposure_usd", align: "right", render: (s) => money(s.exposure_usd) },
              { key: "worst_rating", label: "Worst rating", term: "internal_risk_rating", align: "right", render: (s) => <span className={s.worst_rating >= 5 ? "font-medium text-bad-fg" : ""}>{s.worst_rating}</span> },
              { key: "also_our_gp", label: "Also our GP?", render: (s) => (s.also_our_gp ? <Chip tone="warn">Yes — conflict check</Chip> : <span className="text-fg-3">No</span>) },
            ]}
          />
        </div>
      )}

      {tab === "overlap" &&
        (d.obligor_overlap.length ? (
          <DataTable
            rows={d.obligor_overlap}
            rowKey={(_r, i) => String(i)}
            exportName="obligor-overlap"
            columns={Object.keys(d.obligor_overlap[0]).map((k) => ({ key: k, label: humanize(k), align: typeof d.obligor_overlap[0][k] === "number" ? ("right" as const) : undefined }))}
          />
        ) : (
          <Card>
            <EmptyState
              icon={GitMerge}
              title="No obligor overlap at the latest quarter"
              body={d.obligor_overlap_error ?? "No borrower is financed by more than one fund, and no portfolio company also appears in the credit book (Company SAME_ENTITY_AS Borrower)."}
              action={<Link to="/gp/data-quality"><Button>Check graph integrity</Button></Link>}
            />
          </Card>
        ))}
    </div>
  );
}

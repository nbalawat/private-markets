import { irrReason } from "@/lib/reasons";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, ArrowRight } from "lucide-react";
import { useApi } from "@/app/session";
import { ChartFrame, SERIES, TimeSeries } from "@/components/charts";
import { DataTable } from "@/components/DataTable";
import { SectionTitle, StrategyChip } from "@/components/domain";
import { KpiGrid, KpiTile } from "@/components/KpiTile";
import { Chip, EmptyState, ErrorState, PageHeader, PageSkeleton, Skeleton, StatusChip, Reason } from "@/components/ui";
import { axisMult, date, humanize, money, mult, pct, quarterShort, relDays } from "@/lib/format";
import type { FundLatest, LiquidityRow, LpRequest, Notice, ProgrammePoint } from "@/lib/types";

export interface Investor360 {
  programme: (ProgrammePoint & { investor_name: string; investor_type: string; region: string; relationship_manager: string })[];
  funds: FundLatest[];
  liquidity: LiquidityRow[];
  notices: Notice[];
  requests: LpRequest[];
}

/** Compact LP 360 used in the IR request side panel (J10) and the investor page. */
export function InvestorSummary({ investorId, compact = false }: { investorId: string; compact?: boolean }) {
  const q = useApi<Investor360>(`/api/gp/investors/${investorId}`);
  if (q.isLoading) return <Skeleton className="h-48" />;
  if (q.error) return <ErrorState error={q.error} />;
  const d = q.data!;
  const all = d.programme.filter((p) => p.portfolio_scope === "ALL");
  const last = all[all.length - 1];
  const liq = [...d.liquidity].sort((a, b) => a.as_of_date.localeCompare(b.as_of_date)).at(-1);
  if (!last) return <EmptyState title="No positions" />;
  return (
    <div className="space-y-4" data-testid="investor-summary">
      <div className="grid grid-cols-3 gap-2">
        {[
          ["Commitment", money(last.commitment)],
          ["NAV", money(last.nav)],
          ["Unfunded", money(last.unfunded)],
          ["TVPI", mult(last.tvpi)],
          ["Net IRR", pct(last.irr)],
          ["DPI", mult(last.dpi)],
        ].map(([k, v]) => (
          <div key={k} className="rounded-lg border border-line p-2.5">
            <div className="text-[11px] text-fg-3">{k}</div>
            <div className="text-[15px] font-semibold tnum">{v}</div>
          </div>
        ))}
      </div>
      {liq && (
        <div className="text-[12.5px] text-fg-2">
          LTM: {money(liq.calls_ltm_usd)} called, {money(liq.distributions_ltm_usd)} distributed.
        </div>
      )}
      <div>
        <div className="mb-1 text-[12px] font-medium text-fg-2">Commitments ({d.funds.length})</div>
        <div className="divide-y divide-line rounded-lg border border-line">
          {d.funds.slice(0, compact ? 6 : 50).map((f) => (
            <Link key={f.fund_id} to={`/gp/funds/${f.fund_id}`} className="grid grid-cols-[1fr_auto_auto] gap-3 px-3 py-1.5 text-[12.5px] hover:bg-hover">
              <span className="truncate">{f.fund_name}</span>
              <span className="tnum text-fg-2">{money(f.commitment, f.fund_currency)}</span>
              <span className="w-12 text-right tnum">{mult(f.tvpi)}</span>
            </Link>
          ))}
        </div>
      </div>
      <div>
        <div className="mb-1 text-[12px] font-medium text-fg-2">Recent notices</div>
        {d.notices.length ? (
          <div className="divide-y divide-line rounded-lg border border-line">
            {d.notices.slice(0, 5).map((n) => (
              <div key={n.notice_id} className="flex items-center gap-2 px-3 py-1.5 text-[12.5px]">
                <span className="flex-1 truncate">{n.fund_name}</span>
                <span className="tnum">{money(n.amount, n.currency)}</span>
                {n.acknowledged_at ? <Chip tone="good">acked</Chip> : <Chip tone="warn">pending</Chip>}
              </div>
            ))}
          </div>
        ) : (
          <div className="text-[12.5px] text-fg-3">No notices published yet.</div>
        )}
      </div>
      {compact && (
        <Link to={`/gp/investors/${investorId}`} className="inline-flex items-center gap-1 text-[12.5px] font-medium text-accent hover:underline">
          Open LP 360 <ArrowRight className="size-3.5" />
        </Link>
      )}
    </div>
  );
}

export default function Investor() {
  const { investorId = "" } = useParams();
  const q = useApi<Investor360>(`/api/gp/investors/${investorId}`);
  const nav = useNavigate();
  if (q.isLoading) return <PageSkeleton />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const d = q.data!;
  const all = d.programme.filter((p) => p.portfolio_scope === "ALL");
  const last = all[all.length - 1];
  const liq = [...d.liquidity].sort((a, b) => a.as_of_date.localeCompare(b.as_of_date)).at(-1);
  return (
    <div className="anim-fade">
      <Link to="/gp/investors" className="mb-2 inline-flex items-center gap-1 text-[12px] text-fg-3 hover:text-fg">
        <ArrowLeft className="size-3" /> Investors
      </Link>
      <PageHeader
        eyebrow={`LP 360 · ${investorId}`}
        title={last?.investor_name ?? investorId}
        chips={
          last && (
            <>
              <Chip>{humanize(last.investor_type)}</Chip>
              <Chip>{last.region}</Chip>
              <span className="text-[12px] text-fg-3">RM: {last.relationship_manager} · as of {date(last.as_of_date)}</span>
            </>
          )
        }
      />
      {last && (
        <KpiGrid>
          <KpiTile label="Commitment" term="commitment" value={money(last.commitment)} />
          <KpiTile label="NAV" term="nav" value={money(last.nav)} spark={all.slice(-12).map((p) => p.nav)} />
          <KpiTile label="Unfunded" term="unfunded" value={money(last.unfunded)} />
          <KpiTile label="TVPI" term="tvpi" value={mult(last.tvpi)} spark={all.slice(-12).map((p) => p.tvpi)} />
          <KpiTile label="Net IRR" term="irr" value={pct(last.irr)} />
          <KpiTile label="Calls / dist. LTM" term="net_cash_flow_ltm_usd" value={`${money(liq?.calls_ltm_usd)} / ${money(liq?.distributions_ltm_usd)}`} />
        </KpiGrid>
      )}
      <ChartFrame title="Programme multiples" legend={[{ label: "TVPI", color: SERIES[0] }, { label: "DPI", color: SERIES[1] }]} table={{ columns: [{ key: "as_of_date", label: "Quarter", fmt: (v) => quarterShort(String(v)) }, { key: "tvpi", label: "TVPI", fmt: (v) => mult(v as number) }, { key: "dpi", label: "DPI", fmt: (v) => mult(v as number) }], rows: all }}>
        <TimeSeries data={all.filter((p) => (p.paid_in ?? 0) > 0)} series={[{ key: "tvpi", label: "TVPI", color: SERIES[0] }, { key: "dpi", label: "DPI", color: SERIES[1] }]} yFormat={axisMult} />
      </ChartFrame>
      <SectionTitle>Commitments</SectionTitle>
      <DataTable
        rows={d.funds}
        rowKey={(f) => f.fund_id}
        onRowClick={(f) => nav(`/gp/funds/${f.fund_id}?tab=lps`)}
        initialSort={{ key: "commitment", dir: "desc" }}
        columns={[
          { key: "fund_name", label: "Fund", render: (f) => <div><div className="font-medium">{f.fund_name}</div><StrategyChip strategy={f.strategy} sub={f.sub_strategy} /></div> },
          { key: "commitment", label: "Commitment", term: "commitment", align: "right", render: (f) => money(f.commitment, f.fund_currency) },
          { key: "nav", label: "NAV", term: "nav", align: "right", render: (f) => money(f.nav, f.fund_currency) },
          { key: "unfunded", label: "Unfunded", term: "unfunded", align: "right", render: (f) => money(f.unfunded, f.fund_currency) },
          { key: "tvpi", label: "TVPI", term: "tvpi", align: "right", render: (f) => mult(f.tvpi) },
          { key: "irr", label: "Net IRR", term: "irr", align: "right", render: (f) => (f.irr == null ? <Reason why={irrReason(f as unknown as Record<string, unknown>)} /> : pct(f.irr)) },
        ]}
      />
      <div className="grid gap-4 lg:grid-cols-2">
        <div>
          <SectionTitle>Notices</SectionTitle>
          <DataTable
            rows={d.notices}
            rowKey={(n) => n.notice_id}
            empty={<EmptyState title="No notices yet" />}
            columns={[
              { key: "fund_name", label: "Fund" },
              { key: "notice_type", label: "Type", render: (n) => humanize(n.notice_type) },
              { key: "amount", label: "Amount", align: "right", render: (n) => money(n.amount, n.currency) },
              { key: "acknowledged_at", label: "Ack.", render: (n) => (n.acknowledged_at ? <Chip tone="good">{date(n.acknowledged_at)}</Chip> : <Chip tone="warn">Pending</Chip>) },
            ]}
          />
        </div>
        <div>
          <SectionTitle>Requests</SectionTitle>
          <DataTable
            rows={d.requests}
            rowKey={(r) => r.request_id}
            onRowClick={(r) => nav(`/gp/operations?tab=requests&req=${r.request_id}`)}
            empty={<EmptyState title="No requests" />}
            columns={[
              { key: "subject", label: "Subject", render: (r) => <span className="font-medium">{r.subject}</span> },
              { key: "status", label: "Status", render: (r) => <StatusChip status={r.status} /> },
              { key: "updated_at", label: "Updated", render: (r) => relDays(r.updated_at) },
            ]}
          />
        </div>
      </div>
    </div>
  );
}

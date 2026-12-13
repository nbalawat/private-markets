import { useLpInvestorId } from "./shared";
import { src } from "@/lib/explain";
import { useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ArrowLeft, ArrowRight, FileText } from "lucide-react";
import { useApi } from "@/app/session";
import { ChartFrame, SERIES, TimeSeries, type WaterfallStep, IrrChart } from "@/components/charts";
import { DataTable } from "@/components/DataTable";
import { RestatedChip, SectionTitle, StrategyChip } from "@/components/domain";
import { Explain, useDefinition } from "@/components/Explain";
import { KpiGrid, KpiTile } from "@/components/KpiTile";
import { BRIDGE_TERMS, NavBridge } from "@/components/NavBridge";
import { Drawer } from "@/components/overlay";
import { Button, Card, Chip, EmptyState, ErrorState, KeyValue, PageHeader, PageSkeleton, Reason, Skeleton, StatusChip } from "@/components/ui";
import { irrReason } from "@/lib/reasons";
import { axisMult, axisPct, date, humanize, money, moneyFull, mult, multDelta, pct, pctDelta, quarter, quarterShort } from "@/lib/format";
import type { CapitalAccount, CashFlow, LpFundDetail, NavBridgeRow, Neighbor, Notice, Restatement } from "@/lib/types";

export function Holdings({ fundId, title = "Portfolio holdings" }: { fundId: string; title?: string }) {
  const q = useApi<{ neighbors: Neighbor[] }>(`/api/graph/neighbors?node_id=${encodeURIComponent(`Fund:${fundId}`)}`);
  const rows = (q.data?.neighbors ?? []).filter((n) => n.edge_type === "INVESTED_IN" || n.edge_type === "LENDS_TO").sort((a, b) => (b.amount_usd ?? 0) - (a.amount_usd ?? 0));
  if (q.isLoading) return <Skeleton className="h-40" />;
  if (!rows.length) return <EmptyState title="No current holdings in the graph" body="The fund may be fully realised." />;
  const total = rows.reduce((a, r) => a + (r.amount_usd ?? 0), 0);
  return (
    <div>
      <div className="mb-1.5 flex items-center justify-between text-[12px] text-fg-3">
        <span>{title}</span>
        <span>{rows.length} positions · {money(total)}</span>
      </div>
      <div className="divide-y divide-line rounded-lg border border-line">
        {rows.slice(0, 12).map((r) => {
          const moic = Number(r.properties.gross_moic);
          return (
            <div key={r.neighbor_id} className="grid grid-cols-[1fr_auto_auto] items-center gap-3 px-3 py-2 text-[12.5px]">
              <div className="min-w-0">
                <div className="truncate font-medium">{r.neighbor_label}</div>
                <div className="text-[11.5px] text-fg-3">
                  {r.neighbor_type}
                  {r.properties.deal_type ? ` · ${humanize(r.properties.deal_type)}` : ""}
                  {r.properties.worst_rating ? ` · worst rating ${r.properties.worst_rating}` : ""}
                </div>
              </div>
              <span className="text-right tnum text-fg-2">{Number.isFinite(moic) && moic > 0 ? `${moic.toFixed(2)}x` : ""}</span>
              <span className="w-20 text-right font-medium tnum">{money(r.amount_usd)}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function BridgeDrawer({ fundId, row, step, flows, ccy, onClose }: { fundId: string; row: NavBridgeRow; step: WaterfallStep; flows: CashFlow[]; ccy: string; onClose: () => void }) {
  const def = useDefinition(BRIDGE_TERMS[step.key]);
  const inQuarter = flows.filter((f) => f.flow_date > row.prev_as_of && f.flow_date <= row.as_of_date);
  const mine = step.key === "distributions" ? inQuarter.filter((f) => f.direction === "DISTRIBUTION") : step.key === "contributions" || step.key === "fees_and_expenses" ? inQuarter.filter((f) => f.direction !== "DISTRIBUTION") : [];
  return (
    <Drawer open onClose={onClose} title={`${step.label} · ${quarter(row.as_of_date)}`} sub={row.fund_name} width={560}>
      <div data-testid="bridge-drawer" className="space-y-5">
        <Card className="bg-subtle shadow-none">
          <div className="text-[12px] text-fg-3">{step.label}</div>
          <div className="text-[26px] font-semibold tracking-tight tnum">
            {step.value >= 0 ? "+" : "−"}
            {money(Math.abs(step.value), ccy)}
          </div>
          <div className="text-[12.5px] text-fg-2">
            {pct(row.begin_nav ? step.value / row.begin_nav : null)} of opening NAV ({money(row.begin_nav, ccy)}) · fund level, {ccy}
          </div>
          {def.data?.definition && <p className="mt-2 border-t border-line pt-2 text-[12.5px] text-fg-2">{def.data.definition}</p>}
        </Card>
        {step.key === "fees_and_expenses" && (
          <KeyValue
            items={[
              { k: "Management fees", v: money(row.management_fees, ccy) },
              { k: "Fund expenses", v: money(row.fund_expenses, ccy) },
            ]}
          />
        )}
        {mine.length > 0 && (
          <div>
            <div className="mb-1.5 text-[12px] font-medium text-fg-2">Your cash flows in this quarter</div>
            <div className="divide-y divide-line rounded-lg border border-line">
              {mine.map((f, i) => (
                <div key={i} className="flex items-center justify-between px-3 py-2 text-[12.5px]">
                  <span>
                    {date(f.flow_date)} · {humanize(f.transaction_type)}
                    {f.transaction_subtype ? ` (${humanize(f.transaction_subtype).toLowerCase()})` : ""}
                  </span>
                  <span className="font-medium tnum">{moneyFull(f.amount, f.currency)}</span>
                </div>
              ))}
            </div>
          </div>
        )}
        {(step.key === "gross_value_change" || step.key === "other" || step.key === "carried_interest_change" || step.key === "distributions") && (
          <div data-testid="bridge-holdings">
            <Holdings fundId={fundId} title="Contributing holdings (knowledge graph, latest quarter) — value and gross multiple" />
            <p className="mt-2 text-[11.5px] text-fg-3">Deal-level valuation movements and GP commentary are published with the quarterly report.</p>
          </div>
        )}
      </div>
    </Drawer>
  );
}

function StatementDrawer({ s, flows, notices, fundId, onClose }: { s: CapitalAccount; flows: CashFlow[]; notices: Notice[]; fundId: string; onClose: () => void }) {
  const movements = flows.filter((f) => f.flow_date >= s.period_start_date && f.flow_date <= s.period_end_date);
  const periodNotices = notices.filter((n) => n.fund_id === fundId && ((n.effective_date ?? "") >= s.period_start_date || (n.due_date ?? "") >= s.period_start_date) && (n.effective_date ?? "") <= s.period_end_date);
  const lines: [string, number, string?][] = [
    ["Beginning balance", s.beginning_balance, "beginning_balance"],
    ["Contributions — investments", s.contributions_investments],
    ["Contributions — management fees", s.contributions_management_fees],
    ["Contributions — expenses", s.contributions_expenses],
    ["Distributions", -Math.abs(s.distributions), "distributions"],
    ["Net investment income & gains", s.net_investment_income_and_gains],
    ["Ending balance", s.ending_balance, "ending_balance"],
  ];
  return (
    <Drawer open onClose={onClose} title={`Capital account statement · ${quarter(s.period_end_date)}`} sub={`${date(s.period_start_date)} – ${date(s.period_end_date)} · issued ${date(s.issued_date)}`}>
      <div className="space-y-5" data-testid="statement-drawer">
        <div className="rounded-lg border border-line">
          {lines.map(([l, v, term], i) => (
            <div key={l} className={`flex items-center justify-between px-3 py-2 text-[12.5px] ${i === 0 || i === lines.length - 1 ? "bg-subtle font-semibold" : "border-t border-line"}`}>
              <span>{term ? <Explain term={term}>{l}</Explain> : l}</span>
              <span className="tnum">{moneyFull(v, s.currency)}</span>
            </div>
          ))}
        </div>
        <KeyValue
          cols={3}
          items={[
            { k: <Explain term="commitment">Commitment</Explain>, v: money(s.commitment_amount, s.currency) },
            { k: "Cumulative contributions", v: money(s.cumulative_contributions, s.currency) },
            { k: <Explain term="unfunded">Unfunded</Explain>, v: money(s.unfunded_commitment, s.currency) },
          ]}
        />
        <div>
          <div className="mb-1.5 text-[12px] font-medium text-fg-2">Movements in this period ({movements.length})</div>
          {movements.length ? (
            <div className="divide-y divide-line rounded-lg border border-line" data-testid="statement-movements">
              {movements.map((f, i) => {
                const n = periodNotices.find((x) => (x.notice_type === "CAPITAL_CALL") === (f.direction !== "DISTRIBUTION"));
                return (
                  <div key={i} className="flex items-center justify-between gap-3 px-3 py-2 text-[12.5px]">
                    <div className="min-w-0">
                      <div>
                        {date(f.flow_date)} · {humanize(f.transaction_type)}
                        {f.transaction_subtype ? <span className="text-fg-3"> · {humanize(f.transaction_subtype).toLowerCase()}</span> : null}
                      </div>
                      <div className="text-[11.5px] text-fg-3">Cash flow record · {f.direction === "DISTRIBUTION" ? "received" : "paid"}</div>
                    </div>
                    <div className="flex items-center gap-2">
                      {n && (
                        <Link to={`/lp/documents?notice=${n.notice_id}`} className="inline-flex items-center gap-1 text-[12px] text-accent hover:underline">
                          <FileText className="size-3" /> Notice
                        </Link>
                      )}
                      <span className={`font-medium tnum ${f.direction === "DISTRIBUTION" ? "text-good-fg" : ""}`}>
                        {f.direction === "DISTRIBUTION" ? "+" : "−"}
                        {moneyFull(f.amount, f.currency)}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          ) : (
            <p className="text-[12.5px] text-fg-3">No cash movements in this period — the change is valuation only.</p>
          )}
        </div>
      </div>
    </Drawer>
  );
}

export default function Fund() {
  const { fundId = "" } = useParams();
  const q = useApi<LpFundDetail>(`/api/lp/funds/${fundId}`);
  const notices = useApi<Notice[]>("/api/lp/notices");
  const [sp, setSp] = useSearchParams();
  const [bridgeSel, setBridgeSel] = useState<{ row: NavBridgeRow; step: WaterfallStep } | null>(null);
  const stmtId = sp.get("statement");
  const inv = useLpInvestorId();

  const d = q.data;
  const hist = useMemo(() => (d?.history ?? []).filter((h) => (h.paid_in ?? 0) > 0), [d]);
  const restated: Restatement[] = useMemo(() => (d?.restatements ?? []).filter((r) => r.was_restated || r.estimate_vs_final_pct !== null).sort((a, b) => b.period_end_date.localeCompare(a.period_end_date)), [d]);

  if (q.isLoading) return <PageSkeleton />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  if (!d || d.error)
    return (
      <Card>
        <EmptyState title="You have no position in this fund" body="Only funds in which your organisation holds a commitment are visible here." action={<Link to="/lp/portfolio"><Button icon={ArrowLeft}>Back to portfolio</Button></Link>} />
      </Card>
    );

  const ccy = d.fund.fund_currency ?? "USD";
  const last = hist[hist.length - 1];
  const prev = hist[hist.length - 2];
  const delta = (k: "tvpi" | "dpi" | "irr") => (last && prev && last[k] != null && prev[k] != null ? (last[k] as number) - (prev[k] as number) : null);
  const restatedSet = new Set(restated.filter((r) => r.was_restated).map((r) => r.period_end_date.slice(0, 10)));
  const markers = hist.filter((h) => restatedSet.has(h.as_of_date.slice(0, 10)) && h.tvpi !== null).map((h) => ({ x: h.as_of_date, y: h.tvpi as number, label: "restated" }));
  const statements = [...d.capital_accounts].sort((a, b) => b.period_end_date.localeCompare(a.period_end_date));
  const stmt = statements.find((s) => s.period_end_date === stmtId);

  return (
    <div className="anim-fade">
      <Link to="/lp/portfolio" className="mb-2 inline-flex items-center gap-1 text-[12px] text-fg-3 hover:text-fg">
        <ArrowLeft className="size-3" /> Portfolio
      </Link>
      <PageHeader
        title={d.fund.fund_name ?? fundId}
        chips={
          <>
            <StrategyChip strategy={d.fund.strategy} sub={d.fund.sub_strategy} />
            <Chip>Vintage {d.fund.vintage_year}</Chip>
            <Chip>{ccy}</Chip>
            {d.fund.primary_benchmark && <Chip>vs {d.fund.primary_benchmark}</Chip>}
            {restatedSet.size > 0 && <RestatedChip />}
            {last && <span className="text-[12px] text-fg-3">Your position as of {date(last.as_of_date)}</span>}
          </>
        }
      />
      {last && (
        <KpiGrid>
          <KpiTile label="Your NAV" term="nav" source={inv ? src.lpFund("nav", inv, fundId, last.as_of_date, d.fund.fund_name) : null} value={money(last.nav, ccy)} spark={hist.slice(-12).map((h) => h.nav)} />
          <KpiTile label="Paid-in" term="paid_in" source={inv ? src.lpFund("paid_in", inv, fundId, last.as_of_date, d.fund.fund_name) : null} value={money(last.paid_in, ccy)} foot={<span>{money(last.unfunded, ccy)} unfunded</span>} />
          <KpiTile label="Distributed" term="distributed" source={inv ? src.lpFund("distributed", inv, fundId, last.as_of_date, d.fund.fund_name) : null} value={money(last.distributed, ccy)} />
          <KpiTile label="TVPI" term="tvpi" source={inv ? src.lpFund("tvpi", inv, fundId, last.as_of_date, d.fund.fund_name) : null} value={mult(last.tvpi)} delta={delta("tvpi")} deltaText={multDelta(delta("tvpi"))} spark={hist.slice(-12).map((h) => h.tvpi)} />
          <KpiTile label="DPI" term="dpi" source={inv ? src.lpFund("dpi", inv, fundId, last.as_of_date, d.fund.fund_name) : null} value={mult(last.dpi)} delta={delta("dpi")} deltaText={multDelta(delta("dpi"))} spark={hist.slice(-12).map((h) => h.dpi)} />
          <KpiTile label="Net IRR" term="irr" source={inv ? src.lpFund("irr", inv, fundId, last.as_of_date, d.fund.fund_name) : null} value={last.irr == null ? <Reason why={irrReason(last as unknown as Record<string, unknown>)} /> : pct(last.irr)} delta={delta("irr")} deltaText={pctDelta(delta("irr"))} foot={<span>KS-PME {mult(last.ks_pme)}</span>} />
        </KpiGrid>
      )}

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
        {d.nav_bridge.length ? (
          <NavBridge
            rows={d.nav_bridge}
            restatements={d.restatements}
            ccy={ccy}
            quarterParam={sp.get("q")}
            setQuarterParam={(v) => setSp((p) => { const n = new URLSearchParams(p); if (v) n.set("q", v); else n.delete("q"); return n; }, { replace: true })}
            onSelect={(row, step) => setBridgeSel({ row, step })}
          />
        ) : (
          <Card>
            <EmptyState title="No NAV bridge available" body="The fund has not reported quarterly NAV components yet." />
          </Card>
        )}
        <div className="grid gap-4">
          <ChartFrame
            title="Multiples"
            sub={markers.length ? "Amber dots mark restated quarters" : "Your TVPI and DPI in this fund"}
            legend={[
              { label: "TVPI", color: SERIES[0] },
              { label: "DPI", color: SERIES[1] },
            ]}
            table={{ columns: [{ key: "as_of_date", label: "Quarter", fmt: (v) => quarterShort(String(v)) }, { key: "tvpi", label: "TVPI", fmt: (v) => mult(v as number) }, { key: "dpi", label: "DPI", fmt: (v) => mult(v as number) }], rows: hist }}
          >
            <TimeSeries explain={(r, k) => (inv ? src.lpFund(k, inv, fundId, String(r.as_of_date), d.fund.fund_name) : null)} data={hist} series={[{ key: "tvpi", label: "TVPI", color: SERIES[0] }, { key: "dpi", label: "DPI", color: SERIES[1] }]} yFormat={axisMult} height={150} markers={markers} refLines={[{ y: 1, label: "1.0x" }]} />
          </ChartFrame>
          <ChartFrame title="Net IRR" sub="Since inception · first 2 years NM (not meaningful)" table={{ columns: [{ key: "as_of_date", label: "Quarter", fmt: (v) => quarterShort(String(v)) }, { key: "irr", label: "Net IRR", fmt: (v) => pct(v as number) }], rows: hist }}>
            <IrrChart explain={(r, k) => (inv ? src.lpFund(k, inv, fundId, String(r.as_of_date), d.fund.fund_name) : null)} data={hist} series={[{ key: "irr", label: "Net IRR", color: SERIES[0] }]} yFormat={axisPct} height={120} />
          </ChartFrame>
        </div>
      </div>

      <SectionTitle id="statements" right={<span className="text-[12px] text-fg-3">Click a statement to tie each movement to its cash flow and notice</span>}>
        Capital account statements
      </SectionTitle>
      <DataTable
        testId="capital-accounts"
        rows={statements}
        rowKey={(s) => s.period_end_date}
        selectedKey={stmtId}
        onRowClick={(s) => setSp((p) => { const n = new URLSearchParams(p); n.set("statement", s.period_end_date); return n; })}
        maxHeight={360}
        exportName={`capital-account-${fundId}`}
        columns={[
          { key: "period_end_date", label: "Period", render: (s) => <span className="font-medium">{quarter(s.period_end_date)}</span> },
          { key: "beginning_balance", label: "Beginning", term: "beginning_balance", align: "right", render: (s) => money(s.beginning_balance, s.currency) },
          { key: "contributions_total", label: "Contributions", term: "contributions", align: "right", render: (s) => money(s.contributions_total, s.currency) },
          { key: "distributions", label: "Distributions", term: "distributions", align: "right", render: (s) => money(s.distributions, s.currency) },
          { key: "net_investment_income_and_gains", label: "Income & gains", align: "right", render: (s) => money(s.net_investment_income_and_gains, s.currency), hideBelow: "md" },
          { key: "ending_balance", label: "Ending", term: "ending_balance", align: "right", render: (s) => <span className="font-medium">{money(s.ending_balance, s.currency)}</span> },
          { key: "unfunded_commitment", label: "Unfunded", term: "unfunded", align: "right", render: (s) => money(s.unfunded_commitment, s.currency), hideBelow: "lg" },
          { key: "issued_date", label: "Issued", render: (s) => date(s.issued_date), hideBelow: "lg" },
          { key: "_go", label: "", sortable: false, render: () => <ArrowRight className="size-3.5 text-fg-3" />, width: 24 },
        ]}
      />

      <div className="grid gap-4 xl:grid-cols-2">
        <div>
          <SectionTitle>Cash flows</SectionTitle>
          <DataTable
            rows={d.cash_flows}
            rowKey={(f, i) => `${f.flow_date}-${i}`}
            maxHeight={320}
            exportName={`cash-flows-${fundId}`}
            initialSort={{ key: "flow_date", dir: "desc" }}
            columns={[
              { key: "flow_date", label: "Date", render: (f) => date(f.flow_date) },
              { key: "transaction_type", label: "Type", render: (f) => <StatusChip status={f.direction === "DISTRIBUTION" ? "RESOLVED" : "OPEN"} label={humanize(f.transaction_type)} /> },
              { key: "transaction_subtype", label: "Detail", render: (f) => <span className="text-fg-2">{humanize(f.transaction_subtype)}</span> },
              { key: "amount", label: "Amount", align: "right", render: (f) => moneyFull(f.amount, f.currency) },
            ]}
          />
        </div>
        <div>
          <SectionTitle>Restatements & estimates</SectionTitle>
          <DataTable
            rows={restated}
            rowKey={(r) => r.period_end_date}
            maxHeight={320}
            empty={<EmptyState title="No restatements" body="Every reported NAV for this fund matches its final figure." />}
            columns={[
              { key: "period_end_date", label: "Period", render: (r) => quarter(r.period_end_date) },
              { key: "status", label: "Status", sortable: false, render: (r) => (r.was_restated ? <RestatedChip /> : <Chip tone="info">Estimate → final</Chip>) },
              { key: "final_nav", label: "Final NAV", align: "right", render: (r) => money(r.final_nav, ccy) },
              { key: "restated_nav", label: "Restated NAV", align: "right", render: (r) => money(r.restated_nav, ccy) },
              { key: "restatement_pct", label: "Δ vs final", term: "restatement_pct", align: "right", render: (r) => pct(r.restatement_pct ?? r.estimate_vs_final_pct, 2) },
            ]}
          />
        </div>
      </div>

      {bridgeSel && <BridgeDrawer fundId={fundId} row={bridgeSel.row} step={bridgeSel.step} flows={d.cash_flows} ccy={ccy} onClose={() => setBridgeSel(null)} />}
      {stmt && (
        <StatementDrawer
          s={stmt}
          flows={d.cash_flows}
          notices={notices.data ?? []}
          fundId={fundId}
          onClose={() => setSp((p) => { const n = new URLSearchParams(p); n.delete("statement"); return n; })}
        />
      )}
    </div>
  );
}

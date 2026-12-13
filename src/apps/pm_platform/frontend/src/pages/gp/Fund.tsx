import { src } from "@/lib/explain";
import { useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ArrowLeft, ClipboardCheck, HandCoins } from "lucide-react";
import { useApi } from "@/app/session";
import { ChartFrame, HeadroomBullet, QuartileStrip, SERIES, TimeSeries, type WaterfallStep, IrrChart } from "@/components/charts";
import { DataTable } from "@/components/DataTable";
import { RestatedChip, SectionTitle, StrategyChip } from "@/components/domain";
import { Explain, useDefinition } from "@/components/Explain";
import { KpiGrid, KpiTile } from "@/components/KpiTile";
import { BRIDGE_TERMS, NavBridge } from "@/components/NavBridge";
import { Drawer } from "@/components/overlay";
import { Button, Card, CardTitle, Chip, EmptyState, ErrorState, KeyValue, PageHeader, PageSkeleton, Reason, StatusChip, Tabs, useUrlState } from "@/components/ui";
import { axisMult, axisPct, bps, date, humanize, money, mult, multDelta, pct, pctDelta, price, quarter, quarterShort, ratio } from "@/lib/format";
import { Holdings } from "@/pages/lp/Fund";
import { headroomReason, irrReason, pmePlusReason, peerReason, yieldReason } from "@/lib/reasons";
import type { CreditPortfolioRow, FundLatest, NavBridgeRow, Restatement } from "@/lib/types";

type Deal = Record<string, unknown> & { investment_id: string; company_name: string; sector: string; country_name: string; deal_type: string; investment_date: string; invested_capital: number; realized_proceeds: number; unrealized_value: number; gross_moic: number; gross_irr: number; realization_status: string; valuation_multiple: number | null; deal_lead: string; actual_value_change: number | null; vc_revenue_growth: number | null; vc_margin_expansion: number | null; vc_multiple_expansion: number | null; vc_deleveraging: number | null; vc_other: number | null; holding_period_years: number | null; was_restated: boolean; valuation_method: string; currency: string; ownership_pct: number | null; entry_multiple: number | null };
type Loan = Record<string, unknown> & { loan_id: string; borrower_name: string; sector: string; seniority: string; loan_status: string; internal_risk_rating: number; rating_change_qoq: number | null; principal_outstanding: number; fair_value_price: number; spread_bps: number; ytw: number; net_leverage: number; interest_coverage: number; loan_to_value: number; min_covenant_headroom: number | null; expected_loss_1y: number };
interface LpPos { investor_id: string; investor_name: string | null; commitment: number; paid_in: number; distributed: number; nav: number; unfunded: number; tvpi: number; irr: number; dpi: number }
interface Detail {
  fund: FundLatest;
  history: FundLatest[];
  benchmarks: { benchmark_code: string; ks_pme: number; direct_alpha: number; ln_pme_irr: number | null; pme_plus_irr: number | null; pme_plus_lambda?: number | null; irr: number }[];
  nav_bridge: NavBridgeRow[];
  restatements: Restatement[];
  lp_positions: LpPos[];
  deals?: Deal[];
  loans?: Loan[];
  credit_history?: CreditPortfolioRow[];
}

type Tab = "overview" | "portfolio" | "bridge" | "lps" | "restatements";

function DealDrawer({ d, onClose }: { d: Deal; onClose: () => void }) {
  const vc = [
    ["Revenue growth", d.vc_revenue_growth],
    ["Margin expansion", d.vc_margin_expansion],
    ["Multiple expansion", d.vc_multiple_expansion],
    ["Deleveraging", d.vc_deleveraging],
    ["Other", d.vc_other],
  ] as [string, number | null][];
  const max = Math.max(1, ...vc.map(([, v]) => Math.abs(v ?? 0)));
  return (
    <Drawer open onClose={onClose} title={d.company_name} sub={`${d.sector} · ${d.country_name} · ${humanize(d.deal_type)} · led by ${d.deal_lead}`}>
      <div className="space-y-5">
        <KeyValue
          cols={3}
          items={[
            { k: "Invested", v: money(d.invested_capital, d.currency) },
            { k: "Realised", v: money(d.realized_proceeds, d.currency) },
            { k: "Unrealised", v: money(d.unrealized_value, d.currency) },
            { k: <Explain term="gross_moic">Gross MOIC</Explain>, v: mult(d.gross_moic) },
            { k: "Gross IRR", v: d.gross_irr == null ? <Reason why={irrReason(d)}>NM · {irrReason(d)}</Reason> : pct(d.gross_irr) },
            { k: "Holding period", v: d.holding_period_years ? `${d.holding_period_years.toFixed(1)} yrs` : "—" },
            { k: "Entry multiple", v: ratio(d.entry_multiple, 1) },
            { k: "Current multiple", v: ratio(d.valuation_multiple, 1) },
            { k: "Valuation method", v: humanize(d.valuation_method) },
          ]}
        />
        <div>
          <div className="mb-2 text-[12px] font-medium text-fg-2">Value creation bridge (entry → current)</div>
          <div className="space-y-1.5">
            {vc.map(([l, v]) => (
              <div key={l} className="grid grid-cols-[130px_1fr_80px] items-center gap-3 text-[12.5px]">
                <span className="text-fg-2">{l}</span>
                <span className="relative h-3 rounded bg-subtle">
                  <span className="absolute inset-y-0 rounded" style={{ left: (v ?? 0) >= 0 ? "50%" : `${50 - (Math.abs(v ?? 0) / max) * 50}%`, width: `${(Math.abs(v ?? 0) / max) * 50}%`, background: (v ?? 0) >= 0 ? "var(--s1)" : "var(--s8)" }} />
                  <span className="absolute inset-y-[-2px] left-1/2 w-px bg-fg-3" />
                </span>
                <span className="text-right tnum">{money(v, d.currency)}</span>
              </div>
            ))}
          </div>
        </div>
        {d.was_restated && <RestatedChip />}
      </div>
    </Drawer>
  );
}

function GpBridgeDrawer({ row, step, deals, ccy, onClose }: { row: NavBridgeRow; step: WaterfallStep; deals: Deal[]; ccy: string; onClose: () => void }) {
  const def = useDefinition(BRIDGE_TERMS[step.key]);
  const movers = [...deals].filter((d) => d.actual_value_change !== null && d.realization_status !== "REALIZED").sort((a, b) => (step.value < 0 ? (a.actual_value_change ?? 0) - (b.actual_value_change ?? 0) : (b.actual_value_change ?? 0) - (a.actual_value_change ?? 0)));
  return (
    <Drawer open onClose={onClose} title={`${step.label} · ${quarter(row.as_of_date)}`} sub={row.fund_name}>
      <div className="space-y-4" data-testid="bridge-drawer">
        <Card className="bg-subtle shadow-none">
          <div className="text-[26px] font-semibold tnum">
            {step.value >= 0 ? "+" : "−"}
            {money(Math.abs(step.value), ccy)}
          </div>
          <div className="text-[12.5px] text-fg-2">{pct(row.begin_nav ? step.value / row.begin_nav : null)} of opening NAV</div>
          {def.data?.definition && <p className="mt-2 border-t border-line pt-2 text-[12.5px] text-fg-2">{def.data.definition}</p>}
        </Card>
        {movers.length === 0 && (
          <div data-testid="bridge-holdings">
            <Holdings fundId={row.fund_id} title="Current positions (knowledge graph, latest quarter)" />
          </div>
        )}
        {movers.length > 0 && (
          <div data-testid="bridge-holdings">
            <div className="mb-1.5 text-[12px] font-medium text-fg-2">Contributing deals — value change since entry</div>
            <div className="divide-y divide-line rounded-lg border border-line">
              {movers.slice(0, 10).map((d) => (
                <div key={d.investment_id} className="grid grid-cols-[1fr_auto_auto] items-center gap-3 px-3 py-2 text-[12.5px]">
                  <div className="min-w-0">
                    <div className="truncate font-medium">{d.company_name}</div>
                    <div className="text-[11.5px] text-fg-3">
                      {d.sector} · {humanize(d.valuation_method)}
                    </div>
                  </div>
                  <span className="text-fg-2 tnum">{mult(d.gross_moic)}</span>
                  <span className={`w-20 text-right font-medium tnum ${(d.actual_value_change ?? 0) < 0 ? "text-bad-fg" : ""}`}>{money(d.actual_value_change, d.currency)}</span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </Drawer>
  );
}

export default function Fund() {
  const { fundId = "" } = useParams();
  const q = useApi<Detail>(`/api/gp/funds/${fundId}`);
  const g2n = useApi<{ gross_to_net: Record<string, unknown>[] }>("/api/gp/funds");
  const [tab, setTab] = useUrlState<Tab>("tab", "overview");
  const [sp, setSp] = useSearchParams();
  const nav = useNavigate();
  const [deal, setDeal] = useState<Deal | null>(null);
  const [bridgeSel, setBridgeSel] = useState<{ row: NavBridgeRow; step: WaterfallStep } | null>(null);
  const d = q.data;
  const hist = useMemo(() => (d?.history ?? []).filter((h) => (h.paid_in ?? 0) > 0), [d]);

  if (q.isLoading) return <PageSkeleton />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const f = d!.fund;
  const ccy = f.fund_currency;
  const isCredit = f.strategy === "PRIVATE_CREDIT";
  const prev = hist[hist.length - 2];
  const dl = (k: "tvpi" | "dpi" | "irr") => (prev && f[k] != null && prev[k] != null ? (f[k] as number) - (prev[k] as number) : null);
  const restated = d!.restatements.filter((r) => r.was_restated || r.estimate_vs_final_pct !== null).sort((a, b) => b.period_end_date.localeCompare(a.period_end_date));
  const restatedSet = new Set(restated.filter((r) => r.was_restated).map((r) => r.period_end_date.slice(0, 10)));
  const markers = hist.filter((h) => restatedSet.has(String(h.as_of_date).slice(0, 10)) && h.tvpi !== null).map((h) => ({ x: h.as_of_date, y: h.tvpi as number, label: "restated" }));
  const gn = (g2n.data?.gross_to_net ?? []).find((r) => r.fund_id === fundId);
  const credit = d!.credit_history ?? [];

  const tabs: { id: Tab; label: string; count?: number }[] = [
    { id: "overview", label: "Overview" },
    { id: "portfolio", label: isCredit ? "Loans" : "Deals", count: isCredit ? d!.loans?.length : d!.deals?.length },
    { id: "bridge", label: "NAV bridge" },
    ...(d!.lp_positions.length ? [{ id: "lps" as Tab, label: "LP positions", count: d!.lp_positions.length }] : []),
    { id: "restatements", label: "Restatements", count: restated.length },
  ];

  return (
    <div className="anim-fade">
      <Link to="/gp/funds" className="mb-2 inline-flex items-center gap-1 text-[12px] text-fg-3 hover:text-fg">
        <ArrowLeft className="size-3" /> Funds
      </Link>
      <PageHeader
        title={f.fund_name}
        chips={
          <>
            <StrategyChip strategy={f.strategy} sub={f.sub_strategy} />
            <Chip>Vintage {f.vintage_year}</Chip>
            <StatusChip status={f.fund_status} />
            <Chip>{ccy}</Chip>
            <Chip>vs {f.primary_benchmark ?? f.benchmark_code}</Chip>
            {restatedSet.size > 0 && <RestatedChip />}
            <span className="text-[12px] text-fg-3">as of {date(f.as_of_date)}</span>
          </>
        }
        right={
          <>
            <Button icon={ClipboardCheck} onClick={() => nav(`/gp/operations?tab=close&fund=${fundId}`)}>
              Quarter close
            </Button>
            <Button icon={HandCoins} variant="primary" onClick={() => nav(`/gp/operations?tab=notices&new=CAPITAL_CALL&fund=${fundId}`)}>
              New capital call
            </Button>
          </>
        }
      />
      <KpiGrid>
        <KpiTile label="NAV" term="nav" source={src.fund("nav", f)} value={money(f.nav, ccy)} spark={hist.slice(-12).map((h) => h.nav)} foot={<span>of {money(f.fund_size, ccy)} fund</span>} />
        <KpiTile label="TVPI" term="tvpi" source={src.fund("tvpi", f)} value={mult(f.tvpi)} delta={dl("tvpi")} deltaText={multDelta(dl("tvpi"))} spark={hist.slice(-12).map((h) => h.tvpi)} />
        <KpiTile label="DPI" term="dpi" source={src.fund("dpi", f)} value={mult(f.dpi)} delta={dl("dpi")} deltaText={multDelta(dl("dpi"))} spark={hist.slice(-12).map((h) => h.dpi)} />
        <KpiTile label="Net IRR" term="irr" source={src.fund("irr", f)} value={f.irr == null ? <Reason why={irrReason(f as unknown as Record<string, unknown>)} /> : pct(f.irr)}
          {...(hist.length < 8
            ? { foot: <span className="text-[var(--fg-3)]">Not yet meaningful · {hist.length} of 8 quarters (J-curve)</span> }
            : { delta: dl("irr"), deltaText: pctDelta(dl("irr")) })} />
        <KpiTile label="KS-PME" term="ks_pme" source={src.fund("ks_pme", f)} value={mult(f.ks_pme)} foot={<span>direct α {pct(f.direct_alpha)}</span>} />
        {f.tvpi_quartile != null ? (
          <KpiTile label="Peer quartile" term="tvpi_quartile" source={src.peer("tvpi_quartile", f)} value={<QuartileStrip q={f.tvpi_quartile} label="TVPI" />} foot={<span>{[f.irr_quartile != null && `IRR Q${f.irr_quartile}`, f.dpi_quartile != null && `DPI Q${f.dpi_quartile}`].filter(Boolean).join(" · ") || "TVPI only ranked"}</span>} />
        ) : (
          <KpiTile
            label="Peer quartile"
            term="tvpi_quartile" source={src.peer("tvpi_quartile", f)}
            value={<span className="text-[15px] text-fg-2" data-reason={peerReason(f)}>No peer cohort</span>}
            foot={<span title="Peer quartiles need a vintage/strategy cohort in the peer data set; young funds and bespoke vehicles are not ranked.">{peerReason(f)}{f.ks_pme != null ? ` · KS-PME ${mult(f.ks_pme)}` : ""}</span>}
          />
        )}
      </KpiGrid>
      <Tabs tabs={tabs} value={tab} onChange={setTab} className="mb-4" />

      {tab === "overview" && (
        <div className="grid gap-4 lg:grid-cols-2">
          <ChartFrame
            title="Multiples"
            sub={markers.length ? "Amber dots: restated quarters" : "Since inception"}
            legend={[
              { label: "TVPI", color: SERIES[0] },
              { label: "DPI", color: SERIES[1] },
              { label: "KS-PME", color: SERIES[2], dashed: true },
            ]}
            table={{ columns: [{ key: "as_of_date", label: "Quarter", fmt: (v) => quarterShort(String(v)) }, { key: "tvpi", label: "TVPI", fmt: (v) => mult(v as number) }, { key: "dpi", label: "DPI", fmt: (v) => mult(v as number) }], rows: hist }}
          >
            <TimeSeries explain={(r, k) => src.fund(k, { ...f, as_of_date: String(r.as_of_date) })} data={hist} series={[{ key: "tvpi", label: "TVPI", color: SERIES[0] }, { key: "dpi", label: "DPI", color: SERIES[1] }, { key: "ks_pme", label: "KS-PME", color: SERIES[2], dashed: true }]} yFormat={axisMult} markers={markers} refLines={[{ y: 1, label: "1.0x" }]} />
          </ChartFrame>
          <ChartFrame
            title="Net IRR vs public market equivalent"
            sub="Fund IRR against PME+ IRR on its benchmark · first 2 years shaded as not meaningful (NM)"
            legend={[
              { label: "Net IRR", color: SERIES[0] },
              { label: "PME+ IRR", color: SERIES[1], dashed: true },
              { label: "NM (first 8 quarters)", color: "var(--fg-3)", dashed: true },
            ]}
            table={{ columns: [{ key: "as_of_date", label: "Quarter", fmt: (v) => quarterShort(String(v)) }, { key: "irr", label: "Net IRR", fmt: (v) => pct(v as number) }, { key: "pme_plus_irr", label: "PME+ IRR", fmt: (v) => pct(v as number) }], rows: hist }}
          >
            <IrrChart explain={(r, k) => src.fund(k, { ...f, as_of_date: String(r.as_of_date) })} data={hist} series={[{ key: "irr", label: "Net IRR", color: SERIES[0] }, { key: "pme_plus_irr", label: "PME+ IRR", color: SERIES[1], dashed: true }]} yFormat={axisPct} />
          </ChartFrame>
          <Card>
            <CardTitle title="Benchmarks" sub="Public market equivalents at the latest quarter" />
            <DataTable
              rows={d!.benchmarks}
              rowKey={(b) => b.benchmark_code}
              columns={[
                { key: "benchmark_code", label: "Benchmark", render: (b) => <span className="font-medium">{b.benchmark_code}</span> },
                { key: "ks_pme", label: "KS-PME", term: "ks_pme", align: "right", render: (b) => mult(b.ks_pme) },
                { key: "direct_alpha", label: "Direct α", term: "direct_alpha", align: "right", render: (b) => pct(b.direct_alpha) },
                { key: "pme_plus_irr", label: "PME+ IRR", term: "pme_plus_irr", align: "right", render: (b) => (b.pme_plus_irr == null ? <Reason why={pmePlusReason(b as unknown as Record<string, unknown>)} /> : pct(b.pme_plus_irr)) },
                { key: "irr", label: "Fund IRR", term: "irr", align: "right", render: (b) => (b.irr == null ? <Reason why={irrReason(b as unknown as Record<string, unknown>)} /> : pct(b.irr)) },
              ]}
            />
          </Card>
          <Card>
            <CardTitle title="Gross to net" sub="Fee, expense and carry drag" />
            {gn ? (
              <KeyValue
                cols={3}
                items={[
                  { k: <Explain term="gross_irr">Gross IRR</Explain>, v: pct(gn.gross_irr as number) },
                  { k: "Net IRR", v: pct(gn.net_irr as number) },
                  { k: "IRR spread", v: pct(gn.irr_gross_net_spread as number) },
                  { k: <Explain term="gross_moic">Gross MOIC</Explain>, v: mult(gn.gross_moic as number) },
                  { k: "Net TVPI", v: mult(gn.net_tvpi as number) },
                  { k: "Multiple spread", v: mult(gn.multiple_gross_net_spread as number) },
                  { k: "Mgmt fees (cum.)", v: money(gn.cumulative_management_fees as number, ccy) },
                  { k: "Accrued carry", v: money(gn.accrued_carried_interest as number, ccy) },
                  { k: "Fees % commitment", v: pct(gn.fees_pct_of_commitment as number) },
                ]}
              />
            ) : (
              <EmptyState title="No gross-to-net analysis" body="Available for funds with deal-level cash flows at the latest quarter." />
            )}
          </Card>
          {isCredit && credit.length > 0 && (
            <ChartFrame
              title="Credit quality"
              sub="Non-accrual and watchlist share of the book"
              legend={[
                { label: "Non-accrual (cost)", color: SERIES[0] },
                { label: "Watchlist (par)", color: SERIES[1] },
                { label: "Covenant breach (par)", color: SERIES[2] },
              ]}
              className="lg:col-span-2"
            >
              <TimeSeries data={credit} series={[{ key: "non_accrual_rate_cost", label: "Non-accrual (cost)" }, { key: "watchlist_rate", label: "Watchlist (par)" }, { key: "pct_in_covenant_breach", label: "Covenant breach (par)" }]} yFormat={axisPct} />
            </ChartFrame>
          )}
        </div>
      )}

      {tab === "portfolio" &&
        (isCredit ? (
          <DataTable
            testId="loans-table"
            rows={d!.loans ?? []}
            rowKey={(l) => l.loan_id}
            onRowClick={(l) => nav(`/gp/credit/loans/${l.loan_id}`)}
            filterable
            urlKey="loans"
            initialSort={{ key: "principal_outstanding", dir: "desc" }}
            exportName={`${fundId}-loans`}
            empty={<EmptyState title="No open loans" body="This fund has fully realised its loan book." />}
            columns={[
              { key: "borrower_name", label: "Borrower", render: (l) => <div><div className="font-medium">{l.borrower_name}</div><div className="text-[11.5px] text-fg-3">{l.loan_id} · {l.sector}</div></div> },
              { key: "seniority", label: "Seniority", render: (l) => humanize(l.seniority), hideBelow: "xl" },
              { key: "loan_status", label: "Status", render: (l) => <StatusChip status={l.loan_status} /> },
              { key: "internal_risk_rating", label: "Rating", term: "internal_risk_rating", align: "right", explain: (l) => src.loan("internal_risk_rating", { ...l, as_of_date: String(l.as_of_date ?? f.as_of_date) }), render: (l) => <span>{l.internal_risk_rating}{(l.rating_change_qoq ?? 0) > 0 && <span className="ml-1 text-bad-fg">↓</span>}</span> },
              { key: "principal_outstanding", label: "Par", align: "right", explain: (l) => src.loan("principal_outstanding", { ...l, as_of_date: String(l.as_of_date ?? f.as_of_date) }), render: (l) => money(l.principal_outstanding, ccy) },
              { key: "fair_value_price", label: "Price", term: "fair_value_price", align: "right", explain: (l) => src.loan("fair_value_price", { ...l, as_of_date: String(l.as_of_date ?? f.as_of_date) }), render: (l) => price(l.fair_value_price) },
              { key: "spread_bps", label: "Spread", align: "right", render: (l) => bps(l.spread_bps), hideBelow: "lg" },
              { key: "ytw", label: "YTW", term: "ytw", align: "right", explain: (l) => src.loan("ytw", { ...l, as_of_date: String(l.as_of_date ?? f.as_of_date) }), render: (l) => (l.ytw == null ? <Reason why={yieldReason(l)} /> : pct(l.ytw)) },
              { key: "net_leverage", label: "Net lev.", term: "net_leverage", align: "right", explain: (l) => src.loan("net_leverage", { ...l, as_of_date: String(l.as_of_date ?? f.as_of_date) }), render: (l) => ratio(l.net_leverage, 1) },
              { key: "interest_coverage", label: "ICR", term: "interest_coverage", align: "right", explain: (l) => src.loan("interest_coverage", { ...l, as_of_date: String(l.as_of_date ?? f.as_of_date) }), render: (l) => ratio(l.interest_coverage, 1), hideBelow: "lg" },
              { key: "min_covenant_headroom", label: "Headroom", term: "headroom_pct", explain: (l) => src.loan("min_covenant_headroom", { ...l, as_of_date: String(l.as_of_date ?? f.as_of_date) }), render: (l) => (l.min_covenant_headroom == null ? <Reason why={headroomReason(l)}>{l.covenant_lite ? "Cov-lite" : "No test"}</Reason> : <HeadroomBullet value={l.min_covenant_headroom} width={80} />) },
            ]}
          />
        ) : (
          <DataTable
            testId="deals-table"
            rows={d!.deals ?? []}
            rowKey={(x) => x.investment_id}
            onRowClick={setDeal}
            filterable
            urlKey="deals"
            initialSort={{ key: "unrealized_value", dir: "desc" }}
            exportName={`${fundId}-deals`}
            columns={[
              { key: "company_name", label: "Company", render: (x) => <div><div className="font-medium">{x.company_name}</div><div className="text-[11.5px] text-fg-3">{x.sector} · {x.country_name}</div></div> },
              { key: "investment_date", label: "Entry", render: (x) => date(x.investment_date), hideBelow: "lg" },
              { key: "realization_status", label: "Status", render: (x) => <Chip>{humanize(x.realization_status)}</Chip> },
              { key: "invested_capital", label: "Invested", align: "right", explain: (x) => src.deal("invested_capital", x), render: (x) => money(x.invested_capital, ccy) },
              { key: "realized_proceeds", label: "Realised", align: "right", explain: (x) => src.deal("realized_proceeds", x), render: (x) => money(x.realized_proceeds, ccy), hideBelow: "lg" },
              { key: "unrealized_value", label: "Unrealised", align: "right", explain: (x) => src.deal("unrealized_value", x), render: (x) => money(x.unrealized_value, ccy) },
              { key: "gross_moic", label: "Gross MOIC", term: "gross_moic", align: "right", explain: (x) => src.deal("gross_moic", x), render: (x) => mult(x.gross_moic) },
              { key: "gross_irr", label: "Gross IRR", term: "gross_irr", align: "right", explain: (x) => src.deal("gross_irr", x), render: (x) => (x.gross_irr == null ? <Reason why={irrReason(x)} /> : pct(x.gross_irr)) },
              { key: "valuation_multiple", label: "EV/EBITDA", align: "right", render: (x) => ratio(x.valuation_multiple, 1), hideBelow: "xl" },
            ]}
          />
        ))}

      {tab === "bridge" &&
        (d!.nav_bridge.length ? (
          <NavBridge
            rows={d!.nav_bridge}
            restatements={d!.restatements}
            ccy={ccy}
            quarterParam={sp.get("q")}
            setQuarterParam={(v) => setSp((p) => { const n = new URLSearchParams(p); if (v) n.set("q", v); else n.delete("q"); return n; }, { replace: true })}
            onSelect={(row, step) => setBridgeSel({ row, step })}
          />
        ) : (
          <Card>
            <EmptyState title="No NAV bridge" />
          </Card>
        ))}

      {tab === "lps" && (
        <DataTable
          testId="lp-positions"
          rows={d!.lp_positions}
          rowKey={(p) => p.investor_id}
          onRowClick={(p) => nav(`/gp/investors/${p.investor_id}`)}
          filterable
          initialSort={{ key: "commitment", dir: "desc" }}
          exportName={`${fundId}-lp-positions`}
          columns={[
            { key: "investor_name", label: "Investor", render: (p) => <div><div className="font-medium">{p.investor_name ?? "GP commitment"}</div><div className="text-[11.5px] text-fg-3">{p.investor_id}</div></div> },
            { key: "commitment", label: "Commitment", term: "commitment", align: "right", explain: (p) => src.lpFund("commitment", p.investor_id, f.fund_id, f.as_of_date, p.investor_name ?? undefined), render: (p) => money(p.commitment, ccy) },
            { key: "paid_in", label: "Paid-in", term: "paid_in", align: "right", explain: (p) => src.lpFund("paid_in", p.investor_id, f.fund_id, f.as_of_date, p.investor_name ?? undefined), render: (p) => money(p.paid_in, ccy) },
            { key: "distributed", label: "Distributed", term: "distributed", align: "right", explain: (p) => src.lpFund("distributed", p.investor_id, f.fund_id, f.as_of_date, p.investor_name ?? undefined), render: (p) => money(p.distributed, ccy), hideBelow: "lg" },
            { key: "nav", label: "NAV", term: "nav", align: "right", explain: (p) => src.lpFund("nav", p.investor_id, f.fund_id, f.as_of_date, p.investor_name ?? undefined), render: (p) => money(p.nav, ccy) },
            { key: "unfunded", label: "Unfunded", term: "unfunded", align: "right", explain: (p) => src.lpFund("unfunded", p.investor_id, f.fund_id, f.as_of_date, p.investor_name ?? undefined), render: (p) => money(p.unfunded, ccy) },
            { key: "tvpi", label: "TVPI", term: "tvpi", align: "right", explain: (p) => src.lpFund("tvpi", p.investor_id, f.fund_id, f.as_of_date, p.investor_name ?? undefined), render: (p) => mult(p.tvpi) },
          ]}
        />
      )}

      {tab === "restatements" && (
        <>
          <SectionTitle>Estimate → final → restated</SectionTitle>
          <DataTable
            rows={restated}
            rowKey={(r) => r.period_end_date}
            empty={<EmptyState title="No restatements or estimates" body="Every reported NAV matches its final figure." />}
            columns={[
              { key: "period_end_date", label: "Period", render: (r) => quarter(r.period_end_date) },
              { key: "was_restated", label: "Status", render: (r) => (r.was_restated ? <RestatedChip /> : <Chip tone="info">Estimate → final</Chip>) },
              { key: "estimate_nav", label: "Estimate NAV", align: "right", render: (r) => money(r.estimate_nav, ccy) },
              { key: "final_nav", label: "Final NAV", align: "right", render: (r) => money(r.final_nav, ccy) },
              { key: "restated_nav", label: "Restated NAV", align: "right", render: (r) => money(r.restated_nav, ccy) },
              { key: "estimate_vs_final_pct", label: "Est. vs final", align: "right", render: (r) => pct(r.estimate_vs_final_pct, 2) },
              { key: "restatement_pct", label: "Restatement", term: "restatement_pct", align: "right", render: (r) => pct(r.restatement_pct, 2) },
              { key: "days_to_final", label: "Days to final", align: "right" },
            ]}
          />
        </>
      )}

      {deal && <DealDrawer d={deal} onClose={() => setDeal(null)} />}
      {bridgeSel && <GpBridgeDrawer row={bridgeSel.row} step={bridgeSel.step} deals={d!.deals ?? []} ccy={ccy} onClose={() => setBridgeSel(null)} />}
    </div>
  );
}

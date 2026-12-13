import { src, withExplain } from "@/lib/explain";
import { useMemo } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowRight, HandCoins } from "lucide-react";
import { useApi } from "@/app/session";
import { QuartileStrip, SERIES, TimeSeries } from "@/components/charts";
import { DataTable, type Column } from "@/components/DataTable";
import { StrategyChip } from "@/components/domain";
import { Explain } from "@/components/Explain";
import { Drawer } from "@/components/overlay";
import { Button, Card, Chip, ErrorState, KeyValue, PageHeader, PageSkeleton, Reason, Segmented, Skeleton, StatusChip, useUrlState } from "@/components/ui";
import { peerReason , irrReason } from "@/lib/reasons";
import { axisMult, money, mult, pct } from "@/lib/format";
import type { FundLatest } from "@/lib/types";

type Strat = "all" | "PRIVATE_EQUITY" | "PRIVATE_CREDIT";

function FundDrawer({ fund, onClose }: { fund: FundLatest; onClose: () => void }) {
  const q = useApi<{ history: FundLatest[] }>(`/api/gp/funds/${fund.fund_id}`);
  const nav = useNavigate();
  const hist = (q.data?.history ?? []).filter((h) => (h.paid_in ?? 0) > 0);
  return (
    <Drawer
      open
      onClose={onClose}
      title={fund.fund_name}
      sub={
        <span className="inline-flex items-center gap-2">
          <StrategyChip strategy={fund.strategy} sub={fund.sub_strategy} /> · vintage {fund.vintage_year} · {fund.fund_currency}
        </span>
      }
      footer={
        <div className="flex items-center justify-between gap-2">
          <Button icon={HandCoins} onClick={() => nav(`/gp/operations?tab=notices&new=CAPITAL_CALL&fund=${fund.fund_id}`)}>
            New capital call
          </Button>
          <Button variant="primary" onClick={() => nav(`/gp/funds/${fund.fund_id}`)} data-testid="open-fund-page">
            Open fund page <ArrowRight className="size-3.5" />
          </Button>
        </div>
      }
    >
      <div className="space-y-5" data-testid="fund-drawer">
        <div className="grid grid-cols-3 gap-2">
          {[
            ["NAV", money(fund.nav, fund.fund_currency), "nav"],
            ["TVPI", mult(fund.tvpi), "tvpi"],
            ["Net IRR", pct(fund.irr), "irr"],
            ["DPI", mult(fund.dpi), "dpi"],
            ["KS-PME", mult(fund.ks_pme), "ks_pme"],
            ["Unfunded", money(fund.unfunded, fund.fund_currency), "unfunded"],
          ].map(([l, v, t]) => (
            <Card key={l} className="p-3 shadow-none">
              <div className="text-[11.5px] text-fg-3">
                <Explain term={t}>{l}</Explain>
              </div>
              <div className="text-[17px] font-semibold tnum">{v}</div>
            </Card>
          ))}
        </div>
        <div>
          <div className="mb-1 text-[12px] font-medium text-fg-2">TVPI and DPI since inception</div>
          {q.isLoading ? (
            <Skeleton className="h-[160px]" />
          ) : (
            <TimeSeries data={hist} series={[{ key: "tvpi", label: "TVPI", color: SERIES[0] }, { key: "dpi", label: "DPI", color: SERIES[1] }]} yFormat={axisMult} height={160} refLines={[{ y: 1, label: "1.0x" }]} />
          )}
        </div>
        <KeyValue
          items={[
            { k: "Peer TVPI quartile", v: fund.tvpi_quartile == null ? <Reason why={peerReason(fund)}>No peer cohort</Reason> : <QuartileStrip q={fund.tvpi_quartile} /> },
            { k: "Peer IRR quartile", v: fund.irr_quartile == null ? <Reason why={peerReason(fund)}>No peer cohort</Reason> : <QuartileStrip q={fund.irr_quartile} /> },
            { k: "Peer DPI quartile", v: <QuartileStrip q={fund.dpi_quartile} /> },
            { k: "Status", v: <StatusChip status={fund.fund_status} /> },
            { k: "Fund size", v: money(fund.fund_size, fund.fund_currency) },
            { k: "Benchmark", v: fund.primary_benchmark ?? fund.benchmark_code ?? "—" },
          ]}
        />
      </div>
    </Drawer>
  );
}

export default function Funds() {
  const q = useApi<{ funds: FundLatest[] }>("/api/gp/funds");
  const [strat, setStrat] = useUrlState<Strat>("strategy", "all");
  const [drawer, setDrawer] = useUrlState<string>("fund", "");
  const rows = useMemo(() => (q.data?.funds ?? []).filter((f) => strat === "all" || f.strategy === strat), [q.data, strat]);

  if (q.isLoading) return <PageSkeleton />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const open = q.data!.funds.find((f) => f.fund_id === drawer);
  const totalNav = rows.reduce((a, f) => a + (f.nav_usd ?? 0), 0);

  const cols: Column<FundLatest>[] = [
    {
      key: "fund_name",
      label: "Fund",
      render: (f) => (
        <div>
          <Link to={`/gp/funds/${f.fund_id}`} onClick={(e) => e.stopPropagation()} className="font-medium hover:text-accent hover:underline">
            {f.fund_name}
          </Link>
          <div className="text-[11.5px] text-fg-3">
            <StrategyChip strategy={f.strategy} sub={f.sub_strategy} />
          </div>
        </div>
      ),
    },
    { key: "vintage_year", label: "Vintage", term: "vintage_year", align: "right" },
    { key: "fund_status", label: "Status", render: (f) => <StatusChip status={f.fund_status} />, hideBelow: "lg" },
    { key: "commitment_usd", label: "Size (USD)", term: "commitment", align: "right", render: (f) => money(f.commitment_usd), hideBelow: "xl" },
    { key: "nav_usd", label: "NAV (USD)", term: "nav_usd", align: "right", render: (f) => money(f.nav_usd) },
    { key: "unfunded_usd", label: "Dry powder", term: "unfunded_usd", align: "right", render: (f) => money(f.unfunded_usd), hideBelow: "xl" },
    { key: "tvpi", label: "TVPI", term: "tvpi", align: "right", render: (f) => mult(f.tvpi) },
    { key: "dpi", label: "DPI", term: "dpi", align: "right", render: (f) => mult(f.dpi) },
    { key: "irr", label: "Net IRR", term: "irr", align: "right", render: (f) => (f.irr == null ? <Reason why={irrReason(f as unknown as Record<string, unknown>)} /> : pct(f.irr)) },
    { key: "ks_pme", label: "KS-PME", term: "ks_pme", align: "right", render: (f) => <span className={(f.ks_pme ?? 2) < 1 ? "text-bad-fg" : ""}>{mult(f.ks_pme)}</span> },
    { key: "tvpi_quartile", label: "TVPI Q", term: "tvpi_quartile", render: (f) => (f.tvpi_quartile == null ? <Reason why={peerReason(f)}>No cohort</Reason> : <QuartileStrip q={f.tvpi_quartile} label="TVPI" />), hideBelow: "md" },
    { key: "irr_quartile", label: "IRR Q", term: "irr_quartile", render: (f) => (f.irr_quartile == null ? <Reason why={peerReason(f)}>No cohort</Reason> : <QuartileStrip q={f.irr_quartile} label="IRR" />), hideBelow: "lg" },
  ];

  return (
    <div className="anim-fade">
      <PageHeader
        title="Funds"
        sub="Every fund at its latest quarter, with peer quartiles. Click a row for details without leaving the grid."
        right={<Chip>{rows.length} funds · {money(totalNav)} NAV</Chip>}
      />
      <DataTable
        testId="funds-grid"
        rows={rows}
        columns={withExplain<FundLatest, Column<FundLatest>>(cols, ["nav_usd", "nav", "tvpi", "dpi", "irr", "ks_pme", "unfunded", "paid_in", "distributed"], (m, f) => src.fund(m, f)).map((c) => (c.key === "tvpi_quartile" || c.key === "irr_quartile" ? { ...c, explain: (f: FundLatest) => src.peer(c.key, f) } : c))}
        rowKey={(f) => f.fund_id}
        onRowClick={(f) => setDrawer(f.fund_id)}
        selectedKey={drawer || null}
        urlKey="funds"
        initialSort={{ key: "nav_usd", dir: "desc" }}
        filterable
        filterPlaceholder="Filter funds…"
        exportName="funds"
        toolbar={
          <Segmented<Strat>
            value={strat}
            onChange={setStrat}
            options={[
              { id: "all", label: "All" },
              { id: "PRIVATE_EQUITY", label: "Private equity" },
              { id: "PRIVATE_CREDIT", label: "Private credit" },
            ]}
          />
        }
      />
      {open && <FundDrawer fund={open} onClose={() => setDrawer(null)} />}
    </div>
  );
}

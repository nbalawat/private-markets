import { useMemo } from "react";
import { Link, useNavigate } from "react-router-dom";
import { HandCoins, Printer } from "lucide-react";
import { useApi, useSession } from "@/app/session";
import { BarList, ChartFrame, QuartileStrip, SERIES, StackedArea } from "@/components/charts";
import { InsightList, SectionTitle, StrategyChip } from "@/components/domain";
import { KpiGrid, KpiTile } from "@/components/KpiTile";
import { Button, Card, CardTitle, Chip, ErrorState, PageHeader, PageSkeleton } from "@/components/ui";
import { axisMoney, date, money, mult, pct, quarter, quarterShort } from "@/lib/format";
import type { GpBriefing } from "@/lib/types";

export default function Briefing() {
  const q = useApi<GpBriefing>("/api/gp/briefing");
  const { session } = useSession();
  const nav = useNavigate();

  const aum = useMemo(() => {
    const m = new Map<string, Record<string, number | string>>();
    for (const r of q.data?.aum ?? []) {
      const row = m.get(r.as_of_date) ?? { as_of_date: r.as_of_date };
      row[r.strategy] = r.aum_usd;
      m.set(r.as_of_date, row);
    }
    return [...m.values()].sort((a, b) => String(a.as_of_date).localeCompare(String(b.as_of_date)));
  }, [q.data]);

  if (q.isLoading) return <PageSkeleton />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const b = q.data!;
  const h = b.headline;
  const funds = b.funds;
  const live = funds.filter((f) => f.fund_status !== "LIQUIDATED");
  const top = funds.filter((f) => f.tvpi_quartile === 1).length;
  const trailing = funds.filter((f) => (f.ks_pme ?? 2) < 1).length;
  const lastAum = aum[aum.length - 1];
  const prevAum = aum[aum.length - 5];
  const aumTotal = lastAum ? Number(lastAum.PRIVATE_EQUITY ?? 0) + Number(lastAum.PRIVATE_CREDIT ?? 0) : null;
  const aumPrev = prevAum ? Number(prevAum.PRIVATE_EQUITY ?? 0) + Number(prevAum.PRIVATE_CREDIT ?? 0) : null;
  const navTotal = funds.reduce((a, f) => a + (f.nav_usd ?? 0), 0);
  const byNav = [...funds].filter((f) => (f.nav_usd ?? 0) > 0).sort((a, b) => (b.nav_usd ?? 0) - (a.nav_usd ?? 0));
  const actions = b.insights.filter((i) => i.severity === "action").length;
  const firstName = (session?.user.name ?? "").split(" ")[0];

  return (
    <div className="anim-fade">
      <PageHeader
        eyebrow={`${quarter(h.as_of_date)} · data as of ${date(h.as_of_date)} · role ${b.role}`}
        title={`Firm briefing${firstName ? ` for ${firstName}` : ""}`}
        sub={
          <span data-testid="briefing-lead">
            {h.funds} funds with <strong className="font-semibold text-fg">{money(h.nav_usd)}</strong> NAV and {money(h.unfunded_usd)} dry powder; {top} fund{top === 1 ? "" : "s"} top-quartile on TVPI, {trailing} trailing public markets.{" "}
            {actions ? `${actions} item${actions > 1 ? "s" : ""} need${actions > 1 ? "" : "s"} action.` : "Nothing needs action."}
          </span>
        }
        right={
          <>
            <Button icon={Printer} onClick={() => window.print()}>
              Board pack
            </Button>
            <Button icon={HandCoins} variant="primary" onClick={() => nav("/gp/operations?tab=notices&new=CAPITAL_CALL")}>
              New capital call
            </Button>
          </>
        }
      />
      <KpiGrid>
        <KpiTile label="Firm NAV" term="nav_usd" value={money(h.nav_usd)} foot={<span>USD, all funds</span>} to="/gp/funds" />
        <KpiTile label="Dry powder" term="unfunded_usd" value={money(h.unfunded_usd)} foot={<span>unfunded commitments</span>} />
        <KpiTile label="AUM" term="aum_usd" value={money(aumTotal)} delta={aumTotal !== null && aumPrev ? aumTotal / aumPrev - 1 : null} deltaText={aumTotal !== null && aumPrev ? pct(aumTotal / aumPrev - 1) : ""} deltaSuffix="YoY" spark={aum.slice(-12).map((r) => Number(r.PRIVATE_EQUITY ?? 0) + Number(r.PRIVATE_CREDIT ?? 0))} />
        <KpiTile label="Active funds" term="active_funds" value={String(live.length)} foot={<span>of {h.funds} total</span>} to="/gp/funds" />
        <KpiTile label="Top-quartile TVPI" term="tvpi_quartile" value={`${top} / ${funds.length}`} foot={<span>vs peer vintage cohort</span>} to="/gp/funds?funds.sort=tvpi_quartile:asc" />
        <KpiTile label="Trailing public markets" term="ks_pme" value={`${trailing} fund${trailing === 1 ? "" : "s"}`} foot={<span>{trailing ? "KS-PME below 1.00x" : "all funds at or above KS-PME 1.00x"}</span>} to="/gp/funds?funds.sort=ks_pme:asc" />
      </KpiGrid>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_400px]">
        <div>
          <SectionTitle right={<span className="text-[12px] text-fg-3">Ranked by materiality</span>}>What needs attention</SectionTitle>
          <InsightList insights={b.insights} />
        </div>
        <div className="space-y-4 lg:mt-[52px]">
          <Card>
            <CardTitle title="Peer quartiles" sub="TVPI quartile vs vintage peers (1 = top)" right={<Link to="/gp/funds" className="text-[12px] font-medium text-accent hover:underline">All funds</Link>} />
            <div className="divide-y divide-line">
              {live.slice(0, 9).map((f) => (
                <Link key={f.fund_id} to={`/gp/funds/${f.fund_id}`} className="grid grid-cols-[1fr_auto_auto] items-center gap-3 py-1.5 text-[12.5px] hover:text-accent">
                  <span className="min-w-0 truncate">{f.fund_name.replace("Halcyon Crest ", "")}</span>
                  <span className="w-12 text-right tnum text-fg-2">{mult(f.tvpi)}</span>
                  <QuartileStrip q={f.tvpi_quartile} label="TVPI" />
                </Link>
              ))}
            </div>
          </Card>
        </div>
      </div>

      <div className="mt-6 grid gap-4 lg:grid-cols-2">
        <ChartFrame
          title="Assets under management"
          sub="NAV + dry powder by strategy (USD)"
          legend={[
            { label: "Private equity", color: SERIES[0] },
            { label: "Private credit", color: SERIES[1] },
          ]}
          table={{ columns: [{ key: "as_of_date", label: "Quarter", fmt: (v) => quarterShort(String(v)) }, { key: "PRIVATE_EQUITY", label: "Private equity", fmt: (v) => money(v as number) }, { key: "PRIVATE_CREDIT", label: "Private credit", fmt: (v) => money(v as number) }], rows: aum }}
          testId="chart-aum"
        >
          <StackedArea
            data={aum}
            series={[
              { key: "PRIVATE_EQUITY", label: "Private equity", color: SERIES[0] },
              { key: "PRIVATE_CREDIT", label: "Private credit", color: SERIES[1] },
            ]}
            yFormat={axisMoney()}
            height={240}
          />
        </ChartFrame>
        <ChartFrame title="NAV concentration" sub={`Share of firm NAV (${money(navTotal)}) by fund`} table={{ columns: [{ key: "fund_name", label: "Fund" }, { key: "nav_usd", label: "NAV (USD)", fmt: (v) => money(v as number) }], rows: byNav }}>
          <BarList
            items={byNav.map((f) => ({ key: f.fund_id, label: f.fund_name.replace("Halcyon Crest ", ""), value: f.nav_usd ?? 0, share: (f.nav_usd ?? 0) / (navTotal || 1) }))}
            format={(v) => money(v)}
            onSelect={(k) => nav(`/gp/funds/${k}`)}
            limit={8}
          />
        </ChartFrame>
      </div>

      <SectionTitle right={<Link to="/gp/funds" className="text-[12px] font-medium text-accent hover:underline">Funds grid →</Link>}>Fund performance</SectionTitle>
      <Card pad={false} className="overflow-x-auto">
        <table className="w-full text-[12.75px]">
          <thead className="bg-subtle text-[11.5px] text-fg-3">
            <tr>
              <th className="px-3 py-2 text-left font-medium">Fund</th>
              <th className="px-3 py-2 text-right font-medium">NAV (USD)</th>
              <th className="px-3 py-2 text-right font-medium">TVPI</th>
              <th className="px-3 py-2 text-right font-medium">DPI</th>
              <th className="px-3 py-2 text-right font-medium">Net IRR</th>
              <th className="px-3 py-2 text-left font-medium max-md:hidden">Quartile</th>
              <th className="px-3 py-2 text-left font-medium max-md:hidden">Status</th>
            </tr>
          </thead>
          <tbody>
            {live.map((f) => (
              <tr key={f.fund_id} className="cursor-pointer border-t border-line hover:bg-hover" onClick={() => nav(`/gp/funds/${f.fund_id}`)}>
                <td className="px-3 py-2">
                  <div className="font-medium">{f.fund_name}</div>
                  <StrategyChip strategy={f.strategy} sub={f.sub_strategy} />
                </td>
                <td className="px-3 py-2 text-right tnum">{money(f.nav_usd)}</td>
                <td className="px-3 py-2 text-right tnum">{mult(f.tvpi)}</td>
                <td className="px-3 py-2 text-right tnum">{mult(f.dpi)}</td>
                <td className="px-3 py-2 text-right tnum">{pct(f.irr)}</td>
                <td className="px-3 py-2 max-md:hidden">
                  <QuartileStrip q={f.tvpi_quartile} />
                </td>
                <td className="px-3 py-2 max-md:hidden">
                  <Chip>{f.fund_status?.toLowerCase()}</Chip>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}

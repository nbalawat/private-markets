import { useMemo } from "react";
import { useApi } from "@/app/session";
import { ChartFrame, SERIES, TimeSeries, IrrChart } from "@/components/charts";
import { SectionTitle } from "@/components/domain";
import { KpiGrid, KpiTile } from "@/components/KpiTile";
import { ErrorState, PageHeader, PageSkeleton, Segmented, useUrlState } from "@/components/ui";
import { axisMoney, axisMult, axisPct, date, money, mult, multDelta, pct, pctDelta, quarterShort } from "@/lib/format";
import type { FundLatest, ProgrammePoint } from "@/lib/types";
import { LpFundsTable, useLpInvestorId } from "./shared";
import { src } from "@/lib/explain";

type Scope = "ALL" | "PRIVATE_EQUITY" | "PRIVATE_CREDIT";

export default function Portfolio() {
  const q = useApi<{ funds: FundLatest[]; history: ProgrammePoint[] }>("/api/lp/portfolio");
  const [scope, setScope] = useUrlState<Scope>("scope", "ALL");
  const inv = useLpInvestorId();
  const explainPt = (r: Record<string, unknown>, k: string) => (inv ? src.lpPortfolio(k, inv, String(r.as_of_date), scope) : null);

  const hist = useMemo(() => (q.data?.history ?? []).filter((h) => h.portfolio_scope === scope).map((h) => ({ ...h, net_cash: (h.distributed ?? 0) - (h.paid_in ?? 0) })), [q.data, scope]);
  const funds = useMemo(() => (q.data?.funds ?? []).filter((f) => scope === "ALL" || f.strategy === scope), [q.data, scope]);
  const scopes = useMemo(() => new Set((q.data?.history ?? []).map((h) => h.portfolio_scope)), [q.data]);

  if (q.isLoading) return <PageSkeleton />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const last = hist[hist.length - 1];
  const prev = hist[hist.length - 2];
  const trough = hist.reduce((m, h) => (h.net_cash < m.net_cash ? h : m), hist[0] ?? { net_cash: 0, as_of_date: "" });
  const breakeven = hist.find((h, i) => i > 0 && h.net_cash >= 0 && hist[i - 1].net_cash < 0);
  const d = (k: "tvpi" | "dpi" | "irr") => (last && prev && last[k] != null && prev[k] != null ? (last[k] as number) - (prev[k] as number) : null);

  return (
    <div className="anim-fade">
      <PageHeader
        title="Portfolio"
        sub="Programme performance since inception, by strategy. Hover any metric for its definition."
        right={
          <Segmented<Scope>
            value={scope}
            onChange={(v) => setScope(v)}
            options={[
              { id: "ALL", label: "All" },
              ...(scopes.has("PRIVATE_EQUITY") ? [{ id: "PRIVATE_EQUITY" as Scope, label: "Private equity" }] : []),
              ...(scopes.has("PRIVATE_CREDIT") ? [{ id: "PRIVATE_CREDIT" as Scope, label: "Private credit" }] : []),
            ]}
          />
        }
      />
      {last && (
        <KpiGrid>
          <KpiTile label="Commitment" term="commitment" value={money(last.commitment)} foot={<span>{pct((last.paid_in ?? 0) / (last.commitment || 1), 0)} called</span>} />
          <KpiTile label="NAV" term="nav" value={money(last.nav)} spark={hist.slice(-12).map((h) => h.nav)} />
          <KpiTile label="TVPI" term="tvpi" value={mult(last.tvpi)} delta={d("tvpi")} deltaText={multDelta(d("tvpi"))} spark={hist.slice(-12).map((h) => h.tvpi)} />
          <KpiTile label="DPI" term="dpi" value={mult(last.dpi)} delta={d("dpi")} deltaText={multDelta(d("dpi"))} spark={hist.slice(-12).map((h) => h.dpi)} />
          <KpiTile label="Net IRR" term="irr" value={pct(last.irr)} delta={d("irr")} deltaText={pctDelta(d("irr"))} spark={hist.slice(-12).map((h) => h.irr)} />
          <KpiTile label="Direct alpha" term="direct_alpha" value={pct(last.direct_alpha)} foot={<span>KS-PME {mult(last.ks_pme)}</span>} />
        </KpiGrid>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <ChartFrame
          title="Multiples over time"
          sub="TVPI and DPI since inception"
          legend={[
            { label: "TVPI", color: SERIES[0] },
            { label: "DPI", color: SERIES[1] },
            { label: "KS-PME", color: SERIES[2], dashed: true },
          ]}
          table={{ columns: [{ key: "as_of_date", label: "Quarter", fmt: (v) => quarterShort(String(v)) }, { key: "tvpi", label: "TVPI", fmt: (v) => mult(v as number) }, { key: "dpi", label: "DPI", fmt: (v) => mult(v as number) }, { key: "ks_pme", label: "KS-PME", fmt: (v) => mult(v as number) }], rows: hist }}
          testId="chart-multiples"
        >
          <TimeSeries
            explain={explainPt}
            data={hist.filter((h) => (h.paid_in ?? 0) > 0)}
            series={[
              { key: "tvpi", label: "TVPI", color: SERIES[0] },
              { key: "dpi", label: "DPI", color: SERIES[1] },
              { key: "ks_pme", label: "KS-PME", color: SERIES[2], dashed: true },
            ]}
            yFormat={axisMult}
            refLines={[{ y: 1, label: "1.0x" }]}
          />
        </ChartFrame>
        <ChartFrame title="Net IRR over time" sub="Since-inception, annualised · first 2 years shaded: IRR is not meaningful (NM) early in the J-curve" table={{ columns: [{ key: "as_of_date", label: "Quarter", fmt: (v) => quarterShort(String(v)) }, { key: "irr", label: "Net IRR", fmt: (v) => pct(v as number) }], rows: hist }}>
          <IrrChart explain={explainPt} data={hist} series={[{ key: "irr", label: "Net IRR", color: SERIES[0] }]} yFormat={axisPct} />
        </ChartFrame>
        <ChartFrame
          title="J-curve"
          sub={
            <>
              Cumulative net cash flow (distributed − paid-in). Trough {money(trough?.net_cash)} in {quarterShort(trough?.as_of_date)}
              {breakeven ? `; break-even ${quarterShort(breakeven.as_of_date)}` : "; not yet at break-even"}.
            </>
          }
          table={{ columns: [{ key: "as_of_date", label: "Quarter", fmt: (v) => quarterShort(String(v)) }, { key: "net_cash", label: "Net cash flow", fmt: (v) => money(v as number) }], rows: hist }}
          testId="chart-jcurve"
        >
          <TimeSeries data={hist} series={[{ key: "net_cash", label: "Cumulative net cash flow", color: SERIES[0] }]} yFormat={axisMoney()} area zeroLine />
        </ChartFrame>
        <ChartFrame
          title="Capital and value"
          sub="Paid-in vs distributed and NAV"
          legend={[
            { label: "Paid-in", color: SERIES[0] },
            { label: "Distributed", color: SERIES[1] },
            { label: "NAV", color: SERIES[2] },
          ]}
          table={{ columns: [{ key: "as_of_date", label: "Quarter", fmt: (v) => quarterShort(String(v)) }, { key: "paid_in", label: "Paid-in", fmt: (v) => money(v as number) }, { key: "distributed", label: "Distributed", fmt: (v) => money(v as number) }, { key: "nav", label: "NAV", fmt: (v) => money(v as number) }], rows: hist }}
        >
          <TimeSeries
            data={hist}
            series={[
              { key: "paid_in", label: "Paid-in", color: SERIES[0] },
              { key: "distributed", label: "Distributed", color: SERIES[1] },
              { key: "nav", label: "NAV", color: SERIES[2] },
            ]}
            yFormat={axisMoney()}
          />
        </ChartFrame>
      </div>

      <SectionTitle right={<span className="text-[12px] text-fg-3">Latest reported quarter per fund{last ? ` · programme as of ${date(last.as_of_date)}` : ""}</span>}>Funds</SectionTitle>
      <LpFundsTable funds={funds} testId="portfolio-funds" />
    </div>
  );
}

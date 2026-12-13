import { src } from "@/lib/explain";
import { Link } from "react-router-dom";
import { ArrowRight, Printer, Sparkles, Wallet } from "lucide-react";
import { useApi, useSession } from "@/app/session";
import { useUi } from "@/app/ui-state";
import { SegmentBar } from "@/components/charts";
import { InsightList, SectionTitle, STRATEGY_LABEL } from "@/components/domain";
import { Explain } from "@/components/Explain";
import { KpiGrid, KpiTile } from "@/components/KpiTile";
import { Button, Card, CardTitle, Chip, ErrorState, PageHeader, PageSkeleton, Reason, Skeleton } from "@/components/ui";
import { irrReason } from "@/lib/reasons";
import { date, money, mult, multDelta, pct, pctDelta, quarter } from "@/lib/format";
import type { LpBriefing, LpCash } from "@/lib/types";
import { LpFundsTable } from "./shared";

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

export default function Briefing() {
  const { session } = useSession();
  const { openAsk } = useUi();
  const q = useApi<LpBriefing>("/api/lp/briefing");
  const cash = useApi<LpCash>("/api/lp/cash");

  if (q.isLoading) return <PageSkeleton />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const b = q.data!;
  const h = b.headline;
  const hist = h.history ?? [];
  const firstName = (session?.user.name ?? "").replace(/\s*\(.*\)$/, "").split(" ")[0];
  const dTvpi = h.tvpi != null && h.tvpi_prev != null ? h.tvpi - h.tvpi_prev : null;
  const dIrr = h.irr != null && h.irr_prev != null ? h.irr - h.irr_prev : null;
  const dDpi = h.dpi != null && h.dpi_prev != null ? h.dpi - h.dpi_prev : null;
  const beat = (h.ks_pme ?? 0) >= 1;
  const strat = b.by_strategy.filter((s) => s.portfolio_scope !== "ALL");
  const next = cash.data?.forecast?.[0];
  const next2 = cash.data?.forecast?.slice(0, 1) ?? [];
  const openNotices = (cash.data?.notices ?? []).filter((n) => !n.acknowledged_at);
  const openCalls = openNotices.filter((n) => n.notice_type === "CAPITAL_CALL");
  const actionCount = b.insights.filter((i) => i.severity === "action").length;

  return (
    <div className="anim-fade">
      <PageHeader
        eyebrow={`${quarter(h.as_of_date)} briefing · data as of ${date(h.as_of_date)}`}
        title={`${greeting()}${firstName ? `, ${firstName}` : ""}`}
        sub={
          <span data-testid="briefing-lead">
            <strong className="font-semibold text-fg">{b.investor_name}</strong>: programme TVPI <strong className="font-semibold text-fg">{mult(h.tvpi)}</strong>
            {dTvpi !== null && ` (${multDelta(dTvpi)} QoQ)`}, net IRR <strong className="font-semibold text-fg">{pct(h.irr)}</strong>, DPI <strong className="font-semibold text-fg">{mult(h.dpi)}</strong>; {beat ? "outperforming" : "trailing"} public markets (KS-PME {mult(h.ks_pme)} vs {h.benchmark ?? "benchmark"}).
            {actionCount > 0 ? ` ${actionCount} item${actionCount > 1 ? "s" : ""} need${actionCount > 1 ? "" : "s"} your action.` : " Nothing needs your action."}
          </span>
        }
        right={
          <>
            <Button icon={Printer} onClick={() => window.print()}>
              Board pack
            </Button>
            <Button icon={Sparkles} variant="primary" onClick={() => openAsk("What is my look-through exposure by sector?")}>
              Ask about my exposure
            </Button>
          </>
        }
      />

      <KpiGrid>
        <KpiTile label="Net asset value" term="nav" source={src.lpPortfolio("nav", b.investor_id, String(h.as_of_date ?? ""))} value={money(h.nav)} foot={<span>of {money(h.commitment)} committed</span>} to="/lp/portfolio" testId="kpi-nav" />
        <KpiTile label="TVPI" term="tvpi" source={src.lpPortfolio("tvpi", b.investor_id, String(h.as_of_date ?? ""))} value={mult(h.tvpi)} delta={dTvpi} deltaText={multDelta(dTvpi)} spark={hist.map((x) => x.tvpi)} to="/lp/portfolio" testId="kpi-tvpi" />
        <KpiTile label="Net IRR" term="irr" source={src.lpPortfolio("irr", b.investor_id, String(h.as_of_date ?? ""))} value={h.irr == null ? <Reason why={irrReason(h as unknown as Record<string, unknown>)} /> : pct(h.irr)} delta={dIrr} deltaText={pctDelta(dIrr)} spark={hist.map((x) => x.irr)} to="/lp/portfolio" testId="kpi-irr" />
        <KpiTile label="DPI" term="dpi" source={src.lpPortfolio("dpi", b.investor_id, String(h.as_of_date ?? ""))} value={mult(h.dpi)} delta={dDpi} deltaText={multDelta(dDpi)} spark={hist.map((x) => x.dpi)} to="/lp/cash" testId="kpi-dpi" />
        <KpiTile
          label="KS-PME"
          term="ks_pme" source={src.lpPortfolio("ks_pme", b.investor_id, String(h.as_of_date ?? ""))}
          value={mult(h.ks_pme)}
          foot={<Chip tone={beat ? "good" : "warn"}>{beat ? "Beating" : "Trailing"} {h.benchmark ?? "benchmark"}</Chip>}
          testId="kpi-pme"
        />
        <KpiTile label="Unfunded" term="unfunded" source={src.lpPortfolio("unfunded", b.investor_id, String(h.as_of_date ?? ""))} value={money(h.unfunded)} foot={<span>{pct((h.unfunded ?? 0) / (h.commitment || 1), 0)} of commitment</span>} to="/lp/cash" testId="kpi-unfunded" />
      </KpiGrid>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_360px]">
        <div>
          <SectionTitle right={<span className="text-[12px] text-fg-3">Ranked by materiality · every number links to its evidence</span>}>What matters this quarter</SectionTitle>
          {b.insights.length ? <InsightList insights={b.insights} /> : <Card>Nothing material changed this quarter.</Card>}
        </div>
        <div className="space-y-4 lg:mt-[52px]">
          <Card data-testid="cash-card">
            <CardTitle
              title={
                <span className="inline-flex items-center gap-1.5">
                  <Wallet className="size-4 text-fg-3" /> Next 90 days cash
                </span>
              }
              sub={next ? `Forecast quarter ending ${date(next.forecast_quarter_end)}` : "Liquidity forecast"}
              right={
                <Link to="/lp/cash" className="text-[12px] font-medium text-accent hover:underline">
                  Details
                </Link>
              }
            />
            {cash.isLoading ? (
              <Skeleton className="h-20" />
            ) : next ? (
              <div className="space-y-2">
                {next2.map((f) => {
                  const net = f.distributions - f.calls;
                  return (
                    <div key={f.forecast_quarter_end} className="grid grid-cols-3 gap-2">
                      <div>
                        <div className="text-[11.5px] text-fg-3">Expected calls</div>
                        <div className="text-[15px] font-semibold tnum">{money(f.calls)}</div>
                      </div>
                      <div>
                        <div className="text-[11.5px] text-fg-3">Distributions</div>
                        <div className="text-[15px] font-semibold tnum">{money(f.distributions)}</div>
                      </div>
                      <div>
                        <div className="text-[11.5px] text-fg-3">Net cash</div>
                        <div className={`text-[15px] font-semibold tnum ${net >= 0 ? "text-good-fg" : "text-bad-fg"}`}>{net >= 0 ? "+" : ""}{money(net)}</div>
                      </div>
                    </div>
                  );
                })}
                <Link to="/lp/cash#notices" className="mt-1 flex items-center justify-between rounded-lg bg-subtle px-3 py-2 text-[12.5px] hover:bg-hover" data-testid="notices-due">
                  <span>
                    {openCalls.length ? (
                      <>
                        <strong className="font-semibold">{openCalls.length}</strong> capital call{openCalls.length > 1 ? "s" : ""} to acknowledge ·{" "}
                        <span className="tnum">{money(openCalls.reduce((a, n) => a + (n.amount ?? 0), 0), openCalls[0].currency)}</span>
                      </>
                    ) : openNotices.length ? (
                      `${openNotices.length} notice(s) to review`
                    ) : (
                      "No notices awaiting acknowledgement"
                    )}
                  </span>
                  <ArrowRight className="size-3.5 text-fg-3" />
                </Link>
              </div>
            ) : (
              <p className="text-[12.5px] text-fg-3">No forecast available yet.</p>
            )}
          </Card>
          <Card>
            <CardTitle title="Strategy split" sub="Share of NAV by strategy" />
            <SegmentBar parts={strat.map((s) => ({ label: STRATEGY_LABEL[s.portfolio_scope] ?? s.portfolio_scope, value: s.nav, color: s.portfolio_scope === "PRIVATE_CREDIT" ? "var(--s2)" : "var(--s1)" }))} format={(v) => money(v)} />
            <div className="mt-3 divide-y divide-line text-[12.5px]">
              {strat.map((s) => (
                <div key={s.portfolio_scope} className="grid grid-cols-[1fr_auto_auto_auto] gap-3 py-1.5">
                  <span className="text-fg-2">{STRATEGY_LABEL[s.portfolio_scope]}</span>
                  <span className="tnum">
                    <Explain term="tvpi">{mult(s.tvpi)}</Explain>
                  </span>
                  <span className="tnum">
                    <Explain term="irr">{pct(s.irr)}</Explain>
                  </span>
                  <span className="tnum text-fg-3">{money(s.unfunded)} unf.</span>
                </div>
              ))}
            </div>
          </Card>
        </div>
      </div>

      <SectionTitle right={<Link to="/lp/portfolio" className="text-[12px] font-medium text-accent hover:underline">Portfolio analytics →</Link>}>Your funds</SectionTitle>
      <LpFundsTable funds={b.funds} testId="lp-funds" />
    </div>
  );
}

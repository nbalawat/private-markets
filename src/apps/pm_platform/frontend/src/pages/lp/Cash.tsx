import { useMemo, useState } from "react";
import { CheckCircle2, Clock, FileText } from "lucide-react";
import { useApi } from "@/app/session";
import { ChartFrame, Columns, SERIES } from "@/components/charts";
import { DataTable } from "@/components/DataTable";
import { SectionTitle } from "@/components/domain";
import { KpiGrid, KpiTile } from "@/components/KpiTile";
import { Drawer } from "@/components/overlay";
import { Button, Card, Chip, cx, EmptyState, ErrorState, PageHeader, PageSkeleton } from "@/components/ui";
import { axisMoney, date, dateTime, humanize, money, moneyFull, mult, personName, quarterShort, relDays } from "@/lib/format";
import { useAckNotice } from "@/lib/mutations";
import type { LpCash, Notice } from "@/lib/types";

const TYPE_LABEL: Record<string, string> = { CAPITAL_CALL: "Capital call", DISTRIBUTION: "Distribution", QUARTERLY_REPORT: "Quarterly report" };

export function NoticeRow({ n, onOpen }: { n: Notice; onOpen: (n: Notice) => void }) {
  const ack = useAckNotice();
  const due = n.due_date ? relDays(n.due_date) : "";
  const urgent = !n.acknowledged_at && n.due_date && new Date(n.due_date).getTime() - Date.now() < 10 * 86400000;
  return (
    <div data-testid="notice-row" data-notice={n.notice_id} data-batch={n.batch_id} className="flex flex-wrap items-center gap-3 px-4 py-3 hover:bg-hover/60">
      <div className={cx("flex size-8 shrink-0 items-center justify-center rounded-lg", n.notice_type === "DISTRIBUTION" ? "bg-good-soft text-good-fg" : n.notice_type === "CAPITAL_CALL" ? "bg-accent-soft text-accent" : "bg-subtle text-fg-3")}>
        <FileText className="size-4" />
      </div>
      <button className="min-w-0 flex-1 text-left" onClick={() => onOpen(n)}>
        <div className="flex flex-wrap items-center gap-2">
          <span className="truncate text-[13px] font-medium text-fg">{n.fund_name}</span>
          <Chip tone={n.notice_type === "CAPITAL_CALL" ? "accent" : n.notice_type === "DISTRIBUTION" ? "good" : "neutral"}>{TYPE_LABEL[n.notice_type] ?? humanize(n.notice_type)}</Chip>
        </div>
        <div className="mt-0.5 text-[12px] text-fg-3">
          {n.due_date ? (
            <span className={cx(urgent && "font-medium text-warn-fg")}>
              Due {date(n.due_date)} ({due})
            </span>
          ) : (
            <>Effective {date(n.effective_date)}</>
          )}
          {n.published_at && <> · published {date(n.published_at)}</>}
        </div>
      </button>
      <div className="w-28 text-right text-[14px] font-semibold tnum">{money(n.amount, n.currency)}</div>
      <div className="flex w-[150px] justify-end">
        {n.acknowledged_at ? (
          <span className="inline-flex items-center gap-1 text-[12px] text-good-fg" data-testid="acknowledged">
            <CheckCircle2 className="size-3.5" /> Acknowledged {date(n.acknowledged_at)}
          </span>
        ) : (
          <Button size="sm" variant="primary" onClick={() => ack.mutate(n)} loading={ack.isPending} data-testid="ack-button">
            Acknowledge
          </Button>
        )}
      </div>
    </div>
  );
}

export function NoticeDrawer({ n, onClose }: { n: Notice; onClose: () => void }) {
  const ack = useAckNotice();
  return (
    <Drawer
      open
      onClose={onClose}
      title={n.title}
      sub={`${TYPE_LABEL[n.notice_type] ?? n.notice_type} · ${n.fund_name}`}
      footer={
        n.acknowledged_at ? (
          <span className="inline-flex items-center gap-1.5 text-[12.5px] text-good-fg">
            <CheckCircle2 className="size-4" /> Acknowledged by {personName(n.acknowledged_by)} on {dateTime(n.acknowledged_at)}
          </span>
        ) : (
          <div className="flex items-center justify-between">
            <span className="text-[12px] text-fg-3">Acknowledging confirms receipt; it does not move money.</span>
            <Button variant="primary" onClick={() => ack.mutate(n)} loading={ack.isPending}>
              Acknowledge
            </Button>
          </div>
        )
      }
    >
      <div className="mb-4 grid grid-cols-3 gap-3">
        <Card className="shadow-none">
          <div className="text-[11.5px] text-fg-3">Amount</div>
          <div className="text-[18px] font-semibold tnum">{moneyFull(n.amount, n.currency)}</div>
        </Card>
        <Card className="shadow-none">
          <div className="text-[11.5px] text-fg-3">Effective</div>
          <div className="text-[14px] font-medium">{date(n.effective_date)}</div>
        </Card>
        <Card className="shadow-none">
          <div className="text-[11.5px] text-fg-3">Due</div>
          <div className="text-[14px] font-medium">{date(n.due_date)}</div>
        </Card>
      </div>
      <pre className="font-sans text-[13px] leading-relaxed whitespace-pre-wrap text-fg-2">{n.body}</pre>
    </Drawer>
  );
}

export default function Cash() {
  const q = useApi<LpCash>("/api/lp/cash");
  const [open, setOpen] = useState<Notice | null>(null);
  const liq = useMemo(() => [...(q.data?.liquidity ?? [])].sort((a, b) => a.as_of_date.localeCompare(b.as_of_date)), [q.data]);
  const forecast = useMemo(() => (q.data?.forecast ?? []).map((f) => ({ ...f, calls_neg: -f.calls, net: f.distributions - f.calls })), [q.data]);
  const hist = useMemo(() => liq.slice(-16).map((l) => ({ ...l, calls_neg: -l.calls_usd })), [liq]);

  if (q.isLoading) return <PageSkeleton />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const d = q.data!;
  const l = liq[liq.length - 1];
  const notices = [...d.notices].sort((a, b) => Number(!!a.acknowledged_at) - Number(!!b.acknowledged_at) || (a.due_date ?? "").localeCompare(b.due_date ?? ""));
  const pending = notices.filter((n) => !n.acknowledged_at);
  const next4 = forecast.slice(0, 4);
  const callsNext = next4.reduce((a, f) => a + f.calls, 0);
  const distNext = next4.reduce((a, f) => a + f.distributions, 0);

  return (
    <div className="anim-fade">
      <PageHeader title="Cash & liquidity" sub="What you owe, what's coming back, and what you need to acknowledge." />
      {l && (
        <KpiGrid>
          <KpiTile label="Calls (LTM)" term="calls_ltm_usd" value={money(l.calls_ltm_usd)} spark={liq.slice(-12).map((x) => x.calls_ltm_usd)} />
          <KpiTile label="Distributions (LTM)" term="distributions_ltm_usd" value={money(l.distributions_ltm_usd)} spark={liq.slice(-12).map((x) => x.distributions_ltm_usd)} />
          <KpiTile label="Net cash flow (LTM)" term="net_cash_flow_ltm_usd" value={<span className={l.net_cash_flow_ltm_usd >= 0 ? "text-good-fg" : "text-bad-fg"}>{l.net_cash_flow_ltm_usd >= 0 ? "+" : ""}{money(l.net_cash_flow_ltm_usd)}</span>} />
          <KpiTile label="Distribution / call" term="distribution_to_call_ratio_ltm" value={mult(l.distribution_to_call_ratio_ltm)} foot={<span>{(l.distribution_to_call_ratio_ltm ?? 0) >= 1 ? "Self-funding" : "Net cash user"}</span>} />
          <KpiTile label="Unfunded" term="unfunded_usd" value={money(l.unfunded_usd)} foot={<span>{mult(l.unfunded_to_nav_ratio)} of NAV</span>} />
          <KpiTile label="Next 12 months" term="net_cash_flow_usd" value={<span className={distNext - callsNext >= 0 ? "text-good-fg" : "text-bad-fg"}>{distNext - callsNext >= 0 ? "+" : ""}{money(distNext - callsNext)}</span>} foot={<span>{money(callsNext)} calls · {money(distNext)} dist.</span>} />
        </KpiGrid>
      )}

      <SectionTitle id="notices" right={<span className="text-[12px] text-fg-3">{pending.length ? `${pending.length} awaiting acknowledgement` : "All acknowledged"}</span>}>
        Notices
      </SectionTitle>
      <Card pad={false} className="divide-y divide-line overflow-hidden" data-testid="notices">
        {notices.length ? (
          notices.slice(0, 12).map((n) => <NoticeRow key={n.notice_id} n={n} onOpen={setOpen} />)
        ) : (
          <EmptyState icon={Clock} title="No notices yet" body="Capital call and distribution notices from your GP appear here the moment they are published." />
        )}
      </Card>

      <div className="mt-6 grid gap-4 lg:grid-cols-2">
        <ChartFrame
          title="Liquidity forecast"
          sub="Expected calls and distributions per quarter (model forecast); line = net cash"
          legend={[
            { label: "Distributions", color: SERIES[0], kind: "box" },
            { label: "Calls", color: SERIES[1], kind: "box" },
            { label: "Net", color: "var(--fg-2)" },
          ]}
          table={{
            columns: [
              { key: "forecast_quarter_end", label: "Quarter", fmt: (v) => quarterShort(String(v)) },
              { key: "calls", label: "Calls", fmt: (v) => money(v as number) },
              { key: "distributions", label: "Distributions", fmt: (v) => money(v as number) },
              { key: "net", label: "Net", fmt: (v) => money(v as number) },
            ],
            rows: forecast,
          }}
          testId="chart-forecast"
        >
          {forecast.length ? (
            <Columns
              data={forecast}
              x="forecast_quarter_end"
              series={[
                { key: "distributions", label: "Distributions", color: SERIES[0] },
                { key: "calls_neg", label: "Calls", color: SERIES[1] },
              ]}
              line={{ key: "net", label: "Net" }}
              yFormat={axisMoney()}
            />
          ) : (
            <EmptyState title="No forecast yet" body="The cash-flow forecast model has not produced a run for this investor." />
          )}
        </ChartFrame>
        <ChartFrame
          title="Calls and distributions"
          sub="Actuals, last 16 quarters (USD)"
          legend={[
            { label: "Distributions", color: SERIES[0], kind: "box" },
            { label: "Calls", color: SERIES[1], kind: "box" },
          ]}
          table={{
            columns: [
              { key: "as_of_date", label: "Quarter", fmt: (v) => quarterShort(String(v)) },
              { key: "calls_usd", label: "Calls", fmt: (v) => money(v as number) },
              { key: "distributions_usd", label: "Distributions", fmt: (v) => money(v as number) },
            ],
            rows: hist,
          }}
        >
          <Columns
            data={hist}
            x="as_of_date"
            series={[
              { key: "distributions_usd", label: "Distributions", color: SERIES[0] },
              { key: "calls_neg", label: "Calls", color: SERIES[1] },
            ]}
            yFormat={axisMoney()}
          />
        </ChartFrame>
      </div>

      <SectionTitle>Recent cash flows</SectionTitle>
      <DataTable
        rows={d.recent_flows}
        rowKey={(f, i) => `${f.flow_date}-${i}`}
        maxHeight={400}
        filterable
        urlKey="flows"
        exportName="recent-cash-flows"
        columns={[
          { key: "flow_date", label: "Date", render: (f) => date(f.flow_date) },
          { key: "fund_id", label: "Fund" },
          { key: "transaction_type", label: "Type", render: (f) => humanize(f.transaction_type) },
          { key: "transaction_subtype", label: "Detail", render: (f) => <span className="text-fg-2">{humanize(f.transaction_subtype)}</span>, hideBelow: "md" },
          { key: "contribution_usd", label: "Paid (USD)", align: "right", render: (f) => (f.contribution_usd ? money(f.contribution_usd) : "—") },
          { key: "distribution_usd", label: "Received (USD)", align: "right", render: (f) => (f.distribution_usd ? money(f.distribution_usd) : "—") },
        ]}
      />
      {open && <NoticeDrawer n={notices.find((x) => x.notice_id === open.notice_id) ?? open} onClose={() => setOpen(null)} />}
    </div>
  );
}

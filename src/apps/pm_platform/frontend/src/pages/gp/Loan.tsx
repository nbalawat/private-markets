import { src } from "@/lib/explain";
import { useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, NotebookPen, Plus } from "lucide-react";
import { apiKey, useApi, useSession } from "@/app/session";
import { ChartFrame, HeadroomBullet, SERIES, TimeSeries } from "@/components/charts";
import { DataTable } from "@/components/DataTable";
import { SectionTitle } from "@/components/domain";
import { KpiGrid, KpiTile } from "@/components/KpiTile";
import { useToast } from "@/components/toast";
import { Avatar, Button, Card, CardTitle, Chip, EmptyState, ErrorState, Field, PageHeader, PageSkeleton, Select, StatusChip, Textarea, Reason } from "@/components/ui";
import { apiPost, errorMessage } from "@/lib/api";
import { axisPct, date, dateTime, humanize, money, pct, personName, price, quarterShort, ratio } from "@/lib/format";
import type { CreditAction, Neighbor } from "@/lib/types";
import { sponsorNode } from "./Credit";

type LoanRow = Record<string, unknown> & {
  loan_id: string;
  fund_id: string;
  fund_name: string;
  borrower_id: string;
  borrower_name: string;
  sector: string;
  sponsor_name: string | null;
  seniority: string;
  facility_type: string;
  loan_status: string;
  internal_risk_rating: number;
  prev_rating: number | null;
  rating_change_qoq: number | null;
  principal_outstanding: number;
  fair_value_price: number;
  net_leverage: number;
  interest_coverage: number;
  loan_to_value: number;
  ytw: number;
  expected_loss_1y: number;
  pd_1y: number;
  max_net_leverage_covenant: number | null;
  min_interest_coverage_covenant: number | null;
  covenant_lite: boolean;
  maturity_date: string;
  origination_date: string;
  currency: string;
  spread_bps: number;
  as_of_date: string;
};
interface Cov {
  test_id: string;
  test_date: string;
  covenant_type: string;
  threshold: number;
  actual_value: number;
  direction: string;
  test_result: string;
  waiver_granted: boolean;
  headroom_pct: number;
  is_breach: boolean;
  early_warning: boolean;
}
interface LoanDetail {
  loan: LoanRow;
  history: LoanRow[];
  covenants: Cov[];
  actions: CreditAction[];
  graph: Neighbor[];
  action_types: Record<string, string>;
}

function graphLink(n: Neighbor): string {
  if (n.neighbor_type === "Fund") return `/gp/funds/${n.neighbor_id.split(":")[1]}`;
  if (n.neighbor_type === "Loan") return `/gp/credit/loans/${n.neighbor_id.split(":")[1]}`;
  if (n.neighbor_type === "Investor") return `/gp/investors/${n.neighbor_id.split(":")[1]}`;
  return `/gp/graph/${encodeURIComponent(n.neighbor_id)}`;
}

export default function Loan() {
  const { loanId = "" } = useParams();
  const path = `/api/gp/credit/loans/${loanId}`;
  const q = useApi<LoanDetail>(path);
  const { persona, investor, session } = useSession();
  const qc = useQueryClient();
  const toast = useToast();
  const [form, setForm] = useState({ action_type: "NOTE", body: "", proposed_rating: "" });

  const add = useMutation({
    mutationFn: (payload: Record<string, unknown>) => apiPost<{ action_id: string }>("/api/gp/credit/actions", payload),
    onMutate: async (payload) => {
      const key = apiKey(persona, investor, path);
      await qc.cancelQueries({ queryKey: key });
      const prev = qc.getQueryData<LoanDetail>(key);
      if (prev)
        qc.setQueryData<LoanDetail>(key, {
          ...prev,
          actions: [
            { action_id: "optimistic", loan_id: loanId, fund_id: prev.loan.fund_id, borrower_name: prev.loan.borrower_name, action_type: String(payload.action_type), body: String(payload.body), proposed_rating: payload.proposed_rating as number | null, created_by: session?.user.email ?? persona, created_at: new Date().toISOString().slice(0, 19).replace("T", " ") },
            ...prev.actions,
          ],
        });
      return { prev, key };
    },
    onError: (e, _p, ctx) => {
      if (ctx?.prev) qc.setQueryData(ctx.key, ctx.prev);
      toast({ tone: "error", title: "Action not logged", body: errorMessage(e) });
    },
    onSuccess: () => {
      toast({ tone: "success", title: "Credit action logged", body: "Recorded in the audit trail." });
      setForm({ action_type: "NOTE", body: "", proposed_rating: "" });
    },
    onSettled: () => qc.invalidateQueries({ queryKey: ["api", persona] }),
  });

  const d = q.data;
  const hist = useMemo(() => d?.history ?? [], [d]);
  const covHist = useMemo(() => {
    const m = new Map<string, Record<string, unknown>>();
    // Full history: covenant_monitoring (API) carries the latest tests only, so derive each quarter's direction-aware
    // headroom from loan_metrics (actual ratio vs that quarter's covenant level), then overlay the reported tests.
    for (const h of d?.history ?? []) {
      const r: Record<string, unknown> = { test_date: String(h.as_of_date).slice(0, 10) };
      const lev = h.net_leverage as number | null, maxLev = h.max_net_leverage_covenant as number | null;
      const ic = h.interest_coverage as number | null, minIc = h.min_interest_coverage_covenant as number | null;
      if (lev != null && maxLev) r.MAX_NET_LEVERAGE = (maxLev - lev) / maxLev;
      if (ic != null && minIc) r.MIN_INTEREST_COVERAGE = (ic - minIc) / minIc;
      if (Object.keys(r).length > 1) m.set(r.test_date as string, r);
    }
    // reported tests only fill quarters the loan tape does not cover (never overwrite: thresholds can differ, see note)
    for (const c of d?.covenants ?? []) {
      const r = m.get(c.test_date) ?? { test_date: c.test_date };
      if (r[c.covenant_type] == null) r[c.covenant_type] = c.headroom_pct;
      m.set(c.test_date, r);
    }
    return [...m.values()].sort((a, b) => String(a.test_date).localeCompare(String(b.test_date)));
  }, [d]);

  if (q.isLoading) return <PageSkeleton />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const l = d!.loan;
  const ccy = l.currency;
  const latestTest = d!.covenants.reduce((m, c) => (c.test_date > m ? c.test_date : m), "");
  const latestCov = d!.covenants.filter((c) => c.test_date === latestTest);
  const covTypes = [...new Set(d!.covenants.map((c) => c.covenant_type))];
  const graphGroups = d!.graph.reduce<Record<string, Neighbor[]>>((acc, n) => {
    (acc[n.edge_type] ??= []).push(n);
    return acc;
  }, {});

  return (
    <div className="anim-fade">
      <Link to="/gp/credit?tab=watchlist" className="mb-2 inline-flex items-center gap-1 text-[12px] text-fg-3 hover:text-fg">
        <ArrowLeft className="size-3" /> Covenant watchlist
      </Link>
      <PageHeader
        eyebrow={`Borrower 360 · ${l.loan_id}`}
        title={l.borrower_name}
        chips={
          <>
            <StatusChip status={l.loan_status} />
            <Chip>{humanize(l.facility_type)}</Chip>
            <Chip>{l.sector}</Chip>
            {l.sponsor_name && (
              <Link to={`/gp/graph/${encodeURIComponent(sponsorNode(l.sponsor_name))}`}>
                <Chip tone="accent">Sponsor: {l.sponsor_name}</Chip>
              </Link>
            )}
            <Link to={`/gp/funds/${l.fund_id}`}>
              <Chip>{l.fund_name}</Chip>
            </Link>
            {l.covenant_lite && <Chip tone="warn">Covenant-lite</Chip>}
            <span className="text-[12px] text-fg-3">as of {date(l.as_of_date)} · matures {date(l.maturity_date)}</span>
          </>
        }
      />
      <KpiGrid>
        <KpiTile label="Par outstanding" term="principal_outstanding" source={src.loan("principal_outstanding", l)} value={money(l.principal_outstanding, ccy)} foot={<span>spread {Math.round(l.spread_bps)} bps</span>} />
        <KpiTile label="Price" term="fair_value_price" source={src.loan("fair_value_price", l)} value={price(l.fair_value_price)} spark={hist.slice(-12).map((h) => h.fair_value_price)} />
        <KpiTile label="Risk rating" term="internal_risk_rating" source={src.loan("internal_risk_rating", l)} value={l.internal_risk_rating == null ? <Reason why={`No current rating: loan is ${humanize(String(l.loan_status)).toLowerCase()} as of ${date(String(l.as_of_date))}`}>{humanize(String(l.loan_status))}</Reason> : String(l.internal_risk_rating)} delta={l.rating_change_qoq} deltaText={l.rating_change_qoq ? `${l.rating_change_qoq > 0 ? "+" : ""}${l.rating_change_qoq} notch` : "unchanged"} upIsGood={false} spark={hist.slice(-12).map((h) => h.internal_risk_rating)} />
        <KpiTile label="Net leverage" term="net_leverage" source={src.loan("net_leverage", l)} value={ratio(l.net_leverage, 2)} foot={<span>covenant ≤ {ratio(l.max_net_leverage_covenant, 2)}</span>} spark={hist.slice(-12).map((h) => h.net_leverage)} />
        <KpiTile label="Interest cover" term="interest_coverage" source={src.loan("interest_coverage", l)} value={ratio(l.interest_coverage, 2)} foot={<span>covenant ≥ {ratio(l.min_interest_coverage_covenant, 2)}</span>} spark={hist.slice(-12).map((h) => h.interest_coverage)} />
        <KpiTile label="Expected loss (1y)" term="expected_loss_1y" source={src.loan("expected_loss_1y", l)} value={money(l.expected_loss_1y, ccy)} foot={<span>PD {pct(l.pd_1y)} · LTV {pct(l.loan_to_value, 0)}</span>} />
      </KpiGrid>

      <div className="grid gap-4 lg:grid-cols-2">
        <ChartFrame title="Net leverage" sub="Net debt / LTM EBITDA vs maximum covenant" table={{ columns: [{ key: "as_of_date", label: "Quarter", fmt: (v) => quarterShort(String(v)) }, { key: "net_leverage", label: "Net leverage", fmt: (v) => ratio(v as number) }], rows: hist }}>
          <TimeSeries data={hist} series={[{ key: "net_leverage", label: "Net leverage", color: SERIES[0] }]} yFormat={(v) => `${v.toFixed(1)}x`} refLines={l.max_net_leverage_covenant ? [{ y: l.max_net_leverage_covenant, label: `Covenant ${ratio(l.max_net_leverage_covenant, 2)}` }] : []} height={200} />
        </ChartFrame>
        <ChartFrame title="Interest coverage" sub="LTM EBITDA / interest vs minimum covenant" table={{ columns: [{ key: "as_of_date", label: "Quarter", fmt: (v) => quarterShort(String(v)) }, { key: "interest_coverage", label: "ICR", fmt: (v) => ratio(v as number) }], rows: hist }}>
          <TimeSeries data={hist} series={[{ key: "interest_coverage", label: "Interest coverage", color: SERIES[0] }]} yFormat={(v) => `${v.toFixed(1)}x`} refLines={l.min_interest_coverage_covenant ? [{ y: l.min_interest_coverage_covenant, label: `Covenant ${ratio(l.min_interest_coverage_covenant, 2)}` }] : []} height={200} />
        </ChartFrame>
        <ChartFrame title="Price" sub="Fair value mark, points of par" table={{ columns: [{ key: "as_of_date", label: "Quarter", fmt: (v) => quarterShort(String(v)) }, { key: "fair_value_price", label: "Price", fmt: (v) => price(v as number) }], rows: hist }}>
          <TimeSeries data={hist} series={[{ key: "fair_value_price", label: "Price", color: SERIES[0] }]} yFormat={(v) => v.toFixed(0)} refLines={[{ y: 100, label: "Par" }]} height={200} />
        </ChartFrame>
        {covHist.length < 2 ? (
          <Card>
            <CardTitle title="Covenant headroom" sub={`Latest test ${date(latestTest)} vs prior quarter; below 0 = breach, tick = 10% early warning`} />
            <div className="space-y-3">
              {latestCov.map((c) => (
                <div key={c.test_id} className="grid grid-cols-[1fr_auto] items-center gap-3">
                  <div>
                    <div className="text-[12.5px] font-medium">{humanize(c.covenant_type)}</div>
                    <div className="text-[11.5px] text-fg-3 tnum">
                      {c.direction === "MAX" ? "≤" : "≥"} {ratio(c.threshold, 2)} · actual {ratio(c.actual_value, 2)}
                      {(c as Cov & { prev_headroom?: number | null }).prev_headroom != null && <> · prior {pct((c as Cov & { prev_headroom?: number | null }).prev_headroom)}</>}
                    </div>
                  </div>
                  <HeadroomBullet value={c.headroom_pct} width={160} />
                </div>
              ))}
              {!latestCov.length && <EmptyState title="No covenant tests" body="Covenant-lite facility or no tests reported." />}
            </div>
          </Card>
        ) : (
        <ChartFrame
          title="Covenant headroom"
          sub="Direction-aware headroom per covenant each quarter; below 0 = breach"
          legend={covTypes.map((c, i) => ({ label: humanize(c), color: SERIES[i] }))}
          table={{ columns: [{ key: "test_date", label: "Test", fmt: (v) => quarterShort(String(v)) }, ...covTypes.map((c) => ({ key: c, label: humanize(c), fmt: (v: unknown) => pct(v as number) }))], rows: covHist }}
        >
          <TimeSeries data={covHist} x="test_date" series={covTypes.map((c, i) => ({ key: c, label: humanize(c), color: SERIES[i] }))} yFormat={axisPct} zeroLine refLines={[{ y: 0.1, label: "10% early warning" }]} height={200} />
          {(() => {
            const last = covHist.find((r) => r.test_date === latestTest);
            const diff = latestCov.filter((c) => last && typeof last[c.covenant_type] === "number" && Math.abs((last[c.covenant_type] as number) - c.headroom_pct) > 0.01);
            return diff.length ? (
              <p className="mt-2 text-[11.5px] text-fg-3" data-testid="covenant-basis-note">
                Lines use the loan tape's covenant levels. Latest reported test differs:{" "}
                {diff.map((c) => `${humanize(c.covenant_type)} ${pct(c.headroom_pct)} vs threshold ${ratio(c.threshold, 2)}`).join("; ")} (see covenants below).
              </p>
            ) : null;
          })()}
        </ChartFrame>
        )}
      </div>

      <div className="mt-6 grid gap-4 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
        <div>
          <SectionTitle right={<span className="text-[12px] text-fg-3">Tested {date(latestTest)}</span>}>Covenants</SectionTitle>
          <DataTable
            testId="covenants"
            rows={latestCov}
            rowKey={(c) => c.test_id}
            columns={[
              { key: "covenant_type", label: "Covenant", render: (c) => <span className="font-medium">{humanize(c.covenant_type)}</span> },
              { key: "direction", label: "Test", render: (c) => (c.direction === "MAX" ? "≤" : "≥") + " " + ratio(c.threshold, 2) },
              { key: "actual_value", label: "Actual", align: "right", render: (c) => ratio(c.actual_value, 2) },
              { key: "headroom_pct", label: "Headroom", term: "headroom_pct", render: (c) => <HeadroomBullet value={c.headroom_pct} /> },
              { key: "test_result", label: "Result", render: (c) => <span className="inline-flex gap-1"><StatusChip status={c.test_result} />{c.waiver_granted && <Chip tone="info">Waived</Chip>}</span> },
            ]}
          />
          <SectionTitle>Credit actions</SectionTitle>
          <Card>
            <form
              className="mb-4 grid gap-3 sm:grid-cols-[180px_1fr]"
              onSubmit={(e) => {
                e.preventDefault();
                if (!form.body.trim()) return;
                add.mutate({ loan_id: l.loan_id, fund_id: l.fund_id, borrower_name: l.borrower_name, action_type: form.action_type, body: form.body, proposed_rating: form.action_type === "RATING_OVERRIDE_PROPOSAL" && form.proposed_rating ? Number(form.proposed_rating) : null });
              }}
              data-testid="credit-action-form"
            >
              <div className="space-y-3">
                <Field label="Action">
                  <Select value={form.action_type} onChange={(e) => setForm({ ...form, action_type: e.target.value })} aria-label="Action type">
                    {Object.entries(d!.action_types).map(([k, v]) => (
                      <option key={k} value={k}>
                        {v}
                      </option>
                    ))}
                  </Select>
                </Field>
                {form.action_type === "RATING_OVERRIDE_PROPOSAL" && (
                  <Field label="Proposed rating">
                    <Select value={form.proposed_rating} onChange={(e) => setForm({ ...form, proposed_rating: e.target.value })}>
                      <option value="">Select…</option>
                      {[1, 2, 3, 4, 5, 6].map((r) => (
                        <option key={r} value={r}>
                          {r}
                        </option>
                      ))}
                    </Select>
                  </Field>
                )}
              </div>
              <div className="flex flex-col gap-2">
                <Field label="Note">
                  <Textarea value={form.body} onChange={(e) => setForm({ ...form, body: e.target.value })} placeholder="e.g. Sponsor committed equity cure; waiver for Q3 net leverage test under discussion." className="min-h-20" data-testid="credit-action-body" />
                </Field>
                <Button type="submit" variant="primary" icon={Plus} className="self-end" loading={add.isPending} disabled={!form.body.trim()} data-testid="credit-action-submit">
                  Log action
                </Button>
              </div>
            </form>
            {d!.actions.length ? (
              <ol className="relative space-y-3 border-l border-line pl-4" data-testid="credit-actions">
                {d!.actions.map((a) => (
                  <li key={a.action_id} className="relative">
                    <span className="absolute top-1 -left-[21px] size-2.5 rounded-full border-2 border-surface bg-accent" />
                    <div className="flex flex-wrap items-center gap-2 text-[12px] text-fg-3">
                      <Chip tone="accent">{d!.action_types[a.action_type] ?? humanize(a.action_type)}</Chip>
                      {a.proposed_rating && <Chip>→ rating {a.proposed_rating}</Chip>}
                      <Avatar name={personName(a.created_by)} className="size-5 text-[9px]" /> {personName(a.created_by)} · {dateTime(a.created_at)}
                    </div>
                    <p className="mt-1 text-[13px] whitespace-pre-wrap text-fg">{a.body}</p>
                  </li>
                ))}
              </ol>
            ) : (
              <EmptyState icon={NotebookPen} title="No actions logged yet" body="Notes, watchlist adds, rating proposals and waiver decisions appear here with the audit trail." />
            )}
          </Card>
        </div>
        <div>
          <SectionTitle>Knowledge graph neighbours</SectionTitle>
          <Card data-testid="graph-neighbours">
            <CardTitle title="Connected entities" sub="Other funds' exposure, sponsor, sector and country — one hop from the borrower" />
            <div className="space-y-3">
              {Object.entries(graphGroups).map(([edge, ns]) => (
                <div key={edge}>
                  <div className="mb-1 text-[11px] font-medium tracking-wider text-fg-3 uppercase">{edge.replace(/_/g, " ")}</div>
                  <div className="divide-y divide-line rounded-lg border border-line">
                    {ns.map((n) => (
                      <Link key={n.neighbor_id} to={graphLink(n)} className="flex items-center gap-2 px-3 py-2 text-[12.5px] hover:bg-hover">
                        <Chip>{n.neighbor_type}</Chip>
                        <span className="flex-1 truncate font-medium">{n.neighbor_label}</span>
                        {n.amount_usd !== null && <span className="tnum text-fg-2">{money(n.amount_usd)}</span>}
                        {n.properties.worst_rating && <span className="text-[11.5px] text-fg-3">worst {n.properties.worst_rating}</span>}
                        <ArrowRight className="size-3.5 text-fg-3" />
                      </Link>
                    ))}
                  </div>
                </div>
              ))}
              {!d!.graph.length && <EmptyState title="Not in the graph yet" />}
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}

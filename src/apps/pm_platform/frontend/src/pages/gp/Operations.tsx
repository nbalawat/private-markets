import { useEffect, useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { AlertTriangle, ArrowLeft, ArrowRight, Check, CheckCircle2, ClipboardCheck, FileSignature, HandCoins, Lock, MessagesSquare, Send, ShieldCheck, Sparkles, Wand2, XCircle } from "lucide-react";
import { useApi, useSession } from "@/app/session";
import { DataTable } from "@/components/DataTable";
import { SectionTitle } from "@/components/domain";
import { Dialog, Drawer } from "@/components/overlay";
import { useToast } from "@/components/toast";
import { Alert, Avatar, Button, Card, CardTitle, Chip, cx, EmptyState, ErrorState, Field, Input, KeyValue, PageHeader, PageSkeleton, Segmented, Select, Skeleton, StatusChip, Tabs, Textarea, useUrlState } from "@/components/ui";
import { apiPost, errorMessage } from "@/lib/api";
import { controlLabel, date, dateTime, humanize, money, moneyFull, pct, personName, quarter, relDays } from "@/lib/format";
import { useBatchAction } from "@/lib/mutations";
import type { Allocation, Batch, FundLatest, GpOps, Message, Restatement } from "@/lib/types";
import { Thread } from "@/pages/lp/Requests";
import { InvestorSummary, type Investor360 } from "./Investor";

type Tab = "notices" | "requests" | "close" | "audit";

/* ============================================================================ approval stepper */
function Stepper({ b, acked, total }: { b: Batch; acked?: number; total?: number }) {
  const steps = [
    { id: "DRAFT", label: "Prepared", who: b.created_by, at: b.created_at },
    { id: "APPROVED", label: "Approved", who: b.approved_by, at: b.approved_at },
    { id: "PUBLISHED", label: "Published", who: b.published_by, at: b.published_at },
    { id: "ACK", label: total ? `Acknowledged ${acked ?? 0}/${total}` : "Acknowledged", who: null, at: null },
  ];
  const reached = (id: string) =>
    b.status === "CANCELLED" ? id === "DRAFT" : id === "DRAFT" ? true : id === "APPROVED" ? ["APPROVED", "PUBLISHED"].includes(b.status) : id === "PUBLISHED" ? b.status === "PUBLISHED" : b.status === "PUBLISHED" && !!total && acked === total;
  return (
    <ol className="flex items-start" data-testid="stepper">
      {steps.map((s, i) => {
        const done = reached(s.id);
        const current = !done && (i === 0 || reached(steps[i - 1].id));
        return (
          <li key={s.id} className="relative flex flex-1 flex-col items-center text-center">
            {i > 0 && <span className={cx("absolute top-3 right-1/2 left-[-50%] h-0.5", done || current ? "bg-accent/60" : "bg-line")} />}
            <span className={cx("relative z-[1] flex size-6 items-center justify-center rounded-full border-2 text-[11px] font-semibold", done ? "border-accent bg-accent text-accent-fg" : current ? "border-accent bg-surface text-accent" : "border-line bg-surface text-fg-3")}>
              {done ? <Check className="size-3.5" strokeWidth={3} /> : i + 1}
            </span>
            <span className={cx("mt-1.5 text-[12px] font-medium", done || current ? "text-fg" : "text-fg-3")}>{s.label}</span>
            {s.who && <span className="text-[11px] text-fg-3">{personName(s.who)}</span>}
            {s.at && <span className="text-[10.5px] text-fg-3">{dateTime(s.at)}</span>}
          </li>
        );
      })}
    </ol>
  );
}

/* ============================================================================ wizard */
interface WizardForm {
  fund_id: string;
  notice_type: string;
  total_amount: string;
  allocation_basis: string;
  effective_date: string;
  due_date: string;
  purpose: string;
}

function addDays(n: number) {
  const d = new Date();
  d.setDate(d.getDate() + n);
  return d.toISOString().slice(0, 10);
}

function Wizard({ type, fundId, ops, onClose, onCreated }: { type: string; fundId: string | null; ops: GpOps; onClose: () => void; onCreated: (id: string) => void }) {
  const funds = useApi<{ funds: FundLatest[] }>("/api/gp/funds");
  const toast = useToast();
  const qc = useQueryClient();
  const { persona } = useSession();
  const [step, setStep] = useState<1 | 2>(1);
  const [form, setForm] = useState<WizardForm>({
    fund_id: fundId ?? "",
    notice_type: type,
    total_amount: "",
    allocation_basis: type === "DISTRIBUTION" ? "PAID_IN" : "COMMITMENT",
    effective_date: addDays(7),
    due_date: addDays(21),
    purpose: type === "DISTRIBUTION" ? "Realisation proceeds" : "Follow-on investment",
  });
  const liveFunds = (funds.data?.funds ?? []).filter((f) => f.fund_status !== "LIQUIDATED");
  const fund = liveFunds.find((f) => f.fund_id === form.fund_id) ?? (funds.data?.funds ?? []).find((f) => f.fund_id === form.fund_id);
  const amount = Number(form.total_amount.replace(/[, ]/g, ""));
  const payload = { ...form, total_amount: amount, purpose: form.purpose };
  const errors = {
    fund: !form.fund_id ? "Choose a fund" : null,
    amount: !(amount > 0) ? "Enter a positive amount" : null,
    dates: form.due_date < form.effective_date ? "Due date must be on or after the effective date" : null,
  };
  const valid = !errors.fund && !errors.amount && !errors.dates;

  const preview = useMutation({ mutationFn: () => apiPost<{ allocations: Allocation[]; warnings: string[]; total: number }>("/api/gp/ops/batches/preview", payload) });
  const create = useMutation({
    mutationFn: () => apiPost<{ batch_id: string; warnings: string[] }>("/api/gp/ops/batches", payload),
    onSuccess: (r) => {
      toast({ tone: "success", title: "Batch created — awaiting four-eyes approval", body: `${humanize(form.notice_type)} for ${fund?.fund_name}: ${money(amount, fund?.fund_currency)}. A second approver must approve before publishing.` });
      qc.invalidateQueries({ queryKey: ["api", persona] });
      onCreated(r.batch_id);
    },
    onError: (e) => toast({ tone: "error", title: "Could not create batch", body: errorMessage(e) }),
  });

  const allocs = preview.data?.allocations ?? [];
  const warnings = preview.data?.warnings ?? [];

  return (
    <Dialog
      open
      onClose={onClose}
      width={step === 1 ? 620 : 820}
      title={`New ${ops.notice_types[form.notice_type]?.toLowerCase() ?? "notice"}`}
      sub={step === 1 ? "Step 1 of 2 · Details" : "Step 2 of 2 · Allocation preview — check before submitting for approval"}
      footer={
        step === 1 ? (
          <>
            <Button variant="ghost" onClick={onClose}>
              Cancel
            </Button>
            <Button
              variant="primary"
              disabled={!valid}
              loading={preview.isPending}
              data-testid="wizard-preview"
              onClick={() => preview.mutate(undefined, { onSuccess: () => setStep(2), onError: (e) => toast({ tone: "error", title: "Preview failed", body: errorMessage(e) }) })}
            >
              Preview allocation <ArrowRight className="size-3.5" />
            </Button>
          </>
        ) : (
          <>
            <Button variant="ghost" icon={ArrowLeft} onClick={() => setStep(1)}>
              Back
            </Button>
            <Button variant="primary" icon={Send} loading={create.isPending} onClick={() => create.mutate()} data-testid="wizard-submit">
              Submit for approval
            </Button>
          </>
        )
      }
    >
      {step === 1 ? (
        <div className="grid grid-cols-2 gap-3" data-testid="wizard">
          <div className="col-span-2">
            <Segmented
              value={form.notice_type}
              onChange={(v) => setForm({ ...form, notice_type: v, allocation_basis: v === "DISTRIBUTION" ? "PAID_IN" : "COMMITMENT" })}
              options={Object.entries(ops.notice_types)
                .filter(([k]) => k !== "QUARTERLY_REPORT")
                .map(([k, v]) => ({ id: k, label: v }))}
            />
          </div>
          <div className="col-span-2">
            <Field label="Fund" error={form.fund_id ? null : undefined} hint={fund ? `${fund.fund_currency} · unfunded ${money(fund.unfunded, fund.fund_currency)} · NAV ${money(fund.nav, fund.fund_currency)}` : undefined}>
              <Select value={form.fund_id} onChange={(e) => setForm({ ...form, fund_id: e.target.value })} data-testid="wizard-fund" aria-label="Fund">
                <option value="">Select a fund…</option>
                {liveFunds.map((f) => (
                  <option key={f.fund_id} value={f.fund_id}>
                    {f.fund_name} ({f.fund_id})
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <Field label={`Total amount (${fund?.fund_currency ?? "fund currency"})`} hint={amount > 0 ? `${moneyFull(amount, fund?.fund_currency)} · ${fund?.unfunded ? pct(amount / fund.unfunded) + " of unfunded" : ""}` : "e.g. 25,000,000"} error={form.total_amount && errors.amount ? errors.amount : null}>
            <Input inputMode="decimal" value={form.total_amount} onChange={(e) => setForm({ ...form, total_amount: e.target.value })} placeholder="0" className="tnum" data-testid="wizard-amount" aria-label="Total amount" />
          </Field>
          <Field label="Allocation basis" hint="Pro rata across LPs on this basis">
            <Select value={form.allocation_basis} onChange={(e) => setForm({ ...form, allocation_basis: e.target.value })}>
              {Object.entries(ops.allocation_bases).map(([k, v]) => (
                <option key={k} value={k}>
                  {humanize(v)}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Effective date">
            <Input type="date" value={form.effective_date} onChange={(e) => setForm({ ...form, effective_date: e.target.value })} />
          </Field>
          <Field label="Due date" error={errors.dates}>
            <Input type="date" value={form.due_date} onChange={(e) => setForm({ ...form, due_date: e.target.value })} data-testid="wizard-due" />
          </Field>
          <div className="col-span-2">
            <Field label="Purpose (shown to LPs)">
              <Input value={form.purpose} onChange={(e) => setForm({ ...form, purpose: e.target.value })} />
            </Field>
          </div>
        </div>
      ) : (
        <div className="space-y-3" data-testid="wizard-preview-step">
          <div className="grid grid-cols-4 gap-2">
            <Card className="p-3 shadow-none">
              <div className="text-[11.5px] text-fg-3">Total</div>
              <div className="text-[16px] font-semibold tnum">{money(preview.data?.total, fund?.fund_currency)}</div>
            </Card>
            <Card className="p-3 shadow-none">
              <div className="text-[11.5px] text-fg-3">LPs</div>
              <div className="text-[16px] font-semibold tnum">{allocs.length}</div>
            </Card>
            <Card className="p-3 shadow-none">
              <div className="text-[11.5px] text-fg-3">Largest allocation</div>
              <div className="text-[16px] font-semibold tnum">{money(Math.max(0, ...allocs.map((a) => a.amount)), fund?.fund_currency)}</div>
            </Card>
            <Card className="p-3 shadow-none">
              <div className="text-[11.5px] text-fg-3">Due</div>
              <div className="text-[16px] font-semibold">{date(form.due_date)}</div>
            </Card>
          </div>
          {warnings.length > 0 ? (
            <Alert tone="warn" title={`${warnings.length} warning${warnings.length > 1 ? "s" : ""} — review before submitting`}>
              <ul className="mt-1 max-h-28 list-disc space-y-0.5 overflow-auto pl-4" data-testid="wizard-warnings">
                {warnings.slice(0, 12).map((w) => (
                  <li key={w}>{w.replace(/^nan:/, "GP commitment:")}</li>
                ))}
                {warnings.length > 12 && <li>…and {warnings.length - 12} more</li>}
              </ul>
            </Alert>
          ) : (
            <Alert tone="good" title="No warnings">Every LP has sufficient unfunded commitment; allocations sum exactly to the total.</Alert>
          )}
          <DataTable
            rows={allocs}
            rowKey={(a) => a.investor_id}
            maxHeight={300}
            initialSort={{ key: "amount", dir: "desc" }}
            columns={[
              { key: "investor_name", label: "Investor", render: (a) => <span className="font-medium">{a.investor_name ?? "GP commitment"}</span> },
              { key: "basis_amount", label: humanize(ops.allocation_bases[form.allocation_basis] ?? "basis"), align: "right", render: (a) => money(a.basis_amount, fund?.fund_currency) },
              { key: "share_of_total", label: "Share", align: "right", render: (a) => pct(a.share_of_total, 2) },
              { key: "amount", label: "Amount", align: "right", render: (a) => <span className="font-medium">{moneyFull(a.amount, fund?.fund_currency)}</span> },
              { key: "unfunded_after", label: "Unfunded after", align: "right", render: (a) => <span className={(a.unfunded_after ?? 0) < 0 ? "text-bad-fg" : ""}>{money(a.unfunded_after, fund?.fund_currency)}</span> },
            ]}
          />
        </div>
      )}
    </Dialog>
  );
}

/* ============================================================================ batch drawer */
function BatchDrawer({ id, canApprove, onClose }: { id: string; canApprove: boolean; onClose: () => void }) {
  const q = useApi<{ batch: Batch; allocations: Allocation[]; acknowledgements: { investor_id: string; title: string; amount: number; acknowledged_by: string | null; acknowledged_at: string | null }[] }>(`/api/gp/ops/batches/${id}`, { refetchInterval: 15_000 });
  const [err, setErr] = useState<string | null>(null);
  const act = useBatchAction(() => setErr(null));
  const run = (action: "approve" | "publish" | "cancel") => {
    setErr(null);
    act.mutate({ id, action }, { onError: (e) => setErr(errorMessage(e)) });
  };
  const b = q.data?.batch;
  const acks = q.data?.acknowledgements ?? [];
  const acked = acks.filter((a) => a.acknowledged_at).length;
  return (
    <Drawer
      open
      onClose={onClose}
      width={680}
      title={b ? `${humanize(b.notice_type)} · ${b.fund_name}` : "Notice batch"}
      sub={b ? `${moneyFull(b.total_amount, b.currency)} · due ${date(b.due_date)} · batch ${b.batch_id}` : undefined}
      footer={
        b && (
          <div className="flex flex-wrap items-center gap-2">
            {(b.status === "DRAFT" || b.status === "APPROVED") && (
              <Button variant="ghost" icon={XCircle} onClick={() => run("cancel")} loading={act.isPending && act.variables?.action === "cancel"}>
                Cancel batch
              </Button>
            )}
            <span className="ml-auto" />
            {!canApprove && b.status !== "PUBLISHED" && <span className="inline-flex items-center gap-1 text-[12px] text-fg-3"><Lock className="size-3.5" /> Your role cannot approve or publish</span>}
            {b.status === "DRAFT" && (
              <Button variant="primary" icon={ShieldCheck} onClick={() => run("approve")} loading={act.isPending && act.variables?.action === "approve"} data-testid="approve-batch">
                Approve (four-eyes)
              </Button>
            )}
            {b.status === "APPROVED" && (
              <Button variant="primary" icon={Send} onClick={() => run("publish")} loading={act.isPending && act.variables?.action === "publish"} data-testid="publish-batch">
                Publish to LPs
              </Button>
            )}
          </div>
        )
      }
    >
      {!b ? (
        <Skeleton className="h-64" />
      ) : (
        <div className="space-y-5" data-testid="batch-drawer" data-status={b.status}>
          <Card className="shadow-none">
            <Stepper b={b} acked={acked} total={acks.length || undefined} />
          </Card>
          {err && (
            <div data-testid="workflow-error">
              <Alert tone="bad" title="Blocked by a workflow control">
                {err}
              </Alert>
            </div>
          )}
          <KeyValue
            cols={3}
            items={[
              { k: "Status", v: <StatusChip status={b.status} /> },
              { k: "Allocation basis", v: humanize(b.allocation_basis) },
              { k: "Effective", v: date(b.effective_date) },
              { k: "Prepared by", v: personName(b.created_by) },
              { k: "Purpose", v: b.purpose ?? "—" },
              { k: "LPs", v: String(q.data!.allocations.length) },
            ]}
          />
          {b.status === "PUBLISHED" ? (
            <div data-testid="ack-tracking">
              <div className="mb-2 flex items-center justify-between">
                <span className="text-[13px] font-semibold">Acknowledgement tracking</span>
                <span className="text-[12px] text-fg-3 tnum" data-testid="ack-count">
                  {acked} of {acks.length} acknowledged
                </span>
              </div>
              <div className="mb-3 h-2 overflow-hidden rounded-full bg-subtle">
                <div className="h-full rounded-full bg-[var(--s1)] transition-[width]" style={{ width: `${(acked / (acks.length || 1)) * 100}%` }} />
              </div>
              <DataTable
                rows={acks}
                rowKey={(a) => a.investor_id}
                maxHeight={320}
                initialSort={{ key: "acknowledged_at", dir: "desc" }}
                columns={[
                  { key: "investor_id", label: "Investor", render: (a) => <span className="font-medium">{q.data!.allocations.find((x) => x.investor_id === a.investor_id)?.investor_name ?? a.investor_id}</span> },
                  { key: "amount", label: "Amount", align: "right", render: (a) => money(a.amount, b.currency) },
                  { key: "acknowledged_at", label: "Acknowledged", render: (a) => (a.acknowledged_at ? <span className="inline-flex items-center gap-1 text-good-fg" data-testid={`ack-${a.investor_id}`}><CheckCircle2 className="size-3.5" /> {dateTime(a.acknowledged_at)}</span> : <Chip tone="warn">Pending</Chip>) },
                ]}
              />
            </div>
          ) : (
            <div>
              <div className="mb-2 text-[13px] font-semibold">Allocations</div>
              <DataTable
                rows={q.data!.allocations}
                rowKey={(a) => a.investor_id}
                maxHeight={320}
                initialSort={{ key: "amount", dir: "desc" }}
                columns={[
                  { key: "investor_name", label: "Investor", render: (a) => a.investor_name ?? "GP commitment" },
                  { key: "basis_amount", label: "Basis", align: "right", render: (a) => money(a.basis_amount, b.currency) },
                  { key: "unfunded_before", label: "Unfunded before", align: "right", render: (a) => money(a.unfunded_before, b.currency) },
                  { key: "amount", label: "Amount", align: "right", render: (a) => moneyFull(a.amount, b.currency) },
                ]}
              />
            </div>
          )}
        </div>
      )}
    </Drawer>
  );
}

function NoticesTab({ ops }: { ops: GpOps }) {
  const [sp, setSp] = useSearchParams();
  const newType = sp.get("new");
  const fundParam = sp.get("fund");
  const batchId = sp.get("batch");
  const [filter, setFilter] = useUrlState<"open" | "all">("show", "all");
  const act = useBatchAction();
  const set = (k: string, v: string | null, extraDelete: string[] = []) =>
    setSp((p) => {
      const n = new URLSearchParams(p);
      if (v) n.set(k, v);
      else n.delete(k);
      extraDelete.forEach((x) => n.delete(x));
      return n;
    });
  const batches = [...ops.batches].sort((a, b) => b.created_at.localeCompare(a.created_at)).filter((b) => filter === "all" || b.status === "DRAFT" || b.status === "APPROVED");
  const pending = ops.batches.filter((b) => b.status === "DRAFT" || b.status === "APPROVED").length;

  return (
    <>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Segmented
          value={filter}
          onChange={setFilter}
          options={[
            { id: "all", label: `All batches (${ops.batches.length})` },
            { id: "open", label: `Awaiting approval / publish (${pending})` },
          ]}
        />
        <span className="ml-auto" />
        <Button icon={HandCoins} onClick={() => set("new", "DISTRIBUTION")}>
          New distribution
        </Button>
        <Button variant="primary" icon={HandCoins} onClick={() => set("new", "CAPITAL_CALL")} data-testid="new-capital-call">
          New capital call
        </Button>
      </div>
      <Card pad={false} className="overflow-hidden" data-testid="batches">
        {batches.length ? (
          <div className="divide-y divide-line">
            {batches.map((b) => (
              <div key={b.batch_id} className="flex flex-wrap items-center gap-3 px-4 py-3 hover:bg-hover/60" data-testid="batch-row" data-batch={b.batch_id}>
                <span className={cx("flex size-8 items-center justify-center rounded-lg", b.notice_type === "DISTRIBUTION" ? "bg-good-soft text-good-fg" : "bg-accent-soft text-accent")}>
                  <FileSignature className="size-4" />
                </span>
                <button className="min-w-0 flex-1 text-left" onClick={() => set("batch", b.batch_id)}>
                  <div className="flex items-center gap-2">
                    <span className="truncate text-[13px] font-medium">
                      {humanize(b.notice_type)} · {b.fund_name}
                    </span>
                    <StatusChip status={b.status} />
                  </div>
                  <div className="text-[12px] text-fg-3">
                    Prepared by {personName(b.created_by)} {relDays(b.created_at)} · due {date(b.due_date)}
                    {b.approved_by && <> · approved by {personName(b.approved_by)}</>}
                  </div>
                </button>
                <span className="w-28 text-right text-[14px] font-semibold tnum">{money(b.total_amount, b.currency)}</span>
                <div className="flex w-[120px] justify-end">
                  {ops.can_approve && b.status === "DRAFT" && (
                    <Button size="sm" variant="primary" loading={act.isPending && act.variables?.id === b.batch_id} onClick={() => act.mutate({ id: b.batch_id, action: "approve" })}>
                      Approve
                    </Button>
                  )}
                  {ops.can_approve && b.status === "APPROVED" && (
                    <Button size="sm" variant="primary" loading={act.isPending && act.variables?.id === b.batch_id} onClick={() => act.mutate({ id: b.batch_id, action: "publish" })}>
                      Publish
                    </Button>
                  )}
                  {b.status === "PUBLISHED" && (
                    <Button size="sm" variant="ghost" onClick={() => set("batch", b.batch_id)}>
                      Track acks
                    </Button>
                  )}
                </div>
              </div>
            ))}
          </div>
        ) : (
          <EmptyState icon={HandCoins} title={filter === "open" ? "Nothing awaiting approval" : "No notice batches yet"} body="Issue a capital call or distribution: preview the pro-rata allocation, submit, and a second person approves before LPs see it." action={<Button variant="primary" onClick={() => set("new", "CAPITAL_CALL")}>New capital call</Button>} />
        )}
      </Card>
      {newType && (
        <Wizard
          type={newType}
          fundId={fundParam}
          ops={ops}
          onClose={() => set("new", null, ["fund"])}
          onCreated={(id) =>
            setSp((p) => {
              const n = new URLSearchParams(p);
              n.delete("new");
              n.delete("fund");
              n.set("batch", id);
              return n;
            })
          }
        />
      )}
      {batchId && <BatchDrawer id={batchId} canApprove={ops.can_approve} onClose={() => set("batch", null)} />}
    </>
  );
}

/* ============================================================================ requests */
function RequestsTab({ ops }: { ops: GpOps }) {
  const [sel, setSel] = useUrlState<string>("req", "");
  const [status, setStatusFilter] = useUrlState<string>("status", "open");
  const { session, persona } = useSession();
  const thread = useApi<{ messages: Message[] }>(sel ? `/api/gp/ops/requests/${sel}` : null);
  const reqs = [...ops.requests].sort((a, b) => b.updated_at.localeCompare(a.updated_at)).filter((r) => (status === "open" ? r.status !== "RESOLVED" : true));
  const cur = ops.requests.find((r) => r.request_id === sel);
  const lp360 = useApi<Investor360>(cur && ops.can_approve ? `/api/gp/investors/${cur.investor_id}` : null);
  const [reply, setReply] = useState("");
  const [newStatus, setNewStatus] = useState("IN_PROGRESS");
  const toast = useToast();
  const qc = useQueryClient();
  useEffect(() => {
    setReply("");
    setNewStatus(cur?.status === "OPEN" ? "IN_PROGRESS" : cur?.status ?? "IN_PROGRESS");
  }, [sel, cur?.status]);
  const send = useMutation({
    mutationFn: () => apiPost(`/api/gp/ops/requests/${sel}/reply`, { body: reply, status: newStatus }),
    onSuccess: () => {
      toast({ tone: "success", title: "Reply sent", body: `Status: ${humanize(newStatus)}. The LP sees it in their portal.` });
      setReply("");
      qc.invalidateQueries({ queryKey: ["api", persona] });
    },
    onError: (e) => toast({ tone: "error", title: "Reply failed", body: errorMessage(e) }),
  });

  const draft = () => {
    const p = lp360.data?.programme.filter((x) => x.portfolio_scope === "ALL").at(-1);
    const name = p?.investor_name ?? cur?.investor_id;
    const lines = [
      `Dear ${name} team,`,
      "",
      `Thank you for your question regarding "${cur?.subject}".`,
      p ? `For reference, as of ${date(p.as_of_date)} your commitments to Halcyon Crest funds total ${money(p.commitment)}, with NAV of ${money(p.nav)}, ${money(p.unfunded)} unfunded, TVPI ${p.tvpi?.toFixed(2)}x and net IRR ${pct(p.irr)}.` : "",
      "",
      "[Answer]",
      "",
      `Kind regards,`,
      session?.user.name.replace(/\s*-.*$/, "") ?? "Investor Relations",
    ];
    setReply(lines.filter((l, i) => l !== "" || lines[i - 1] !== "").join("\n"));
  };

  return (
    <div className="grid min-h-[520px] gap-4 xl:grid-cols-[320px_minmax(0,1fr)_340px] lg:grid-cols-[300px_minmax(0,1fr)]">
      <Card pad={false} className="overflow-hidden">
        <div className="border-b border-line p-2">
          <Segmented size="sm" value={status} onChange={setStatusFilter} options={[{ id: "open", label: "Open" }, { id: "all", label: "All" }]} />
        </div>
        {reqs.length ? (
          <ul className="divide-y divide-line" data-testid="gp-request-list">
            {reqs.map((r) => (
              <li key={r.request_id}>
                <button onClick={() => setSel(r.request_id)} className={cx("w-full px-3.5 py-3 text-left hover:bg-hover", sel === r.request_id && "bg-accent-soft/60")}>
                  <div className="flex items-center gap-2">
                    <span className="flex-1 truncate text-[13px] font-medium">{r.subject}</span>
                    <StatusChip status={r.status} />
                  </div>
                  <div className="mt-0.5 text-[12px] text-fg-3">
                    {r.investor_id} · {r.category} · {relDays(r.created_at)}
                  </div>
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <EmptyState icon={MessagesSquare} title="Inbox zero" body="No open LP requests." />
        )}
      </Card>
      <Card className="flex flex-col">
        {cur ? (
          <>
            <div className="mb-3 border-b border-line pb-3">
              <div className="flex items-center gap-2">
                <h3 className="flex-1 text-[15px] font-semibold">{cur.subject}</h3>
                <StatusChip status={cur.status} />
              </div>
              <div className="text-[12px] text-fg-3">
                {cur.investor_id} · {cur.category} · {cur.priority === "HIGH" ? "high priority · " : ""}opened {dateTime(cur.created_at)}
              </div>
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto">
              <Thread messages={thread.data?.messages ?? []} loading={thread.isLoading} mySide="GP" />
            </div>
            <div className="mt-3 space-y-2 border-t border-line pt-3">
              <Textarea value={reply} onChange={(e) => setReply(e.target.value)} placeholder="Write a reply…" data-testid="gp-reply" />
              <div className="flex flex-wrap items-center gap-2">
                <Button icon={Wand2} onClick={draft} disabled={!lp360.data}>
                  Draft from LP data
                </Button>
                <span className="ml-auto text-[12px] text-fg-3">Set status</span>
                <Select value={newStatus} onChange={(e) => setNewStatus(e.target.value)} className="w-40" aria-label="Status">
                  {ops.request_statuses.map((s) => (
                    <option key={s} value={s}>
                      {humanize(s)}
                    </option>
                  ))}
                </Select>
                <Button variant="primary" icon={Send} onClick={() => send.mutate()} loading={send.isPending} disabled={!reply.trim()} data-testid="gp-send">
                  Send
                </Button>
              </div>
            </div>
          </>
        ) : (
          <EmptyState icon={MessagesSquare} title="Select a request" body="Requests from LPs arrive here with the LP's context alongside." />
        )}
      </Card>
      <Card className="max-xl:hidden">
        <CardTitle title="LP 360" sub={cur ? cur.investor_id : "Select a request"} />
        {cur ? ops.can_approve ? <InvestorSummary investorId={cur.investor_id} compact /> : <Alert tone="info">Investor data is restricted to investor relations and administrators.</Alert> : null}
      </Card>
    </div>
  );
}

/* ============================================================================ quarter close */
function quarterEnds(asOf: string | null | undefined): string[] {
  const out: string[] = [];
  const d = asOf ? new Date(asOf + "T00:00:00") : new Date();
  let y = d.getFullYear();
  let q = Math.floor(d.getMonth() / 3);
  for (let i = 0; i < 6; i++) {
    const m = q * 3 + 3;
    const last = new Date(y, m, 0).getDate();
    out.push(`${y}-${String(m).padStart(2, "0")}-${last}`);
    q -= 1;
    if (q < 0) {
      q = 3;
      y -= 1;
    }
  }
  return out;
}

function CloseTab({ ops }: { ops: GpOps }) {
  const { session, persona } = useSession();
  const funds = useApi<{ funds: FundLatest[] }>("/api/gp/funds");
  const dq = useApi<{ scorecard: { control: string; status: string; detail: string; metric: number; threshold: number }[] }>("/api/gp/data-quality");
  const quarters = quarterEnds(session?.data_as_of);
  const [fundParam, setFund] = useUrlState<string>("fund", "");
  // default: the largest live fund by NAV (a fund that actually has a close to run)
  const fundId = fundParam || ([...(funds.data?.funds ?? [])].filter((f) => f.fund_status !== "LIQUIDATED").sort((a, b) => (b.nav_usd ?? 0) - (a.nav_usd ?? 0))[0]?.fund_id ?? "");
  const [asOf, setAsOf] = useUrlState<string>("asof", quarters[0]);
  const path = fundId ? `/api/gp/ops/close/${fundId}/${asOf}` : null;
  const q = useApi<{ signoffs: { step: string; signed_by: string; signed_at: string; note: string }[]; commentary: { commentary_id: string; version: number; text: string; source: string; status: string; edited_by: string; edited_at: string; approved_by: string | null; approved_at: string | null }[]; steps: Record<string, string>; restatements: Restatement[] }>(path);
  const toast = useToast();
  const qc = useQueryClient();
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [text, setText] = useState("");
  const [source, setSource] = useState("MANUAL");
  const [err, setErr] = useState<string | null>(null);
  const inv = () => qc.invalidateQueries({ queryKey: ["api", persona] });

  const sign = useMutation({
    mutationFn: (step: string) => apiPost(`/api/gp/ops/close/${fundId}/${asOf}/sign`, { step, note: notes[step] ?? "" }),
    onSuccess: (_r, step) => {
      toast({ tone: "success", title: "Signed off", body: ops.close_steps[step] });
      setErr(null);
      inv();
    },
    onError: (e) => {
      setErr(errorMessage(e));
      toast({ tone: "error", title: "Sign-off blocked", body: errorMessage(e) });
    },
  });
  const draft = useMutation({
    mutationFn: () => apiPost<{ text: string; source: string }>(`/api/gp/ops/commentary/${fundId}/${asOf}/draft`),
    onSuccess: (r) => {
      setText(r.text);
      setSource(r.source);
      toast({ tone: "info", title: "Draft ready", body: r.source === "TEMPLATE" ? "Generated from the fund's metrics (template). Edit before saving." : "Drafted by AI functions from governed metrics. Edit before saving." });
    },
    onError: (e) => toast({ tone: "error", title: "Draft failed", body: errorMessage(e) }),
  });
  const save = useMutation({
    mutationFn: () => apiPost<{ commentary_id: string }>(`/api/gp/ops/commentary/${fundId}/${asOf}`, { text, source }),
    onSuccess: () => {
      toast({ tone: "success", title: "Commentary saved", body: "New version awaiting approval by a second person." });
      inv();
    },
    onError: (e) => toast({ tone: "error", title: "Save failed", body: errorMessage(e) }),
  });
  const approve = useMutation({
    mutationFn: (id: string) => apiPost(`/api/gp/ops/commentary/${id}/approve`),
    onSuccess: () => {
      toast({ tone: "success", title: "Commentary approved" });
      setErr(null);
      inv();
    },
    onError: (e) => {
      setErr(errorMessage(e));
      toast({ tone: "error", title: "Approval blocked", body: errorMessage(e) });
    },
  });

  const liveFunds = (funds.data?.funds ?? []).filter((f) => f.fund_status !== "LIQUIDATED");
  const d = q.data;
  const signed = new Map((d?.signoffs ?? []).map((s) => [s.step, s]));
  const steps = Object.entries(d?.steps ?? ops.close_steps);
  const done = steps.filter(([k]) => signed.has(k)).length;
  const blocking = (dq.data?.scorecard ?? []).filter((s) => s.status === "FAIL");
  const rs = (d?.restatements ?? []).find((r) => r.period_end_date.slice(0, 10) === asOf);
  const versions = [...(d?.commentary ?? [])].sort((a, b) => b.version - a.version);

  return (
    <div data-testid="close-cockpit">
      <div className="mb-4 flex flex-wrap items-center gap-2 text-[12.5px] text-fg-3">
        <span>Closing</span>
        <Select value={fundId} onChange={(e) => setFund(e.target.value)} className="w-auto max-w-[20rem] font-medium" aria-label="Fund">
          {liveFunds.map((f) => (
            <option key={f.fund_id} value={f.fund_id}>
              {f.fund_name}
            </option>
          ))}
        </Select>
        <span>for</span>
        <Select value={asOf} onChange={(e) => setAsOf(e.target.value)} className="w-auto font-medium" aria-label="Quarter">
          {quarters.map((x) => (
            <option key={x} value={x}>
              {quarter(x)}
            </option>
          ))}
        </Select>
        <span className="ml-auto inline-flex items-center gap-2 text-[13px]">
          <span className="relative size-8">
            <svg viewBox="0 0 36 36" className="size-8 -rotate-90">
              <circle cx="18" cy="18" r="15" fill="none" stroke="var(--line)" strokeWidth="4" />
              <circle cx="18" cy="18" r="15" fill="none" stroke="var(--s1)" strokeWidth="4" strokeDasharray={`${(done / (steps.length || 1)) * 94.2} 94.2`} strokeLinecap="round" />
            </svg>
          </span>
          <span>
            <strong className="tnum">
              {done}/{steps.length}
            </strong>{" "}
            sign-offs · {done === steps.length ? <span className="text-good-fg">ready to close</span> : "in progress"}
          </span>
        </span>
      </div>
      {err && (
        <div className="mb-3">
          <Alert tone="bad" title="Blocked by a four-eyes control">
            {err}
          </Alert>
        </div>
      )}
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <Card>
          <CardTitle title="Close checklist" sub="Each step is signed by a named person and audited" />
          {q.isLoading ? (
            <Skeleton className="h-48" />
          ) : (
            <ol className="space-y-2">
              {steps.map(([k, label], i) => {
                const s = signed.get(k);
                return (
                  <li key={k} className={cx("rounded-lg border p-3", s ? "border-good/30 bg-good-soft/50" : "border-line")} data-testid={`close-step-${k}`}>
                    <div className="flex items-center gap-2.5">
                      <span className={cx("flex size-6 items-center justify-center rounded-full text-[11px] font-semibold", s ? "bg-good text-white" : "bg-subtle text-fg-3")}>{s ? <Check className="size-3.5" strokeWidth={3} /> : i + 1}</span>
                      <span className="flex-1 text-[13px] font-medium">{label}</span>
                      {s ? (
                        <span className="text-[12px] text-fg-2">
                          {personName(s.signed_by)} · {dateTime(s.signed_at)}
                        </span>
                      ) : (
                        <Button size="sm" variant="primary" onClick={() => sign.mutate(k)} loading={sign.isPending && sign.variables === k}>
                          Sign off
                        </Button>
                      )}
                    </div>
                    {s?.note ? (
                      <p className="mt-1.5 pl-8 text-[12.5px] text-fg-2">“{s.note}”</p>
                    ) : !s ? (
                      <div className="mt-2 pl-8">
                        <Input placeholder="Note (optional)" aria-label={`Note for ${label}`} value={notes[k] ?? ""} onChange={(e) => setNotes({ ...notes, [k]: e.target.value })} />
                      </div>
                    ) : null}
                  </li>
                );
              })}
            </ol>
          )}
        </Card>
        <div className="space-y-4">
          <Card>
            <CardTitle title="Blocking data-quality issues" sub="Controls failing in the latest pipeline run" />
            {blocking.length ? (
              <ul className="space-y-1.5">
                {blocking.map((b) => (
                  <li key={b.control} className="flex items-start gap-2 text-[12.5px]">
                    <AlertTriangle className="mt-0.5 size-3.5 shrink-0 text-bad-fg" />
                    <span>
                      <span className="font-medium">{controlLabel(b.control)}</span> — {b.detail} <span className="text-fg-3 tnum">({Number(b.metric).toFixed(2)} vs {b.threshold})</span>
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <Alert tone="good">No failing controls.</Alert>
            )}
          </Card>
          <Card>
            <CardTitle title="NAV status" sub={`${quarter(asOf)} estimate → final → restated`} />
            {rs ? (
              <KeyValue
                cols={3}
                items={[
                  { k: "Status", v: rs.was_restated ? <Chip tone="warn">Restated</Chip> : rs.final_nav !== null ? <Chip tone="good">Final</Chip> : <Chip tone="info">Estimate</Chip> },
                  { k: "Final NAV", v: money(rs.final_nav) },
                  { k: "Estimate vs final", v: pct(rs.estimate_vs_final_pct, 2) },
                  { k: "Report versions", v: String(rs.report_versions) },
                  { k: "Final reported", v: date(rs.final_reported_at) },
                  { k: "Days to final", v: String(rs.days_to_final ?? "—") },
                ]}
              />
            ) : (
              <p className="text-[12.5px] text-fg-3">No NAV reported for this quarter yet.</p>
            )}
          </Card>
        </div>
      </div>
      <SectionTitle>Quarterly commentary</SectionTitle>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
        <Card>
          <Textarea value={text} onChange={(e) => { setText(e.target.value); setSource("MANUAL"); }} placeholder="Draft the LP commentary for this quarter, or let AI draft it from governed metrics…" className="min-h-40" data-testid="commentary-text" />
          <div className="mt-2 flex items-center gap-2">
            <Button icon={Sparkles} onClick={() => draft.mutate()} loading={draft.isPending} data-testid="commentary-draft">
              Draft with AI
            </Button>
            {source !== "MANUAL" && <Chip tone="accent">source: {source.toLowerCase()}</Chip>}
            <span className="ml-auto" />
            <Button variant="primary" onClick={() => save.mutate()} loading={save.isPending} disabled={!text.trim()} data-testid="commentary-save">
              Save new version
            </Button>
          </div>
        </Card>
        <Card>
          <CardTitle title="Versions" sub="Approval needs someone other than the last editor" />
          {versions.length ? (
            <ul className="space-y-2" data-testid="commentary-versions">
              {versions.map((v) => (
                <li key={v.commentary_id} className="rounded-lg border border-line p-2.5">
                  <div className="flex items-center gap-2 text-[12px]">
                    <span className="font-semibold">v{v.version}</span>
                    <StatusChip status={v.status === "APPROVED" ? "PUBLISHED" : "DRAFT"} label={humanize(v.status)} />
                    <span className="text-fg-3">
                      {personName(v.edited_by)} · {relDays(v.edited_at)} · {v.source.toLowerCase()}
                    </span>
                    {v.status !== "APPROVED" && ops.can_approve && (
                      <Button size="sm" className="ml-auto" onClick={() => approve.mutate(v.commentary_id)} loading={approve.isPending && approve.variables === v.commentary_id}>
                        Approve
                      </Button>
                    )}
                  </div>
                  <p className="mt-1 line-clamp-3 text-[12.5px] text-fg-2">{v.text}</p>
                  <button className="mt-1 text-[11.5px] text-accent hover:underline" onClick={() => setText(v.text)}>
                    Edit from this version
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState title="No commentary yet" body="Draft, save, then a second person approves." />
          )}
        </Card>
      </div>
    </div>
  );
}

/* ============================================================================ audit */
function AuditTab({ ops }: { ops: GpOps }) {
  return (
    <DataTable
      testId="audit"
      rows={ops.audit}
      rowKey={(a) => a.event_id}
      filterable
      urlKey="audit"
      exportName="audit-log"
      initialSort={{ key: "created_at", dir: "desc" }}
      empty={<EmptyState icon={ClipboardCheck} title="No audit events yet" body="Every create, approve, publish, sign-off and acknowledgement is recorded here." />}
      columns={[
        { key: "created_at", label: "When", render: (a) => dateTime(a.created_at) },
        { key: "actor", label: "Who", render: (a) => <span className="inline-flex items-center gap-1.5"><Avatar name={personName(a.actor)} className="size-5 text-[9px]" />{personName(a.actor)}</span> },
        { key: "action", label: "Action", render: (a) => <Chip tone={a.action === "APPROVE" || a.action === "PUBLISH" ? "good" : a.action === "CANCEL" ? "bad" : "neutral"}>{a.action}</Chip> },
        { key: "entity", label: "Entity", render: (a) => humanize(a.entity) },
        { key: "entity_id", label: "Id", render: (a) => <code className="text-[11.5px] text-fg-2">{a.entity_id}</code>, hideBelow: "lg" },
        { key: "detail", label: "Detail", render: (a) => <span className="block max-w-[380px] truncate text-fg-2" title={a.detail}>{a.detail}</span> },
      ]}
    />
  );
}

export default function Operations() {
  const q = useApi<GpOps>("/api/gp/ops");
  const [tab, setTab] = useUrlState<Tab>("tab", "notices");
  const ops = q.data;
  const counts = useMemo(
    () => ({
      notices: ops?.batches.filter((b) => b.status === "DRAFT" || b.status === "APPROVED").length ?? 0,
      requests: ops?.requests.filter((r) => r.status !== "RESOLVED").length ?? 0,
    }),
    [ops],
  );
  if (q.isLoading) return <PageSkeleton />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  return (
    <div className="anim-fade">
      <PageHeader
        title="Operations"
        sub="Capital calls and distributions with four-eyes approval, LP requests, quarter close and the audit trail — stored in Lakebase."
        chips={!ops!.can_approve ? <Chip tone="warn" icon={Lock}>Read-only for approvals: your role cannot approve or publish</Chip> : <Chip tone="good" icon={ShieldCheck}>You can approve work prepared by others</Chip>}
      />
      <Tabs<Tab>
        className="mb-4"
        value={tab}
        onChange={setTab}
        tabs={[
          { id: "notices", label: "Capital calls & distributions", count: counts.notices || undefined },
          { id: "requests", label: "LP requests", count: counts.requests || undefined },
          { id: "close", label: "Quarter close" },
          { id: "audit", label: "Audit log" },
        ]}
      />
      {tab === "notices" && <NoticesTab ops={ops!} />}
      {tab === "requests" && <RequestsTab ops={ops!} />}
      {tab === "close" && <CloseTab ops={ops!} />}
      {tab === "audit" && <AuditTab ops={ops!} />}
    </div>
  );
}

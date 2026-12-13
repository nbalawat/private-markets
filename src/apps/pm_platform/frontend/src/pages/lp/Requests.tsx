import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { MessageSquarePlus, MessagesSquare, Send } from "lucide-react";
import { useApi, useSession } from "@/app/session";
import { Dialog } from "@/components/overlay";
import { useToast } from "@/components/toast";
import { Avatar, Button, Card, cx, EmptyState, ErrorState, Field, Input, PageHeader, PageSkeleton, Select, Spinner, StatusChip, Textarea, useUrlState } from "@/components/ui";
import { apiPost, errorMessage } from "@/lib/api";
import { dateTime, personName, relDays } from "@/lib/format";
import type { FundLatest, LpRequest, Message } from "@/lib/types";

export function Thread({ messages, loading, mySide }: { messages: Message[]; loading?: boolean; mySide: "LP" | "GP" }) {
  if (loading)
    return (
      <div className="flex items-center gap-2 p-4 text-fg-3">
        <Spinner /> Loading conversation…
      </div>
    );
  return (
    <div className="space-y-3" data-testid="thread">
      {messages.map((m) => {
        const mine = m.author_side === mySide;
        return (
          <div key={m.message_id} className={cx("flex gap-2.5", mine && "flex-row-reverse")}>
            <Avatar name={personName(m.author)} />
            <div className={cx("max-w-[80%] rounded-xl px-3 py-2", mine ? "rounded-tr-sm bg-accent-soft" : "rounded-tl-sm bg-subtle")}>
              <div className="mb-0.5 text-[11.5px] text-fg-3">
                {personName(m.author)} · {m.author_side === "GP" ? "Investor relations" : "LP"} · {dateTime(m.created_at)}
              </div>
              <div className="text-[13px] whitespace-pre-wrap text-fg">{m.body}</div>
            </div>
          </div>
        );
      })}
    </div>
  );
}

function NewRequest({ open, onClose, categories, funds, onCreated }: { open: boolean; onClose: () => void; categories: string[]; funds: FundLatest[]; onCreated: (id: string) => void }) {
  const [form, setForm] = useState({ category: categories[0] ?? "Other", fund_id: "", priority: "NORMAL", subject: "", body: "" });
  const toast = useToast();
  const qc = useQueryClient();
  const { persona } = useSession();
  const m = useMutation({
    mutationFn: () => apiPost<{ request_id: string }>("/api/lp/requests", { ...form, fund_id: form.fund_id || null }),
    onSuccess: (r) => {
      toast({ tone: "success", title: "Request sent", body: "Investor relations has been notified. Typical response: 1 business day." });
      qc.invalidateQueries({ queryKey: ["api", persona] });
      setForm((f) => ({ ...f, subject: "", body: "" }));
      onCreated(r.request_id);
    },
    onError: (e) => toast({ tone: "error", title: "Could not send request", body: errorMessage(e) }),
  });
  const valid = form.subject.trim().length > 2 && form.body.trim().length > 2;
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="New request to investor relations"
      sub="Goes straight to the GP's IR inbox with your entitlements attached."
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" icon={Send} disabled={!valid} loading={m.isPending} onClick={() => m.mutate()} data-testid="submit-request">
            Send request
          </Button>
        </>
      }
    >
      <div className="grid grid-cols-2 gap-3">
        <Field label="Category">
          <Select value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })}>
            {categories.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </Select>
        </Field>
        <Field label="Fund (optional)">
          <Select value={form.fund_id} onChange={(e) => setForm({ ...form, fund_id: e.target.value })}>
            <option value="">All / not fund-specific</option>
            {funds.map((f) => (
              <option key={f.fund_id} value={f.fund_id}>
                {f.fund_name}
              </option>
            ))}
          </Select>
        </Field>
        <div className="col-span-2">
          <Field label="Subject">
            <Input value={form.subject} onChange={(e) => setForm({ ...form, subject: e.target.value })} placeholder="e.g. Timing of 2026 K-1s" autoFocus data-testid="request-subject" />
          </Field>
        </div>
        <div className="col-span-2">
          <Field label="Message">
            <Textarea value={form.body} onChange={(e) => setForm({ ...form, body: e.target.value })} placeholder="What do you need?" data-testid="request-body" />
          </Field>
        </div>
        <Field label="Priority">
          <Select value={form.priority} onChange={(e) => setForm({ ...form, priority: e.target.value })}>
            <option value="NORMAL">Normal</option>
            <option value="HIGH">High</option>
          </Select>
        </Field>
      </div>
    </Dialog>
  );
}

export default function Requests() {
  const q = useApi<{ requests: LpRequest[]; categories: string[] }>("/api/lp/requests");
  const funds = useApi<{ funds: FundLatest[] }>("/api/lp/portfolio");
  const [sel, setSel] = useUrlState<string>("id", "");
  const [isNew, setNew] = useUrlState<string>("new", "");
  const thread = useApi<{ messages: Message[] }>(sel ? `/api/lp/requests/${sel}` : null);
  const [reply, setReply] = useState("");
  const toast = useToast();
  const qc = useQueryClient();
  const { persona } = useSession();
  const send = useMutation({
    mutationFn: () => apiPost(`/api/lp/requests/${sel}/reply`, { body: reply }),
    onSuccess: () => {
      setReply("");
      qc.invalidateQueries({ queryKey: ["api", persona] });
    },
    onError: (e) => toast({ tone: "error", title: "Reply not sent", body: errorMessage(e) }),
  });

  if (q.isLoading) return <PageSkeleton />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const reqs = [...q.data!.requests].sort((a, b) => b.updated_at.localeCompare(a.updated_at));
  const current = reqs.find((r) => r.request_id === sel);

  return (
    <div className="anim-fade">
      <PageHeader
        title="Requests"
        sub="Questions to investor relations, with a full audit trail."
        right={
          <Button variant="primary" icon={MessageSquarePlus} onClick={() => setNew("1")} data-testid="new-request">
            New request
          </Button>
        }
      />
      <div className="grid min-h-[480px] gap-4 lg:grid-cols-[360px_minmax(0,1fr)]">
        <Card pad={false} className="overflow-hidden">
          {reqs.length ? (
            <ul className="divide-y divide-line" data-testid="request-list">
              {reqs.map((r) => (
                <li key={r.request_id}>
                  <button onClick={() => setSel(r.request_id)} className={cx("w-full px-4 py-3 text-left hover:bg-hover", sel === r.request_id && "bg-accent-soft/60")}>
                    <div className="flex items-center gap-2">
                      <span className="flex-1 truncate text-[13px] font-medium">{r.subject}</span>
                      <StatusChip status={r.status} />
                    </div>
                    <div className="mt-0.5 text-[12px] text-fg-3">
                      {r.category} · updated {relDays(r.updated_at)}
                    </div>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState icon={MessagesSquare} title="No requests yet" body="Ask IR anything — reporting, tax documents, transfers." action={<Button icon={MessageSquarePlus} onClick={() => setNew("1")}>New request</Button>} />
          )}
        </Card>
        <Card className="flex flex-col">
          {current ? (
            <>
              <div className="mb-3 flex items-start justify-between gap-3 border-b border-line pb-3">
                <div>
                  <h3 className="text-[15px] font-semibold">{current.subject}</h3>
                  <div className="text-[12px] text-fg-3">
                    {current.category} · opened {dateTime(current.created_at)} by {personName(current.created_by)}
                  </div>
                </div>
                <StatusChip status={current.status} />
              </div>
              <div className="min-h-0 flex-1 overflow-y-auto">
                <Thread messages={thread.data?.messages ?? []} loading={thread.isLoading} mySide="LP" />
              </div>
              {current.status !== "RESOLVED" && (
                <form
                  className="mt-3 flex items-end gap-2 border-t border-line pt-3"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (reply.trim()) send.mutate();
                  }}
                >
                  <Textarea value={reply} onChange={(e) => setReply(e.target.value)} placeholder="Reply…" className="min-h-10" rows={2} />
                  <Button variant="primary" icon={Send} type="submit" loading={send.isPending} disabled={!reply.trim()}>
                    Send
                  </Button>
                </form>
              )}
            </>
          ) : (
            <EmptyState icon={MessagesSquare} title="Select a request" body="Pick a conversation on the left, or start a new one." />
          )}
        </Card>
      </div>
      <NewRequest
        open={!!isNew}
        onClose={() => setNew(null)}
        categories={q.data!.categories}
        funds={funds.data?.funds ?? []}
        onCreated={(id) => {
          setNew(null);
          setTimeout(() => setSel(id), 0);
        }}
      />
    </div>
  );
}

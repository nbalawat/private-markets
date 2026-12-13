import { useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Bell, CheckCheck, FileSignature, Inbox as InboxIcon, MessageSquare } from "lucide-react";
import { useApi, useSession } from "@/app/session";
import { Floating } from "@/components/overlay";
import { Button, Chip, cx, EmptyState, StatusChip } from "@/components/ui";
import { date, money, personName, relDays } from "@/lib/format";
import { useAckNotice, useBatchAction } from "@/lib/mutations";
import type { GpOps, Notice } from "@/lib/types";

/** Exceptions over reports: what needs action, each item with its primary action inline. */
export function InboxButton() {
  const { side } = useSession();
  const anchor = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const lp = useApi<Notice[]>(side === "lp" ? "/api/lp/notices" : null);
  const gp = useApi<GpOps>(side === "gp" ? "/api/gp/ops" : null);

  const lpItems = (lp.data ?? []).filter((n) => !n.acknowledged_at);
  const batches = (gp.data?.batches ?? []).filter((b) => b.status === "DRAFT" || b.status === "APPROVED");
  const reqs = (gp.data?.requests ?? []).filter((r) => r.status !== "RESOLVED");
  const count = side === "lp" ? lpItems.length : batches.length + reqs.length;

  return (
    <>
      <button
        ref={anchor}
        onClick={() => setOpen((o) => !o)}
        className={cx("relative inline-flex size-8 items-center justify-center rounded-lg text-fg-2 hover:bg-hover hover:text-fg", open && "bg-hover text-fg")}
        aria-label={`Inbox, ${count} item${count === 1 ? "" : "s"} need action`}
        data-testid="inbox-button"
      >
        <Bell className="size-4" strokeWidth={1.8} />
        {count > 0 && (
          <span data-testid="inbox-count" className="absolute -top-0.5 -right-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-bad px-1 text-[10px] font-semibold text-white tnum">
            {count > 99 ? "99+" : count}
          </span>
        )}
      </button>
      <Floating anchor={anchor} open={open} onClose={() => setOpen(false)} align="end" className="w-[400px] max-w-[calc(100vw-16px)]">
        <div className="flex items-center justify-between border-b border-line px-4 py-3">
          <div className="flex items-center gap-2 text-[13px] font-semibold">
            <InboxIcon className="size-4 text-fg-3" /> Inbox
          </div>
          <span className="text-[12px] text-fg-3">{count ? `${count} need${count === 1 ? "s" : ""} action` : "All clear"}</span>
        </div>
        <div className="max-h-[420px] overflow-y-auto p-1.5">
          {side === "lp" ? <LpInbox items={lpItems} close={() => setOpen(false)} /> : <GpInbox ops={gp.data} close={() => setOpen(false)} />}
        </div>
      </Floating>
    </>
  );
}

function LpInbox({ items, close }: { items: Notice[]; close: () => void }) {
  const ack = useAckNotice();
  if (!items.length) return <EmptyState icon={CheckCheck} title="You're all caught up" body="No notices are waiting for acknowledgement." />;
  return (
    <ul>
      {items.map((n) => (
        <li key={n.notice_id} className="flex items-start gap-3 rounded-lg px-2.5 py-2.5 hover:bg-hover">
          <FileSignature className="mt-0.5 size-4 shrink-0 text-fg-3" />
          <div className="min-w-0 flex-1">
            <div className="truncate text-[12.5px] font-medium text-fg">{n.fund_name}</div>
            <div className="text-[12px] text-fg-2">
              {n.notice_type === "CAPITAL_CALL" ? "Capital call" : n.notice_type === "DISTRIBUTION" ? "Distribution" : "Notice"} · <span className="tnum">{money(n.amount, n.currency)}</span>
              {n.due_date && <> · due {date(n.due_date)} ({relDays(n.due_date)})</>}
            </div>
          </div>
          <Button size="sm" variant="primary" onClick={() => ack.mutate(n)} loading={ack.isPending && ack.variables?.notice_id === n.notice_id}>
            Acknowledge
          </Button>
        </li>
      ))}
      <li className="px-2.5 pt-1.5 pb-1">
        <Link to="/lp/cash#notices" onClick={close} className="text-[12px] font-medium text-accent hover:underline">
          Open Cash & liquidity →
        </Link>
      </li>
    </ul>
  );
}

function GpInbox({ ops, close }: { ops?: GpOps; close: () => void }) {
  const nav = useNavigate();
  const act = useBatchAction();
  if (!ops) return null;
  const batches = ops.batches.filter((b) => b.status === "DRAFT" || b.status === "APPROVED");
  const reqs = ops.requests.filter((r) => r.status !== "RESOLVED");
  if (!batches.length && !reqs.length) return <EmptyState icon={CheckCheck} title="Nothing waiting on you" body="No notice batches pending approval and no open LP requests." />;
  return (
    <ul>
      {batches.map((b) => (
        <li key={b.batch_id} className="flex items-start gap-3 rounded-lg px-2.5 py-2.5 hover:bg-hover">
          <FileSignature className="mt-0.5 size-4 shrink-0 text-fg-3" />
          <button
            className="min-w-0 flex-1 text-left"
            onClick={() => {
              close();
              nav(`/gp/operations?tab=notices&batch=${b.batch_id}`);
            }}
          >
            <div className="truncate text-[12.5px] font-medium text-fg">
              {b.notice_type === "CAPITAL_CALL" ? "Capital call" : b.notice_type === "DISTRIBUTION" ? "Distribution" : "Notice"} · {b.fund_name}
            </div>
            <div className="flex items-center gap-1.5 text-[12px] text-fg-2">
              <StatusChip status={b.status} /> <span className="tnum">{money(b.total_amount, b.currency)}</span> · by {personName(b.created_by)}
            </div>
          </button>
          {ops.can_approve && (
            <Button size="sm" variant="primary" loading={act.isPending && act.variables?.id === b.batch_id} onClick={() => act.mutate({ id: b.batch_id, action: b.status === "DRAFT" ? "approve" : "publish" })}>
              {b.status === "DRAFT" ? "Approve" : "Publish"}
            </Button>
          )}
        </li>
      ))}
      {reqs.map((r) => (
        <li key={r.request_id}>
          <button
            className="flex w-full items-start gap-3 rounded-lg px-2.5 py-2.5 text-left hover:bg-hover"
            onClick={() => {
              close();
              nav(`/gp/operations?tab=requests&req=${r.request_id}`);
            }}
          >
            <MessageSquare className="mt-0.5 size-4 shrink-0 text-fg-3" />
            <div className="min-w-0 flex-1">
              <div className="truncate text-[12.5px] font-medium text-fg">{r.subject}</div>
              <div className="flex items-center gap-1.5 text-[12px] text-fg-2">
                <Chip>{r.investor_id}</Chip> {r.category} · {relDays(r.created_at)}
              </div>
            </div>
            <StatusChip status={r.status} />
          </button>
        </li>
      ))}
    </ul>
  );
}

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useSession } from "@/app/session";
import { useToast } from "@/components/toast";
import { apiPost, errorMessage } from "./api";
import type { LpCash, Notice } from "./types";

/** LP acknowledges a notice — optimistic: the row flips to acknowledged immediately, rolled back on error. */
export function useAckNotice() {
  const qc = useQueryClient();
  const toast = useToast();
  const { persona, session } = useSession();
  return useMutation({
    mutationFn: (n: Notice) => apiPost<{ ok: boolean }>(`/api/lp/notices/${n.notice_id}/ack`),
    onMutate: async (n) => {
      await qc.cancelQueries({ queryKey: ["api", persona] });
      const now = new Date().toISOString().slice(0, 19).replace("T", " ");
      const patch = (x: Notice) => (x.notice_id === n.notice_id ? { ...x, acknowledged_at: now, acknowledged_by: session?.user.email ?? persona } : x);
      const snapshot = qc.getQueriesData({ queryKey: ["api", persona] });
      qc.setQueriesData<unknown>({ queryKey: ["api", persona] }, (old: unknown) => {
        if (Array.isArray(old) && old.length && typeof old[0] === "object" && old[0] && "notice_id" in (old[0] as object)) return (old as Notice[]).map(patch);
        if (old && typeof old === "object" && "notices" in (old as object) && Array.isArray((old as LpCash).notices)) return { ...(old as LpCash), notices: (old as LpCash).notices.map(patch) };
        return old;
      });
      return { snapshot };
    },
    onError: (e, _n, ctx) => {
      ctx?.snapshot.forEach(([k, v]) => qc.setQueryData(k, v));
      toast({ tone: "error", title: "Could not acknowledge notice", body: errorMessage(e) });
    },
    onSuccess: (_r, n) => toast({ tone: "success", title: "Notice acknowledged", body: `${n.fund_name} — the GP's acknowledgement tracker is updated.` }),
    onSettled: () => qc.invalidateQueries({ queryKey: ["api", persona] }),
  });
}

/** GP notice batch workflow action (approve / publish / cancel). Four-eyes violations come back as 409 detail. */
export function useBatchAction(onDone?: (action: string) => void) {
  const qc = useQueryClient();
  const toast = useToast();
  const { persona } = useSession();
  return useMutation({
    mutationFn: ({ id, action }: { id: string; action: "approve" | "publish" | "cancel" }) => apiPost<{ ok?: boolean; published?: number }>(`/api/gp/ops/batches/${id}/${action}`),
    onSuccess: (r, v) => {
      const title = v.action === "approve" ? "Batch approved" : v.action === "publish" ? "Notices published" : "Batch cancelled";
      toast({ tone: "success", title, body: v.action === "publish" ? `${r.published ?? 0} LP notices are now live in the LP portal.` : undefined });
      onDone?.(v.action);
    },
    onError: (e, v) => toast({ tone: "error", title: v.action === "approve" ? "Approval blocked" : v.action === "publish" ? "Publish blocked" : "Action failed", body: errorMessage(e) }),
    onSettled: () => qc.invalidateQueries({ queryKey: ["api", persona] }),
  });
}

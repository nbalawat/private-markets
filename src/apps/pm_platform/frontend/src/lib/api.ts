/** Thin fetch client. Identity: in local mode the persona switcher sets X-PM-Demo-User; LP users may pick an
 * investor (X-PM-Investor). On Databricks Apps the proxy forwards the signed-in user, so no headers are sent. */

import { SNAPSHOT, SNAPSHOT_READ_ONLY, SnapshotMiss, snapshotGet } from "./snapshot";

export class ApiError extends Error {
  status: number;
  detail: string;
  constructor(status: number, detail: string) {
    super(detail || `Request failed (${status})`);
    this.status = status;
    this.detail = detail;
  }
}

type Identity = { persona: string | null; investor: string | null };
const identity: Identity = { persona: null, investor: null };

export function setIdentity(next: Partial<Identity>) {
  Object.assign(identity, next);
}

export function getIdentity(): Identity {
  return { ...identity };
}

function headers(path: string, extra?: HeadersInit): HeadersInit {
  const h: Record<string, string> = { Accept: "application/json" };
  if (identity.persona) h["X-PM-Demo-User"] = identity.persona;
  if (identity.investor && path.startsWith("/api/lp")) h["X-PM-Investor"] = identity.investor;
  return { ...h, ...(extra as Record<string, string>) };
}

async function handle<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body?.detail === "string" ? body.detail : JSON.stringify(body?.detail ?? body);
    } catch {
      /* not json */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

export async function apiGet<T>(path: string, signal?: AbortSignal): Promise<T> {
  if (SNAPSHOT) {
    try {
      const [status, body] = await snapshotGet(path, identity.persona, identity.investor);
      if (status >= 400) {
        const d = (body as { detail?: unknown } | null)?.detail;
        throw new ApiError(status, typeof d === "string" ? d : JSON.stringify(d ?? body));
      }
      return body as T;
    } catch (e) {
      if (e instanceof SnapshotMiss) throw new ApiError(e.status, e.message);
      throw e;
    }
  }
  const res = await fetch(path, { headers: headers(path), signal });
  return handle<T>(res);
}

export async function apiPost<T>(path: string, body?: unknown): Promise<T> {
  if (SNAPSHOT) throw new ApiError(403, SNAPSHOT_READ_ONLY);
  const res = await fetch(path, {
    method: "POST",
    headers: headers(path, { "Content-Type": "application/json" }),
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  return handle<T>(res);
}

export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) return e.detail || e.message;
  if (e instanceof Error) return e.message;
  return String(e);
}

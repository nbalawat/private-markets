/**
 * Read-only snapshot mode (build with VITE_SNAPSHOT=1, see tools/snapshot/).
 *
 * The app runs with no backend: every GET is answered from responses captured from the real app for each demo
 * persona (tools/snapshot/capture.cjs), packed into ./data/*.json (tools/snapshot/pack.py): a small map per persona
 * and content-addressed body shards fetched on demand. Actions (POST) are
 * refused with a clear message. Nothing here runs in the normal build.
 */
import { snapshotSemantic } from "./snapshotSearch";

export const SNAPSHOT = import.meta.env.VITE_SNAPSHOT === "1";

type Captured = [number, unknown];
type Index = { captured_at: string; data_as_of: string; personas: Record<string, string>; body_shards: number };

const files = new Map<string, Promise<unknown>>();
function load<T>(name: string): Promise<T> {
  if (!files.has(name))
    files.set(name, fetch(`./data/${name}`).then((r) => {
      if (!r.ok) throw new Error(`Snapshot file ${name} missing (${r.status})`);
      return r.json();
    }));
  return files.get(name)! as Promise<T>;
}
const index = () => load<Index>("index.json");

async function bodyOf(h: string): Promise<Captured> {
  const ix = await index();
  const shard = parseInt(h.slice(0, 8), 16) % ix.body_shards;
  return (await load<Record<string, Captured>>(`b-${shard}.json`))[h];
}

export class SnapshotMiss extends Error {
  status: number;
  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
  }
}

/** Resolve one GET from the snapshot: [status, body]. */
export async function snapshotGet(path: string, persona: string | null, investor: string | null): Promise<Captured> {
  const ix = await index();
  const who = persona && ix.personas[persona] ? persona : Object.keys(ix.personas)[0];
  if (path.startsWith("/api/search/semantic")) return snapshotSemantic(path, who, load);
  const map = await load<Record<string, string>>(ix.personas[who]);
  if (path.startsWith("/api/explain")) {
    const h = map[`X|${path}`];
    if (h) return bodyOf(h);
    throw new SnapshotMiss(404, "This number's explanation was not captured in the snapshot");
  }
  const lp = path.startsWith("/api/lp");
  const h = (lp && investor ? map[`${investor}|${path}`] : undefined) ?? map[`|${path}`] ?? (await load<Record<string, string>>("shared.json"))[path];
  if (h) {
    const r = await bodyOf(h);
    if (path === "/api/session" && r[0] === 200) {
      // offer only the personas this snapshot captured in the switcher
      const body = structuredClone(r[1]) as { personas?: Record<string, { email: string }[]> };
      for (const side of Object.keys(body.personas ?? {}))
        body.personas![side] = body.personas![side].filter((x) => x.email in ix.personas);
      return [200, body];
    }
    return r;
  }
  if (path.startsWith("/api/search")) return [200, []];
  throw new SnapshotMiss(404, "This view was not captured in the read-only snapshot");
}

export const SNAPSHOT_READ_ONLY =
  "This is a read-only snapshot of the platform: actions such as approvals, requests and drafting are disabled. " +
  "Run the app (docs/RUNBOOK.md) to try them.";

export async function snapshotInfo(): Promise<{ captured_at: string; data_as_of: string }> {
  return index();
}

/** In a sandboxed frame localStorage may throw: give the app an in-memory stand-in so it still renders. */
export function ensureStorage() {
  try {
    const k = "__pm_probe";
    window.localStorage.setItem(k, "1");
    window.localStorage.removeItem(k);
  } catch {
    const m = new Map<string, string>();
    const mem = {
      getItem: (k: string) => (m.has(k) ? m.get(k)! : null),
      setItem: (k: string, v: string) => void m.set(k, String(v)),
      removeItem: (k: string) => void m.delete(k),
      clear: () => m.clear(),
      key: (i: number) => [...m.keys()][i] ?? null,
      get length() { return m.size; },
    };
    try { Object.defineProperty(window, "localStorage", { value: mem, configurable: true }); } catch { /* best effort */ }
  }
}

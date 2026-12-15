/**
 * Semantic search inside the read-only snapshot (no server). Two tiers, both from tools/snapshot/search_pack.py:
 *  1. curated queries: the platform engine's own results (keywords + meaning + knowledge graph) per persona;
 *  2. anything else: keywords + the governed vocabulary over the documents this persona may see (the engine's
 *     visibility, precomputed), ranked with the engine's BM25 (pmapp/search.py), and labelled as such.
 */
import type { SemanticHit, SemanticResult } from "./types";

type Doc = [string, string, string, string, string, string | null, string | null, string]; // id, type, title, subtitle, body, route_gp, route_lp, keywords
type Pack = { docs: Doc[]; vocab: { synonyms: Record<string, string[]>; types: Record<string, string> }; visible: Record<string, number[]>; curated: Record<string, string> };

const INLINE = new Set(["Metric", "Term", "Convention", "Academy", "Decision"]);
const STOP = new Set("a an and are as at be by did do does for from has have how i in is it its me my of on or our show the their them there these this to us was we what when where which who why will with you your all any list find give tell get about than over into".split(" "));
const FIELD_W: [number, number][] = [[2, 3], [7, 2], [3, 1.5], [4, 1]]; // doc column -> weight (title, keywords, subtitle, body)
const K1 = 1.2;
const B = 0.75;

const stem = (t: string) => (t.length > 4 && t.endsWith("ies") ? t.slice(0, -3) + "y" : t.length > 3 && t.endsWith("s") && !/(ss|us|is)$/.test(t) ? t.slice(0, -1) : t);
export function tokens(text: string): string[] {
  const s = (text || "").toLowerCase();
  return [...(s.match(/[a-z0-9]+/g) ?? []).map(stem), ...(s.match(/[a-z0-9]+(?:[-_][a-z0-9]+)+/g) ?? [])];
}

interface Built {
  post: Map<string, Map<number, number>>;
  dl: Float32Array;
  avgdl: number;
  n: number;
}
let built: Built | null = null;
function build(p: Pack): Built {
  if (built) return built;
  const post = new Map<string, Map<number, number>>();
  const dl = new Float32Array(p.docs.length);
  p.docs.forEach((d, i) => {
    for (const [col, w] of FIELD_W)
      for (const t of tokens(String(d[col] ?? ""))) {
        let m = post.get(t);
        if (!m) post.set(t, (m = new Map()));
        m.set(i, (m.get(i) ?? 0) + w);
        dl[i] += w;
      }
  });
  const avgdl = dl.reduce((a, b) => a + b, 0) / Math.max(1, dl.length);
  return (built = { post, dl, avgdl, n: p.docs.length });
}

function phraseHits(words: string[], phrases: string[]): string[] {
  const q = ` ${words.join(" ")} `;
  return phrases.filter((ph) => q.includes(` ${tokens(ph).filter((t) => !t.includes("-") && !t.includes("_")).join(" ")} `));
}

const norm = (q: string) => q.toLowerCase().split(/\s+/).filter(Boolean).join(" ");

/** Rank in the browser: keywords + vocabulary over the persona's visible documents. */
export function localSearch(p: Pack, persona: string, q: string, side: "gp" | "lp", limit: number, types: string[] | null): SemanticResult {
  const t0 = performance.now();
  const b = build(p);
  const vis = new Set(p.visible[persona] ?? []);
  const words = (q.toLowerCase().match(/[a-z0-9]+/g) ?? []).map(stem);
  const terms = new Map<string, number>();
  for (const t of tokens(q)) if (!STOP.has(t)) terms.set(t, 1);
  const synonyms: SemanticResult["interpretation"]["synonyms"] = [];
  for (const group of Object.values(p.vocab.synonyms)) {
    const hit = phraseHits(words, group);
    if (!hit.length) continue;
    synonyms.push({ phrase: hit[0], means: group[0], group: group.slice(0, 6) });
    group.forEach((ph, k) => { for (const t of tokens(ph)) if (!STOP.has(t)) terms.set(t, Math.max(terms.get(t) ?? 0, k === 0 ? 1 : 0.4)); });
  }
  const wanted = [...new Set(phraseHits(words, Object.keys(p.vocab.types)).map((ph) => p.vocab.types[ph]))];
  const score = new Map<number, number>();
  for (const [t, wq] of terms) {
    const m = b.post.get(t);
    if (!m) continue;
    const idf = Math.log(1 + (b.n - m.size + 0.5) / (m.size + 0.5));
    for (const [i, tf] of m) {
      if (!vis.has(i)) continue;
      score.set(i, (score.get(i) ?? 0) + (wq * idf * tf * (K1 + 1)) / (tf + K1 * (1 - B + (B * b.dl[i]) / b.avgdl)));
    }
  }
  const ql = norm(q);
  for (const [i] of score) {
    const d = p.docs[i];
    if (d[2].toLowerCase() === ql || d[0].split(":").pop()!.toLowerCase() === ql) score.set(i, score.get(i)! * 3);
    if (wanted.length && wanted.includes(d[1])) score.set(i, score.get(i)! * 1.5);
  }
  let ranked = [...score.entries()].sort((a, b2) => b2[1] - a[1]).map(([i]) => i);
  const counts: Record<string, number> = {};
  for (const i of ranked) counts[p.docs[i][1]] = (counts[p.docs[i][1]] ?? 0) + 1;
  if (types?.length) ranked = ranked.filter((i) => types.includes(p.docs[i][1]));
  const results: SemanticHit[] = ranked
    .map((i) => {
      const [doc_id, doc_type, title, subtitle, body, rg, rl] = p.docs[i];
      const matched = [...terms.keys()].filter((t) => t.length > 2 && b.post.get(t)?.has(i));
      return {
        doc_id, doc_type, title, subtitle, snippet: body.length > 240 ? body.slice(0, 239).replace(/\s+\S*$/, "") + "…" : body,
        node_id: doc_id.includes(":") && /^[A-Z]/.test(doc_id) ? doc_id : null, route: side === "gp" ? rg : rl, as_of_date: null,
        source: "snapshot", score: Math.round(score.get(i)! * 1000) / 1000,
        reasons: matched.length ? [{ kind: "keyword" as const, text: `matches ${matched.slice(0, 6).join(", ")}` }] : [],
        detail: INLINE.has(doc_type) ? body : null,
      };
    })
    .filter((h) => h.route || INLINE.has(h.doc_type))
    .slice(0, limit);
  return {
    query: q,
    interpretation: { synonyms, types: wanted, entities: [], residual: [] },
    modes: ["keyword", "vocabulary"],
    note: "Read-only snapshot: this query is ranked in your browser by keywords and the domain vocabulary. Meaning and knowledge-graph search run in the platform (the suggested queries show their results).",
    model: null, counts, total: ranked.length, results, took_ms: Math.round(performance.now() - t0),
  };
}

/** /api/search/semantic in the snapshot. */
export async function snapshotSemantic(path: string, persona: string, load: <T>(f: string) => Promise<T>): Promise<[number, unknown]> {
  const u = new URL(path, "http://snapshot");
  const q = u.searchParams.get("q") ?? "";
  const side = (u.searchParams.get("side") === "lp" ? "lp" : "gp") as "gp" | "lp";
  const limit = Number(u.searchParams.get("limit") ?? 20);
  const types = u.searchParams.get("types")?.split(",").filter(Boolean) ?? null;
  const pack = await load<Pack>("search.json");
  if (!(pack.visible[persona] ?? []).length) return [403, { detail: "Search requires access to the workbench or the portal" }];
  const file = pack.curated[persona];
  const curated = file ? (await load<Record<string, SemanticResult>>(file))[norm(q)] : undefined;
  if (curated) {
    const rs = types?.length ? curated.results.filter((r) => types.includes(r.doc_type)) : curated.results;
    return [200, { ...curated, results: rs.slice(0, limit) }];
  }
  return [200, localSearch(pack, persona, q, side, limit, types)];
}

/**
 * Capture a read-only snapshot of the running app for every demo persona.
 *
 * Drives the real UI with Playwright (so every request is exactly what the frontend sends), records every /api GET
 * response, follows every in-app link, and fetches the explanation behind every explainable number on each page
 * (the `data-source` attribute) plus the definition behind every metric label (`data-explain`).
 *
 *   PM_BASE_URL=http://localhost:8000 node tools/snapshot/capture.cjs <out.json>
 *   (run with NODE_PATH=src/apps/pm_platform/frontend/node_modules)
 */
const { chromium } = require("@playwright/test");
const fs = require("fs");

const BASE = process.env.PM_BASE_URL || "http://localhost:8000";
const OUT = process.argv[2] || "snapshot.json";

const LP = [
  { persona: "cio@northbridge-pension.example", investors: [null] },
  { persona: "investments@aster-foundation.example", investors: [null] },
  { persona: "advisor@meridian-consulting.example", investors: ["LP003", "LP004", "LP005"] },
];
const GP = [
  { persona: "maria.chen@halcyon-crest.example", explain: true, graphLimit: 400 },
  { persona: "james.okafor@halcyon-crest.example", explain: false, graphLimit: 0 },
  { persona: "priya.raman@halcyon-crest.example", explain: false, graphLimit: 0 },
  { persona: "outsider@example.com", explain: false, seedsOnly: true },
];
const LP_SEEDS = ["/lp/briefing", "/lp/portfolio", "/lp/cash", "/lp/exposure", "/lp/documents", "/lp/requests", "/lp/metrics"];
const GP_SEEDS = ["/gp/briefing", "/gp/funds", "/gp/credit", "/gp/investors", "/gp/operations", "/gp/data-quality", "/gp/platform", "/gp/metrics"];

const responses = {}; // "persona|investor|path" -> [status, bodyText]
const explains = {};  // "persona|path" -> [status, bodyText]
const shared = {};    // "*|path" (persona-independent: definitions, metric registry) -> [status, bodyText]
const stats = { pages: 0 };

const keyOf = (persona, investor, path) => `${persona}|${investor ?? ""}|${path}`;
const explainPath = (s) =>
  `/api/explain?metric=${encodeURIComponent(s.metric)}&table=${encodeURIComponent(s.table)}&key=${encodeURIComponent(JSON.stringify(s.key))}`;

async function getJson(ctx, path, headers) {
  const r = await ctx.request.get(BASE + path, { headers });
  return [r.status(), await r.text()];
}

async function crawl(browser, { persona, investor, seeds, side, explain, followLinks, graphLimit = 400 }) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  page.on("response", async (res) => {
    const u = new URL(res.url());
    if (!u.pathname.startsWith("/api/") || res.request().method() !== "GET" || u.pathname === "/api/openapi.json") return;
    const h = res.request().headers();
    const path = u.pathname + u.search;
    const k = keyOf(h["x-pm-demo-user"] || persona, path.startsWith("/api/lp") ? h["x-pm-investor"] || investor : null, path);
    try { responses[k] = [res.status(), await res.text()]; } catch { /* aborted */ }
  });
  const headers = { "X-PM-Demo-User": persona };
  const qs = `?as=${encodeURIComponent(persona)}${investor ? `&inv=${investor}` : ""}`;
  const seen = new Set(), queue = [...seeds];
  const allowed = new RegExp(`^/${side}/(?!metrics\\?)[^?#]*$`);
  let extraSeeded = false, graphPages = 0;
  for (;;) {
    if (!queue.length && side === "gp" && followLinks && !extraSeeded) {
      // rows that open by click (watchlist, investors grid) are not links: seed every loan and investor id
      extraSeeded = true;
      const mine = Object.entries(responses).filter(([k]) => k.startsWith(`${persona}|`)).map(([, v]) => v[1]).join("\n");
      for (const id of new Set(mine.match(/LN-F\d{3}-\d{3}/g) ?? [])) queue.push(`/gp/credit/loans/${id}`);
      const inv = responses[keyOf(persona, null, "/api/gp/investors")];
      if (inv && inv[0] === 200) for (const i of JSON.parse(inv[1])) queue.push(`/gp/investors/${i.investor_id}`);
    }
    if (!queue.length) break;
    const route = queue.shift();
    if (seen.has(route)) continue;
    seen.add(route);
    await page.goto(BASE + route + qs);
    try { await page.waitForLoadState("networkidle", { timeout: 15000 }); } catch { /* keep going */ }
    await page.waitForTimeout(150);
    stats.pages++;
    if (explain) {
      const srcs = [...new Set(await page.$$eval("[data-source]", (els) => els.map((e) => e.getAttribute("data-source"))))];
      const todo = srcs.map((s) => explainPath(JSON.parse(s))).filter((p) => !(`${persona}|${p}` in explains));
      for (let i = 0; i < todo.length; i += 12)
        await Promise.all(todo.slice(i, i + 12).map(async (p) => { explains[`${persona}|${p}`] = await getJson(ctx, p, headers); }));
    }
    const terms = [...new Set(await page.$$eval("[data-explain]", (els) => els.map((e) => e.getAttribute("data-explain"))))];
    for (const t of terms) {
      for (const p of [`/api/define?term=${encodeURIComponent(t)}`, `/api/metrics/${encodeURIComponent(t)}`])
        if (!(`*|${p}` in shared)) shared[`*|${p}`] = await getJson(ctx, p, headers);
    }
    if (!followLinks) continue;
    const hrefs = await page.$$eval("a[href]", (els) => els.map((e) => e.getAttribute("href")));
    for (const h of hrefs) {
      if (!h || !h.startsWith("/")) continue;
      const clean = h.split("#")[0];
      // graph pages: one level deep from a normal page (they link to thousands of nodes)
      if (clean.includes("/graph/") && (route.includes("/graph/") || graphPages >= graphLimit)) continue;
      if (clean.includes("/graph/") && !seen.has(clean) && !queue.includes(clean)) graphPages++;
      if (allowed.test(clean) && !seen.has(clean)) queue.push(clean);
    }
    if (stats.pages % 50 === 0) console.log(`  ${stats.pages} pages, ${Object.keys(responses).length} responses, ${Object.keys(explains).length} explanations`);
  }
  // detail endpoints opened by clicking rows (drawers): fetch them from the ids in the list responses
  const ops = responses[keyOf(persona, null, "/api/gp/ops")];
  if (ops && ops[0] === 200) {
    const o = JSON.parse(ops[1]);
    for (const b of o.batches ?? []) await rec(ctx, persona, null, `/api/gp/ops/batches/${encodeURIComponent(b.batch_id)}`, headers);
    for (const r of o.requests ?? []) await rec(ctx, persona, null, `/api/gp/ops/requests/${encodeURIComponent(r.request_id)}`, headers);
    const funds = responses[keyOf(persona, null, "/api/gp/funds")];
    if (funds && funds[0] === 200)
      for (const f of JSON.parse(funds[1]).funds ?? []) if (f.fund_id && f.as_of_date)
        await rec(ctx, persona, null, `/api/gp/ops/close/${encodeURIComponent(f.fund_id)}/${encodeURIComponent(String(f.as_of_date).slice(0, 10))}`, headers);
  }
  const lpReq = responses[keyOf(persona, investor, "/api/lp/requests")];
  if (lpReq && lpReq[0] === 200) {
    const h2 = investor ? { ...headers, "X-PM-Investor": investor } : headers;
    for (const r of JSON.parse(lpReq[1]).requests ?? []) await rec(ctx, persona, investor, `/api/lp/requests/${encodeURIComponent(r.request_id)}`, h2);
  }
  await ctx.close();
}

async function rec(ctx, persona, investor, path, headers) {
  const k = keyOf(persona, investor, path);
  if (!(k in responses)) responses[k] = await getJson(ctx, path, headers);
}

(async () => {
  const t0 = Date.now();
  const browser = await chromium.launch();
  const ONLY = process.env.ONLY; // "gp": recapture the GP side only, merged into an existing <out.json>
  if (ONLY && fs.existsSync(OUT)) {
    const prev = JSON.parse(fs.readFileSync(OUT, "utf8"));
    const keep = (k) => !(k.split("|")[0].endsWith("@halcyon-crest.example") || k.startsWith("outsider@"));
    for (const [k, v] of Object.entries(prev.responses)) if (keep(k)) responses[k] = v;
    for (const [k, v] of Object.entries(prev.explains)) if (keep(k)) explains[k] = v;
    Object.assign(shared, prev.shared);
  }
  for (const p of ONLY === "gp" ? [] : LP)
    for (const inv of p.investors) {
      console.log(`LP ${p.persona} ${inv ?? ""}`);
      await crawl(browser, { persona: p.persona, investor: inv, seeds: LP_SEEDS, side: "lp", explain: true, followLinks: true });
    }
  for (const p of GP) {
    console.log(`GP ${p.persona}`);
    await crawl(browser, { persona: p.persona, investor: null, seeds: GP_SEEDS, side: "gp", explain: p.explain, followLinks: !p.seedsOnly, graphLimit: p.graphLimit ?? 0 });
  }
  // the whole metric registry, so every entry of the metric library opens
  const ctx = await browser.newContext();
  const list = await getJson(ctx, "/api/metrics", {});
  shared["*|/api/metrics"] = list;
  for (const m of JSON.parse(list[1])) {
    const id = m.metric ?? m.id ?? m.name;
    for (const p of [`/api/metrics/${encodeURIComponent(id)}`, `/api/define?term=${encodeURIComponent(id)}`])
      if (!(`*|${p}` in shared)) shared[`*|${p}`] = await getJson(ctx, p, {});
  }
  await browser.close();
  fs.writeFileSync(OUT, JSON.stringify({ base: BASE, captured_at: new Date().toISOString(), responses, explains, shared }));
  console.log(`done in ${Math.round((Date.now() - t0) / 1000)}s: ${stats.pages} pages, ${Object.keys(responses).length} responses, ` +
    `${Object.keys(explains).length} explanations, ${Object.keys(shared).length} shared; ${(fs.statSync(OUT).size / 1e6).toFixed(1)} MB`);
})();

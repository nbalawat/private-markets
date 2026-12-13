/**
 * "No mock-ups": every metric on every page/tab is a real calculation from the API.
 *  (a) no KPI tile or headline-metric cell renders empty / "—" / NaN / undefined / Infinity unless the UI states a
 *      reason (an element carrying data-reason, e.g. "NM", "No peer cohort");
 *  (b) sampled headline numbers equal the API value formatted with the app's own formatters (no re-computation).
 */
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { money, mult, pct, ratio } from "../src/lib/format";
import { ADMIN, as, LP, settle } from "./helpers";

const LP_PAGES = [
  "/lp/briefing",
  "/lp/portfolio",
  "/lp/portfolio?scope=PRIVATE_EQUITY",
  "/lp/portfolio?scope=PRIVATE_CREDIT",
  "/lp/cash",
  "/lp/exposure",
  "/lp/exposure?dim=region",
  "/lp/documents",
  "/lp/requests",
];
const GP_PAGES = [
  "/gp/briefing",
  "/gp/funds",
  "/gp/credit",
  "/gp/credit?tab=watchlist",
  "/gp/credit?tab=sponsors",
  "/gp/credit?tab=overlap",
  "/gp/investors",
  "/gp/investors/LP001",
  "/gp/operations",
  "/gp/operations?tab=requests",
  "/gp/operations?tab=close",
  "/gp/operations?tab=audit",
  "/gp/data-quality",
  "/gp/platform",
];
const GP_FUND_TABS = ["overview", "portfolio", "bridge", "lps", "restatements"];

const BAD = /^(|—|–|-|NaN|undefined|null|Infinity|-Infinity)$|NaN|undefined|Infinity/;

async function api<T>(request: APIRequestContext, who: string, path: string): Promise<T> {
  const r = await request.get(path, { headers: { "X-PM-Demo-User": who } });
  expect(r.ok(), `${path} → ${r.status()}`).toBeTruthy();
  return (await r.json()) as T;
}

/** Scan the rendered page and return human-readable offenders. */
async function offenders(page: Page, url: string, headline: string[]): Promise<string[]> {
  return page.evaluate(
    ({ url, headline, bad }) => {
      const re = new RegExp(bad);
      const out: string[] = [];
      const text = (el: Element) => (el.textContent ?? "").replace(/\s+/g, " ").trim();
      document.querySelectorAll('[data-testid="kpi-value"]').forEach((el) => {
        const tile = el.closest('[data-testid^="kpi"]:not([data-testid="kpi-value"])') ?? el;
        if (re.test(text(el)) && !tile.querySelector("[data-reason]")) {
          const label = tile.querySelector("[data-explain]")?.textContent ?? text(tile).slice(0, 30);
          out.push(`${url} · KPI "${label}" = "${text(el)}"`);
        }
      });
      document.querySelectorAll("td[data-col]").forEach((td) => {
        const col = td.getAttribute("data-col") ?? "";
        const term = td.getAttribute("data-term") ?? "";
        if (!headline.includes(col) && !headline.includes(term)) return;
        if (re.test(text(td)) && !td.querySelector("[data-reason]")) {
          const row = td.closest("tr")?.getAttribute("data-row") ?? "?";
          out.push(`${url} · cell ${col} (row ${row}) = "${text(td)}"`);
        }
      });
      const main = document.querySelector("main");
      const m = main && /\b(NaN|undefined|Infinity)\b/.exec(main.innerText);
      if (m) out.push(`${url} · page text contains "${m[0]}" near "${main!.innerText.slice(Math.max(0, m.index - 40), m.index + 20).replace(/\s+/g, " ")}"`);
      return out;
    },
    { url, headline, bad: BAD.source },
  );
}

test("(a) every KPI and headline metric renders a real value or states why not — LP and GP admin, every page/tab", async ({ browser, request }) => {
  test.setTimeout(240_000);
  const headline = (await api<{ metric: string }[]>(request, ADMIN, "/api/metrics?tier=headline")).map((m) => m.metric);
  expect(headline.length).toBeGreaterThan(10);
  const funds = (await api<{ funds: { fund_id: string }[] }>(request, ADMIN, "/api/gp/funds")).funds.map((f) => f.fund_id);
  const lpFunds = (await api<{ funds: { fund_id: string }[] }>(request, LP, "/api/lp/briefing")).funds.map((f) => f.fund_id);
  const credit = await api<{ watchlist: { loan_id: string }[] }>(request, ADMIN, "/api/gp/credit");
  const loans = [...new Set(credit.watchlist.map((w) => w.loan_id))].slice(0, 5);

  const all: string[] = [];
  const visit = async (who: string, urls: string[]) => {
    const ctx = await browser.newContext();
    const page = await ctx.newPage();
    await as(page, who);
    for (const url of urls) {
      await page.goto(url);
      await settle(page);
      await expect(page.locator("main h1"), url).toBeVisible();
      all.push(...(await offenders(page, url, headline)));
    }
    await ctx.close();
  };
  await visit(LP, [...LP_PAGES, ...lpFunds.map((f) => `/lp/funds/${f}`)]);
  await visit(ADMIN, [
    ...GP_PAGES,
    ...funds.flatMap((f) => GP_FUND_TABS.map((t) => `/gp/funds/${f}?tab=${t}`)),
    ...loans.map((l) => `/gp/credit/loans/${l}`),
  ]);
  expect(all, `Metrics without a value or stated reason:\n${all.join("\n")}`).toEqual([]);
});

/* -------------------------------------------------------------- (b) UI value == formatted API value */
const kpi = (page: Page, term: string) => page.locator('[data-testid^="kpi"]').filter({ has: page.locator(`[data-explain="${term}"]`) }).first().getByTestId("kpi-value");

test("(b) LP briefing headline numbers are the API's numbers", async ({ page, request }) => {
  const h = (await api<{ headline: Record<string, number> }>(request, LP, "/api/lp/briefing")).headline;
  await as(page, LP);
  await page.goto("/lp/briefing");
  await settle(page);
  await expect(page.getByTestId("kpi-nav").getByTestId("kpi-value")).toHaveText(money(h.nav));
  await expect(page.getByTestId("kpi-tvpi").getByTestId("kpi-value")).toHaveText(mult(h.tvpi));
  await expect(page.getByTestId("kpi-irr").getByTestId("kpi-value")).toHaveText(pct(h.irr));
  await expect(page.getByTestId("kpi-dpi").getByTestId("kpi-value")).toHaveText(mult(h.dpi));
  await expect(page.getByTestId("kpi-pme").getByTestId("kpi-value")).toHaveText(mult(h.ks_pme));
  await expect(page.getByTestId("kpi-unfunded").getByTestId("kpi-value")).toHaveText(money(h.unfunded));
});

test("(b) LP fund page and funds table show the API's numbers", async ({ page, request }) => {
  const b = await api<{ funds: { fund_id: string }[] }>(request, LP, "/api/lp/briefing");
  const fid = b.funds[0].fund_id;
  const d = await api<{ fund: { fund_currency: string }; history: Record<string, number>[] }>(request, LP, `/api/lp/funds/${fid}`);
  const last = d.history[d.history.length - 1];
  const ccy = d.fund.fund_currency ?? "USD";
  await as(page, LP);
  await page.goto(`/lp/funds/${fid}`);
  await settle(page);
  await expect(kpi(page, "nav")).toHaveText(money(last.nav, ccy));
  await expect(kpi(page, "paid_in")).toHaveText(money(last.paid_in, ccy));
  await expect(kpi(page, "distributed")).toHaveText(money(last.distributed, ccy));
  await expect(kpi(page, "tvpi")).toHaveText(mult(last.tvpi));
  await expect(kpi(page, "dpi")).toHaveText(mult(last.dpi));
  await expect(kpi(page, "irr")).toHaveText(last.irr == null ? /NM/ : pct(last.irr));
});

test("(b) GP fund grid, fund page and loan page show the API's numbers", async ({ page, request }) => {
  const funds = (await api<{ funds: Record<string, never>[] }>(request, ADMIN, "/api/gp/funds")).funds as unknown as Record<string, number | string | null>[];
  await as(page, ADMIN);
  await page.goto("/gp/funds");
  await settle(page);
  const sample = funds.filter((f) => f.tvpi != null && f.irr != null).slice(0, 6);
  for (const f of sample) {
    const row = page.getByTestId("funds-grid").locator(`tr[data-row="${f.fund_id}"]`);
    await expect(row.locator('td[data-col="tvpi"]'), `${f.fund_id} tvpi`).toHaveText(mult(f.tvpi as number));
    await expect(row.locator('td[data-col="dpi"]'), `${f.fund_id} dpi`).toHaveText(mult(f.dpi as number));
    await expect(row.locator('td[data-col="irr"]'), `${f.fund_id} irr`).toHaveText(pct(f.irr as number));
  }

  const fid = String(sample[0].fund_id);
  const fd = (await api<{ fund: Record<string, number | string> }>(request, ADMIN, `/api/gp/funds/${fid}`)).fund;
  await page.goto(`/gp/funds/${fid}`);
  await settle(page);
  await expect(kpi(page, "nav")).toHaveText(money(fd.nav as number, String(fd.fund_currency)));
  await expect(kpi(page, "tvpi")).toHaveText(mult(fd.tvpi as number));
  await expect(kpi(page, "dpi")).toHaveText(mult(fd.dpi as number));
  await expect(kpi(page, "irr")).toHaveText(pct(fd.irr as number));
  await expect(kpi(page, "ks_pme")).toHaveText(mult(fd.ks_pme as number));

  const credit = await api<{ watchlist: { loan_id: string }[] }>(request, ADMIN, "/api/gp/credit");
  const lid = credit.watchlist[0].loan_id;
  const ld = (await api<{ loan: Record<string, number | string> }>(request, ADMIN, `/api/gp/credit/loans/${lid}`)).loan;
  await page.goto(`/gp/credit/loans/${lid}`);
  await settle(page);
  await expect(kpi(page, "principal_outstanding")).toHaveText(money(ld.principal_outstanding as number, String(ld.currency)));
  await expect(kpi(page, "net_leverage")).toHaveText(ratio(ld.net_leverage as number, 2));
  await expect(kpi(page, "interest_coverage")).toHaveText(ratio(ld.interest_coverage as number, 2));
  await expect(kpi(page, "expected_loss_1y")).toHaveText(money(ld.expected_loss_1y as number, String(ld.currency)));
});

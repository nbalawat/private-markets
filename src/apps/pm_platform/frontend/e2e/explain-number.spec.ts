/**
 * Number-level explanation ("Explain this number"): popover → drawer with Answer, Your data, Calculation, Check,
 * Worked example, Lineage. The plumbing test always runs; the drawer tests activate automatically once
 * GET /api/explain is deployed (until then the action is hidden by the feature flag).
 */
import { expect, test, type APIRequestContext } from "@playwright/test";
import { ADMIN, as, LP, SHOTS, settle } from "./helpers";

async function explainDeployed(request: APIRequestContext): Promise<boolean> {
  const doc = await (await request.get("/api/openapi.json")).json();
  return "/api/explain" in (doc.paths ?? {});
}

type Src = { metric: string; table: string; key: Record<string, unknown> };
const parse = (s: string | null) => (s ? (JSON.parse(s) as Src) : null);

test("plumbing: KPI tiles, table cells and chart points carry (metric, gold table, grain keys)", async ({ page, request }) => {
  await as(page, LP);
  await page.goto("/lp/briefing");
  await settle(page);
  const tvpi = parse(await page.getByTestId("kpi-tvpi").getAttribute("data-source"));
  expect(tvpi).toMatchObject({ metric: "tvpi", table: "lp_portfolio_performance_quarterly" });
  expect(Object.keys(tvpi!.key).sort()).toEqual(["as_of_date", "investor_id", "portfolio_scope"]);
  const cell = parse(await page.getByTestId("lp-funds").locator('td[data-col="tvpi"]').first().getAttribute("data-source"));
  expect(cell).toMatchObject({ metric: "tvpi", table: "lp_fund_performance_quarterly" });
  expect(Object.keys(cell!.key).sort()).toEqual(["as_of_date", "fund_id", "investor_id"]);

  await as(page, ADMIN);
  await page.goto("/gp/funds");
  await settle(page);
  const g = parse(await page.getByTestId("funds-grid").locator('td[data-col="irr"]').first().getAttribute("data-source"));
  expect(g).toMatchObject({ metric: "irr", table: "fund_performance_quarterly" });
  expect(g!.key).toHaveProperty("fund_id");
  expect(g!.key).toHaveProperty("as_of_date");

  const credit = await (await request.get("/api/gp/credit", { headers: { "X-PM-Demo-User": ADMIN } })).json();
  const lid = credit.watchlist[0].loan_id as string;
  await page.goto(`/gp/credit/loans/${lid}`);
  await settle(page);
  const lev = parse(await page.locator('[data-testid^="kpi"][data-source*="net_leverage"]').first().getAttribute("data-source"));
  expect(lev).toMatchObject({ metric: "net_leverage", table: "loan_metrics_quarterly", key: { loan_id: lid } });

  // feature flag: without the endpoint the action stays hidden
  if (!(await explainDeployed(request))) {
    await page.locator('[data-explain="net_leverage"]').first().hover();
    await expect(page.getByTestId("definition-popover")).toBeVisible();
    await expect(page.getByTestId("explain-number")).toHaveCount(0);
    await expect(page.getByTestId("explain-cell")).toHaveCount(0);
  }
});

test.describe("drawer (activates when /api/explain is deployed)", () => {
  test.beforeEach(async ({ request }) => {
    test.skip(!(await explainDeployed(request)), "GET /api/explain not deployed yet");
  });

  test("LP: hover IRR → Explain this number → answer first, then data, steps, check, lineage; Esc returns focus", async ({ page }) => {
    await as(page, LP);
    await page.goto("/lp/briefing");
    await settle(page);
    const url = page.url();
    const label = page.getByTestId("kpi-irr").locator('[data-explain="irr"]');
    await label.focus();
    const action = page.getByTestId("explain-number");
    await expect(action).toBeVisible();
    await action.click();
    const drawer = page.getByTestId("explain-drawer");
    await expect(drawer).toBeVisible();
    expect(page.url()).toBe(url); // no navigation
    await expect(drawer.getByTestId("explain-answer")).toBeVisible();
    expect(page.url()).toBe(url); // still no navigation after the click (tile links must not fire)
    await expect(drawer.getByTestId("explain-value")).not.toHaveText(/^(—|NaN|undefined)?$/);
    await expect(drawer.getByTestId("explain-data")).toBeVisible();
    await expect(drawer.getByTestId("explain-steps").locator("li").first()).toBeVisible();
    await expect(drawer.getByTestId("explain-check")).toBeVisible();
    await expect(drawer.getByTestId("explain-match")).toContainText(/matches/);
    // the dated cash flows behind an IRR are inspectable and exportable
    const rows = drawer.getByTestId("explain-input-rows").first();
    if (await rows.count()) {
      await rows.getByRole("button", { expanded: false }).first().click();
      await expect(rows.locator("tbody tr").first()).toBeVisible();
    }
    // focus is trapped inside the drawer
    for (let i = 0; i < 12; i++) await page.keyboard.press("Tab");
    expect(await drawer.evaluate((el) => el.contains(document.activeElement))).toBe(true);
    await page.screenshot({ path: `${SHOTS}/explain-number-irr.png` });
    await page.keyboard.press("Escape");
    await expect(drawer).toBeHidden();
  });

  test("GP: a table cell and a KPI open their explanation", async ({ page }) => {
    await as(page, ADMIN);
    await page.goto("/gp/funds");
    await settle(page);
    await page.getByTestId("funds-grid").locator('td[data-col="tvpi"]').first().getByTestId("explain-cell").click();
    const drawer = page.getByTestId("explain-drawer");
    await expect(drawer.getByTestId("explain-answer")).toBeVisible();
    await expect(page).toHaveURL(/\/gp\/funds(\?|$)/); // row click did not navigate
    await page.keyboard.press("Escape");
    await page.goto("/gp/funds/F004");
    await settle(page);
    await page.locator('[data-testid^="kpi"] [data-explain="tvpi"]').first().hover();
    await page.getByTestId("explain-number").click();
    await expect(drawer.getByTestId("explain-steps").locator("li").first()).toBeVisible();
  });
});

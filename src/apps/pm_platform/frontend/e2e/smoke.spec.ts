import { expect, test } from "@playwright/test";
import { ADMIN, as, LP, SHOTS, settle, watchErrors } from "./helpers";

const LP_PAGES = [
  ["lp-briefing", "/lp/briefing"],
  ["lp-portfolio", "/lp/portfolio"],
  ["lp-fund", "/lp/funds/F017"],
  ["lp-cash", "/lp/cash"],
  ["lp-exposure", "/lp/exposure"],
  ["lp-documents", "/lp/documents"],
  ["lp-requests", "/lp/requests"],
  ["lp-graph", "/lp/graph/Company%3AC017011"],
  ["lp-metrics", "/lp/metrics"],
];
const GP_PAGES = [
  ["gp-briefing", "/gp/briefing"],
  ["gp-funds", "/gp/funds"],
  ["gp-funds-drawer", "/gp/funds?fund=F004"],
  ["gp-fund-pe", "/gp/funds/F004"],
  ["gp-fund-young", "/gp/funds/F006"],
  ["gp-fund-pe-deals", "/gp/funds/F004?tab=portfolio"],
  ["gp-fund-bridge", "/gp/funds/F004?tab=bridge"],
  ["gp-fund-lps", "/gp/funds/F004?tab=lps"],
  ["gp-fund-credit", "/gp/funds/F022?tab=portfolio"],
  ["gp-credit", "/gp/credit"],
  ["gp-credit-watchlist", "/gp/credit?tab=watchlist"],
  ["gp-credit-sponsors", "/gp/credit?tab=sponsors"],
  ["gp-credit-overlap", "/gp/credit?tab=overlap"],
  ["gp-loan", "/gp/credit/loans/LN-F026-006"],
  ["gp-investors", "/gp/investors"],
  ["gp-investor", "/gp/investors/LP001"],
  ["gp-operations", "/gp/operations"],
  ["gp-operations-requests", "/gp/operations?tab=requests"],
  ["gp-operations-close", "/gp/operations?tab=close"],
  ["gp-operations-audit", "/gp/operations?tab=audit"],
  ["gp-data-quality", "/gp/data-quality"],
  ["gp-platform", "/gp/platform"],
  ["gp-graph-sponsor", "/gp/graph/Sponsor%3Avellacottcapital"],
  ["gp-metrics", "/gp/metrics"],
];

for (const [name, url] of LP_PAGES) {
  test(`LP page loads without errors: ${name}`, async ({ page }) => {
    await as(page, LP);
    const errors = watchErrors(page);
    await page.goto(url);
    await settle(page);
    await expect(page.locator("main h1")).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: false });
    expect(errors, errors.join("\n")).toEqual([]);
    // GP-internal documents (board updates) must never surface in the LP portal
    await expect(page.locator("main")).not.toContainText(/board update/i);
  });
}

for (const [name, url] of GP_PAGES) {
  test(`GP (ADMIN) page loads without errors: ${name}`, async ({ page }) => {
    await as(page, ADMIN);
    const errors = watchErrors(page);
    await page.goto(url);
    await settle(page);
    await expect(page.locator("main h1")).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: false });
    expect(errors, errors.join("\n")).toEqual([]);
  });
}

test("dark theme renders (GP briefing, LP briefing)", async ({ page }) => {
  await as(page, ADMIN, "dark");
  const errors = watchErrors(page);
  await page.goto("/gp/briefing");
  await settle(page);
  await page.screenshot({ path: `${SHOTS}/gp-briefing-dark.png` });
  await page.goto("/gp/credit/loans/LN-F026-006");
  await settle(page);
  await page.screenshot({ path: `${SHOTS}/gp-loan-dark.png` });
  expect(errors).toEqual([]);
});

test("tablet layout (1024px) for the LP briefing", async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 900 });
  await as(page, LP);
  await page.goto("/lp/briefing");
  await settle(page);
  await page.screenshot({ path: `${SHOTS}/lp-briefing-tablet.png` });
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
  expect(overflow).toBe(false);
});

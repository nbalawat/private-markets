import { expect, test } from "@playwright/test";
import { ADMIN, as, LP, SHOTS, settle, watchErrors } from "./helpers";

/** Semantic search: keywords + meaning + knowledge graph, scoped to the persona (pmapp/search.py). */

test("S1 · GP: a relationship question is answered by the knowledge graph, with its path", async ({ page }) => {
  await as(page, ADMIN);
  const errors = watchErrors(page);
  await page.goto(`/gp/search?q=${encodeURIComponent("loans of halcyon crest capital solutions fund i in breach")}`);
  const hits = page.getByTestId("search-hit");
  await expect(hits.first()).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("search-interpretation")).toContainText("Halcyon Crest Capital Solutions Fund I");
  await expect(page.getByTestId("search-interpretation")).toContainText(/graph/);
  const loan = page.locator('[data-testid="search-hit"][data-doc^="Loan:"]').first();
  await expect(loan).toHaveAttribute("data-doc", "Loan:LN-F026-006"); // the one in breach ranks first in the traversal
  await expect(loan.getByTestId("hit-path")).toContainText("holds");
  await page.screenshot({ path: `${SHOTS}/s1-gp-search-graph.png` });
  await loan.locator("button").first().click();
  await expect(page).toHaveURL(/\/gp\/credit\/loans\/LN-F026-006/);
  await settle(page);
  expect(errors).toEqual([]);
});

test("S2 · practitioner language finds the governed definition, shown inline", async ({ page }) => {
  await as(page, ADMIN);
  await page.goto("/gp/search?q=money%20multiple");
  const first = page.getByTestId("search-hit").first();
  await expect(first).toHaveAttribute("data-doc", "metric:tvpi", { timeout: 30_000 });
  await expect(page.getByTestId("search-interpretation")).toContainText("tvpi");
  await first.getByText("read definition").click();
  await expect(first.getByTestId("hit-detail")).toContainText(/Formula: \(distributed \+ nav\) \/ paid_in/);
  await page.getByTestId("search-facets").getByRole("button", { name: /^Metrics/ }).click();
  await expect(page).toHaveURL(/types=Metric/);
  await expect(page.locator('[data-testid="search-hit"]:not([data-doc^="metric:"])')).toHaveCount(0);
});

test("S3 · LP: search never reveals what the LP is not entitled to", async ({ page }) => {
  await as(page, LP);
  await page.goto("/lp/search?q=apexpath");
  await expect(page.getByText("Nothing you can see matches")).toBeVisible({ timeout: 30_000 });
  await page.goto(`/lp/search?q=${encodeURIComponent("what do I actually own underneath my funds")}`);
  const first = page.getByTestId("search-hit").first();
  await expect(first).toBeVisible({ timeout: 30_000 });
  await expect(page.locator('[data-testid="search-hit"][data-doc^="Investor:"]:not([data-doc="Investor:LP001"])')).toHaveCount(0);
  await expect(page.locator('[data-testid="search-hit"][data-doc="screen:lp:/lp/exposure"]')).toBeVisible();
});

test("S4 · ⌘K: semantic results in the palette, 'see all' opens the search page", async ({ page }) => {
  await as(page, ADMIN);
  await page.goto("/gp/briefing");
  await settle(page);
  await page.keyboard.press("ControlOrMeta+k");
  await page.getByTestId("palette-input").fill("who is about to breach");
  await expect(page.getByTestId("palette-entity").first()).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("palette-entity").filter({ hasText: "Covenant watchlist" })).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/s4-palette-semantic.png` });
  await page.getByTestId("palette-search-all").click();
  await expect(page).toHaveURL(/\/gp\/search\?q=who/);
  await expect(page.getByTestId("search-hit").first()).toBeVisible();
});

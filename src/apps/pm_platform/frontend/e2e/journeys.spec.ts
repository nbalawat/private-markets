import { expect, test, type Page } from "@playwright/test";
import { ADMIN, as, IR, LP, SHOTS, settle, watchErrors } from "./helpers";

/** Fund used for the capital-call journey: LP001 (the cio@northbridge-pension persona) has unfunded commitment in it. */
const CALL_FUND = "F017";
const CALL_FUND_NAME = "European Buyout Fund III";

async function palette(page: Page, text: string) {
  await page.keyboard.press("ControlOrMeta+k");
  const input = page.getByTestId("palette-input");
  await expect(input).toBeVisible();
  await input.fill(text);
}

test("J1 · LP briefing answers 'how are we doing?' with zero clicks", async ({ page }) => {
  await as(page, LP);
  const errors = watchErrors(page);
  await page.goto("/");
  await expect(page).toHaveURL(/\/lp\/briefing/);
  await settle(page);
  const lead = page.getByTestId("briefing-lead");
  await expect(lead).toContainText(/TVPI \d+\.\d{2}x/);
  await expect(lead).toContainText(/IRR -?\d+\.\d%/);
  for (const id of ["kpi-nav", "kpi-tvpi", "kpi-irr", "kpi-dpi", "kpi-pme", "kpi-unfunded"]) {
    await expect(page.getByTestId(id).getByTestId("kpi-value")).toHaveText(/(\$|€|£)?-?[\d.,]+(bn|m|k|x|%)?/);
  }
  await expect(page.getByTestId("kpi-nav").getByTestId("kpi-value")).toHaveText(/^\$[\d.]+(bn|m)$/);
  await expect(page.getByTestId("insight-card").first()).toBeVisible();
  await expect(page.getByTestId("cash-card")).toBeVisible();
  await expect(page.getByTestId("freshness")).toContainText("2026");
  await page.screenshot({ path: `${SHOTS}/j1-lp-briefing.png` });
  expect(errors).toEqual([]);
});

test("J3 · LP: what drove NAV this quarter? (⌘K → fund → bridge bar → drawer)", async ({ page }) => {
  await as(page, LP);
  const errors = watchErrors(page);
  await page.goto("/lp/briefing");
  await settle(page);
  await palette(page, CALL_FUND_NAME);
  const hit = page.getByTestId("palette-entity").filter({ hasText: CALL_FUND_NAME }).first();
  await expect(hit).toBeVisible();
  await hit.click(); // click 1
  await expect(page).toHaveURL(new RegExp(`/lp/funds/${CALL_FUND}`));
  await settle(page);
  const chart = page.getByTestId("nav-bridge-chart");
  await expect(chart).toBeVisible();
  await page.locator('[data-testid="bridge-bar-gross_value_change"]').first().click({ force: true }); // click 2
  const drawer = page.getByTestId("bridge-drawer");
  await expect(drawer).toBeVisible();
  await expect(drawer).toContainText(/value change/i);
  await expect(page.getByTestId("bridge-holdings")).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/j3-lp-nav-bridge-drawer.png` });
  expect(errors).toEqual([]);
});

test("J8 · capital call: IR prepares → four-eyes blocks self-approval → ADMIN approves & publishes → LP acknowledges → tracked", async ({ browser }) => {
  // --- IR prepares the call (⌘K "new capital call" → wizard → preview → submit)
  const irCtx = await browser.newContext();
  const ir = await irCtx.newPage();
  await as(ir, IR);
  await ir.goto("/gp/briefing");
  await settle(ir);
  await palette(ir, "new capital call");
  await ir.keyboard.press("Enter");
  await expect(ir).toHaveURL(/\/gp\/operations.*new=CAPITAL_CALL/);
  await ir.getByTestId("wizard-fund").selectOption(CALL_FUND);
  await ir.getByTestId("wizard-amount").fill("2,500,000");
  await ir.getByTestId("wizard-due").fill("2027-01-29");
  await ir.getByTestId("wizard-preview").click();
  const preview = ir.getByTestId("wizard-preview-step");
  await expect(preview).toBeVisible();
  await expect(preview).toContainText(/[$€£]2\.5m/);
  await ir.screenshot({ path: `${SHOTS}/j8-1-wizard-preview.png` });
  await ir.getByTestId("wizard-submit").click();
  await expect(ir).toHaveURL(/batch=/);
  const batchId = new URL(ir.url()).searchParams.get("batch")!;
  expect(batchId).toBeTruthy();
  const irDrawer = ir.getByTestId("batch-drawer");
  await expect(irDrawer).toHaveAttribute("data-status", "DRAFT");
  // four-eyes: the preparer cannot approve their own batch
  await ir.getByTestId("approve-batch").click();
  await expect(ir.getByTestId("workflow-error")).toContainText(/four-eyes|prepared this notice batch|cannot approve|not permitted|role/i);
  await ir.screenshot({ path: `${SHOTS}/j8-2-four-eyes-blocked.png` });
  await irCtx.close();

  // --- ADMIN approves and publishes (Inbox shows it pending)
  const adCtx = await browser.newContext();
  const admin = await adCtx.newPage();
  await as(admin, ADMIN);
  await admin.goto(`/gp/operations?batch=${batchId}`);
  const drawer = admin.getByTestId("batch-drawer");
  await expect(drawer).toHaveAttribute("data-status", "DRAFT");
  await admin.getByTestId("approve-batch").click();
  await expect(drawer).toHaveAttribute("data-status", "APPROVED");
  await admin.getByTestId("publish-batch").click();
  await expect(drawer).toHaveAttribute("data-status", "PUBLISHED");
  await expect(admin.getByTestId("ack-count")).toContainText(/0 of \d+ acknowledged/);

  // --- LP sees the notice and acknowledges it inline
  const lpCtx = await browser.newContext();
  const lp = await lpCtx.newPage();
  await as(lp, LP);
  await lp.goto("/lp/cash#notices");
  await settle(lp);
  const row = lp.locator(`[data-testid="notice-row"][data-batch="${batchId}"]`);
  await expect(row).toBeVisible();
  await expect(row).toContainText(CALL_FUND_NAME);
  await row.getByTestId("ack-button").click();
  await expect(row.getByTestId("acknowledged")).toBeVisible();
  await lp.screenshot({ path: `${SHOTS}/j8-3-lp-acknowledged.png` });
  await lpCtx.close();

  // --- ADMIN sees the acknowledgement tracked
  await admin.reload();
  await expect(admin.getByTestId("ack-tracking").getByTestId("ack-LP001")).toBeVisible();
  await expect(admin.getByTestId("ack-count")).toContainText(/^1 of \d+ acknowledged/);
  await admin.screenshot({ path: `${SHOTS}/j8-4-ack-tracking.png` });
  await adCtx.close();
});

test("J9 · GP: breach on the briefing → watchlist → borrower 360 in two clicks", async ({ page }) => {
  await as(page, ADMIN);
  const errors = watchErrors(page);
  await page.goto("/gp/briefing");
  await settle(page);
  await page.getByTestId("insight-card").filter({ hasText: /covenant breach/i }).first().click(); // click 1
  await expect(page).toHaveURL(/\/gp\/credit\?.*tab=watchlist/);
  await settle(page);
  const firstRow = page.getByTestId("watchlist").locator("tbody tr").first();
  const borrower = (await firstRow.locator("td").first().locator("div > div").first().textContent())?.trim() ?? "";
  await firstRow.click(); // click 2
  await expect(page).toHaveURL(/\/gp\/credit\/loans\//);
  await settle(page);
  await expect(page.locator("main h1")).toHaveText(borrower);
  await expect(page.getByTestId("covenants")).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/j9-gp-borrower-360.png` });
  expect(errors).toEqual([]);
});

test("J11 · every metric explains itself without navigation (hover, keyboard) + Ask hand-off", async ({ page }) => {
  await as(page, LP);
  const errors = watchErrors(page);
  await page.goto("/lp/briefing");
  await settle(page);
  const url = page.url();

  // hover a headline KPI label
  await page.getByTestId("kpi-tvpi").locator('[data-explain="tvpi"]').hover();
  const pop = page.getByTestId("definition-popover");
  await expect(pop).toBeVisible();
  await expect(pop).toContainText(/paid-in/i);
  await expect(pop).toContainText(/Formula/i);
  await expect(pop.getByTestId("metric-standard")).toContainText(/ILPA|GIPS/);
  await expect(pop.getByTestId("trust-marker")).toContainText(/Verified by \d+ automated tests?/);
  await page.waitForTimeout(350); // let the pop-in animation settle for the screenshot
  await page.screenshot({ path: `${SHOTS}/j11-explain-tvpi.png` });
  expect(page.url()).toBe(url); // no navigation

  // keyboard: focus the IRR label → popover; Escape closes
  await page.mouse.move(0, 0);
  await page.getByTestId("kpi-irr").locator('[data-explain="irr"]').focus();
  await expect(pop).toBeVisible();
  await expect(pop).toContainText(/IRR/);
  await expect(pop.getByTestId("metric-standard")).toContainText(/GIPS/);
  await page.keyboard.press("Escape");
  await expect(pop).toBeHidden();

  // KS-PME cites Kaplan & Schoar
  await page.getByTestId("kpi-pme").locator('[data-explain="ks_pme"]').hover();
  await expect(pop.getByTestId("metric-standard")).toContainText("Kaplan & Schoar (2005)");

  // column headers explain too
  await page.getByTestId("lp-funds").locator('thead [data-explain="dpi"]').hover();
  await expect(pop).toContainText(/DPI/);

  // hand-off to Ask
  await pop.getByRole("button", { name: /Ask/ }).click();
  await expect(page.getByTestId("ask-panel")).toBeVisible();
  expect(page.url()).toBe(url); // the hand-off never navigates
  expect(errors).toEqual([]);
});

test("Metric library · reachable from ⌘K for both personas, searchable, grouped, headline first", async ({ page }) => {
  for (const [who, side] of [[LP, "lp"], [ADMIN, "gp"]] as const) {
    await as(page, who);
    await page.goto(`/${side}/briefing`);
    await settle(page);
    await palette(page, "metric library");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(new RegExp(`/${side}/metrics`));
    await settle(page);
    const lib = page.getByTestId("metric-library");
    await expect(lib.getByTestId("metric-family").first()).toBeVisible();
    // headline metrics come first within each family
    const firstFamilyRows = lib.getByTestId("metric-family").first().getByTestId("metric-row");
    await expect(firstFamilyRows.first()).toContainText("Headline");

    await page.getByTestId("metric-search").fill("pme");
    await expect(page).toHaveURL(/q=pme/);
    const ks = lib.locator('[data-testid="metric-row"][data-metric="ks_pme"]');
    await expect(ks).toBeVisible();
    await expect(ks).toContainText("Kaplan & Schoar");
    await ks.click();
    const drawer = page.getByTestId("metric-drawer");
    await expect(drawer).toContainText("Kaplan & Schoar (2005)");
    await expect(drawer.getByTestId("trust-marker")).toContainText(/Verified by \d+ automated test/);
    await page.waitForTimeout(350);
    await page.screenshot({ path: `${SHOTS}/${side}-metric-library-pme.png` });
    await page.keyboard.press("Escape");
  }
});

test("LP never sees GP-internal board documents in the knowledge graph", async ({ page }) => {
  await as(page, LP);
  await page.goto("/lp/graph/Company%3AC017011");
  await settle(page);
  await expect(page.locator("main")).not.toContainText(/board update/i);
  await expect(page.locator("main")).not.toContainText(/DESCRIBES/i);
  await expect(page.getByTestId("graph-look-through")).toContainText(/Your look-through \$/);
  await page.goto("/lp/graph/Document%3ADOC-INV-F017-011-2025");
  await expect(page.locator("main")).toContainText(/Not available in the LP portal/);
});

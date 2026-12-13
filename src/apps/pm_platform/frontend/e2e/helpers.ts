import { expect, type Page } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const LP = "cio@northbridge-pension.example";
export const ADMIN = "maria.chen@halcyon-crest.example";
export const IR = "james.okafor@halcyon-crest.example";
export const SHOTS = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../../../../docs/screenshots");

/** Select a demo persona before the app boots (local mode persona switcher state). */
export async function as(page: Page, email: string, theme: "light" | "dark" = "light") {
  await page.addInitScript(
    ([e, t]) => {
      localStorage.setItem("pm.persona", e);
      localStorage.setItem("pm.theme", t);
    },
    [email, theme],
  );
}

/** Collect console errors and failed /api responses for the lifetime of the page. */
export function watchErrors(page: Page) {
  const errors: string[] = [];
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(`console: ${m.text()}`);
  });
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
  page.on("response", (r) => {
    if (r.url().includes("/api/") && r.status() >= 400) errors.push(`${r.status()} ${r.request().method()} ${r.url()}`);
  });
  return errors;
}

export async function settle(page: Page) {
  await page.waitForLoadState("networkidle");
  await expect(page.locator(".skeleton")).toHaveCount(0, { timeout: 20_000 });
}

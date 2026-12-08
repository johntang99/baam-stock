// OQ-109 · daily forecast accuracy page, with the class-frequency baseline (OQ-110). SYNTHETIC fixture (虚构): four pilot stocks, 1-day main and move-model shadow
// forecasts settled 11-18 → 11-24, open 5-day windows, one settlement written after the fixture clock and one forecast
// published after it (neither may count), and the page closed to viewers (the rows are internal_shadow).
import { expect, test } from "@playwright/test";

test("researcher sees the running score, models, stocks and settled forecasts @mobile", async ({ page }, info) => {
  await page.goto("/admin/accuracy");
  await expect(page.getByRole("heading", { name: "Forecast accuracy" })).toBeVisible();
  await expect(page.getByTestId("accuracy-takeaway")).toContainText("of 20 settled forecasts right");
  await expect(page.getByTestId("kpi-count")).toContainText("40 · 8"); // 20 main + 20 shadow settled; 4 five-day + 4 late-settling waiting
  await expect(page.getByTestId("kpi-range")).toContainText("20 settled");
  await expect(page.getByTestId("trend-hitRate")).toBeVisible();
  await expect(page.getByTestId("trend-brier-base-1d")).toBeAttached(); // the 1-day baseline line
  await expect(page.getByTestId("accuracy-takeaway")).toContainText("historical share");
  await expect(page.getByTestId("acc-base-1d")).toContainText("20");
  await expect(page.getByTestId("acc-verdict-1d")).toContainText("too few (20 of 30)");
  await expect(page.locator("[data-testid='acc-base-5d']")).toHaveCount(0); // the 5-day run has no baseline and nothing settled
  await expect(page.getByTestId("acc-stock-NVDA")).toContainText("NVDA");
  await expect(page.getByTestId("acc-row-pred_synthetic_acc_1d_nvda_1120")).toBeVisible();
  await expect(page.getByTestId("acc-up-2026-12-01-1d")).toContainText("4"); // settled after the fixture clock: still waiting
  await expect(page.locator("[data-testid='acc-row-pred_synthetic_acc_1d_nvda_late_settle']")).toHaveCount(0);
  await expect(page.locator("[data-testid='acc-up-2026-12-03-1d']")).toHaveCount(0); // published after the clock
  await page.screenshot({ path: `test-results/screens/accuracy-${info.project.name}.png`, fullPage: true });
});

test("viewers cannot open the accuracy page", async ({ context, page, baseURL }) => {
  await context.addCookies([{ name: "fixture_role", value: "viewer", url: baseURL! }]);
  await page.goto("/admin/accuracy");
  await expect(page.getByTestId("accuracy-kpis")).toHaveCount(0);
});

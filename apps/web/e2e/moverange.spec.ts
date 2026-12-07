// OQ-106 · expected-move card on the stock page. SYNTHETIC fixture (虚构): NVDA mv-0.1 shadow ranges from two move
// models (the newer is shown), settled outcomes, one forecast published after the fixture clock (never shown), and the
// card hidden from viewers (shadow forecasts are researcher+).
import { expect, test } from "@playwright/test";

test("researcher sees the expected-move ranges and how settled outcomes landed @mobile", async ({ page }, info) => {
  await page.goto("/stock/NVDA");
  const card = page.getByTestId("move-range-card");
  await expect(card).toContainText("research shadow");
  const d1 = page.getByTestId("move-tgt_close_1d_v1");
  await expect(d1).toContainText("-2.10pp to +2.30pp"); // newest model, latest forecast before the clock
  await expect(d1).not.toContainText("-9.00pp"); // published after the fixture clock
  await expect(page.getByTestId("move-cover-tgt_close_1d_v1")).toContainText("2 of 3");
  await expect(page.getByTestId("move-cover-tgt_close_5d_v1")).toContainText("1 of 1");
  await expect(page.getByTestId("move-cover-tgt_close_20d_v1")).toContainText("none settled yet");
  await expect(page.getByTestId("move-row-pred_synthetic_mv_1d_1124")).toContainText("Outside");
  await expect(page.getByTestId("move-row-pred_synthetic_mv_1d_1127")).toContainText("Inside");
  await expect(page.getByTestId("move-settled")).not.toContainText("+9.00pp"); // old model's rows are not shown
  await card.screenshot({ path: `test-results/screens/move-range-${info.project.name}.png` });
});

test("viewers do not see the shadow ranges", async ({ context, page, baseURL }) => {
  await context.addCookies([{ name: "fixture_role", value: "viewer", url: baseURL! }]);
  await page.goto("/stock/NVDA");
  await expect(page.getByTestId("market-card")).toBeVisible();
  await expect(page.getByTestId("move-range-card")).toHaveCount(0);
});

test("a stock without shadow ranges says so", async ({ page }) => {
  await page.goto("/stock/AMD");
  await expect(page.getByTestId("move-range-card")).toContainText("No move-size ranges");
});

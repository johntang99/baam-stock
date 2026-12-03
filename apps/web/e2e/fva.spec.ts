// DP 2.25 · AC-54 card: the 10:00 slot forecast settled (two curves, result, accuracy), the 11:30 one in progress,
// a table view for the chart, screenshots. SYNTHETIC fixture (the 11:31 ET state, lib/data/fixture-fva.ts).
import { expect, test } from "@playwright/test";

const shot = (name: string) => ({ path: `test-results/screens/${name}.png`, fullPage: true });

test("stock page: forecast vs actual card @mobile", async ({ page }, info) => {
  await page.goto("/stock/NVDA");
  const card = page.getByTestId("fva-card");
  const settled = card.getByTestId("fva-settled");
  await expect(settled).toContainText("10:00");
  await expect(settled.getByTestId("fva-chart")).toBeVisible();
  await expect(settled.getByTestId("fva-actual-line")).toHaveCount(1);
  await expect(settled.getByTestId("fva-outcome")).toContainText("Outperform");
  await expect(settled.getByTestId("fva-outcome")).toContainText("Hit");
  await expect(card.getByTestId("fva-current")).toContainText("11:30");
  await expect(card.getByTestId("fva-current").getByTestId("fva-actual-line")).toHaveCount(0); // not started
  await expect(card.getByTestId("acc-session")).toContainText("Not enough samples");
  await expect(card.getByTestId("acc-rolling_20d")).toContainText("53%");
  await page.screenshot(shot(`ac54-fva-card-${info.project.name}`));
});

test("chart table view lists forecast and actual by minute (accessibility)", async ({ page }) => {
  await page.goto("/stock/NVDA");
  const t = page.getByTestId("fva-settled").getByTestId("fva-table");
  await t.locator("summary").click();
  const rows = t.locator("tbody tr");
  await expect(rows).toHaveCount(13); // 0..60 every 5 minutes
  await expect(rows.last()).toContainText("+0.42pp");
  await expect(page.getByTestId("fva-settled").getByRole("img")).toHaveAccessibleName(/forecast vs actual/);
});

test("hover shows every series at the nearest minute", async ({ page }) => {
  await page.goto("/stock/NVDA");
  const chart = page.getByTestId("fva-settled").getByTestId("fva-chart");
  await expect(chart).toBeVisible(); // boundingBox does not wait
  await chart.scrollIntoViewIfNeeded(); // mouse.move uses viewport coordinates
  const box = (await chart.boundingBox())!;
  await page.mouse.move(box.x + box.width * 0.96, box.y + box.height / 2); // inside the plot area, nearest 60 min
  await expect(page.getByTestId("fva-settled").getByRole("status")).toContainText("t0 + 60 min");
  await expect(page.getByTestId("fva-settled").getByRole("status")).toContainText("+0.42pp");
});

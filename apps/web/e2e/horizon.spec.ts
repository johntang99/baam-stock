// DP 5.09 · mid-horizon forecasts on the predictions page (contract-1.0). SYNTHETIC fixture (fictional): two 16:30 forecasts
// for NVDA whose models are not approved, so they show as internal ("model in validation").
import { expect, test } from "@playwright/test";

const shot = (name: string) => ({ path: `test-results/screens/${name}.png`, fullPage: true });

test("Short-term / Mid-term tabs: mid-horizon forecasts only under Mid-term @mobile", async ({ page }, info) => {
  await page.goto("/predictions");
  await expect(page.getByTestId("horizon-tabs")).toContainText("Short-term");
  await expect(page.getByTestId("predictions-table")).toContainText("pred_nvda_20261201_1520_60m");
  await expect(page.getByTestId("row-pred_nvda_20261201_1630_close_5d")).toHaveCount(0);
  await page.getByTestId("horizon-tabs").getByText("Mid-term").click();
  await expect(page.getByTestId("horizon-note")).toContainText("official close");
  await expect(page.getByTestId("horizon-note")).toContainText("not used for trade signals");
  const row = page.getByTestId("row-pred_nvda_20261201_1630_close_5d");
  await expect(row).toContainText("5 trading days (close)");
  await expect(page.getByTestId("row-pred_nvda_20261201_1630_close_1d")).toContainText("Next trading day");
  await expect(page.getByTestId("predictions-table")).not.toContainText("pred_nvda_20261201_1520_60m");
  await page.getByLabel("Target").selectOption("close_1d");
  await page.getByRole("button", { name: "Filter" }).click();
  await expect(page).toHaveURL(/horizon=mid/);
  await expect(page.getByTestId("row-pred_nvda_20261201_1630_close_5d")).toHaveCount(0);
  await expect(page.getByTestId("row-pred_nvda_20261201_1630_close_1d")).toBeVisible();
  await page.screenshot(shot(`p5-horizon-${info.project.name}`));
});

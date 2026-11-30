// DP 5.09 · mid-horizon forecasts on the predictions page (contract-1.0). SYNTHETIC fixture (虚构): two 16:30 forecasts
// for NVDA whose models are not approved, so they show as internal ("模型验证中").
import { expect, test } from "@playwright/test";

const shot = (name: string) => ({ path: `test-results/screens/${name}.png`, fullPage: true });

test("短线 / 中期 tabs: mid-horizon forecasts only under 中期 @mobile", async ({ page }, info) => {
  await page.goto("/predictions");
  await expect(page.getByTestId("horizon-tabs")).toContainText("短线");
  await expect(page.getByTestId("predictions-table")).toContainText("pred_nvda_20261201_1520_60m");
  await expect(page.getByTestId("row-pred_nvda_20261201_1630_close_5d")).toHaveCount(0);
  await page.getByTestId("horizon-tabs").getByText("中期").click();
  await expect(page.getByTestId("horizon-note")).toContainText("官方收盘价");
  await expect(page.getByTestId("horizon-note")).toContainText("不用于买卖信号");
  const row = page.getByTestId("row-pred_nvda_20261201_1630_close_5d");
  await expect(row).toContainText("5 个交易日（收盘）");
  await expect(page.getByTestId("row-pred_nvda_20261201_1630_close_1d")).toContainText("下 1 个交易日");
  await expect(page.getByTestId("predictions-table")).not.toContainText("pred_nvda_20261201_1520_60m");
  await page.getByLabel("目标").selectOption("close_1d");
  await page.getByRole("button", { name: "筛选" }).click();
  await expect(page).toHaveURL(/horizon=mid/);
  await expect(page.getByTestId("row-pred_nvda_20261201_1630_close_5d")).toHaveCount(0);
  await expect(page.getByTestId("row-pred_nvda_20261201_1630_close_1d")).toBeVisible();
  await page.screenshot(shot(`p5-horizon-${info.project.name}`));
});

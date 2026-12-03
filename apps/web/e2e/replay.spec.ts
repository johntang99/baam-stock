// Forecast replay stepper (prototype parity 6) on SYNTHETIC fixture data (虚构).
import { expect, test } from "@playwright/test";

const ID = "pred_nvda_20261201_1520_60m";

test("@mobile replay hides the outcome until step 5 and shows the path from step 4", async ({ page }) => {
  await page.goto("/replay");
  await page.getByTestId(`pick-${ID}`).getByRole("link").click();
  await expect(page).toHaveURL(new RegExp(`/replay/${ID}\\?step=1`));
  await expect(page.getByTestId("replay-step-1")).toBeVisible();
  await expect(page.getByTestId("replay-outcome")).toContainText("revealed at step 5");
  await expect(page.getByTestId("replay-facts")).toContainText("The forecast appears at step 2");
  await page.getByTestId("replay-next").click();
  await expect(page.getByTestId("replay-facts").getByTestId("prob-bars")).toBeVisible();
  await expect(page.getByTestId("fva-actual-line")).toHaveCount(0); // no path before the start
  await page.goto(`/replay/${ID}?step=4`);
  await expect(page.getByTestId("fva-actual-line")).toHaveCount(1);
  await expect(page.getByTestId("replay-outcome")).toContainText("revealed at step 5");
  await page.getByTestId("replay-next").click();
  await expect(page.getByTestId("replay-outcome")).toContainText("+0.24pp");
  await expect(page.getByTestId("replay-outcome")).toContainText("Hit");
  await expect(page.getByTestId("replay-locked")).toContainText("benchmark_version_id");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(page.viewportSize()!.width);
});

test("play advances through the steps", async ({ page }) => {
  await page.goto(`/replay/${ID}?step=5`);
  await page.getByTestId("replay-play").click();
  await expect(page).toHaveURL(/step=2/, { timeout: 5_000 });
  await expect(page).toHaveURL(/step=5/, { timeout: 10_000 });
});

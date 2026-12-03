// Monitor cards (prototype parity 5) on SYNTHETIC fixture data (虚构).
import { expect, test } from "@playwright/test";

test("@mobile monitor card: last close with sparkline, snapshot move, explanation, forecast status", async ({ page }) => {
  await page.goto("/");
  const nvda = page.getByTestId("card-NVDA");
  await expect(nvda.getByTestId("last-close")).toContainText("Official close");
  await expect(nvda.getByTestId("sparkline")).toHaveAttribute("aria-label", /total return over the last \d+ sessions/);
  await expect(nvda).toContainText("Regular");
  await expect(nvda).toContainText(/New catalyst|No new catalyst/);
  const fs = nvda.getByTestId("forecast-status");
  await expect(fs).toContainText("60-min");
  await expect(fs).toContainText("Next day");
  await expect(page.getByTestId("status-legend")).toContainText("Awaiting settlement");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(page.viewportSize()!.width);
});

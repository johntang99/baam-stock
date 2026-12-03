// Forecast detail page (prototype "short-term forecast" view): relative-performance chart with the forecast window,
// probability bars, threshold, interval, ticker / target navigation and history. SYNTHETIC fixture (fictional prices).
import { expect, test } from "@playwright/test";

const shot = (name: string) => ({ path: `test-results/screens/${name}.png`, fullPage: true });

test("mid-horizon forecast: chart, window, probabilities and interval @mobile", async ({ page }, info) => {
  await page.goto("/predictions/pred_nvda_20261201_1630_close_5d");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("NVDA · 5 trading days (close)");
  const chart = page.getByTestId("chart-card");
  await expect(chart.getByTestId("rel-chart")).toBeVisible();
  await expect(chart.getByTestId("rel-window")).toHaveCount(1);
  await expect(chart.getByTestId("rel-band")).toHaveCount(1); // p10-p90 at the window end
  await expect(chart).toContainText("window starts at the next official close");
  const bars = page.getByTestId("prob-bars");
  await expect(bars.getByTestId("prob-outperform")).toContainText("46%");
  await expect(bars.getByTestId("prob-outperform")).toContainText("✓");
  await expect(page.getByTestId("interval")).toContainText("+4.40pp");
  await expect(page.getByTestId("forecast-card")).toContainText("Model in validation");
  await expect(page.getByTestId("locked-inputs")).toContainText("benchmark_version_id");
  await chart.getByText("Table view", { exact: true }).click();
  await expect(chart.getByTestId("rel-table")).toContainText("(base)");
  await page.screenshot(shot(`forecast-detail-mid-${info.project.name}`));
});

test("target tabs switch between the horizons of the same stock", async ({ page }) => {
  await page.goto("/predictions/pred_nvda_20261201_1630_close_5d");
  const tabs = page.getByTestId("target-tabs");
  await expect(tabs.locator("a.active")).toHaveText("5 trading days (close)");
  await tabs.getByText("Next trading day (close)").click();
  await expect(page).toHaveURL(/pred_nvda_20261201_1630_close_1d$/);
  await expect(page.getByTestId("history")).toContainText("Next trading day (close)");
});

test("short-term forecast: daily context chart, hover reads a session, theme toggle", async ({ page }) => {
  await page.goto("/predictions/pred_nvda_20261201_1520_60m");
  const chart = page.getByTestId("chart-card");
  await expect(chart).toContainText("Daily context only");
  await expect(chart.getByTestId("rel-window")).toHaveCount(0);
  const svg = chart.getByTestId("rel-chart");
  await svg.scrollIntoViewIfNeeded();
  const box = (await svg.boundingBox())!;
  await page.mouse.move(box.x + box.width * 0.5, box.y + box.height / 2);
  await expect(chart.getByRole("status")).toContainText("close");
  await expect(chart.getByRole("status")).toContainText("relative");
  await page.getByTestId("theme-toggle").click(); // auto -> light
  await page.getByTestId("theme-toggle").click(); // light -> dark
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.screenshot(shot("forecast-detail-short-dark"));
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark"); // stored per browser
});

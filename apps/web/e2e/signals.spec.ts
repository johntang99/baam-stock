// DP 6.09 · signals board (contract-1.1). SYNTHETIC fixture (fictional): an example definition in paper trading.
import { expect, test } from "@playwright/test";

const shot = (name: string) => ({ path: `test-results/screens/${name}.png`, fullPage: true });

test("signals board: definition, backtest gate, paper clock, positions and reasons @mobile", async ({ page }, info) => {
  await page.goto("/admin/signals");
  await expect(page.getByTestId("signals-note")).toContainText("no orders are ever sent");
  const d = page.getByTestId("sigdef-close5d_relative_example");
  await expect(d.getByTestId("sigdef-status")).toHaveText("In paper trading");
  await expect(d.getByTestId("sigdef-rules")).toContainText("with an offsetting peer basket position");
  await expect(d.getByTestId("backtest-gate")).toContainText("Pass");
  await expect(d.getByTestId("backtest-gate")).toContainText("out of sample 1984 trading days");
  await expect(d.getByTestId("paper-clock")).toContainText("25 / 63");
  await expect(d.getByTestId("paper-deviation")).toContainText("No significant deviation");
  await expect(d.getByTestId("equity-backtest").getByRole("img")).toHaveAccessibleName(/Backtest equity/);
  await expect(d.getByTestId("positions")).toContainText("stop");
  await expect(d.getByTestId("signal-sec_avgo")).toContainText("new_event");
  await expect(d.getByTestId("signal-sec_nvda")).toContainText("Enter long");
  await d.getByTestId("equity-paper-table").locator("summary").click();
  await expect(d.getByTestId("equity-paper-table").locator("tbody tr")).toHaveCount(25);
  await page.screenshot(shot(`p6-signals-${info.project.name}`));
});

test("viewers cannot open the signals board", async ({ page, context, baseURL }) => {
  await context.addCookies([{ name: "fixture_role", value: "viewer", url: baseURL! }]);
  await page.goto("/admin/signals");
  await expect(page.getByTestId("state-error")).toContainText("No access");
});

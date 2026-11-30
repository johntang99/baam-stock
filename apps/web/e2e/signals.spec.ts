// DP 6.09 · signals board (contract-1.1). SYNTHETIC fixture (虚构): an example definition in paper trading.
import { expect, test } from "@playwright/test";

const shot = (name: string) => ({ path: `test-results/screens/${name}.png`, fullPage: true });

test("signals board: definition, backtest gate, paper clock, positions and reasons @mobile", async ({ page }, info) => {
  await page.goto("/admin/signals");
  await expect(page.getByTestId("signals-note")).toContainText("不发送任何订单");
  const d = page.getByTestId("sigdef-close5d_relative_example");
  await expect(d.getByTestId("sigdef-status")).toHaveText("模拟盘中");
  await expect(d.getByTestId("sigdef-rules")).toContainText("同时反向持有同行篮子");
  await expect(d.getByTestId("backtest-gate")).toContainText("达标");
  await expect(d.getByTestId("backtest-gate")).toContainText("样本外 1984 个交易日");
  await expect(d.getByTestId("paper-clock")).toContainText("25 / 63");
  await expect(d.getByTestId("paper-deviation")).toContainText("无显著偏离");
  await expect(d.getByTestId("equity-backtest").getByRole("img")).toHaveAccessibleName(/回测净值/);
  await expect(d.getByTestId("positions")).toContainText("stop");
  await expect(d.getByTestId("signal-sec_avgo")).toContainText("new_event");
  await expect(d.getByTestId("signal-sec_nvda")).toContainText("入场 做多");
  await d.getByTestId("equity-paper-table").locator("summary").click();
  await expect(d.getByTestId("equity-paper-table").locator("tbody tr")).toHaveCount(25);
  await page.screenshot(shot(`p6-signals-${info.project.name}`));
});

test("viewers cannot open the signals board", async ({ page, context, baseURL }) => {
  await context.addCookies([{ name: "fixture_role", value: "viewer", url: baseURL! }]);
  await page.goto("/admin/signals");
  await expect(page.getByTestId("state-error")).toContainText("没有权限");
});

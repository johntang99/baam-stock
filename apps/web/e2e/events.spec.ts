// DP 2.17-2.18 pages: approval and closing are separate milestones (AC-44); the event question and the
// conditional forecast show their rules and status (AC-43, AC-45). SYNTHETIC fixture deal (虚构).
import { expect, test } from "@playwright/test";

const shot = (name: string) => ({ path: `test-results/screens/${name}.png`, fullPage: true });

test("AC-44: regulatory clearance and closing are two milestones", async ({ page }) => {
  await page.goto("/events/evt_fixture_deal_001");
  const list = page.getByTestId("milestones");
  const clearance = list.locator('[data-milestone="regulatory_clearance"]');
  const closing = list.locator('[data-milestone="closing"]');
  await expect(clearance).toContainText("已获监管批准");
  await expect(clearance).toHaveAttribute("data-status", "occurred");
  await expect(closing).toContainText("完成交割");
  await expect(closing).toHaveAttribute("data-status", "scheduled");
  await expect(closing).toContainText("预计");
  await expect(page.getByTestId("clearance-note")).toContainText("不等于已完成交割");
  await page.screenshot(shot("event-deal-milestones"));
});

test("AC-43 / AC-45: event question and conditional forecast", async ({ page }) => {
  await page.goto("/predictions/pred_fixture_deal_close");
  const q = page.getByTestId("event-question");
  await expect(q).toContainText("是否完成交割");
  await expect(q).toContainText("company_8k");
  await expect(q).toContainText("截止前无公开确认");
  await page.goto("/predictions/pred_fixture_deal_terminated");
  await expect(page.getByText("等待触发")).toBeVisible();
  await expect(page.getByTestId("event-question")).toContainText("若 确认终止");
  await expect(page.getByTestId("event-question")).toContainText("不计入命中率");
  await page.screenshot(shot("prediction-conditional"));
});

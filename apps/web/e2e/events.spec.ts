// DP 2.17-2.18 pages: approval and closing are separate milestones (AC-44); the event question and the
// conditional forecast show their rules and status (AC-43, AC-45). SYNTHETIC fixture deal (fictional).
import { expect, test } from "@playwright/test";

const shot = (name: string) => ({ path: `test-results/screens/${name}.png`, fullPage: true });

test("AC-44: regulatory clearance and closing are two milestones", async ({ page }) => {
  await page.goto("/events/evt_fixture_deal_001");
  const list = page.getByTestId("milestones");
  const clearance = list.locator('[data-milestone="regulatory_clearance"]');
  const closing = list.locator('[data-milestone="closing"]');
  await expect(clearance).toContainText("Regulatory clearance");
  await expect(clearance).toHaveAttribute("data-status", "occurred");
  await expect(closing).toContainText("Closing");
  await expect(closing).toHaveAttribute("data-status", "scheduled");
  await expect(closing).toContainText("Scheduled");
  await expect(page.getByTestId("clearance-note")).toContainText("is not the same as closing");
  await page.screenshot(shot("event-deal-milestones"));
});

test("AC-43 / AC-45: event question and conditional forecast", async ({ page }) => {
  await page.goto("/predictions/pred_fixture_deal_close");
  const q = page.getByTestId("event-question");
  await expect(q).toContainText("Will the deal close");
  await expect(q).toContainText("company_8k");
  await expect(q).toContainText("No public confirmation before the deadline");
  await page.goto("/predictions/pred_fixture_deal_terminated");
  await expect(page.getByText("Awaiting trigger")).toBeVisible();
  await expect(page.getByTestId("event-question")).toContainText("If Termination confirmed");
  await expect(page.getByTestId("event-question")).toContainText("excluded from the hit rate");
  await page.screenshot(shot("prediction-conditional"));
});

// Event detail page (prototype parity 4) on SYNTHETIC fixture data (虚构).
import { expect, test } from "@playwright/test";

test("@mobile deal event: timeline, outcome question, resolution rule, conditional forecast, analogues, cross-industry", async ({ page }) => {
  await page.goto("/events/evt_fixture_deal_001");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("deal:co_nvda");
  await expect(page.getByTestId("milestones").locator("li")).toHaveCount(3);
  const outcome = page.getByTestId("outcome-card");
  await expect(outcome).toContainText("Will the deal close before 2026-12-31");
  await expect(outcome).toContainText("No public confirmation before the deadline");
  await expect(outcome).toContainText("no probabilities are shown");
  await expect(page.getByTestId("resolution-card")).toContainText("Closing");
  const cond = page.getByTestId("conditional-card");
  await expect(cond).toContainText("Awaiting trigger");
  await expect(cond.getByTestId("prob-bars")).toBeVisible();
  await expect(page.getByTestId("securities-card").getByRole("link", { name: "AMD" })).toBeVisible();
  const nvda = page.getByTestId("analysis-sec_nvda");
  await expect(nvda.getByTestId("analogues-sec_nvda")).toContainText("n = 11");
  await expect(nvda.getByTestId("analogues-sec_nvda")).toContainText("+0.6pp");
  await expect(nvda.getByTestId("impact-sec_nvda")).toContainText("Direct exposure");
  const amd = page.getByTestId("analysis-sec_amd");
  await expect(amd.getByTestId("analogues-sec_amd")).toContainText("Not enough historical cases");
  await expect(amd.getByTestId("impact-sec_amd")).toContainText("Indirect exposure");
  await expect(page.getByTestId("versions-table").locator("tbody tr")).toHaveCount(2);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(page.viewportSize()!.width);
});

test("policy event lists its linked stock forecasts", async ({ page }) => {
  await page.goto("/events/evt_policy_export_demo_001");
  await expect(page.getByTestId("linked-predictions").locator("li").first()).toContainText("NVDA");
});

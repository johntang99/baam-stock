// DP 2.20 docket milestone candidates (AC-47): a reviewer confirms before anything becomes a milestone.
// SYNTHETIC fixture case (fictional).
import { expect, test } from "@playwright/test";

test("researcher sees candidates but cannot review", async ({ page }) => {
  await page.goto("/ops/milestones");
  await expect(page.getByTestId("cand-mcand_fixture_1")).toContainText("Court order");
  await expect(page.getByTestId("review-mcand_fixture_1")).toHaveCount(0);
});

test("reviewer confirms one candidate and rejects another", async ({ page, context, baseURL }) => {
  await context.addCookies([{ name: "fixture_role", value: "reviewer", url: baseURL! }]);
  await page.goto("/events/evt_fixture_case_001");
  await expect(page.getByText("No milestones yet")).toBeVisible(); // nothing written before review
  await page.goto("/ops/milestones");
  const order = page.getByTestId("review-mcand_fixture_1");
  await order.getByRole("button", { name: "Confirm" }).click();
  await expect(page.getByTestId("cand-mcand_fixture_1")).toHaveCount(0); // left the pending list
  const verdict = page.getByTestId("review-mcand_fixture_2");
  await verdict.getByRole("button", { name: "Reject" }).click();
  await expect(verdict.getByRole("alert")).toContainText("note");
  await verdict.getByLabel("Note").fill("Mislabelled: not a verdict (synthetic review)");
  await verdict.getByRole("button", { name: "Reject" }).click();
  await expect(page.getByText("No candidates pending review")).toBeVisible();
  await page.goto("/ops/milestones?all=1");
  await expect(page.getByTestId("cand-mcand_fixture_1")).toHaveAttribute("data-status", "accepted");
  await expect(page.getByTestId("cand-mcand_fixture_2")).toHaveAttribute("data-status", "rejected");
  await page.goto("/events/evt_fixture_case_001");
  await expect(page.getByTestId("milestones").locator('[data-milestone="order"]')).toHaveAttribute("data-status", "occurred");
  await page.screenshot({ path: "test-results/screens/milestone-review.png", fullPage: true });
});

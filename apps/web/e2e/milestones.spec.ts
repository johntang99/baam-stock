// DP 2.20 docket milestone candidates (AC-47): a reviewer confirms before anything becomes a milestone.
// SYNTHETIC fixture case (虚构).
import { expect, test } from "@playwright/test";

test("researcher sees candidates but cannot review", async ({ page }) => {
  await page.goto("/ops/milestones");
  await expect(page.getByTestId("cand-mcand_fixture_1")).toContainText("法院命令");
  await expect(page.getByTestId("review-mcand_fixture_1")).toHaveCount(0);
});

test("reviewer confirms one candidate and rejects another", async ({ page, context, baseURL }) => {
  await context.addCookies([{ name: "fixture_role", value: "reviewer", url: baseURL! }]);
  await page.goto("/events/evt_fixture_case_001");
  await expect(page.getByText("暂无里程碑")).toBeVisible(); // nothing written before review
  await page.goto("/ops/milestones");
  const order = page.getByTestId("review-mcand_fixture_1");
  await order.getByRole("button", { name: "确认" }).click();
  await expect(page.getByTestId("cand-mcand_fixture_1")).toHaveCount(0); // left the pending list
  const verdict = page.getByTestId("review-mcand_fixture_2");
  await verdict.getByRole("button", { name: "拒绝" }).click();
  await expect(verdict.getByRole("alert")).toContainText("note");
  await verdict.getByLabel("说明").fill("误标：并非裁决（合成审核）");
  await verdict.getByRole("button", { name: "拒绝" }).click();
  await expect(page.getByText("没有待审核的候选")).toBeVisible();
  await page.goto("/ops/milestones?all=1");
  await expect(page.getByTestId("cand-mcand_fixture_1")).toHaveAttribute("data-status", "accepted");
  await expect(page.getByTestId("cand-mcand_fixture_2")).toHaveAttribute("data-status", "rejected");
  await page.goto("/events/evt_fixture_case_001");
  await expect(page.getByTestId("milestones").locator('[data-milestone="order"]')).toHaveAttribute("data-status", "occurred");
  await page.screenshot({ path: "test-results/screens/milestone-review.png", fullPage: true });
});

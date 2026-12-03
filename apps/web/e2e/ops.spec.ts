// Operations pages (DP 2.12; AC-36 page side). SYNTHETIC fixture data.
import { expect, test } from "@playwright/test";

test("sources page shows status, last success and errors", async ({ page }) => {
  await page.goto("/ops/sources");
  await expect(page.getByTestId("source-src_sec_edgar")).toHaveAttribute("data-status", "down");
  await expect(page.getByTestId("source-src_sec_edgar")).toContainText("source unreachable");
  await expect(page.getByTestId("source-src_federal_register")).toContainText("Degraded");
  await page.screenshot({ path: "test-results/screens/ops-sources.png", fullPage: true });
});

test("alerts can be acknowledged once, with who and when", async ({ page }) => {
  await page.goto("/ops/jobs");
  const row = page.getByTestId("alert-alert_FIXTURE1");
  await expect(row).toContainText("critical");
  await page.getByTestId("ack-alert_FIXTURE1").click();
  await expect(row.getByTestId("acked")).toContainText("fixture-researcher");
  await expect(page.getByTestId("alert-alert_FIXTURE4")).toHaveCount(0); // resolved alerts hidden by default
  await page.goto("/ops/jobs?alerts=all");
  await expect(page.getByTestId("alert-alert_FIXTURE4")).toContainText("fixture-researcher");
  await page.screenshot({ path: "test-results/screens/ops-alerts.png", fullPage: true });
});

test("dead jobs: only admin can requeue", async ({ page, context, baseURL }) => {
  await page.goto("/ops/jobs?status=dead");
  await expect(page.getByTestId("jobs-table")).toContainText("job_FIXTURE_C");
  await expect(page.getByTestId("requeue-job_FIXTURE_C")).toHaveCount(0);
  expect((await page.request.post("/api/ops/jobs/job_FIXTURE_C/requeue")).status()).toBe(403);
  await context.addCookies([{ name: "fixture_role", value: "admin", url: baseURL! }]);
  await page.reload();
  await page.getByTestId("requeue-job_FIXTURE_C").click();
  await expect(page.getByTestId("state-empty")).toBeVisible(); // no dead jobs left
  await page.goto("/ops/jobs?status=queued");
  await expect(page.getByTestId("jobs-table")).toContainText("requeued by fixture-admin");
});

test("viewer cannot open the ops pages", async ({ page, context, baseURL }) => {
  await context.addCookies([{ name: "fixture_role", value: "viewer", url: baseURL! }]);
  for (const p of ["/ops/sources", "/ops/jobs"]) {
    await page.goto(p);
    await expect(page.getByTestId("state-error")).toContainText("No access");
  }
  expect((await page.request.post("/api/ops/alerts/alert_FIXTURE2/ack")).status()).toBe(403);
});

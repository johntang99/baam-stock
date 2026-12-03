// Training back office (DP 3.01-3.07; AC-19..AC-22 page side). SYNTHETIC fixture data (fictional).
import { expect, test } from "@playwright/test";

const LIVE = "mdl_fx_regular_60m_market_logit_v3";
const SHADOW_FAIL = "mdl_fx_regular_60m_market_event_logit_v1";
const SHADOW_READY = "mdl_fx_regular_60m_market_event_logit_v2";
const CANDIDATE = "mdl_fx_regular_60m_market_sector_company_v1";

test("viewers cannot open the back office or its API", async ({ page, context, baseURL }) => {
  await context.addCookies([{ name: "fixture_role", value: "viewer", url: baseURL! }]);
  for (const p of ["/admin", "/admin/runs", "/admin/evaluations/eval_fx_ex83_event_v1_vs_live_v3", "/admin/approvals"]) {
    await page.goto(p);
    await expect(page.getByTestId("state-error")).toContainText("No access");
  }
  expect((await page.request.get("/api/admin/training-runs")).status()).toBe(403);
  expect((await page.request.post(`/api/admin/models/${SHADOW_READY}/submit`, { data: {} })).status()).toBe(403);
});

test("overview, training runs and a manual training request", async ({ page }) => {
  await page.goto("/admin");
  await expect(page.getByTestId("live-regular_60m")).toContainText("mdl_fx_regular_60m_"); // the lifecycle test may change which one
  await page.getByTestId("admin-nav").getByText("Training runs").click();
  await expect(page.getByTestId("runs-table")).toContainText("the train split needs at least two label classes");
  await page.getByTestId("train-recipe").selectOption("market_sector_company");
  await page.getByTestId("train-submit").click();
  await expect(page.getByTestId("train-msg")).toContainText("Queued job_fx_train_");
  await page.goto("/admin/runs/tr_fx_event_v2");
  await expect(page.getByTestId("run-metrics")).toContainText("brier_skill_score");
  await expect(page.getByTestId("run-models")).toContainText(SHADOW_READY);
});

test("dataset versions compare row by row", async ({ page }) => {
  await page.goto("/admin/datasets");
  await page.getByTestId("compare-ds_fx_regular_60m_20261206_v1").click();
  await expect(page.getByTestId("diff-added")).toContainText("1,872");
  await expect(page.getByTestId("diff-corrected")).toContainText("3");
  await expect(page.getByTestId("diff-filtered")).toContainText("12");
  await expect(page.getByTestId("diff-reasons")).toContainText("no_sync_start_quote");
  await expect(page.getByTestId("diff-splits")).toContainText("2026-07-02..2026-12-04");
  await expect(page.getByTestId("diff-samples")).toContainText("relative_return_pp");
  await page.screenshot({ path: "test-results/screens/admin-dataset-diff.png", fullPage: true });
});

test("parameter comparison shows the company offsets", async ({ page }) => {
  await page.goto(`/admin/models?a=${LIVE}&b=${CANDIDATE}`);
  await expect(page.getByTestId(`params-${LIVE}`)).toContainText("Market only");
  await expect(page.getByTestId(`params-${CANDIDATE}`).getByTestId("offsets")).toContainText("grp_company_sec_amd");
});

test("@mobile AC-19 fictional case: common coverage, failed conditions in words, calibration and confusion", async ({ page }) => {
  await page.goto("/admin/evaluations/eval_fx_ex83_event_v1_vs_live_v3");
  await expect(page.getByTestId("gate")).toContainText("Fail");
  await expect(page.getByTestId("cond-coverage_drop_gt_10pp")).toContainText("Coverage dropped more than 10pp vs comparator");
  await expect(page.getByTestId("cond-holdout_days_lt_60")).toContainText("Fewer than 60 independent trading days in holdout");
  await expect(page.getByTestId("cond-brier_ci_upper_not_below_0")).toBeVisible();
  await expect(page.getByTestId("coverage")).toContainText("Eligible 200");
  await expect(page.getByTestId("coverage")).toContainText("common 100");
  await expect(page.getByTestId("metric-brier")).toContainText("[-0.0190, 0.0050]");
  await expect(page.getByTestId("reliability-outperform")).toBeVisible();
  await page.getByText("Table view", { exact: true }).click();
  await expect(page.getByTestId("reliability-table")).toContainText("Candidate");
  await expect(page.getByTestId("confusion-candidate")).toContainText("21");
  await expect(page.getByTestId("groups-table")).toContainText("security:sec_amd");
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
  await page.screenshot({ path: `test-results/screens/admin-evaluation-${page.viewportSize()?.width}.png`, fullPage: true });
});

test.describe.serial("lifecycle", () => {
  test("shadow progress; a model under 20 sessions or failing the gate cannot be submitted", async ({ page }) => {
    await page.goto("/admin/shadow");
    await expect(page.getByTestId(`shadow-${SHADOW_FAIL}`)).toContainText("9 / 20");
    await expect(page.getByTestId(`shadow-${SHADOW_FAIL}`)).toContainText("Not complete");
    await expect(page.getByTestId(`shadow-${SHADOW_READY}`)).toContainText("22 / 20");
    if (await page.getByTestId(`enter-shadow-${CANDIDATE}-form`).count()) await page.getByTestId(`enter-shadow-${CANDIDATE}`).click();
    await expect(page.getByTestId("shadow-table")).toContainText(CANDIDATE);
    await page.goto("/admin/approvals");
    await page.getByTestId(`submit-${SHADOW_FAIL}`).click();
    await expect(page.getByTestId(`submit-${SHADOW_FAIL}-error`)).toContainText("gate not passed");
  });

  test("AC-20..22 page side: submit, approve with a note by a reviewer, roll back with a reason", async ({ page, context, baseURL }) => {
    await page.goto("/admin/approvals");
    await page.getByTestId(`submit-${SHADOW_READY}`).click();
    await expect(page.getByTestId(`pending-${SHADOW_READY}`)).toContainText("fixture-researcher");
    await expect(page.getByTestId(`approve-${SHADOW_READY}`)).toHaveCount(0); // researchers cannot approve
    await context.addCookies([{ name: "fixture_role", value: "reviewer", url: baseURL! }]);
    await page.reload();
    await page.getByTestId(`approve-${SHADOW_READY}-note`).fill("holdout 64 days + shadow 22 days passed (synthetic)");
    await page.getByTestId(`approve-${SHADOW_READY}`).click();
    const active = page.getByTestId("deployments").locator("tr", { hasText: "active" });
    await expect(active).toContainText(SHADOW_READY);
    await expect(active).toContainText(LIVE); // from the previous live model
    await page.screenshot({ path: "test-results/screens/admin-approved.png", fullPage: true });
    const depId = (await active.getAttribute("data-testid"))!.replace("dep-", "");
    await page.getByTestId(`rollback-${depId}-note`).fill("Degraded after go-live, rolling back (synthetic)");
    await page.getByTestId(`rollback-${depId}`).click();
    await expect(page.getByTestId(`dep-${depId}`)).toContainText("rolled_back");
    await expect(page.getByTestId("deployments").locator("tr", { hasText: "active" })).toContainText(`${SHADOW_READY} → ${LIVE}`);
    await expect(page.getByTestId("review-log")).toContainText("Roll back");
    await page.goto("/admin");
    await expect(page.getByTestId("live-regular_60m")).toContainText(LIVE);
  });
});

test("AC-28 (P3) validation overview for regular_60m_move: coverage and width together, Interval too wide when > 20 % wider than har_vol", async ({ page }) => {
  await page.goto("/admin/evaluations/eval_fx_move_gbdt_v2_vs_v1");
  await expect(page.getByTestId("metric-interval_coverage_p80")).toContainText("81.2%");
  await expect(page.getByTestId("metric-interval_width_p80")).toContainText("1.620");
  await expect(page.getByTestId("metric-interval_coverage_p90")).toBeVisible();
  await expect(page.getByTestId("metric-interval_width_p90")).toBeVisible();
  await expect(page.getByTestId("interval-width-flag")).toContainText("26.6%");
  await expect(page.getByTestId("interval-width-flag")).toContainText("Interval too wide");
  await expect(page.getByTestId("metric-brier")).toHaveCount(0); // direction metrics are not shown for the move target
});

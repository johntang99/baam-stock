// Onboarding stages 1-5 (DP 2.09-2.10, 2.15; AC-32 page side) and 6-8 (DP 3.08-3.09; AC-33 page side). SYNTHETIC
// fixture flow.
import { expect, test } from "@playwright/test";

test("TSM: draft -> profile review -> blocked by D-35 -> admin waiver (audited) -> data_validated", async ({ page, context, baseURL }) => {
  await page.goto("/ops/onboarding");
  await page.getByLabel("代码").fill("tsm");
  await page.getByLabel("目标层级").selectOption("batch2");
  await page.getByRole("button", { name: "新建接入" }).click();
  await page.waitForURL(/\/ops\/onboarding\/onb_/);
  await expect(page.getByTestId("onboarding-stage")).toHaveText("② 档案审核");
  await expect(page.getByTestId("item-identifiers")).toHaveAttribute("data-status", "done");
  await expect(page.getByTestId("profile-review")).toContainText("Our largest customers");

  await page.getByTestId("approve-profile").click();
  await expect(page.getByTestId("item-profile")).toHaveAttribute("data-status", "done");
  await page.getByTestId("advance").click();
  await expect(page.getByTestId("onboarding-stage")).toHaveText("受阻");
  await expect(page.getByTestId("blocked-reason")).toContainText("新闻时间精度已知 81% < 90%");
  const rep = page.getByTestId("backfill-report");
  for (const k of ["分钟行情年数", "覆盖率", "合格报价率", "同步成功率", "新闻时间精度已知"]) await expect(rep).toContainText(k);
  await expect(page.getByTestId("waive-news_time")).toHaveCount(0); // researcher: no waiver buttons
  await page.screenshot({ path: "test-results/screens/onboarding-blocked.png", fullPage: true });

  // a researcher cannot waive through the API either
  const id = page.url().split("/").pop()!;
  const denied = await page.request.post(`/api/ops/onboarding/${id}/waive-item`, { data: { item: "news_time", reason: "x" } });
  expect(denied.status()).toBe(403);

  await context.addCookies([{ name: "fixture_role", value: "admin", url: baseURL! }]);
  await page.reload();
  await page.getByLabel("原因").fill("synthetic test: accepted");
  await page.getByTestId("waive-news_time").click();
  await expect(page.getByTestId("item-news_time")).toHaveAttribute("data-status", "waived");
  await page.getByTestId("waive-llm_spotcheck").click();
  await expect(page.getByTestId("audit")).toContainText("item_waived · fixture-admin · news_time");
  await expect(page.getByTestId("audit")).toContainText("原因：synthetic test: accepted");
  await page.getByTestId("unblock").click();
  await expect(page.getByTestId("onboarding-stage")).toHaveText("⑤ 数据校验");
  await page.screenshot({ path: "test-results/screens/onboarding-validated.png", fullPage: true });

  // stages 6-7: the pool trains market + sector layers; shadow waits for 20 sessions of TSM itself
  await page.getByTestId("advance").click();
  await expect(page.getByTestId("onboarding-stage")).toHaveText("⑦ 影子");
  await expect(page.getByTestId("item-dataset")).toHaveAttribute("data-status", "done");
  await expect(page.getByTestId("item-model_eval")).toHaveAttribute("data-status", "done");
  await expect(page.getByTestId("onb-policy")).toContainText("market_sector_only");
  await expect(page.getByTestId("onb-models")).toContainText("mdl_fx_onb_tsm_market_sector_v1");
  await expect(page.getByTestId("onb-company-score")).toContainText("n = 790");
  await expect(page.getByTestId("onb-shadow")).toContainText("0 / 20 个交易日 · 未满，不能提交审批");
  await expect(page.getByTestId("onb-offset")).toContainText("候选");
  await expect(page.getByTestId("onb-approval")).toContainText("另一位 reviewer");
});

test("@mobile MRVL finished: shadow 22 / 20, company offset off, approved by a reviewer, active", async ({ page }) => {
  await page.goto("/ops/onboarding");
  await page.getByRole("link", { name: /MRVL/ }).first().click();
  await expect(page.getByTestId("onboarding-stage")).toHaveText("⑧ 上线");
  await expect(page.getByTestId("onb-shadow")).toContainText("22 / 20 个交易日 · 已满");
  await expect(page.getByTestId("onb-offset")).toContainText("未启用：company_offset_holdout_not_improved");
  await expect(page.getByTestId("onb-approval")).toContainText("已上线");
  await expect(page.getByTestId("onb-approval")).toContainText("fixture-reviewer");
  await expect(page.getByTestId("onb-holdout")).toContainText("达标");
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
  await page.screenshot({ path: `test-results/screens/onboarding-mrvl-active-${page.viewportSize()?.width}.png`, fullPage: true });
});

test("viewer cannot open onboarding", async ({ page, context, baseURL }) => {
  await context.addCookies([{ name: "fixture_role", value: "viewer", url: baseURL! }]);
  await page.goto("/ops/onboarding");
  await expect(page.getByTestId("state-error")).toContainText("没有权限");
  const r = await page.request.post("/api/ops/onboarding", { data: { ticker: "SYNX", target_tier: "batch2" } });
  expect(r.status()).toBe(403);
});

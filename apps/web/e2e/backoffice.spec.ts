// Back office (DP 3.10-3.13, 3.15; AC-31 page side, AC-55 page side). SYNTHETIC fixture data (虚构): the 10:00 slot's
// forecasts turned overconfident; a drift check fired and a recalibration candidate waits in shadow.
import { expect, test } from "@playwright/test";

const shot = (name: string) => ({ path: `test-results/screens/${name}.png`, fullPage: true });

test("viewers cannot open the back office pages or their APIs", async ({ page, context, baseURL }) => {
  await context.addCookies([{ name: "fixture_role", value: "viewer", url: baseURL! }]);
  for (const p of ["/admin/fva", "/admin/access", "/admin/audit"]) {
    await page.goto(p);
    await expect(page.getByTestId("state-error")).toContainText("没有权限");
  }
  expect((await page.request.get("/api/admin/fva")).status()).toBe(403);
  expect((await page.request.post("/api/admin/reviews/erq_fx_1/tag", { data: { cause: "news_missed" } })).status()).toBe(403);
  expect((await page.request.post("/api/admin/access/invitations", { data: { email: "x@example.test" } })).status()).toBe(403);
});

test("AC-55 预测对照: the 10:00 slot stands out, drift fired, recalibration only in shadow @mobile", async ({ page }, info) => {
  await page.goto("/admin/fva");
  await expect(page.getByTestId("fva-flags")).toContainText("10:00");
  await expect(page.getByTestId("fva-flag-slot-s1000")).toHaveCount(2); // calibration gap + residual bias
  await expect(page.getByTestId("slotcal-s1000-flag")).toBeVisible();
  await expect(page.getByTestId("slotcal-s1130-flag")).toHaveCount(0);
  await expect(page.getByTestId("slotcal-s1000").getByRole("img")).toHaveAccessibleName(/10:00 槽位校准曲线/);
  await expect(page.getByTestId("flag-slot-s1000-residual_bias")).toBeVisible();
  await expect(page.getByTestId("group-slot-s1000")).toContainText("[0.071, 0.262]");
  await expect(page.getByTestId("drift-result")).toHaveText("漂移");
  await expect(page.getByTestId("drift-slot-s1000")).toContainText("恶化");
  await expect(page.getByTestId("drift-slot-s1130")).not.toContainText("恶化");
  await expect(page.getByTestId("drift-recal")).toContainText("mdl_fx_regular_60m_recal_v1");
  await expect(page.getByTestId("drift-recal")).toContainText("线上模型不变");
  await page.getByTestId("slot-calibration-table").locator("summary").click();
  await expect(page.getByTestId("slot-calibration-table")).toContainText("78%");
  await page.screenshot(shot(`ac55-fva-${info.project.name}`));
  await page.getByTestId("fva-target").getByText("预期波动").click();
  await expect(page.getByTestId("fva-flags")).toHaveCount(0);
  await expect(page.getByTestId("drift-result")).toHaveText("正常");
});

test("review queue: tag a large miss; 'other' needs a note", async ({ page }) => {
  await page.goto("/admin/fva");
  const item = page.getByTestId("review-erq_fx_1");
  await expect(item).toContainText("高置信度未命中");
  await item.getByTestId("tag-erq_fx_1-cause").selectOption("other");
  await item.getByTestId("tag-erq_fx_1").click();
  await expect(item.getByTestId("tag-erq_fx_1-error")).toContainText("needs a note");
  await item.getByTestId("tag-erq_fx_1-cause").selectOption("news_missed");
  await item.getByTestId("tag-erq_fx_1-follow").selectOption("data_fix");
  await item.getByTestId("tag-erq_fx_1-note").fill("开盘前公告未采集（synthetic）");
  await item.getByTestId("tag-erq_fx_1").click();
  await expect(item.getByTestId("review-erq_fx_1-tag")).toContainText("新闻漏抓");
  await expect(item.getByTestId("review-erq_fx_1-tag")).toContainText("数据修复");
  await page.goto("/admin/audit");
  await expect(page.getByTestId("audit-trail")).toContainText("error_review_tagged");
});

test("AC-31 visibility levels: a reviewer opens only passing slices; below the target's level is refused", async ({ page, context, baseURL }) => {
  await context.addCookies([{ name: "fixture_role", value: "reviewer", url: baseURL! }]);
  await page.goto("/admin/access");
  const row = page.getByTestId("levels").locator("li").filter({ hasText: "regular_60m ·" }).first();
  await expect(row).toContainText("该目标需要 层级 v2");
  await expect(row).toContainText("通过切片 sec_nvda|midday|no_news");
  const form = row.locator("form");
  const id = (await form.getAttribute("data-testid"))!.replace(/-form$/, "");
  await row.getByTestId(`${id}-level`).selectOption("selected_v1");
  await row.getByTestId(`${id}-note`).fill("try v1");
  await row.getByTestId(id).click();
  await expect(row.getByTestId(`${id}-error`)).toContainText("audience_below_target_level");
  await row.getByTestId(`${id}-level`).selectOption("selected_v2");
  await row.getByTestId(`${id}-slice-sec_nvda|midday|no_news`).check();
  await row.getByTestId(`${id}-note`).fill("NVDA 午盘无新闻切片评估通过（synthetic）");
  await row.getByTestId(id).click();
  const opened = page.getByTestId("levels").locator("li").filter({ hasText: "开放切片 sec_nvda|midday|no_news" });
  await expect(opened.first()).toBeVisible();
  await expect(opened.first()).toContainText("层级 v2");
  await expect(page.getByText("账号与邀请只有管理员")).toBeVisible(); // reviewers do not manage accounts
});

test("accounts are invitation only; an admin invites, changes and revokes @mobile", async ({ page, context, baseURL }, info) => {
  await context.addCookies([{ name: "fixture_role", value: "admin", url: baseURL! }]);
  await page.goto("/admin/access");
  const email = `new.${info.project.name}@example.test`;
  await page.getByTestId("invite-email").fill(email);
  await page.getByTestId("invite-audience").selectOption("selected_v2");
  await page.getByTestId("invite-submit").click();
  await expect(page.getByTestId(`inv-${email}`)).toContainText("待接受");
  await page.getByTestId("invite-email").fill(email);
  await page.getByTestId("invite-submit").click();
  await expect(page.getByTestId("invite-error")).toContainText("already exists");
  const g = page.getByTestId("grant-fixture-viewer");
  await g.getByTestId("access-fixture-viewer-reason").fill("离开项目（synthetic）");
  await g.getByTestId("access-fixture-viewer-revoke").click();
  await expect(page.getByTestId("grant-fixture-viewer")).toContainText("已撤销");
  await expect(page.getByTestId("grant-fixture-admin")).toHaveCount(0); // never one's own row with controls
  await page.screenshot(shot(`ac31-access-${info.project.name}`));
});

test("审计与合规: latest compliance run, past findings and the audit trail", async ({ page }) => {
  await page.goto("/admin/audit");
  await expect(page.getByTestId("compliance-status")).toHaveText("全部通过");
  await expect(page.getByTestId("check-restricted_cited_in_viewer_content")).toContainText("检查 182 项");
  await expect(page.getByTestId("finding-dv_fx_news_17")).toContainText("licensed_internal");
  await expect(page.getByTestId("audit-trail")).toContainText("compliance_run");
  await expect(page.getByTestId("audit-trail")).toContainText("模型审批");
});

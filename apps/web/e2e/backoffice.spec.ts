// Back office (DP 3.10-3.13, 3.15; AC-31 page side, AC-55 page side). SYNTHETIC fixture data (fictional): the 10:00 slot's
// forecasts turned overconfident; a drift check fired and a recalibration candidate waits in shadow.
import { expect, test } from "@playwright/test";

const shot = (name: string) => ({ path: `test-results/screens/${name}.png`, fullPage: true });

test("viewers cannot open the back office pages or their APIs", async ({ page, context, baseURL }) => {
  await context.addCookies([{ name: "fixture_role", value: "viewer", url: baseURL! }]);
  for (const p of ["/admin/fva", "/admin/access", "/admin/audit"]) {
    await page.goto(p);
    await expect(page.getByTestId("state-error")).toContainText("No access");
  }
  expect((await page.request.get("/api/admin/fva")).status()).toBe(403);
  expect((await page.request.post("/api/admin/reviews/erq_fx_1/tag", { data: { cause: "news_missed" } })).status()).toBe(403);
  expect((await page.request.post("/api/admin/access/invitations", { data: { email: "x@example.test" } })).status()).toBe(403);
});

test("AC-55 forecast vs actual: the 10:00 slot stands out, drift fired, recalibration only in shadow @mobile", async ({ page }, info) => {
  await page.goto("/admin/fva");
  await expect(page.getByTestId("fva-flags")).toContainText("10:00");
  await expect(page.getByTestId("fva-flag-slot-s1000")).toHaveCount(2); // calibration gap + residual bias
  await expect(page.getByTestId("slotcal-s1000-flag")).toBeVisible();
  await expect(page.getByTestId("slotcal-s1130-flag")).toHaveCount(0);
  await expect(page.getByTestId("slotcal-s1000").getByRole("img")).toHaveAccessibleName(/10:00 slot calibration curve/);
  await expect(page.getByTestId("flag-slot-s1000-residual_bias")).toBeVisible();
  await expect(page.getByTestId("group-slot-s1000")).toContainText("[0.071, 0.262]");
  await expect(page.getByTestId("drift-result")).toHaveText("Drift");
  await expect(page.getByTestId("drift-slot-s1000")).toContainText("Worse");
  await expect(page.getByTestId("drift-slot-s1130")).not.toContainText("Worse");
  await expect(page.getByTestId("drift-recal")).toContainText("mdl_fx_regular_60m_recal_v1");
  await expect(page.getByTestId("drift-recal")).toContainText("the live model is unchanged");
  await page.getByTestId("slot-calibration-table").locator("summary").click();
  await expect(page.getByTestId("slot-calibration-table")).toContainText("78%");
  await page.screenshot(shot(`ac55-fva-${info.project.name}`));
  await page.getByTestId("fva-target").getByText("Expected move").click();
  await expect(page.getByTestId("fva-flags")).toHaveCount(0);
  await expect(page.getByTestId("drift-result")).toHaveText("Normal");
});

test("review queue: tag a large miss; 'other' needs a note", async ({ page }) => {
  await page.goto("/admin/fva");
  const item = page.getByTestId("review-erq_fx_1");
  await expect(item).toContainText("High-confidence miss");
  await item.getByTestId("tag-erq_fx_1-cause").selectOption("other");
  await item.getByTestId("tag-erq_fx_1").click();
  await expect(item.getByTestId("tag-erq_fx_1-error")).toContainText("needs a note");
  await item.getByTestId("tag-erq_fx_1-cause").selectOption("news_missed");
  await item.getByTestId("tag-erq_fx_1-follow").selectOption("data_fix");
  await item.getByTestId("tag-erq_fx_1-note").fill("Pre-open announcement not collected (synthetic)");
  await item.getByTestId("tag-erq_fx_1").click();
  await expect(item.getByTestId("review-erq_fx_1-tag")).toContainText("News missed");
  await expect(item.getByTestId("review-erq_fx_1-tag")).toContainText("Data fix");
  await page.goto("/admin/audit");
  await expect(page.getByTestId("audit-trail")).toContainText("error_review_tagged");
});

test("AC-31 visibility levels: a reviewer opens only passing slices; below the target's level is refused", async ({ page, context, baseURL }) => {
  await context.addCookies([{ name: "fixture_role", value: "reviewer", url: baseURL! }]);
  await page.goto("/admin/access");
  const row = page.getByTestId("levels").locator("li").filter({ hasText: "regular_60m ·" }).first();
  await expect(row).toContainText("this target needs Tier v2");
  await expect(row).toContainText("passing slices sec_nvda|midday|no_news");
  const form = row.locator("form");
  const id = (await form.getAttribute("data-testid"))!.replace(/-form$/, "");
  await row.getByTestId(`${id}-level`).selectOption("selected_v1");
  await row.getByTestId(`${id}-note`).fill("try v1");
  await row.getByTestId(id).click();
  await expect(row.getByTestId(`${id}-error`)).toContainText("audience_below_target_level");
  await row.getByTestId(`${id}-level`).selectOption("selected_v2");
  await row.getByTestId(`${id}-slice-sec_nvda|midday|no_news`).check();
  await row.getByTestId(`${id}-note`).fill("NVDA midday no-news slice passed evaluation (synthetic)");
  await row.getByTestId(id).click();
  const opened = page.getByTestId("levels").locator("li").filter({ hasText: "open slices sec_nvda|midday|no_news" });
  await expect(opened.first()).toBeVisible();
  await expect(opened.first()).toContainText("Tier v2");
  await expect(page.getByText("Accounts and invitations are visible to admins only")).toBeVisible(); // reviewers do not manage accounts
});

test("accounts are invitation only; an admin invites, changes and revokes @mobile", async ({ page, context, baseURL }, info) => {
  await context.addCookies([{ name: "fixture_role", value: "admin", url: baseURL! }]);
  await page.goto("/admin/access");
  const email = `new.${info.project.name}@example.test`;
  await page.getByTestId("invite-email").fill(email);
  await page.getByTestId("invite-audience").selectOption("selected_v2");
  await page.getByTestId("invite-submit").click();
  await expect(page.getByTestId(`inv-${email}`)).toContainText("Awaiting acceptance");
  await page.getByTestId("invite-email").fill(email);
  await page.getByTestId("invite-submit").click();
  await expect(page.getByTestId("invite-error")).toContainText("already exists");
  const g = page.getByTestId("grant-fixture-viewer");
  await g.getByTestId("access-fixture-viewer-reason").fill("Left the project (synthetic)");
  await g.getByTestId("access-fixture-viewer-revoke").click();
  await expect(page.getByTestId("grant-fixture-viewer")).toContainText("Revoked");
  await expect(page.getByTestId("grant-fixture-admin")).toHaveCount(0); // never one's own row with controls
  await page.screenshot(shot(`ac31-access-${info.project.name}`));
});

test("Audit & compliance: latest compliance run, past findings and the audit trail", async ({ page }) => {
  await page.goto("/admin/audit");
  await expect(page.getByTestId("compliance-status")).toHaveText("All passed");
  await expect(page.getByTestId("check-restricted_cited_in_viewer_content")).toContainText("checked 182");
  await expect(page.getByTestId("finding-dv_fx_news_17")).toContainText("licensed_internal");
  await expect(page.getByTestId("audit-trail")).toContainText("compliance_run");
  await expect(page.getByTestId("audit-trail")).toContainText("Model approval");
});

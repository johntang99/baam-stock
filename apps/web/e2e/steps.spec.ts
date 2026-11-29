// DP 2.26 · AC-58: the stock page three-step bar, ① 信息采集 (matrix, filters, 540-item paging, restricted
// placeholders) and ② 分析与推理 (citations jump to the highlighted item / quote), at desktop and 390px widths.
// SYNTHETIC fixture (lib/data/fixture-collection.ts).
import { expect, test } from "@playwright/test";

const shot = (name: string) => ({ path: `test-results/screens/${name}.png`, fullPage: true });
const POLICY_ITEM = "ci_fx_nvda_00312";

async function apiCounts(request: import("@playwright/test").APIRequestContext) {
  const r = await request.get("/api/securities/sec_nvda/collection");
  expect(r.ok()).toBeTruthy();
  return (await r.json()) as { run: { counts: Record<string, number> }; total: number; next_cursor: string | null };
}

test("step bar numbers match collection_runs.counts @mobile", async ({ page, request }, info) => {
  const api = await apiCounts(request);
  await page.goto("/stock/NVDA");
  const bar = page.getByTestId("step-bar");
  await expect(bar.getByTestId("step1-fetched")).toHaveText(`检索 ${api.run.counts.fetched}`);
  expect(api.run.counts.fetched).toBeGreaterThan(500);
  for (const k of ["kept", "duplicate", "excluded", "pending_review", "failed"])
    await expect(bar.getByTestId(`step1-${k}`)).toContainText(` ${api.run.counts[k]}`);
  await expect(bar.getByTestId("step-2")).toContainText("11 步");
  await expect(bar.getByTestId("step-3")).toContainText("当前");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(page.viewportSize()!.width);
  await page.screenshot(shot(`ac58-stepbar-${info.project.name}`));
});

test("filters by channel x category and disposition agree with the matrix", async ({ page, request }) => {
  const api = await apiCounts(request);
  await page.goto("/stock/NVDA/collection");
  const cell = page.getByTestId("matrix").locator('[data-testid^="cell-news_wire-"]').first();
  const n = (await cell.textContent())!.trim();
  await cell.click();
  await expect(page.getByTestId("item-total")).toHaveText(n);
  await expect(page.getByTestId("items").locator("li")).toHaveCount(Math.min(Number(n), 50));
  const row = page.getByTestId("row-total-policy");
  const rn = (await row.textContent())!.trim();
  await row.click();
  await expect(page.getByTestId("item-total")).toHaveText(rn);
  await page.getByTestId("bucket-excluded").click();
  await expect(page.getByTestId("item-total")).toHaveText(String(api.run.counts.excluded));
  // the filter form: disposition + channel
  await page.goto("/stock/NVDA/collection");
  await page.getByLabel("处置").selectOption("fetch_failed");
  await page.getByRole("button", { name: "筛选" }).click();
  await expect(page.getByTestId("item-total")).toHaveText(String(api.run.counts.failed));
});

test("long list pages through all 540 items @mobile", async ({ page }, info) => {
  await page.goto("/stock/NVDA/collection");
  await expect(page.getByTestId("item-total")).toHaveText("540");
  let pages = 1;
  while (await page.getByTestId("page-next").count()) {
    await page.getByTestId("page-next").click();
    pages++;
    await expect(page.getByText(`第 ${(pages - 1) * 50 + 1}–`)).toBeVisible();
  }
  expect(pages).toBe(11);
  await expect(page.getByText("第 501–540 条")).toBeVisible();
  await expect(page.getByTestId("items").locator("li")).toHaveCount(40);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(page.viewportSize()!.width);
  await page.screenshot(shot(`ac58-collection-last-page-${info.project.name}`));
});

test("restricted items show only the placeholder", async ({ page }) => {
  await page.goto("/stock/NVDA/collection?disposition=excluded_restricted");
  const items = page.getByTestId("items").locator("li");
  expect(await items.count()).toBeGreaterThan(0);
  for (const t of await items.getByTestId("item-title").allTextContents()) expect(t).toBe("［受限材料：合规复核中，内容不显示］");
  await expect(items.locator(".times")).toHaveCount(0);
});

test("② citation jumps to the step-1 item on its page and highlights it @mobile", async ({ page }, info) => {
  await page.goto("/stock/NVDA/reasoning");
  await expect(page.getByTestId("trace").locator("li")).toHaveCount(11);
  await expect(page.getByTestId("trace-step-1")).toContainText("相对收益 = 个股 − 篮子");
  await expect(page.getByTestId("trace-step-9").locator('[data-testid^="ref-item-"]')).toContainText("受限材料");
  await page.screenshot(shot(`ac58-reasoning-${info.project.name}`));
  await page.getByTestId("trace-step-2").getByTestId(`ref-item-${POLICY_ITEM}`).click();
  await expect(page).toHaveURL(new RegExp(`/stock/NVDA/collection\\?item=${POLICY_ITEM}`));
  const item = page.getByTestId(`item-${POLICY_ITEM}`);
  await expect(item).toHaveClass(/focus/);
  await expect(item).toBeInViewport();
  await expect(page.getByText("第 301–350 条")).toBeVisible(); // page 7 of the unfiltered list
  await page.screenshot(shot(`ac58-citation-highlight-${info.project.name}`));
});

test("evidence and quote citations resolve", async ({ page }) => {
  await page.goto("/stock/NVDA/reasoning");
  await page.getByTestId("expl-possible_drivers").getByTestId("ref-evidence-evd_policy_demo_001_1").click();
  await expect(page.getByTestId(`item-${POLICY_ITEM}`)).toHaveClass(/focus/);
  await page.goto("/stock/NVDA/reasoning");
  await page.getByTestId("trace-step-1").getByTestId("ref-quote-rq_nvda_20261201_151959").click();
  await expect(page.getByTestId("quote-rq_nvda_20261201_151959")).toHaveClass(/focus/);
});

test("a plain day has no event analysis; viewers do not see collection items", async ({ page, context, baseURL }) => {
  await page.goto("/stock/AMD/reasoning");
  await expect(page.getByText("本次快照没有事件分析")).toBeVisible();
  await expect(page.getByTestId("step-2")).toContainText("无事件分析");
  await context.addCookies([{ name: "fixture_role", value: "viewer", url: baseURL! }]);
  await page.goto("/stock/NVDA");
  await expect(page.getByTestId("step-1")).toContainText("研究员及以上可见");
  await page.goto("/stock/NVDA/collection");
  await expect(page.getByText("采集条目只对研究员及以上角色开放")).toBeVisible();
  expect((await page.request.get("/api/securities/sec_nvda/collection")).status()).toBe(403);
  await page.goto("/stock/NVDA/reasoning");
  await expect(page.getByTestId("trace").locator("li")).toHaveCount(11); // reasoning stays viewer-readable
});

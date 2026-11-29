// DP 2.29 · AC-59–AC-61 on the page: add a link / text with categories, verification progress and outcomes,
// "继续分析 →" and the before / after comparison. SYNTHETIC fixture (lib/data/fixture-submissions.ts: outcomes follow
// sr.submissions.verify, decided from the URL / text — no network).
import { expect, test, type Page } from "@playwright/test";

const shot = (name: string) => ({ path: `test-results/screens/${name}.png`, fullPage: true });

async function add(page: Page, ticker: string, v: { url?: string; text?: string; cats?: string[] }) {
  await page.goto(`/stock/${ticker}/collection`);
  await page.getByTestId("add-info").click();
  const form = page.getByTestId("submission-form");
  if (v.text !== undefined) {
    await form.getByLabel("文本", { exact: true }).check();
    await form.locator("textarea").fill(v.text);
  } else await form.locator('input[type="url"]').fill(v.url!);
  for (const c of v.cats ?? []) await form.getByLabel(c, { exact: true }).check();
  await page.getByTestId("submit-info").click();
  await expect(page.getByRole("status")).toContainText(/已提交|已提交过/);
}

const item = (page: Page, needle: string) => page.getByTestId("submission-list").locator(":scope > li").filter({ hasText: needle });

test("AC-59: link with 客户需求 only -> system adds 供应链; resubmit returns the original @mobile", async ({ page }, info) => {
  const url = "https://www.reuters.com/technology/synthetic-nvda-orders";
  await add(page, "NVDA", { url, cats: ["客户需求"] });
  const li = item(page, url);
  await expect(li.getByTestId("sub-status")).toHaveText(/仅媒体来源/);
  await expect(li.getByTestId("sub-categories")).toContainText("客户需求");
  await expect(li.getByTestId("sub-categories")).toContainText(/系统追加：.*供应链（0\.(6|7|8|9)\d）/);
  await page.screenshot(shot(`ac59-submission-${info.project.name}`));
  await add(page, "NVDA", { url });
  await expect(page.getByRole("status")).toContainText("已提交过");
  await expect(item(page, url)).toHaveCount(1);
});

test("AC-59: text without a link is unverified; identical content is a duplicate", async ({ page }) => {
  await add(page, "AMD", { text: "听说 AMD 本周需求很强（虚构）" });
  await expect(item(page, "听说 AMD").getByTestId("sub-status")).toHaveText(/无法核实/);
  await add(page, "AMD", { text: "行情汇总：收到 300 条报价，合格率 98.7%，同步成功率 99.0%（虚构）" });
  const dup = item(page, "行情汇总");
  await expect(dup.getByTestId("sub-status")).toHaveText(/重复/);
  await expect(dup.getByRole("link", { name: "查看原条目" })).toBeVisible();
});

test("AC-60: primary source verified + missed by system; 404 fails; suspected MNPI is restricted", async ({ page }) => {
  const sec = "https://www.sec.gov/Archives/edgar/data/0000000/missed-8k-synthetic.htm";
  await add(page, "AVGO", { url: sec });
  const ok = item(page, "missed-8k");
  await expect(ok.getByTestId("sub-status")).toHaveText(/原始来源已核实/);
  await expect(ok).toContainText("系统漏采");
  await ok.locator("summary").click();
  await expect(ok.getByTestId("sub-checks")).toContainText("✓ 追溯原始来源");
  await add(page, "AVGO", { url: "https://www.cnbc.com/404/synthetic-story" });
  await expect(item(page, "cnbc").getByTestId("sub-status")).toHaveText(/链接无法打开/);
  await add(page, "AVGO", { url: "https://blog.example.org/leak-draft-outlook" });
  const leak = item(page, "leak-draft");
  await expect(leak.getByTestId("sub-status")).toHaveText(/受限/);
  await expect(leak.getByRole("checkbox")).toBeDisabled();
  await expect(leak).toContainText("不可继续");
});

test("AC-61: 继续分析 on an unverified item -> supplement run, gaps only, separate scoring; repeat = same run @mobile", async ({ page, request }, info) => {
  await add(page, "NVDA", { text: "朋友说 NVIDIA 订单翻倍（未证实，虚构）" });
  const li = item(page, "朋友说");
  await expect(li.getByTestId("sub-status")).toHaveText(/无法核实/);
  await li.getByRole("checkbox").check();
  await page.getByTestId("continue-analysis").click();
  await expect(page).toHaveURL(/\/stock\/NVDA\/supplement\/pr_/);
  const runId = page.url().split("/").pop()!;
  const cmp = page.getByTestId("supplement-compare");
  await expect(cmp.getByTestId("analysis-compare")).toBeVisible({ timeout: 15_000 });
  await expect(cmp.getByTestId("new-step").first()).toContainText("用户提供，未证实");
  await expect(cmp.getByTestId("new-step").last()).toContainText("结论不因此改变");
  await expect(cmp.getByTestId("pred-compare")).toContainText("user_supplement，不进主评分");
  await expect(cmp.getByTestId("visibility-note")).toContainText("只对提交者与研究员可见");
  await page.screenshot(shot(`ac61-supplement-${info.project.name}`));
  // the same click again within 2 minutes returns the same run
  const subs = await (await request.get("/api/securities/sec_nvda/submissions")).json();
  const sid = subs.find((s: { text: string | null }) => s.text?.startsWith("朋友说")).submission_id;
  const again = await request.post("/api/pipeline-runs", { data: { mode: "supplement", security_id: "sec_nvda", submission_ids: [sid] } });
  expect(again.status()).toBe(200);
  expect((await again.json()).pipeline_run_id).toBe(runId);
});

test("AC-61: verified input moves the supplement forecast; restricted cannot continue", async ({ page, request }) => {
  await add(page, "MU", { url: "https://investors.micron.com/news/synthetic-capacity-update" });
  const li = item(page, "synthetic-capacity");
  await expect(li.getByTestId("sub-status")).toHaveText(/原始来源已核实/);
  await li.getByRole("checkbox").check();
  await page.getByTestId("continue-analysis").click();
  const cmp = page.getByTestId("supplement-compare");
  await expect(cmp.getByTestId("pred-compare")).toBeVisible({ timeout: 15_000 });
  const row = cmp.getByTestId("cmp-tgt_regular_60m_v1");
  const [before, after] = await row.locator("td").evaluateAll((tds) => [tds[1].textContent, tds[2].textContent]);
  expect(before).not.toBe(after?.split(" · user_supplement")[0]);
  await expect(cmp.getByTestId("visibility-note")).toContainText("已共享");
  const subs = await (await request.get("/api/securities/sec_avgo/submissions")).json();
  const leak = subs.find((s: { url: string | null }) => s.url?.includes("leak"));
  if (leak) {
    const r = await request.post("/api/pipeline-runs", { data: { mode: "supplement", security_id: "sec_avgo", submission_ids: [leak.submission_id] } });
    expect(r.status()).toBe(400);
  }
});

test("viewers can add information on ① even without access to the collection items", async ({ page, context, baseURL }) => {
  await context.addCookies([{ name: "fixture_role", value: "viewer", url: baseURL! }]);
  await page.goto("/stock/AMD/collection");
  await expect(page.getByText("采集条目只对研究员及以上角色开放")).toBeVisible();
  await expect(page.getByTestId("add-info")).toBeVisible();
  const r = await page.request.post("/api/securities/sec_amd/submissions", { data: { input_kind: "file" } });
  expect(r.status()).toBe(400);
});

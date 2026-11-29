// The Phase 1 criteria whose on-screen part landed in Phase 2 (docs/acceptance/phase2.md): AC-40 (benchmark not
// computable -> relative is empty, the absolute move stays, the summary says why) and AC-42 (valuation background
// shown with its as_of only when the analysis has one). SYNTHETIC fixture.
import { expect, test } from "@playwright/test";

test("AC-40: monitor card keeps the absolute move when the benchmark is not computable", async ({ page }) => {
  await page.goto("/");
  const card = page.getByTestId("card-AVGO");
  await expect(card).toContainText("+0.35%");
  await expect(card).toContainText("相对篮子 —");
  await expect(card).toContainText("基准不可计算，仅显示绝对涨跌");
});

test("AC-42: valuation background only with a source, always with as_of", async ({ page }) => {
  await page.goto("/stock/NVDA/reasoning");
  const row = page.getByTestId("valuation-row");
  await expect(row).toContainText("仅作背景，不进入模型");
  await expect(row).toContainText("近 3 年 85 分位");
  await expect(row).toContainText("截至 12/01 08:00 ET");
  await page.goto("/events/evt_policy_export_demo_001");
  await expect(page.getByRole("heading", { name: "分析版本" })).toBeVisible();
  await expect(page.getByTestId("valuation-row")).toHaveCount(0); // no licensed source -> no row
});

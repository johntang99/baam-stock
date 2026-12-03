// The Phase 1 criteria whose on-screen part landed in Phase 2 (docs/acceptance/phase2.md): AC-40 (benchmark not
// computable -> relative is empty, the absolute move stays, the summary says why) and AC-42 (valuation background
// shown with its as_of only when the analysis has one). SYNTHETIC fixture.
import { expect, test } from "@playwright/test";

test("AC-40: monitor card keeps the absolute move when the benchmark is not computable", async ({ page }) => {
  await page.goto("/");
  const card = page.getByTestId("card-AVGO");
  await expect(card).toContainText("+0.35%");
  await expect(card).toContainText("vs basket —");
  await expect(card).toContainText("the benchmark cannot be computed, so only the absolute move is shown");
});

test("AC-42: valuation background only with a source, always with as_of", async ({ page }) => {
  await page.goto("/stock/NVDA/reasoning");
  const row = page.getByTestId("valuation-row");
  await expect(row).toContainText("background only, not a model input");
  await expect(row).toContainText("85th pctile (3y)");
  await expect(row).toContainText("as of 12/01 08:00 ET");
  await page.goto("/events/evt_policy_export_demo_001");
  await expect(page.getByRole("heading", { name: "Analysis versions" })).toBeVisible();
  await expect(page.getByTestId("valuation-row")).toHaveCount(0); // no licensed source -> no row
});

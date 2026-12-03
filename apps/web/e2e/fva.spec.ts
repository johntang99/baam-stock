// DP 2.25 · AC-54 card: the 10:00 slot forecast settled (two curves, result, accuracy), the 11:30 one in progress,
// a table view for the chart, screenshots. SYNTHETIC fixture (the 11:31 ET state, lib/data/fixture-fva.ts).
import { expect, test } from "@playwright/test";

const shot = (name: string) => ({ path: `test-results/screens/${name}.png`, fullPage: true });

test("stock page: forecast vs actual card @mobile", async ({ page }, info) => {
  await page.goto("/stock/NVDA");
  const card = page.getByTestId("fva-card");
  const settled = card.getByTestId("fva-settled");
  await expect(settled).toContainText("10:00");
  await expect(settled.getByTestId("fva-chart")).toBeVisible();
  await expect(settled.getByTestId("fva-actual-line")).toHaveCount(1);
  await expect(settled.getByTestId("fva-outcome")).toContainText("Outperform");
  await expect(settled.getByTestId("fva-outcome")).toContainText("Hit");
  await expect(card.getByTestId("fva-current")).toContainText("11:30");
  await expect(card.getByTestId("fva-current").getByTestId("fva-actual-line")).toHaveCount(0); // not started
  await expect(card.getByTestId("acc-session")).toContainText("Not enough samples");
  await expect(card.getByTestId("acc-rolling_20d")).toContainText("53%");
  await page.screenshot(shot(`ac54-fva-card-${info.project.name}`));
});

test("chart table view lists forecast and actual by minute (accessibility)", async ({ page }) => {
  await page.goto("/stock/NVDA");
  const t = page.getByTestId("fva-settled").getByTestId("fva-table");
  await t.locator("summary").click();
  const rows = t.locator("tbody tr");
  await expect(rows).toHaveCount(13); // 0..60 every 5 minutes
  await expect(rows.last()).toContainText("+0.42pp");
  await expect(page.getByTestId("fva-settled").getByRole("img")).toHaveAccessibleName(/forecast vs actual/);
});

test("hover shows every series at the nearest minute", async ({ page }) => {
  await page.goto("/stock/NVDA");
  const chart = page.getByTestId("fva-settled").getByTestId("fva-chart");
  await expect(chart).toBeVisible(); // boundingBox does not wait
  await chart.scrollIntoViewIfNeeded(); // mouse.move uses viewport coordinates
  const box = (await chart.boundingBox())!;
  await page.mouse.move(box.x + box.width * 0.96, box.y + box.height / 2); // inside the plot area, nearest 60 min
  await expect(page.getByTestId("fva-settled").getByRole("status")).toContainText("t0 + 60 min");
  await expect(page.getByTestId("fva-settled").getByRole("status")).toContainText("+0.42pp");
});

test("whole session: every slot in the table, windows on one clock, denominators @mobile", async ({ page }, info) => {
  await page.goto("/stock/NVDA");
  const s = page.getByTestId("fva-session");
  await expect(s).toContainText("Session 2026-12-01");
  const slots = s.getByTestId("fva-slots");
  for (const id of ["s0830_pre_open", "s1000", "s1130", "s1300", "s1430", "s1630_next"]) await expect(slots.getByTestId(`slot-row-${id}`)).toBeVisible();
  const r10 = slots.getByTestId("slot-row-s1000");
  await expect(r10).toContainText("Settled");
  await expect(r10).toContainText("+0.42pp → Outperform");
  await expect(r10).toContainText("✓ Hit");
  await expect(r10).toContainText("Inside p10–p90");
  await expect(r10.getByRole("link", { name: "Replay" })).toHaveAttribute("href", "/replay/pred_nvda_20261201_1000_60m?step=1");
  await expect(slots.getByTestId("slot-row-s1130")).toContainText("Published");
  await expect(slots.getByTestId("slot-row-s1300")).toContainText("No forecast recorded"); // a past session: nothing pending
  const chart = s.getByTestId("session-chart");
  await expect(chart.getByTestId("window-pred_nvda_20261201_1000_60m")).toBeAttached();
  await expect(chart.getByTestId("window-pred_nvda_20261201_1130_60m")).toBeAttached();
  await expect(chart.getByTestId("settled-dot-pred_nvda_20261201_1000_60m")).toBeAttached();
  await expect(chart.getByTestId("slot-mark-s1430")).toBeAttached();
  await expect(chart.getByTestId("now-line")).toHaveCount(0);
  await expect(chart.getByRole("img")).toHaveAccessibleName(/slot forecast's window on the session clock/);
  await expect(page.getByTestId("fva-denominators")).toContainText("38 published, 34 settled");
  await expect(page.getByTestId("fva-card").getByRole("columnheader", { name: "BSS vs base rate" })).toBeVisible();
  await page.screenshot(shot(`fva-session-${info.project.name}`));
});

test("session chart hover reads the window under the pointer", async ({ page }) => {
  await page.goto("/stock/NVDA");
  const svg = page.getByTestId("session-chart").locator("svg");
  await svg.scrollIntoViewIfNeeded();
  const box = (await svg.boundingBox())!;
  // 10:30 ET = 60 of 390 minutes into the plot (plot spans 52..986 of a 1000-wide viewBox)
  const px = box.x + ((52 + (60 / 390) * 934) / 1000) * box.width;
  await page.mouse.move(px, box.y + box.height / 2);
  const tip = page.getByTestId("session-chart").getByRole("status");
  await expect(tip).toContainText("10:30 ET");
  await expect(tip).toContainText("10:00 60-min direction +30 min");
});

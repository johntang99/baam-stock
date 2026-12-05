// Stock detail page (prototype parity 3) on SYNTHETIC fixture data (虚构).
import { expect, test } from "@playwright/test";

test("@mobile stock overview: header, market, explanation, sector chart, readiness, latest per target, evidence", async ({ page }) => {
  await page.goto("/stock/NVDA");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("NVDA");
  await expect(page.getByTestId("ticker-switch").getByRole("link", { name: "AMD" })).toBeVisible();
  const market = page.getByTestId("market-card");
  await expect(market.getByTestId("last-close")).toContainText("vs previous close");
  await expect(market).toContainText("Peer basket");
  await expect(page.getByTestId("explanation-card")).toContainText("Observed facts");
  await expect(page.getByTestId("explanation-card")).toContainText("See the reasoning");
  const sector = page.getByTestId("sector-card");
  await sector.scrollIntoViewIfNeeded();
  await expect(sector.getByTestId("sector-chart")).toBeVisible();
  await expect(sector.getByTestId("sector-stock_pct")).toHaveCount(1);
  await expect(sector.getByTestId("sector-ref_pct")).toHaveCount(1); // SOXX reference
  await sector.getByTestId("sector-table").getByText("Table view", { exact: true }).click();
  await expect(sector.getByTestId("sector-table").locator("tbody tr").first()).toBeVisible();
  await expect(page.getByTestId("ready-stock_reaction")).toBeVisible();
  await expect(page.getByTestId("latest-by-target").getByTestId("latest-tgt_regular_60m_v1")).toBeVisible();
  await expect(page.getByTestId("evidence-card")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(page.viewportSize()!.width);
});

test("ticker switcher moves to another stock", async ({ page }) => {
  await page.goto("/stock/NVDA");
  await page.getByTestId("ticker-switch").getByRole("link", { name: "AMD" }).click();
  await expect(page).toHaveURL(/\/stock\/AMD$/);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("AMD");
});

test("@mobile recent headlines: newest first, linked, nothing received after the clock (contract-1.7)", async ({ page }) => {
  await page.goto("/stock/NVDA");
  const card = page.getByTestId("headlines-card");
  await card.scrollIntoViewIfNeeded();
  const rows = card.locator("tbody tr");
  await expect(rows).toHaveCount(2);
  await expect(rows.first()).toContainText("Synthetic Co order lifts chip names (synthetic)");
  await expect(card.getByRole("link", { name: "Analyst adjusts price target (synthetic)" })).toHaveAttribute("href", "https://news.synthetic.test/2");
  await expect(card).not.toContainText("Later headline after the fixture clock");
  await expect(card).not.toContainText("AMD product update");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(page.viewportSize()!.width);
});

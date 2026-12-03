// DP 2.22 · AC-49 (P2 part): stale data, expired snapshots, superseded / expired predictions, with screenshots.
// SYNTHETIC fixture data at the fixture clock 2026-12-01 10:22 ET.
import { expect, test } from "@playwright/test";

const shot = (name: string) => ({ path: `test-results/screens/${name}.png`, fullPage: true });

test("monitor: stale card shows last valid time; a snapshot past valid_until is marked expired @mobile", async ({ page }, info) => {
  await page.goto("/");
  const mu = page.getByTestId("card-MU");
  await expect(mu.getByTestId("quality-stale")).toHaveText("Data quality: Stale · last valid 10:10 ET");
  await expect(mu.getByTestId("snapshot-expired")).toHaveCount(0);
  await expect(page.getByTestId("card-AVGO").getByTestId("snapshot-expired")).toContainText("Expired");
  await expect(page.getByTestId("card-NVDA").getByTestId("snapshot-expired")).toHaveCount(0);
  await page.screenshot(shot(`ac49-monitor-${info.project.name}`));
});

test("a later fixture clock: every snapshot has expired", async ({ page, context }) => {
  await context.addCookies([{ name: "fixture_now", value: "2026-12-01T16:00:00Z", url: "http://127.0.0.1" }]);
  await page.goto("/");
  for (const t of ["NVDA", "AMD", "AVGO", "MU"]) await expect(page.getByTestId(`card-${t}`).getByTestId("snapshot-expired")).toBeVisible();
});

test("predictions: superseded row is greyed and links to the new version; expired awaits settlement", async ({ page }) => {
  await page.goto("/predictions");
  const old = page.getByTestId("row-pred_amd_20261201_1520_60m");
  await expect(old).toHaveClass(/superseded/);
  await expect(old.getByTestId("display-superseded")).toContainText("Superseded by a newer version");
  expect(await old.evaluate((el) => getComputedStyle(el).opacity)).toBe("0.55");
  await expect(page.getByTestId("row-pred_amd_20261201_1521_60m_r2").getByTestId("display-current")).toBeVisible();
  await expect(page.getByTestId("row-pred_mu_20261201_1410_60m").getByTestId("display-expired")).toContainText("Expired, awaiting settlement");
  await expect(page.getByTestId("row-pred_nvda_20261201_1520_60m").getByTestId("display-settled")).toBeVisible();
  await page.screenshot(shot("ac49-predictions"));
  await old.getByTestId("superseded-link").click();
  await expect(page).toHaveURL(/pred_amd_20261201_1521_60m_r2$/);
  await expect(page.getByTestId("supersedes-note")).toContainText("pred_amd_20261201_1520_60m");
});

test("prediction detail: superseded banner links forward; expired banner", async ({ page }) => {
  await page.goto("/predictions/pred_amd_20261201_1520_60m");
  await expect(page.getByTestId("superseded-banner")).toContainText("pred_amd_20261201_1521_60m_r2");
  await page.screenshot(shot("ac49-superseded-detail"));
  await page.goto("/predictions/pred_mu_20261201_1410_60m");
  await expect(page.getByTestId("expired-banner")).toContainText("awaiting settlement");
});

test("stock detail shows the display state of its predictions", async ({ page }) => {
  await page.goto("/stock/AMD");
  await expect(page.getByTestId("row-pred_amd_20261201_1520_60m")).toHaveClass(/superseded/);
});

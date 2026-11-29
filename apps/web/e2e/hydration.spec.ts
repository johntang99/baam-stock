// Regression: no React hydration errors on the market pages (the 2.25 chart <title> rendered as split text; fixed in 2.26). SYNTHETIC fixture.
import { expect, test } from "@playwright/test";
test("no hydration errors on market pages", async ({ page }) => {
  const errs: string[] = [];
  page.on("pageerror", (e) => errs.push(`${page.url()}: ${e.message.slice(0, 120)}`));
  for (const u of ["/", "/stock/NVDA", "/stock/NVDA/collection", "/stock/NVDA/reasoning", "/predictions", "/events"]) {
    await page.goto(u);
    await page.waitForTimeout(500);
  }
  expect(errs).toEqual([]);
});

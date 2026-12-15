// Research documents (/admin/research, OQ-114 follow-up): docs/research Markdown rendered for researchers only.
import { expect, test } from "@playwright/test";

test("@mobile research documents: list, the AI outlook with its review section, viewers kept out", async ({ page, context, baseURL }) => {
  await page.goto("/admin/research");
  await expect(page.getByTestId("research-docs")).toContainText("2027 年 AI 商业前景与投资分析");
  await page.getByRole("link", { name: "2027 年 AI 商业前景与投资分析" }).click();
  await expect(page.getByRole("heading", { name: "15. 复核意见与执行补充（2026-12-15）" })).toBeVisible();
  await expect(page.getByTestId("markdown").locator("table").first()).toBeVisible();
  expect((await page.goto("/admin/research/no-such-doc"))?.status()).toBe(404);
  await context.addCookies([{ name: "fixture_role", value: "viewer", url: baseURL! }]);
  await page.goto("/admin/research/ai-outlook-2027");
  await expect(page.getByTestId("state-error")).toContainText("No access");
});

import { createProject, expect, register, test } from "./support";

const PAGES = ["", "/traces", "/performance", "/cost", "/datasets", "/prompts", "/evaluators"];

test("a phone gets a menu and pages that fit", async ({ page }) => {
  await register(page);
  const project = await createProject(page);
  await page.getByRole("button", { name: "Open menu" }).click();
  await page.getByRole("link", { name: "Traces" }).click();
  await expect(page.getByRole("heading", { name: "Traces" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Main" })).toBeHidden();
  for (const path of PAGES) {
    await page.goto(project + path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    const extra = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    expect(extra, path).toBeLessThanOrEqual(0);
  }
});

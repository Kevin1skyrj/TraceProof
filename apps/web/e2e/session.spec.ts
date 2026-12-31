import { PASSWORD, createProject, expect, register, test } from "./support";

test("a visitor signs in and returns to the page they asked for", async ({ page }) => {
  const email = await register(page);
  const project = await createProject(page);
  await page.getByRole("button", { name: "Account and theme" }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await page.waitForURL("**/login");

  await page.goto(`${project}/traces`);
  await page.waitForURL(/\/login/);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("not the password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert").filter({ hasText: /./ })).toBeVisible();

  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Projects" })).toBeVisible();
  await page.getByRole("link", { name: "Shop assistant" }).click();
  await expect(page).toHaveURL(project);
});

test("tokens stay out of reach of scripts", async ({ page, context }) => {
  await register(page);
  const cookies = (await context.cookies()).filter((c) => c.httpOnly);
  expect(cookies.length).toBeGreaterThan(0);
  const visible = await page.evaluate(() => [
    document.cookie,
    JSON.stringify({ ...localStorage, ...sessionStorage }),
  ]);
  for (const { value } of cookies) expect(visible.join()).not.toContain(value);
});

test("nobody sees the project of another workspace", async ({ page, browser }) => {
  await register(page);
  const project = await createProject(page, "Secret project");
  const other = await (await browser.newContext()).newPage();
  await register(other, "Kim");
  for (const path of ["", "/traces", "/experiments", "/api-keys"]) {
    await other.goto(project + path);
    await expect(
      other
        .getByRole("main")
        .getByText(/not found|does not exist/i)
        .first(),
    ).toBeVisible();
    await expect(other.getByText("Secret project")).toHaveCount(0);
  }
  await other.context().close();
});

test("the chosen theme survives a reload", async ({ page }) => {
  await register(page);
  await page.getByRole("button", { name: "Account and theme" }).click();
  await page.getByRole("menuitemradio", { name: "Dark" }).click();
  await expect(page.locator("html")).toHaveClass(/dark/);
  await page.reload();
  await expect(page.locator("html")).toHaveClass(/dark/);
});

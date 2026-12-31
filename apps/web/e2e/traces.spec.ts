import { createKey, createProject, expect, register, sendTrace, test } from "./support";

test("a trace is received, found, inspected and reviewed", async ({ page, request }) => {
  await register(page);
  const project = await createProject(page);
  const key = await createKey(page, project);
  await sendTrace(request, key);
  await sendTrace(request, key, { name: "broken-question", failed: true });

  await page.goto(`${project}/traces`);
  await expect(page.getByRole("row")).toHaveCount(3);
  await page
    .getByRole("combobox")
    .filter({ hasText: "Any status" })
    .selectOption({ label: "Error" });
  await expect(page.getByRole("row")).toHaveCount(2);
  await page.getByRole("link", { name: "broken-question" }).click();
  await page.getByRole("button", { name: /write-answer/ }).click();
  await expect(page.getByText("No answer in 30 s").first()).toBeVisible();

  await page.goto(`${project}/traces?q=answer-question`);
  await page.getByRole("link", { name: "answer-question" }).click();
  await page.getByRole("button", { name: /find-orders/ }).click();
  await expect(page.getByText("Order 7 arrives on Tuesday.").first()).toBeVisible();
  await page.getByLabel("Verdict").selectOption({ label: "Incorrect" });
  await page.getByLabel("Comment").fill("It was Wednesday");
  await page.getByRole("button", { name: "Save feedback" }).click();
  await expect(page.getByText("It was Wednesday").first()).toBeVisible();
  await page.goto(`${project}/feedback`);
  await expect(page.getByRole("cell", { name: "It was Wednesday" })).toBeVisible();

  await page.goto(project);
  await expect(page.getByText("50.0%").first()).toBeVisible();
  await expect(page.getByText("ProviderTimeout")).toBeVisible();
});

test("a revoked key stops working", async ({ page, request }) => {
  await register(page);
  const project = await createProject(page);
  const key = await createKey(page, project);
  await sendTrace(request, key);
  await page.getByRole("button", { name: "Revoke" }).click();
  await page.getByRole("button", { name: "Revoke key" }).click();
  await expect(page.getByRole("cell", { name: "Revoked" })).toBeVisible();
  await expect(sendTrace(request, key)).rejects.toThrow(/401|expect/i);
});

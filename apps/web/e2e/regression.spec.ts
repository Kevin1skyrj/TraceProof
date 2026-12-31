import type { Page } from "@playwright/test";
import { createProject, expect, register, test } from "./support";

const documents = [{ id: "fees", text: "The card costs 12 dollars a year." }];
const CASES = [
  {
    id: "price",
    query: "What does the card cost?",
    expected: { answer: "12 dollars", should_refuse: false },
  },
  { id: "bitcoin", query: "Do you sell bitcoin?", expected: { should_refuse: true } },
].map((c) => JSON.stringify({ ...c, context: { documents }, provenance: "synthetic" }));
const PROMPT =
  "Use only these texts.\nIf they lack the answer, say that you do not know.\n\n{{documents}}\n\nQuestion: {{query}}";

async function runExperiment(page: Page, project: string, name: string, version: string) {
  await page.goto(`${project}/experiments`);
  await page.getByRole("button", { name: "New experiment" }).click();
  const form = page.getByRole("dialog");
  await form.getByLabel("Name", { exact: true }).fill(name);
  await form.getByLabel("Answers come from").selectOption("llm");
  await form.getByLabel("Measured on").fill("synthetic data, offline stand-in");
  await form.getByLabel("Prompt", { exact: true }).selectOption({ label: "Answer" });
  const versions = form.getByLabel("Prompt version");
  await expect(versions).toBeEnabled();
  await versions.selectOption({ label: version });
  await form.getByLabel("Model", { exact: true }).fill("extractive");
  await form.getByLabel("Refusal marker").fill("do not know");
  await form.getByRole("checkbox", { name: /^contains/ }).check();
  await form.getByRole("checkbox", { name: /^refusal/ }).check();
  await form.getByRole("button", { name: "Create experiment" }).click();
  await expect(page.getByRole("heading", { name })).toBeVisible();
  await page.getByRole("button", { name: "Start a run" }).first().click();
  await expect(page.getByText("2 of 2 evaluated")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText("Completed").first()).toBeVisible();
}

test("a worse prompt is found, explained and reported", async ({ page }) => {
  test.setTimeout(90_000);
  await register(page);
  const project = await createProject(page);

  await page.goto(`${project}/datasets`);
  await page.getByRole("button", { name: "Import dataset" }).click();
  await page.getByRole("dialog").getByLabel("Name").fill("Questions");
  await page.getByLabel("JSONL file").setInputFiles({
    name: "questions.jsonl",
    mimeType: "application/jsonl",
    buffer: Buffer.from(CASES.join("\n")),
  });
  await page.getByRole("button", { name: "Import", exact: true }).click();
  await expect(page.getByRole("cell", { name: "Do you sell bitcoin?" })).toBeVisible();

  await page.goto(`${project}/prompts`);
  await page.getByRole("button", { name: "New prompt" }).click();
  await page.getByRole("dialog").getByLabel("Name").fill("Answer");
  await page.getByRole("dialog").getByLabel("Template").fill(PROMPT);
  await page.getByRole("button", { name: "Create prompt" }).click();
  await page.getByRole("button", { name: "New version" }).click();
  await page
    .getByRole("dialog")
    .getByLabel("Template")
    .fill(PROMPT.replace(/If they.*\n/, ""));
  await page.getByLabel("What changed").fill("Shorter");
  await page.getByRole("button", { name: "Save version" }).click();
  await expect(page.getByRole("heading", { name: "Version 2" })).toBeVisible();

  await runExperiment(page, project, "Careful", "Version 1");
  await runExperiment(page, project, "Short", "Version 2 (Shorter)");

  await page.goto(`${project}/compare`);
  await page.getByLabel("Baseline: experiment").selectOption({ label: "Careful" });
  await page.getByLabel("Candidate: experiment").selectOption({ label: "Short" });
  await expect(page.getByRole("button", { name: "Newly failing 1" })).toBeVisible();
  await page.locator("summary", { hasText: "Do you sell bitcoin?" }).click();
  await expect(page.getByText("I do not know.").first()).toBeVisible();

  await page.getByRole("button", { name: "Save as report" }).click();
  await page.getByRole("button", { name: "Save report" }).click();
  await expect(page.getByText("Gates failed")).toBeVisible();
  await expect(page.getByText("The number of regressions is 1; at most 0 required")).toBeVisible();
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("link", { name: "JUnit" }).click(),
  ]);
  expect(download.suggestedFilename()).toMatch(/\.xml$/);
});

test("a file with mistakes is refused with the reason", async ({ page }) => {
  await register(page);
  const project = await createProject(page);
  await page.goto(`${project}/datasets`);
  await page.getByRole("button", { name: "Import dataset" }).click();
  await page.getByRole("dialog").getByLabel("Name").fill("Broken");
  await page.getByLabel("JSONL file").setInputFiles({
    name: "broken.jsonl",
    mimeType: "application/jsonl",
    buffer: Buffer.from(`${CASES[0]}\n{"id": "x"}`),
  });
  await page.getByRole("button", { name: "Import", exact: true }).click();
  await expect(page.getByText(/line 2/i)).toBeVisible();
});

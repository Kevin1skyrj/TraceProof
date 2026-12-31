import { randomUUID } from "node:crypto";
import { type APIRequestContext, type Page, test as base, expect } from "@playwright/test";

export const PASSWORD = "correct horse battery";
export const API = "http://127.0.0.1:8010/api/v1";

export async function register(page: Page, name = "Robin"): Promise<string> {
  const email = `${randomUUID()}@example.com`;
  await page.goto("/register");
  await page.getByLabel("Name").fill(name);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Projects" })).toBeVisible();
  return email;
}

/** Returns the address of the new project's overview. */
export async function createProject(page: Page, name = "Shop assistant"): Promise<string> {
  await page.getByRole("button", { name: "New project" }).click();
  await page.getByRole("dialog").getByLabel("Name").fill(name);
  await page.getByRole("button", { name: "Create project" }).click();
  await page.waitForURL(/\/p\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { name })).toBeVisible();
  return new URL(page.url()).pathname;
}

export async function createKey(page: Page, project: string): Promise<string> {
  await page.goto(`${project}/api-keys`);
  await page.getByRole("button", { name: "New API key" }).click();
  await page.getByRole("dialog").getByLabel("Name").fill("e2e");
  await page.getByRole("button", { name: "Create key" }).click();
  const key = await page.getByRole("dialog").getByText(/^tp_/).textContent();
  await page.getByRole("button", { name: "Done" }).click();
  await expect(page.getByText(key ?? "")).toHaveCount(0);
  return key ?? "";
}

/** One question to an assistant that searches, then asks a model. The model may fail. */
export async function sendTrace(
  request: APIRequestContext,
  key: string,
  { name = "answer-question", failed = false } = {},
): Promise<void> {
  const start = Date.now() - 60_000;
  const at = (ms: number) => new Date(start + ms).toISOString();
  const status = failed ? "error" : "ok";
  const body = {
    id: randomUUID(),
    session_id: "chat-1",
    tags: ["e2e"],
    spans: [
      {
        id: "root",
        name,
        kind: "chain",
        status,
        started_at: at(0),
        ended_at: at(1_500),
        input: "When does my order arrive?",
        output: failed ? null : "On Tuesday.",
      },
      {
        id: "search",
        parent_id: "root",
        name: "find-orders",
        kind: "retrieval",
        started_at: at(10),
        ended_at: at(210),
        output: { documents: [{ id: "order-7", text: "Order 7 arrives on Tuesday.", score: 0.9 }] },
      },
      {
        id: "model",
        parent_id: "root",
        name: "write-answer",
        kind: "llm",
        status,
        started_at: at(220),
        ended_at: at(1_480),
        provider: "example",
        model: "example-model",
        input_tokens: 120,
        output_tokens: 8,
        ...(failed && { error_type: "ProviderTimeout", error_message: "No answer in 30 s" }),
      },
    ],
  };
  const response = await request.post(`${API}/traces`, {
    data: body,
    headers: { Authorization: `Bearer ${key}` },
  });
  expect(response.ok(), await response.text()).toBe(true);
}

/** Fails a test when the page logs an error or a request that should work does not. */
export const test = base.extend<{ quiet: void }>({
  quiet: [
    async ({ page }, use) => {
      const problems: string[] = [];
      page.on("pageerror", (e) => problems.push(e.message));
      page.on("response", (r) => {
        if (r.status() >= 500) problems.push(`${r.status()} ${r.url()}`);
      });
      await use();
      expect(problems).toEqual([]);
    },
    { auto: true },
  ],
});
export { expect };

import type { Schemas } from "./api";

export type ExampleIn = Schemas["DatasetVersionIn"]["examples"][number];

/** One JSON object per line. Errors name the line; the API checks the fields. */
export function parseExamples(text: string): ExampleIn[] {
  const examples: ExampleIn[] = [];
  text.split(/\r?\n/).forEach((line, index) => {
    if (!line.trim()) return;
    let value: unknown;
    try {
      value = JSON.parse(line);
    } catch {
      throw new Error(`Line ${index + 1} is not valid JSON`);
    }
    if (value === null || typeof value !== "object" || Array.isArray(value)) {
      throw new Error(`Line ${index + 1} is not a JSON object`);
    }
    examples.push(value as ExampleIn);
  });
  if (!examples.length) throw new Error("The file has no examples");
  return examples;
}

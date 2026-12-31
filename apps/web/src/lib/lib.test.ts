import { describe, expect, it } from "vitest";
import { toFailure } from "./api";
import { OTHER_MODELS, costSeries } from "./cost";
import { diffLines } from "./diff";
import { configFields, readConfig } from "./evaluator-config";
import { ago, count, duration, percent, usd, usdTick } from "./format";
import { isActive, isFinished, parseRunKey, runKey } from "./jobs";
import { parseExamples } from "./jsonl";
import { evaluatorMetrics, runMetrics } from "./metrics";
import { safeNext } from "./navigation";
import { fillBuckets, windowOf } from "./ranges";
import { type Span, selfTimeByKind, spanRows } from "./spans";
import type { Schemas } from "./api";

describe("format", () => {
  it("never shows an unknown value as zero", () => {
    for (const format of [count, duration, usd, percent]) expect(format(null)).toBe("–");
    expect(percent(0, 0)).toBe("–");
  });
  it("keeps small costs visible", () => {
    expect(usd(0.000012)).toBe("$0.000012");
    expect(usd(0)).toBe("$0");
    expect(usd(1234.5)).toBe("$1,234.50");
    expect([0.0255, 0.034, 0.5].map(usdTick)).toEqual(["$0.0255", "$0.034", "$0.5"]);
  });
  it("picks a readable unit", () => {
    expect([0.4, 999, 1_500, 61_000].map(duration)).toEqual([
      "<1 ms",
      "999 ms",
      "1.50 s",
      "1 min 1 s",
    ]);
    expect(count(12_345)).toBe("12.3K");
    expect(ago("2026-01-01T00:00:00Z", Date.parse("2026-01-01T02:30:00Z"))).toBe("2 h ago");
  });
});

describe("safeNext", () => {
  it("keeps paths of this site", () => {
    expect(safeNext("/p/1/traces?q=a")).toBe("/p/1/traces?q=a");
  });
  it.each([
    null,
    "",
    "https://evil.test/x",
    "//evil.test",
    "/\\evil.test",
    "javascript:alert(1)",
    "/..//evil.test",
  ])("sends %s to the projects", (value) => expect(safeNext(value)).toBe("/projects"));
});

describe("toFailure", () => {
  it("names the field that is wrong", () => {
    const failure = toFailure(422, {
      error: {
        code: "validation_error",
        message: "Invalid",
        details: [{ loc: ["body", "name"], message: "too long" }],
      },
    });
    expect(failure.message).toBe("name: too long");
  });
  it("copes with an answer that is not ours", () => {
    expect(toFailure(502, "<html>").message).toBe("The server answered with status 502");
  });
});

function span(id: string, parent: string | null, start: number, ms: number, kind = "chain") {
  return {
    id,
    external_id: id,
    parent_external_id: parent,
    name: id,
    kind,
    started_at: new Date(start).toISOString(),
    latency_ms: ms,
  } as unknown as Span;
}

describe("spans", () => {
  const spans = [
    span("b", "root", 50, 50, "llm"),
    span("a", "root", 0, 40, "tool"),
    span("root", null, 0, 100),
  ];
  it("orders the tree by time and places each bar", () => {
    const rows = spanRows(spans, new Set());
    expect(rows.map((r) => [r.span.external_id, r.depth, r.left, r.width])).toEqual([
      ["root", 0, 0, 100],
      ["a", 1, 0, 40],
      ["b", 1, 50, 50],
    ]);
    expect(spanRows(spans, new Set(["root"]))).toHaveLength(1);
  });
  it("shows a span whose parent never arrived", () => {
    expect(spanRows([span("lost", "missing", 0, 1)], new Set())[0]?.depth).toBe(0);
  });
  it("counts parallel children once and never goes below zero", () => {
    const parallel = [
      span("root", null, 0, 100),
      span("x", "root", 10, 60, "tool"),
      span("y", "root", 30, 60, "tool"),
      span("late", "root", 90, 500, "llm"),
    ];
    const own = Object.fromEntries(selfTimeByKind(parallel).map((p) => [p.kind, p.ms]));
    expect(own).toEqual({ chain: 10, tool: 120, llm: 500 });
  });
});

describe("fillBuckets", () => {
  it("adds quiet days without inventing a latency", () => {
    const now = Date.parse("2026-01-08T12:00:00Z");
    const filled = fillBuckets(
      [{ bucket: "2026-01-05T00:00:00Z", requests: 3, p95: 10 as number | null }],
      "day",
      "7d",
      { requests: 0, p95: null },
      now,
    );
    expect(filled).toHaveLength(8);
    expect(filled.reduce((sum, p) => sum + p.requests, 0)).toBe(3);
    expect(filled[0]).toMatchObject({ requests: 0, p95: null });
    expect(windowOf("24h", now).start).toBe("2026-01-07T12:00:00.000Z");
  });
});

describe("diffLines", () => {
  it("finds the changed line", () => {
    expect(diffLines("a\nb\nc", "a\nx\nc").map((l) => l.kind[0] + l.text)).toEqual([
      "sa",
      "rb",
      "ax",
      "sc",
    ]);
  });
  it("gives back both texts", () => {
    const [before, after] = ["one\ntwo\n\nthree", "zero\none\nthree\nfour"];
    const lines = diffLines(before, after);
    const side = (without: string) =>
      lines
        .filter((l) => l.kind !== without)
        .map((l) => l.text)
        .join("\n");
    expect([side("added"), side("removed")]).toEqual([before, after]);
  });
});

describe("parseExamples", () => {
  it("skips blank lines", () => {
    expect(parseExamples('{"id":"1"}\r\n\n{"id":"2"}\n')).toHaveLength(2);
  });
  it.each([
    ['{"id":1}\n{oops', "Line 2 is not valid JSON"],
    ["[1]", "Line 1 is not a JSON object"],
    ["\n", "The file has no examples"],
  ])("explains %j", (text, message) => expect(() => parseExamples(text)).toThrow(message));
});

describe("evaluator settings", () => {
  const fields = configFields({
    required: ["pattern"],
    properties: {
      threshold: { type: "number", default: 1, minimum: 0, maximum: 1 },
      pattern: { type: "string" },
      full: { type: "boolean", default: false },
      substrings: {
        anyOf: [{ type: "array", items: { type: "string" } }, { type: "null" }],
        default: null,
      },
      json_schema: { anyOf: [{ type: "object" }, { type: "null" }] },
    },
  });
  it("reads the types behind optional settings", () => {
    expect(fields.map((f) => f.type)).toEqual(["number", "string", "boolean", "list", "json"]);
  });
  it("sends only what was filled in", () => {
    expect(
      readConfig(fields, { pattern: "a+", full: "false", substrings: "x\n\n y ", threshold: "" }),
    ).toEqual({
      pattern: "a+",
      full: false,
      substrings: ["x", "y"],
    });
    expect(
      readConfig(fields, { pattern: "a", json_schema: '{"type":"object"}' }).json_schema,
    ).toEqual({ type: "object" });
  });
  it("refuses gaps and broken JSON", () => {
    expect(() => readConfig(fields, {})).toThrow("pattern is required");
    expect(() => readConfig(fields, { pattern: "a", json_schema: "{" })).toThrow("not valid JSON");
  });
});

const summary = (changes: Partial<Schemas["RunSummary"]>): Schemas["RunSummary"] => ({
  cases: 10,
  passed: 5,
  failed: 5,
  undecided: 0,
  pass_rate: 0.5,
  evaluators: {},
  latency_p50_ms: 100,
  latency_p95_ms: 200,
  latency_p99_ms: 200,
  total_cost_usd: null,
  mean_cost_usd: null,
  total_input_tokens: 0,
  total_output_tokens: 10,
  ...changes,
});

describe("metrics", () => {
  it("knows which direction is better", () => {
    const metrics = runMetrics(
      summary({}),
      summary({ pass_rate: 0.4, latency_p95_ms: 100, total_input_tokens: 5 }),
    );
    const found = Object.fromEntries(metrics.map((m) => [m.label, [m.change, m.verdict]]));
    expect(found["Cases passed"]).toEqual(["−10.0 points", "worse"]);
    expect(found["P95 latency"]).toEqual(["−50.0%", "better"]);
    expect(found["P50 latency"]).toEqual(["No change", "same"]);
    expect(found["Mean cost per case"]).toEqual(["–", "unknown"]);
    expect(found["Input tokens"]).toEqual(["+5", "worse"]); // no percentage of zero
  });
  it("lists evaluators that only one run has as unknown", () => {
    const evaluators = {
      exact: { passed: 1, failed: 1, unavailable: 3, errors: 0, pass_rate: 0.5, mean_score: 0.5 },
    };
    expect(evaluatorMetrics(summary({ evaluators }), summary({}))[0]).toMatchObject({
      label: "exact",
      verdict: "unknown",
      measured: "2 / 0",
    });
  });
});

describe("costSeries", () => {
  it("adds everything past the seven largest models up", () => {
    const models = Array.from({ length: 9 }, (_, i) => ({
      provider: "p",
      model: `m${i}`,
      estimated_cost_usd: i,
    }));
    const series = models.map((m) => ({ ...m, bucket: "2026-01-01T00:00:00Z" }));
    const { names, points } = costSeries({
      bucket: "day",
      models,
      series,
    } as unknown as Schemas["Cost"]);
    expect(names).toHaveLength(8);
    expect(points[0]?.[OTHER_MODELS]).toBe(1); // m1; m0 cost nothing
    expect(names.reduce((sum, n) => sum + Number(points[0]?.[n]), 0)).toBe(36);
  });
});

describe("jobs", () => {
  it("tells running from finished", () => {
    expect(["QUEUED", "RUNNING"].every((status) => isActive({ status }))).toBe(true);
    expect(
      ["FAILED", "CANCELLED"].some((status) => isFinished({ status }) || isActive({ status })),
    ).toBe(false);
  });
  it("reads back the runs it named", () => {
    expect(parseRunKey(runKey("e", "r"))).toEqual({ experimentId: "e", runId: "r" });
    expect(parseRunKey(null)).toEqual({ experimentId: undefined, runId: undefined });
  });
});

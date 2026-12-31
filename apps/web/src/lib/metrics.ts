import type { Schemas } from "./api";
import { count, duration, percent, score, usd } from "./format";

type Summary = Schemas["RunSummary"];

export interface Metric {
  label: string;
  baseline: number | null;
  candidate: number | null;
  format: (value: number | null) => string;
  change: string;
  /** Unknown when a side was not measured, neutral when nothing changed. */
  verdict: "better" | "worse" | "same" | "unknown";
}

function metric(
  label: string,
  baseline: number | null,
  candidate: number | null,
  format: Metric["format"],
  higherIsBetter: boolean,
  absolute?: (difference: number) => string,
): Metric {
  if (baseline === null || candidate === null) {
    return { label, baseline, candidate, format, change: "–", verdict: "unknown" };
  }
  const difference = candidate - baseline;
  if (Math.abs(difference) < 1e-9) {
    return { label, baseline, candidate, format, change: "No change", verdict: "same" };
  }
  const sign = difference > 0 ? "+" : "−";
  const size = absolute
    ? absolute(Math.abs(difference))
    : baseline === 0
      ? format(Math.abs(difference))
      : percent(Math.abs(difference / baseline));
  return {
    label,
    baseline,
    candidate,
    format,
    change: sign + size,
    verdict: difference > 0 === higherIsBetter ? "better" : "worse",
  };
}

const points = (difference: number) => `${(difference * 100).toFixed(1)} points`;

export function runMetrics(a: Summary, b: Summary): Metric[] {
  const share = (value: number | null) => percent(value);
  return [
    metric("Cases passed", a.pass_rate, b.pass_rate, share, true, points),
    metric("P50 latency", a.latency_p50_ms, b.latency_p50_ms, duration, false),
    metric("P95 latency", a.latency_p95_ms, b.latency_p95_ms, duration, false),
    metric("Mean cost per case", a.mean_cost_usd, b.mean_cost_usd, usd, false),
    metric("Input tokens", a.total_input_tokens, b.total_input_tokens, count, false),
    metric("Output tokens", a.total_output_tokens, b.total_output_tokens, count, false),
  ];
}

export function evaluatorMetrics(a: Summary, b: Summary): (Metric & { measured: string })[] {
  const names = [...new Set([...Object.keys(a.evaluators), ...Object.keys(b.evaluators)])].sort();
  return names.map((name) => {
    const before = a.evaluators[name];
    const after = b.evaluators[name];
    const measured = (s: typeof before) => (s ? s.passed + s.failed : 0);
    return {
      ...metric(name, before?.mean_score ?? null, after?.mean_score ?? null, score, true, (d) =>
        d.toFixed(2),
      ),
      measured: `${count(measured(before))} / ${count(measured(after))}`,
    };
  });
}

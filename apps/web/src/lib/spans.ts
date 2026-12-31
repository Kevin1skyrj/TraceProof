import type { Schemas } from "./api";

export type Span = Schemas["SpanOut"];

export interface SpanRow {
  span: Span;
  depth: number;
  children: number;
  /** Position on the waterfall, in percent of the trace. */
  left: number;
  width: number;
}

const byStart = (a: Span, b: Span) =>
  a.started_at.localeCompare(b.started_at) || a.external_id.localeCompare(b.external_id);

/** Depth-first rows of the span tree, without the children of collapsed spans. */
export function spanRows(spans: Span[], collapsed: ReadonlySet<string>): SpanRow[] {
  if (!spans.length) return [];
  const ids = new Set(spans.map((s) => s.external_id));
  const children = new Map<string | null, Span[]>();
  for (const span of [...spans].sort(byStart)) {
    const parent = span.parent_external_id;
    const key = parent !== null && ids.has(parent) ? parent : null;
    children.set(key, [...(children.get(key) ?? []), span]);
  }
  const start = Math.min(...spans.map((s) => Date.parse(s.started_at)));
  // Children can outlive the root, for example when a stream is still being read.
  const end = Math.max(...spans.map((s) => Date.parse(s.started_at) + s.latency_ms));
  const total = Math.max(end - start, 0.001);
  const rows: SpanRow[] = [];
  const visit = (span: Span, depth: number) => {
    const below = children.get(span.external_id) ?? [];
    const left = ((Date.parse(span.started_at) - start) / total) * 100;
    const width = Math.min((span.latency_ms / total) * 100, 100 - left);
    rows.push({ span, depth, children: below.length, left, width });
    if (!collapsed.has(span.external_id)) below.forEach((child) => visit(child, depth + 1));
  };
  (children.get(null) ?? []).forEach((root) => visit(root, 0));
  return rows;
}

/** Time per kind that no child accounts for. Parallel children are counted once. */
export function selfTimeByKind(spans: Span[]): { kind: string; ms: number }[] {
  const totals = new Map<string, number>();
  for (const span of spans) {
    const start = Date.parse(span.started_at);
    const end = start + span.latency_ms;
    const covered = spans
      .filter((s) => s.parent_external_id === span.external_id)
      .map((s) => {
        const from = Date.parse(s.started_at);
        return [Math.max(from, start), Math.min(from + s.latency_ms, end)] as const;
      })
      .filter(([from, to]) => to > from)
      .sort((a, b) => a[0] - b[0]);
    let own = span.latency_ms;
    let reached = start;
    for (const [from, to] of covered) {
      own -= Math.max(0, to - Math.max(from, reached));
      reached = Math.max(reached, to);
    }
    totals.set(span.kind, (totals.get(span.kind) ?? 0) + Math.max(own, 0));
  }
  return [...totals].map(([kind, ms]) => ({ kind, ms })).sort((a, b) => b.ms - a.ms);
}

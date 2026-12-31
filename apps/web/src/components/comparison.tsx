"use client";

import { useState } from "react";
import type { Schemas } from "@/lib/api";
import { count, plural, usdTick } from "@/lib/format";
import { type Metric, evaluatorMetrics, runMetrics } from "@/lib/metrics";
import { Answer, Results } from "./case-results";
import { CostQualityChart } from "./charts";
import { type Columns, DataTable } from "./data-table";
import { Button } from "./ui/controls";
import { Badge, Code, Empty, Panel, State } from "./ui/display";

type Outcome = Schemas["CompareOut"];
type Case = Schemas["CaseComparison"];

const ORDER = ["regression", "failing", "fixed", "undecided", "passing"] as const;
const TITLES: Record<(typeof ORDER)[number], string> = {
  regression: "Newly failing",
  failing: "Still failing",
  fixed: "Fixed",
  undecided: "Undecided",
  passing: "Still passing",
};
const VERDICTS = { better: "good", worse: "bad", same: "neutral", unknown: "neutral" } as const;

const right = { number: true };
const metricColumns: Columns<Metric> = [
  { header: "Metric", accessorKey: "label" },
  { header: "Baseline", meta: right, cell: ({ row: { original: m } }) => m.format(m.baseline) },
  { header: "Candidate", meta: right, cell: ({ row: { original: m } }) => m.format(m.candidate) },
  {
    header: "Change",
    meta: right,
    cell: ({ row: { original: m } }) =>
      m.verdict === "unknown" ? (
        <span className="text-soft">Not measured</span>
      ) : (
        <Badge tone={VERDICTS[m.verdict]}>
          {m.change}
          {m.verdict !== "same" && <span className="font-normal">({m.verdict})</span>}
        </Badge>
      ),
  },
];
const evaluatorColumns: Columns<Metric & { measured: string }> = [
  { header: "Evaluator, mean score", accessorKey: "label" },
  ...(metricColumns.slice(1) as Columns<Metric & { measured: string }>),
  { header: "Measured", accessorKey: "measured", meta: right },
];
const gateColumns: Columns<Schemas["GateResult"]> = [
  { header: "Gate", accessorKey: "name" },
  {
    header: "Result",
    cell: ({ row }) => <State value={row.original.passed ? "PASSED" : "FAILED"} />,
  },
  { header: "Why", accessorKey: "detail" },
];

function CaseRow({ value: c }: { value: Case }) {
  return (
    <details className="px-4 py-2">
      <summary className="cursor-pointer text-sm">
        <span className="inline-flex w-[calc(100%-1.25rem)] flex-wrap items-center gap-2 align-top">
          <span className="font-mono text-xs text-soft">{c.example_id}</span>
          <span className="min-w-40 flex-1 truncate">{c.query}</span>
          {c.newly_failing.length > 0 && (
            <span className="text-xs text-soft">{c.newly_failing.join(", ")}</span>
          )}
          {c.lost.length > 0 && <Badge tone="warn">No longer measured: {c.lost.join(", ")}</Badge>}
          <State value={c.change} />
        </span>
      </summary>
      <div className="mt-3 space-y-4 pb-2 pl-4">
        <Code>{c.query}</Code>
        <div className="grid gap-4 grid-cols-1 lg:grid-cols-2">
          {(["baseline", "candidate"] as const).map((side) => (
            <section key={side} className="space-y-2">
              <h3 className="text-xs font-medium text-soft">
                {side === "baseline" ? "Baseline" : "Candidate"}
              </h3>
              <Answer value={{ ...EMPTY, ...c[side] }} />
              <Results results={c[side].results} />
            </section>
          ))}
        </div>
      </div>
    </details>
  );
}
const EMPTY = {
  error: null,
  latency_ms: null,
  input_tokens: null,
  output_tokens: null,
  cost_usd: null,
};
const PAGE = 50;

function Cases({ outcome }: { outcome: Outcome }) {
  const first = ORDER.find((c) => outcome.counts[c]) ?? "passing";
  const [shown, setShown] = useState<(typeof ORDER)[number]>(first);
  const [limit, setLimit] = useState(PAGE);
  const cases = outcome.comparison.cases.filter((c) => c.change === shown);
  return (
    <Panel title="Cases" flush>
      <div role="group" aria-label="Which cases" className="flex flex-wrap gap-1.5 px-4 pb-3">
        {ORDER.map((change) => (
          <Button
            key={change}
            size="small"
            tone={change === shown ? "primary" : "plain"}
            aria-pressed={change === shown}
            onClick={() => {
              setShown(change);
              setLimit(PAGE);
            }}
          >
            {TITLES[change]} {count(outcome.counts[change] ?? 0)}
          </Button>
        ))}
      </div>
      {cases.length ? (
        <div className="divide-y border-t">
          {cases.slice(0, limit).map((c) => (
            <CaseRow key={c.example_id} value={c} />
          ))}
          {cases.length > limit && (
            <div className="p-2 text-center">
              <Button tone="ghost" onClick={() => setLimit(limit + PAGE)}>
                Show more ({count(cases.length - limit)} left)
              </Button>
            </div>
          )}
        </div>
      ) : (
        <Empty title="No cases in this group" />
      )}
    </Panel>
  );
}

export function ComparisonView({ outcome }: { outcome: Outcome }) {
  const { comparison, gates } = outcome;
  const { baseline, candidate, baseline_summary: before, candidate_summary: after } = comparison;
  const measurable = [before, after].every((s) => s.pass_rate !== null && s.mean_cost_usd !== null);
  return (
    <div className="space-y-5">
      <p className="text-sm text-soft">
        <span className="font-medium text-ink">{candidate.name}</span> against{" "}
        <span className="font-medium text-ink">{baseline.name}</span> on {candidate.dataset}.
        Measured on: {candidate.source}
        {baseline.source !== candidate.source && ` (baseline: ${baseline.source})`}.
      </p>
      {outcome.lost_measurements > 0 && (
        <p role="status" className="rounded-md bg-warn-wash px-3 py-2 text-sm text-warn">
          {plural(outcome.lost_measurements, "result")} of the baseline{" "}
          {outcome.lost_measurements === 1 ? "has" : "have"} no counterpart in the candidate, so a
          regression could be hidden.
        </p>
      )}
      {gates.length > 0 && (
        <Panel title={outcome.passed ? "All gates passed" : "Gates failed"} flush>
          <DataTable
            label="Gates"
            rows={gates}
            columns={gateColumns}
            rowKey={(g) => g.name}
            empty={null}
          />
        </Panel>
      )}
      <div className="grid gap-5 grid-cols-1 xl:grid-cols-2">
        <Panel title="Metrics" flush>
          <DataTable
            label="Metrics"
            rows={runMetrics(before, after)}
            columns={metricColumns}
            rowKey={(m) => m.label}
            empty={null}
          />
        </Panel>
        <Panel title="Cost against quality">
          {measurable && !before.mean_cost_usd && !after.mean_cost_usd ? (
            <Empty title="No trade-off">Neither run has a cost, so only the metrics differ.</Empty>
          ) : measurable ? (
            <CostQualityChart
              formatCost={usdTick}
              points={[
                {
                  name: "Baseline",
                  cost: before.mean_cost_usd ?? 0,
                  quality: (before.pass_rate ?? 0) * 100,
                  color: "var(--series-1)",
                },
                {
                  name: "Candidate",
                  cost: after.mean_cost_usd ?? 0,
                  quality: (after.pass_rate ?? 0) * 100,
                  color: "var(--series-2)",
                },
              ]}
            />
          ) : (
            <Empty title="Not enough data">
              Both runs need a pass rate and a known cost for every case.
            </Empty>
          )}
        </Panel>
      </div>
      <Panel title="Evaluators" flush>
        <DataTable
          label="Evaluators"
          rows={evaluatorMetrics(before, after)}
          columns={evaluatorColumns}
          rowKey={(m) => m.label}
          empty={null}
        />
      </Panel>
      <Cases key={`${baseline.name}/${candidate.name}`} outcome={outcome} />
    </div>
  );
}

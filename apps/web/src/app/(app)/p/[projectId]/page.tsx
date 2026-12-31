"use client";

import Link from "next/link";
import { type Point, RankedBars, TimeChart } from "@/components/charts";
import { type Columns, CellLink, DataTable } from "@/components/data-table";
import { Loaded } from "@/components/loaded";
import { RangeSelect } from "@/components/range-select";
import { Button } from "@/components/ui/controls";
import { Badge, Code, Empty, PageHeader, Panel, Stat, Stats } from "@/components/ui/display";
import { type Schemas, api, data } from "@/lib/api";
import { ago, count, duration, percent, usd } from "@/lib/format";
import { useList, useProject, useProjectId, useRange } from "@/lib/hooks";
import { type RangeKey, fillBuckets, windowOf } from "@/lib/ranges";

type Overview = Schemas["Overview"];

const SNIPPET = `from traceproof import TraceProof

client = TraceProof(api_key="tp_...", project="my-app")

@client.trace(name="answer")
def answer(question: str) -> str:
    ...`;

function GettingStarted({ projectId }: { projectId: string }) {
  return (
    <Panel title="Send your first trace" className="mt-5">
      <p className="mb-3 text-sm text-soft">
        Nothing was recorded in this period. Create an API key, then wrap a function of your
        application:
      </p>
      <Code>{SNIPPET}</Code>
      <Button asChild className="mt-3">
        <Link href={`/p/${projectId}/api-keys`}>Create an API key</Link>
      </Button>
    </Panel>
  );
}

function Figures({ o }: { o: Overview }) {
  const measured = o.evaluations_passed + o.evaluations_failed;
  return (
    <Stats>
      <Stat label="Requests" value={count(o.requests)} />
      <Stat
        label="Error rate"
        value={percent(o.errors, o.requests)}
        note={`${count(o.errors)} failed`}
      />
      <Stat
        label="P95 latency"
        value={duration(o.latency_p95_ms)}
        note={`P50 ${duration(o.latency_p50_ms)} · P99 ${duration(o.latency_p99_ms)}`}
      />
      <Stat
        label="Time to first token, P50"
        value={duration(o.ttft_p50_ms)}
        note={o.ttft_p50_ms === null ? "Not reported" : `P95 ${duration(o.ttft_p95_ms)}`}
      />
      <Stat
        label="Estimated cost"
        value={
          o.requests > 0 && o.cost_unknown === o.requests ? "Unknown" : usd(o.estimated_cost_usd)
        }
        note={
          o.cost_unknown > 0
            ? `Without ${count(o.cost_unknown)} of unknown cost`
            : `${count(o.input_tokens + o.output_tokens)} tokens`
        }
      />
      <Stat
        label="Evaluations passed"
        value={percent(o.evaluations_passed, measured)}
        note={`${count(measured)} measured`}
      />
    </Stats>
  );
}

function trafficPoints(o: Overview, range: RangeKey): Point[] {
  const empty = { requests: 0, errors: 0, latency_p95_ms: null };
  return fillBuckets(o.series, o.bucket, range, empty).map((p) => ({
    ...p,
    successful: p.requests - p.errors,
  }));
}

export default function OverviewPage() {
  const projectId = useProjectId();
  const project = useProject();
  const [range] = useRange();
  const query = () => ({ params: { query: { project_id: projectId, ...windowOf(range) } } });
  const overview = useList(["overview", projectId, range], () =>
    data(api.GET("/api/v1/analytics/overview", query())),
  );
  const failures = useList(["failures", projectId, range], () =>
    data(api.GET("/api/v1/analytics/failures", query())),
  );
  const quality = useList(["quality", projectId, range], () =>
    data(api.GET("/api/v1/analytics/quality", query())),
  );
  const errors: Columns<Schemas["ErrorGroup"]> = [
    {
      header: "Error",
      cell: ({ row: { original: e } }) => (
        <CellLink href={`/p/${projectId}/traces/${e.trace_id}`}>{e.error_type}</CellLink>
      ),
    },
    {
      header: "Step",
      cell: ({ row: { original: e } }) => (
        <span className="inline-flex items-center gap-2">
          {e.name} <Badge>{e.kind}</Badge>
        </span>
      ),
    },
    { header: "Count", meta: { number: true }, cell: ({ row }) => count(row.original.count) },
    { header: "Last seen", meta: { number: true }, cell: ({ row }) => ago(row.original.last_seen) },
  ];
  const tools: Columns<Schemas["ToolUsage"]> = [
    { header: "Tool", accessorKey: "name" },
    { header: "Calls", meta: { number: true }, cell: ({ row }) => count(row.original.calls) },
    {
      header: "Failed",
      meta: { number: true },
      cell: ({ row: { original: t } }) => percent(t.errors, t.calls),
    },
    { header: "P95", meta: { number: true }, cell: ({ row }) => duration(row.original.p95_ms) },
  ];
  return (
    <>
      <PageHeader title={project.data?.name ?? "Overview"} description={project.data?.description}>
        <RangeSelect />
      </PageHeader>
      <Loaded query={overview}>
        {(o) => (
          <>
            <Figures o={o} />
            {o.requests === 0 ? (
              <GettingStarted projectId={projectId} />
            ) : (
              <div className="mt-5 grid gap-5 grid-cols-1 xl:grid-cols-2">
                <TimeChart
                  title="Requests"
                  kind="stacked"
                  bucket={o.bucket}
                  points={trafficPoints(o, range)}
                  format={count}
                  series={[
                    { key: "successful", label: "Successful", color: "var(--series-1)" },
                    { key: "errors", label: "Failed", color: "var(--mark-bad)" },
                  ]}
                />
                <TimeChart
                  title="P95 latency"
                  bucket={o.bucket}
                  points={trafficPoints(o, range)}
                  format={duration}
                  series={[{ key: "latency_p95_ms", label: "P95", color: "var(--series-1)" }]}
                />
              </div>
            )}
          </>
        )}
      </Loaded>
      <div className="mt-5 grid items-start gap-5 grid-cols-1 xl:grid-cols-2">
        <div className="space-y-5">
          <Panel title="Most frequent errors" flush>
            <Loaded query={failures}>
              {(f) => (
                <DataTable
                  label="Most frequent errors"
                  rows={f.errors}
                  columns={errors}
                  rowKey={(e) => `${e.error_type}/${e.kind}/${e.name}`}
                  empty={<Empty title="No errors in this period" />}
                />
              )}
            </Loaded>
          </Panel>
          <Panel title="Tool usage" flush>
            <Loaded query={failures}>
              {(f) => (
                <DataTable
                  label="Tool usage"
                  rows={f.tools}
                  columns={tools}
                  rowKey={(t) => t.name}
                  empty={<Empty title="No tool calls in this period" />}
                />
              )}
            </Loaded>
          </Panel>
        </div>
        <Panel title="Pass rate by evaluator">
          <Loaded query={quality}>
            {(q) =>
              q.evaluators.length ? (
                <RankedBars
                  max={1}
                  format={(v) => percent(v)}
                  rows={q.evaluators.map((e) => ({
                    label: e.evaluator,
                    value: e.passed + e.failed ? e.passed / (e.passed + e.failed) : null,
                    note: `${count(e.passed + e.failed)} measured`,
                  }))}
                />
              ) : (
                <Empty title="No evaluations in this period">
                  Run an experiment to measure quality.
                </Empty>
              )
            }
          </Loaded>
        </Panel>
      </div>
    </>
  );
}

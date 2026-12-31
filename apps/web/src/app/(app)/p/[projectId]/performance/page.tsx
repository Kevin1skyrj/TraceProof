"use client";

import { TimeChart } from "@/components/charts";
import { type Columns, DataTable } from "@/components/data-table";
import { Loaded } from "@/components/loaded";
import { RangeSelect } from "@/components/range-select";
import { Badge, Empty, PageHeader, Panel } from "@/components/ui/display";
import { type Schemas, api, data } from "@/lib/api";
import { count, duration, percent } from "@/lib/format";
import { useList, useProjectId, useRange } from "@/lib/hooks";
import { fillBuckets, windowOf } from "@/lib/ranges";

const right = { number: true };
const models: Columns<Schemas["ModelUsage"]> = [
  { header: "Model", accessorFn: (m) => `${m.provider} / ${m.model}` },
  { header: "Calls", accessorKey: "requests", meta: right, cell: (c) => count(c.getValue()) },
  {
    header: "Failed",
    accessorFn: (m) => m.errors / m.requests,
    meta: right,
    cell: (c) => percent(c.getValue()),
  },
  {
    header: "P50",
    accessorKey: "latency_p50_ms",
    meta: right,
    cell: (c) => duration(c.getValue()),
  },
  {
    header: "P95",
    accessorKey: "latency_p95_ms",
    meta: right,
    cell: (c) => duration(c.getValue()),
  },
  {
    header: "First token, P50",
    accessorKey: "ttft_p50_ms",
    meta: right,
    cell: (c) => duration(c.getValue()),
  },
];
const steps: Columns<Schemas["Step"]> = [
  { header: "Step", accessorKey: "name" },
  { header: "Kind", accessorKey: "kind", cell: (c) => <Badge>{c.getValue()}</Badge> },
  { header: "Calls", accessorKey: "calls", meta: right, cell: (c) => count(c.getValue()) },
  {
    header: "Failed",
    accessorFn: (s) => s.errors / s.calls,
    meta: right,
    cell: (c) => percent(c.getValue()),
  },
  { header: "P50", accessorKey: "p50_ms", meta: right, cell: (c) => duration(c.getValue()) },
  { header: "P95", accessorKey: "p95_ms", meta: right, cell: (c) => duration(c.getValue()) },
];

export default function PerformancePage() {
  const projectId = useProjectId();
  const [range] = useRange();
  const query = () => ({ params: { query: { project_id: projectId, ...windowOf(range) } } });
  const latency = useList(["latency", projectId, range], () =>
    data(api.GET("/api/v1/analytics/latency", query())),
  );
  const usage = useList(["cost", projectId, range], () =>
    data(api.GET("/api/v1/analytics/cost", query())),
  );
  return (
    <>
      <PageHeader
        title="Model performance"
        description="Speed and reliability of models and steps."
      >
        <RangeSelect />
      </PageHeader>
      <div className="space-y-5">
        <Loaded query={latency}>
          {(l) => (
            <TimeChart
              title="Request latency"
              bucket={l.bucket}
              points={fillBuckets(
                l.series as {
                  bucket: string;
                  p50_ms: number | null;
                  p95_ms: number | null;
                  p99_ms: number | null;
                }[],
                l.bucket,
                range,
                {
                  p50_ms: null,
                  p95_ms: null,
                  p99_ms: null,
                },
              )}
              format={duration}
              series={[
                { key: "p50_ms", label: "P50", color: "var(--series-1)" },
                { key: "p95_ms", label: "P95", color: "var(--series-2)" },
                { key: "p99_ms", label: "P99", color: "var(--series-3)" },
              ]}
            />
          )}
        </Loaded>
        <Panel title="Models" flush>
          <Loaded query={usage}>
            {(u) => (
              <DataTable
                label="Models"
                sortable
                rows={u.models}
                columns={models}
                rowKey={(m) => `${m.provider}/${m.model}`}
                empty={<Empty title="No model calls in this period" />}
              />
            )}
          </Loaded>
        </Panel>
        <Panel title="Slowest steps" flush>
          <Loaded query={latency}>
            {(l) => (
              <DataTable
                label="Slowest steps"
                sortable
                rows={l.steps}
                columns={steps}
                rowKey={(s) => `${s.kind}/${s.name}`}
                empty={<Empty title="No steps in this period" />}
              />
            )}
          </Loaded>
        </Panel>
      </div>
    </>
  );
}

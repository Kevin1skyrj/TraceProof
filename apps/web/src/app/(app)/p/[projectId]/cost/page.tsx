"use client";

import Link from "next/link";
import { HUES, OTHER, TimeChart } from "@/components/charts";
import { type Columns, DataTable } from "@/components/data-table";
import { Loaded } from "@/components/loaded";
import { RangeSelect } from "@/components/range-select";
import { Empty, PageHeader, Panel, Stat, Stats } from "@/components/ui/display";
import { type Schemas, api, data } from "@/lib/api";
import { OTHER_MODELS, costSeries, modelName } from "@/lib/cost";
import { count, percent, usd, usdTick } from "@/lib/format";
import { useList, useProjectId, useRange } from "@/lib/hooks";
import { fillBuckets, windowOf } from "@/lib/ranges";

type Usage = Schemas["ModelUsage"];
const right = { number: true };
const columns: Columns<Usage> = [
  { header: "Model", accessorFn: modelName },
  { header: "Calls", accessorKey: "requests", meta: right, cell: (c) => count(c.getValue()) },
  {
    header: "Input tokens",
    accessorKey: "input_tokens",
    meta: right,
    cell: (c) => count(c.getValue()),
  },
  {
    header: "Output tokens",
    accessorKey: "output_tokens",
    meta: right,
    cell: (c) => count(c.getValue()),
  },
  {
    header: "Estimated cost",
    accessorKey: "estimated_cost_usd",
    meta: right,
    cell: ({ row: { original: m } }) =>
      m.cost_unknown === m.requests ? "Unknown" : usd(m.estimated_cost_usd),
  },
  {
    header: "Calls of unknown cost",
    accessorKey: "cost_unknown",
    meta: right,
    cell: (c) => count(c.getValue()),
  },
];

function Figures({ models }: { models: Usage[] }) {
  const sum = (
    key: "requests" | "input_tokens" | "output_tokens" | "estimated_cost_usd" | "cost_unknown",
  ) => models.reduce((total, m) => total + m[key], 0);
  const calls = sum("requests");
  const known = calls - sum("cost_unknown");
  return (
    <Stats>
      <Stat
        label="Estimated cost"
        value={calls && !known ? "Unknown" : usd(sum("estimated_cost_usd"))}
      />
      <Stat label="Mean per call" value={known ? usd(sum("estimated_cost_usd") / known) : "–"} />
      <Stat label="Model calls" value={count(calls)} />
      <Stat label="Input tokens" value={count(sum("input_tokens"))} />
      <Stat label="Output tokens" value={count(sum("output_tokens"))} />
      <Stat label="Calls with a known cost" value={percent(known, calls)} />
    </Stats>
  );
}

export default function CostPage() {
  const projectId = useProjectId();
  const [range] = useRange();
  const cost = useList(["cost", projectId, range], () =>
    data(
      api.GET("/api/v1/analytics/cost", {
        params: { query: { project_id: projectId, ...windowOf(range) } },
      }),
    ),
  );
  return (
    <>
      <PageHeader
        title="Cost"
        description={
          <>
            Estimated from reported tokens and the prices in{" "}
            <Link href="/settings" className="text-accent underline underline-offset-2">
              settings
            </Link>
            . Your provider&apos;s bill can differ.
          </>
        }
      >
        <RangeSelect />
      </PageHeader>
      <Loaded query={cost}>
        {(c) => {
          const { names, points } = costSeries(c);
          const zero = Object.fromEntries(names.map((n) => [n, 0]));
          return (
            <div className="space-y-5">
              <Figures models={c.models} />
              <TimeChart
                title="Estimated cost by model"
                kind="stacked"
                bucket={c.bucket}
                points={fillBuckets(points, c.bucket, range, zero)}
                format={usd}
                tick={usdTick}
                series={names.map((name, i) => ({
                  key: name,
                  label: name,
                  color: name === OTHER_MODELS ? OTHER : (HUES[i] ?? OTHER),
                }))}
                empty="No call in this period has a known cost. Add prices in the settings."
              />
              <Panel title="By model" flush>
                <DataTable
                  label="Cost by model"
                  sortable
                  rows={c.models}
                  columns={columns}
                  rowKey={modelName}
                  empty={<Empty title="No model calls in this period" />}
                />
              </Panel>
            </div>
          );
        }}
      </Loaded>
    </>
  );
}

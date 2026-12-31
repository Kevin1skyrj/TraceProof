"use client";

import { CellLink, type Columns, DataTable, Pager } from "@/components/data-table";
import { Loaded } from "@/components/loaded";
import { Empty, PageHeader, Panel, State } from "@/components/ui/display";
import { type Schemas, api, data } from "@/lib/api";
import { count, dateTime, percent } from "@/lib/format";
import { useList, useProjectId, useUrlState } from "@/lib/hooks";

const LIMIT = 50;

interface Summary {
  counts: Record<string, number>;
  baseline_name: string;
  candidate_name: string;
  baseline: Schemas["RunSummary"];
  candidate: Schemas["RunSummary"];
}
const summary = (report: Schemas["ReportOut"]) => report.summary as unknown as Summary;

export default function ReportsPage() {
  const projectId = useProjectId();
  const [get, set] = useUrlState();
  const offset = Number(get("offset")) || 0;
  const reports = useList(["reports", projectId, offset], () =>
    data(
      api.GET("/api/v1/regression-reports", {
        params: { query: { project_id: projectId, limit: LIMIT, offset } },
      }),
    ),
  );
  const right = { number: true };
  const columns: Columns<Schemas["ReportOut"]> = [
    {
      header: "Candidate",
      cell: ({ row: { original: r } }) => (
        <>
          <CellLink href={`/p/${projectId}/reports/${r.id}`}>{summary(r).candidate_name}</CellLink>
          <p className="text-xs text-soft">against {summary(r).baseline_name}</p>
        </>
      ),
    },
    {
      header: "Gates",
      cell: ({ row }) => <State value={row.original.passed ? "PASSED" : "FAILED"} />,
    },
    {
      header: "Cases passed",
      meta: right,
      cell: ({ row: { original: r } }) =>
        `${percent(summary(r).baseline.pass_rate)} → ${percent(summary(r).candidate.pass_rate)}`,
    },
    {
      header: "Newly failing",
      meta: right,
      cell: ({ row }) => count(summary(row.original).counts.regression ?? 0),
    },
    {
      header: "Fixed",
      meta: right,
      cell: ({ row }) => count(summary(row.original).counts.fixed ?? 0),
    },
    { header: "Created", meta: right, cell: ({ row }) => dateTime(row.original.created_at) },
  ];
  return (
    <>
      <PageHeader title="Regression reports" description="Saved comparisons and their gates." />
      <Loaded query={reports}>
        {(page) => (
          <Panel flush>
            <DataTable
              label="Regression reports"
              rows={page.items}
              columns={columns}
              rowKey={(r) => r.id}
              empty={<Empty title="No reports yet">Compare two runs and save the result.</Empty>}
            />
            <Pager
              offset={offset}
              limit={LIMIT}
              total={page.total}
              onChange={(next) => set({ offset: next ? String(next) : null })}
            />
          </Panel>
        )}
      </Loaded>
    </>
  );
}

"use client";

import { CellLink, type Columns, DataTable, Pager } from "@/components/data-table";
import { Loaded } from "@/components/loaded";
import { SearchBox } from "@/components/search-box";
import { Badge, Empty, PageHeader, Panel } from "@/components/ui/display";
import { type Schemas, api, data } from "@/lib/api";
import { dateTime, score } from "@/lib/format";
import { useList, useProjectId, useUrlState } from "@/lib/hooks";

const LIMIT = 50;

export default function FeedbackPage() {
  const projectId = useProjectId();
  const [get, set] = useUrlState();
  const label = get("label") ?? "";
  const offset = Number(get("offset")) || 0;
  const feedback = useList(["feedback", projectId, label, offset], () =>
    data(
      api.GET("/api/v1/feedback", {
        params: {
          query: { project_id: projectId, label: label || undefined, limit: LIMIT, offset },
        },
      }),
    ),
  );
  const columns: Columns<Schemas["FeedbackOut"]> = [
    {
      header: "Trace",
      cell: ({ row: { original: f } }) => (
        <CellLink href={`/p/${projectId}/traces/${f.trace_id}`}>{f.trace_name}</CellLink>
      ),
    },
    { header: "Verdict", cell: ({ row }) => <Badge>{row.original.label}</Badge> },
    { header: "Score", meta: { number: true }, cell: ({ row }) => score(row.original.score) },
    {
      header: "Comment",
      cell: ({ row }) => <p className="max-w-xl break-words">{row.original.comment || "–"}</p>,
    },
    { header: "From", cell: ({ row }) => row.original.author ?? "The application" },
    {
      header: "Given",
      meta: { number: true },
      cell: ({ row }) => dateTime(row.original.created_at),
    },
  ];
  return (
    <>
      <PageHeader title="Human feedback" description="Verdicts that people gave on single traces.">
        <SearchBox
          label="Exact verdict"
          value={label}
          onSearch={(value) => set({ label: value, offset: null })}
        />
      </PageHeader>
      <Loaded query={feedback}>
        {(page) => (
          <Panel flush>
            <DataTable
              label="Human feedback"
              rows={page.items}
              columns={columns}
              rowKey={(f) => f.id}
              empty={
                <Empty title={label ? "No feedback with this verdict" : "No feedback yet"}>
                  Open a trace to give a verdict on it.
                </Empty>
              }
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

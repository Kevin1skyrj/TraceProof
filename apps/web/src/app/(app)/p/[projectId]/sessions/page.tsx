"use client";

import { type Columns, CellLink, DataTable, Pager } from "@/components/data-table";
import { Loaded } from "@/components/loaded";
import { SearchBox } from "@/components/search-box";
import { Empty, PageHeader, Panel } from "@/components/ui/display";
import { type Schemas, api, data } from "@/lib/api";
import { ago, count, duration } from "@/lib/format";
import { useList, useProjectId, useUrlState } from "@/lib/hooks";

const LIMIT = 50;

export default function SessionsPage() {
  const projectId = useProjectId();
  const [get, set] = useUrlState();
  const q = get("q") ?? "";
  const offset = Number(get("offset")) || 0;
  const sessions = useList(["sessions", projectId, q, offset], () =>
    data(
      api.GET("/api/v1/sessions", {
        params: { query: { project_id: projectId, q: q || undefined, limit: LIMIT, offset } },
      }),
    ),
  );
  const columns: Columns<Schemas["SessionOut"]> = [
    {
      header: "Session",
      cell: ({ row: { original: s } }) => (
        <CellLink href={`/p/${projectId}/traces?session=${s.id}&sort=started_at`}>
          {s.external_id}
        </CellLink>
      ),
    },
    { header: "User", cell: ({ row }) => row.original.user_identifier ?? "–" },
    { header: "Traces", meta: { number: true }, cell: ({ row }) => count(row.original.traces) },
    { header: "Failed", meta: { number: true }, cell: ({ row }) => count(row.original.errors) },
    {
      header: "Span of time",
      meta: { number: true },
      cell: ({ row: { original: s } }) => duration(Date.parse(s.last_at) - Date.parse(s.first_at)),
    },
    { header: "Last active", meta: { number: true }, cell: ({ row }) => ago(row.original.last_at) },
  ];
  return (
    <>
      <PageHeader title="Sessions" description="Traces grouped by conversation.">
        <SearchBox
          label="Session id or user"
          value={q}
          onSearch={(value) => set({ q: value, offset: null })}
        />
      </PageHeader>
      <Loaded query={sessions}>
        {(page) => (
          <Panel flush>
            <DataTable
              label="Sessions"
              rows={page.items}
              columns={columns}
              rowKey={(s) => s.id}
              empty={
                <Empty title={q ? "No session matches" : "No sessions yet"}>
                  Pass a session id when you start a trace to group a conversation.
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

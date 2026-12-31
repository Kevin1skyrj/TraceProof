"use client";

import { Plus } from "lucide-react";
import { useRouter } from "next/navigation";
import { CellLink, type Columns, DataTable, Pager } from "@/components/data-table";
import { ExperimentForm, targetOf } from "@/components/experiment-form";
import { Loaded } from "@/components/loaded";
import { Button } from "@/components/ui/controls";
import { Dialog } from "@/components/ui/dialog";
import { Empty, PageHeader, Panel, State } from "@/components/ui/display";
import { type Schemas, api, data } from "@/lib/api";
import { ago, count } from "@/lib/format";
import { useCanWrite, useList, useProjectId, useUrlState } from "@/lib/hooks";

const LIMIT = 50;

export default function ExperimentsPage() {
  const projectId = useProjectId();
  const router = useRouter();
  const canWrite = useCanWrite();
  const [get, set] = useUrlState();
  const offset = Number(get("offset")) || 0;
  const experiments = useList(["experiments", projectId, offset], () =>
    data(
      api.GET("/api/v1/experiments", {
        params: { query: { project_id: projectId, limit: LIMIT, offset } },
      }),
    ),
  );
  const columns: Columns<Schemas["ExperimentListed"]> = [
    {
      header: "Name",
      cell: ({ row: { original: e } }) => (
        <CellLink href={`/p/${projectId}/experiments/${e.id}`}>{e.name}</CellLink>
      ),
    },
    { header: "Answers from", cell: ({ row }) => targetOf(row.original.config) },
    {
      header: "Last run",
      cell: ({ row: { original: e } }) =>
        e.latest_run ? <State value={e.latest_run.job.status} /> : "Not run yet",
    },
    {
      header: "Evaluated",
      meta: { number: true },
      cell: ({ row: { original: e } }) =>
        e.latest_run
          ? `${count(e.latest_run.job.completed_items)} of ${count(e.latest_run.job.total_items)}`
          : "–",
    },
    {
      header: "Runs",
      meta: { number: true },
      cell: ({ row }) => count(row.original.latest_run?.run_number ?? 0),
    },
    {
      header: "Created",
      meta: { number: true },
      cell: ({ row }) => ago(row.original.created_at),
    },
  ];
  return (
    <>
      <PageHeader
        title="Experiments"
        description="One fixed configuration each, so that its runs can be compared."
      >
        {canWrite && (
          <Dialog
            wide
            title="New experiment"
            description="The configuration cannot change afterwards."
            trigger={
              <Button tone="primary">
                <Plus />
                New experiment
              </Button>
            }
          >
            <ExperimentForm onDone={(e) => router.push(`/p/${projectId}/experiments/${e.id}`)} />
          </Dialog>
        )}
      </PageHeader>
      <Loaded query={experiments}>
        {(page) => (
          <Panel flush>
            <DataTable
              label="Experiments"
              rows={page.items}
              columns={columns}
              rowKey={(e) => e.id}
              empty={
                <Empty title="No experiments yet">
                  Create one to measure your application on a dataset.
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

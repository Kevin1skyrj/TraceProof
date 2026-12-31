"use client";

import { Upload } from "lucide-react";
import { useRouter } from "next/navigation";
import type { FormEvent } from "react";
import { CellLink, type Columns, DataTable, Pager } from "@/components/data-table";
import { Loaded } from "@/components/loaded";
import { Button, Field, Input } from "@/components/ui/controls";
import { Dialog } from "@/components/ui/dialog";
import { Empty, PageHeader, Panel } from "@/components/ui/display";
import { type Schemas, api, data } from "@/lib/api";
import { count, dateTime } from "@/lib/format";
import { useCanWrite, useChange, useList, useProjectId, useUrlState } from "@/lib/hooks";

const LIMIT = 50;

function ImportForm({ projectId }: { projectId: string }) {
  const router = useRouter();
  const load = useChange(
    (form: FormData) =>
      data(
        api.POST("/api/v1/datasets/import", {
          // The generated type describes the file as text; the form is sent as it is.
          body: form as never,
          bodySerializer: (body: unknown) => body as FormData,
        }),
      ),
    {
      refresh: [["datasets"]],
      done: "Dataset imported",
      onDone: (d) => router.push(`/p/${projectId}/datasets/${d.id}`),
    },
  );
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    form.set("project_id", projectId);
    load.mutate(form);
  };
  return (
    <form onSubmit={submit} className="space-y-4">
      <Field label="Name">{(ids) => <Input {...ids} name="name" required maxLength={200} />}</Field>
      <Field label="Description">
        {(ids) => <Input {...ids} name="description" maxLength={2000} />}
      </Field>
      <Field
        label="JSONL file"
        hint="One example per line with id, query, expected and provenance."
      >
        {(ids) => (
          <Input
            {...ids}
            name="file"
            type="file"
            accept=".jsonl,.json,.txt"
            required
            className="h-auto py-1.5"
          />
        )}
      </Field>
      <div className="flex justify-end">
        <Button type="submit" tone="primary" disabled={load.isPending}>
          Import
        </Button>
      </div>
    </form>
  );
}

export default function DatasetsPage() {
  const projectId = useProjectId();
  const canWrite = useCanWrite();
  const [get, set] = useUrlState();
  const offset = Number(get("offset")) || 0;
  const datasets = useList(["datasets", projectId, offset], () =>
    data(
      api.GET("/api/v1/datasets", {
        params: { query: { project_id: projectId, limit: LIMIT, offset } },
      }),
    ),
  );
  const columns: Columns<Schemas["DatasetOut"]> = [
    {
      header: "Name",
      cell: ({ row: { original: d } }) => (
        <>
          <CellLink href={`/p/${projectId}/datasets/${d.id}`}>{d.name}</CellLink>
          {d.description && <p className="text-xs text-soft">{d.description}</p>}
        </>
      ),
    },
    {
      header: "Latest version",
      meta: { number: true },
      cell: ({ row }) => row.original.versions[0]?.version ?? "–",
    },
    {
      header: "Examples",
      meta: { number: true },
      cell: ({ row }) => count(row.original.versions[0]?.example_count),
    },
    {
      header: "Updated",
      meta: { number: true },
      cell: ({ row: { original: d } }) => dateTime(d.versions[0]?.created_at ?? d.created_at),
    },
  ];
  return (
    <>
      <PageHeader title="Datasets" description="Versioned examples to test against.">
        {canWrite && (
          <Dialog
            title="Import a dataset"
            trigger={
              <Button tone="primary">
                <Upload />
                Import dataset
              </Button>
            }
          >
            <ImportForm projectId={projectId} />
          </Dialog>
        )}
      </PageHeader>
      <Loaded query={datasets}>
        {(page) => (
          <Panel flush>
            <DataTable
              label="Datasets"
              rows={page.items}
              columns={columns}
              rowKey={(d) => d.id}
              empty={<Empty title="No datasets yet">Import a JSONL file to run experiments.</Empty>}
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

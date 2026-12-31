"use client";

import { Plus } from "lucide-react";
import { useRouter } from "next/navigation";
import type { FormEvent } from "react";
import { CellLink, type Columns, DataTable, Pager } from "@/components/data-table";
import { Loaded } from "@/components/loaded";
import { Button, Field, Input, Textarea } from "@/components/ui/controls";
import { Dialog } from "@/components/ui/dialog";
import { Badge, Empty, PageHeader, Panel } from "@/components/ui/display";
import { type Schemas, api, data } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { useCanWrite, useChange, useList, useProjectId, useUrlState } from "@/lib/hooks";

const LIMIT = 50;

function PromptForm({ projectId }: { projectId: string }) {
  const router = useRouter();
  const create = useChange(
    (body: Schemas["PromptIn"]) => data(api.POST("/api/v1/prompts", { body })),
    {
      refresh: [["prompts"]],
      done: "Prompt created",
      onDone: (p) => router.push(`/p/${projectId}/prompts/${p.id}`),
    },
  );
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    create.mutate({
      project_id: projectId,
      name: String(form.get("name")),
      description: String(form.get("description")),
      content: String(form.get("content")),
    });
  };
  return (
    <form onSubmit={submit} className="space-y-4">
      <Field label="Name">{(ids) => <Input {...ids} name="name" required maxLength={200} />}</Field>
      <Field label="Description">
        {(ids) => <Input {...ids} name="description" maxLength={2000} />}
      </Field>
      <Field
        label="Template"
        hint="Write variables as {{name}}. Experiments fill {{query}} and the fields of an example's context."
      >
        {(ids) => <Textarea {...ids} name="content" rows={10} required />}
      </Field>
      <div className="flex justify-end">
        <Button type="submit" tone="primary" disabled={create.isPending}>
          Create prompt
        </Button>
      </div>
    </form>
  );
}

export default function PromptsPage() {
  const projectId = useProjectId();
  const canWrite = useCanWrite();
  const [get, set] = useUrlState();
  const offset = Number(get("offset")) || 0;
  const prompts = useList(["prompts", projectId, offset], () =>
    data(
      api.GET("/api/v1/prompts", {
        params: { query: { project_id: projectId, limit: LIMIT, offset } },
      }),
    ),
  );
  const columns: Columns<Schemas["PromptOut"]> = [
    {
      header: "Name",
      cell: ({ row: { original: p } }) => (
        <>
          <CellLink href={`/p/${projectId}/prompts/${p.id}`}>{p.name}</CellLink>
          {p.description && <p className="text-xs text-soft">{p.description}</p>}
        </>
      ),
    },
    {
      header: "Variables",
      cell: ({ row }) => (
        <span className="flex flex-wrap gap-1">
          {row.original.latest.variables.map((v) => (
            <Badge key={v} className="font-mono">
              {v}
            </Badge>
          ))}
        </span>
      ),
    },
    {
      header: "Latest version",
      meta: { number: true },
      cell: ({ row }) => row.original.latest.version,
    },
    {
      header: "Updated",
      meta: { number: true },
      cell: ({ row }) => dateTime(row.original.latest.created_at),
    },
  ];
  return (
    <>
      <PageHeader title="Prompts" description="Templates whose versions never change once saved.">
        {canWrite && (
          <Dialog
            wide
            title="New prompt"
            trigger={
              <Button tone="primary">
                <Plus />
                New prompt
              </Button>
            }
          >
            <PromptForm projectId={projectId} />
          </Dialog>
        )}
      </PageHeader>
      <Loaded query={prompts}>
        {(page) => (
          <Panel flush>
            <DataTable
              label="Prompts"
              rows={page.items}
              columns={columns}
              rowKey={(p) => p.id}
              empty={
                <Empty title="No prompts yet">
                  Save a prompt here to version it and test it in experiments.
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

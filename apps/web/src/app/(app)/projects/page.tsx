"use client";

import { Pencil, Plus, Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";
import { Confirm } from "@/components/confirm";
import { CellLink, type Columns, DataTable, Pager } from "@/components/data-table";
import { Loaded } from "@/components/loaded";
import { Button, Field, Input, Select } from "@/components/ui/controls";
import { Dialog } from "@/components/ui/dialog";
import { Empty, PageHeader, Panel } from "@/components/ui/display";
import { type Schemas, api, data } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { useCan, useChange, useList, useWorkspaces } from "@/lib/hooks";

type Project = Schemas["ProjectOut"];
const LIMIT = 50;
const REFRESH = [["projects"], ["project"]];

function ProjectForm({ project, onDone }: { project?: Project; onDone: (p: Project) => void }) {
  const workspaces = useWorkspaces();
  const save = useChange(
    (body: Schemas["ProjectIn"]) =>
      project
        ? data(
            api.PATCH("/api/v1/projects/{project_id}", {
              params: { path: { project_id: project.id } },
              body: { name: body.name, description: body.description },
            }),
          )
        : data(api.POST("/api/v1/projects", { body })),
    { refresh: REFRESH, done: project ? "Project saved" : "Project created", onDone },
  );
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    save.mutate({
      workspace_id: String(form.get("workspace_id") ?? project?.workspace_id),
      name: String(form.get("name")),
      description: String(form.get("description")),
    });
  };
  const writable = workspaces.data?.filter((w) => w.role !== "viewer") ?? [];
  return (
    <form onSubmit={submit} className="space-y-4">
      {!project && (
        <Field label="Workspace">
          {(ids) => (
            <Select {...ids} name="workspace_id" required>
              {writable.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
      )}
      <Field label="Name">
        {(ids) => (
          <Input {...ids} name="name" defaultValue={project?.name} required maxLength={200} />
        )}
      </Field>
      <Field label="Description">
        {(ids) => (
          <Input {...ids} name="description" defaultValue={project?.description} maxLength={2000} />
        )}
      </Field>
      <div className="flex justify-end">
        <Button
          type="submit"
          tone="primary"
          disabled={save.isPending || (!project && !workspaces.data)}
        >
          {project ? "Save" : "Create project"}
        </Button>
      </div>
    </form>
  );
}

function Actions({ project }: { project: Project }) {
  const [editing, setEditing] = useState(false);
  const canEdit = useCan(project.workspace_id, "member");
  const canDelete = useCan(project.workspace_id, "admin");
  const remove = useChange(
    () =>
      data(
        api.DELETE("/api/v1/projects/{project_id}", {
          params: { path: { project_id: project.id } },
        }),
      ),
    { refresh: REFRESH, done: "Project deleted" },
  );
  return (
    <div className="flex justify-end">
      {canEdit && (
        <Dialog
          title="Edit project"
          open={editing}
          onOpenChange={setEditing}
          trigger={
            <Button tone="ghost" size="icon" aria-label={`Edit ${project.name}`}>
              <Pencil />
            </Button>
          }
        >
          <ProjectForm project={project} onDone={() => setEditing(false)} />
        </Dialog>
      )}
      {canDelete && (
        <Confirm
          title={`Delete ${project.name}?`}
          description="Its traces, datasets, prompts, experiments and API keys are deleted too. This cannot be undone."
          action="Delete project"
          onConfirm={() => remove.mutateAsync(undefined)}
          trigger={
            <Button tone="ghost" size="icon" aria-label={`Delete ${project.name}`}>
              <Trash2 />
            </Button>
          }
        />
      )}
    </div>
  );
}

export default function ProjectsPage() {
  const router = useRouter();
  const [offset, setOffset] = useState(0);
  const workspaces = useWorkspaces();
  const projects = useList(["projects", offset], () =>
    data(api.GET("/api/v1/projects", { params: { query: { limit: LIMIT, offset } } })),
  );
  const workspaceName = (id: string) => workspaces.data?.find((w) => w.id === id)?.name ?? "";
  const columns: Columns<Project> = [
    {
      header: "Name",
      cell: ({ row: { original: p } }) => (
        <>
          <CellLink href={`/p/${p.id}`}>{p.name}</CellLink>
          {p.description && <p className="text-xs text-soft">{p.description}</p>}
        </>
      ),
    },
    { header: "Workspace", cell: ({ row }) => workspaceName(row.original.workspace_id) },
    { header: "Created", cell: ({ row }) => dateTime(row.original.created_at) },
    { id: "actions", header: "", cell: ({ row }) => <Actions project={row.original} /> },
  ];
  return (
    <>
      <PageHeader
        title="Projects"
        description="A project holds the traces and tests of one application."
      >
        <Dialog
          title="New project"
          trigger={
            <Button tone="primary">
              <Plus />
              New project
            </Button>
          }
        >
          <ProjectForm onDone={(p) => router.push(`/p/${p.id}`)} />
        </Dialog>
      </PageHeader>
      <Loaded query={projects}>
        {(page) => (
          <Panel flush>
            <DataTable
              label="Projects"
              rows={page.items}
              columns={columns}
              rowKey={(p) => p.id}
              empty={
                <Empty title="No projects yet">
                  Create one to get an API key and start sending traces.
                </Empty>
              }
            />
            <Pager offset={offset} limit={LIMIT} total={page.total} onChange={setOffset} />
          </Panel>
        )}
      </Loaded>
    </>
  );
}

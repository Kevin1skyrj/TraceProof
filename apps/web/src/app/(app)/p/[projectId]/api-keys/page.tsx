"use client";

import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Confirm } from "@/components/confirm";
import { type Columns, DataTable } from "@/components/data-table";
import { CopyButton } from "@/components/json-view";
import { Loaded } from "@/components/loaded";
import { Button, Field, Input, Select } from "@/components/ui/controls";
import { Dialog } from "@/components/ui/dialog";
import { Badge, Code, Empty, PageHeader, Panel, Skeleton } from "@/components/ui/display";
import { type Schemas, api, data } from "@/lib/api";
import { ago, dateTime, isPast } from "@/lib/format";
import { useCan, useChange, useProject, useProjectId, useWorkspaces } from "@/lib/hooks";

type Key = Schemas["ApiKeyOut"];

function CreateKey({ projectId }: { projectId: string }) {
  const [open, setOpen] = useState(false);
  const [secret, setSecret] = useState<string | null>(null);
  const create = useChange(
    (body: Schemas["ApiKeyIn"]) =>
      data(
        api.POST("/api/v1/projects/{project_id}/api-keys", {
          params: { path: { project_id: projectId } },
          body,
        }),
      ),
    { refresh: [["api-keys", projectId]], onDone: (key) => setSecret(key.key) },
  );
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const days = Number(form.get("days"));
    create.mutate({
      name: String(form.get("name")),
      expires_at: days ? new Date(Date.now() + days * 86_400_000).toISOString() : null,
    });
  };
  return (
    <Dialog
      title={secret ? "Copy your key now" : "New API key"}
      description={
        secret
          ? "It is shown only once. Only a fingerprint of it is stored."
          : "The key can send traces and run evaluations in this project only."
      }
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) {
          setSecret(null);
          create.reset(); // drops the key from memory too
        }
      }}
      trigger={
        <Button tone="primary">
          <Plus />
          New API key
        </Button>
      }
    >
      {secret ? (
        <div className="space-y-3">
          <Code>{secret}</Code>
          <div className="flex justify-end gap-2">
            <CopyButton text={secret} label="Copy key" />
            <Button tone="primary" onClick={() => setOpen(false)}>
              Done
            </Button>
          </div>
        </div>
      ) : (
        <form onSubmit={submit} className="space-y-4">
          <Field label="Name" hint="Where the key will be used, such as production.">
            {(ids) => <Input {...ids} name="name" required maxLength={200} />}
          </Field>
          <Field label="Expires">
            {(ids) => (
              <Select {...ids} name="days" defaultValue="90">
                <option value="30">In 30 days</option>
                <option value="90">In 90 days</option>
                <option value="365">In a year</option>
                <option value="0">Never</option>
              </Select>
            )}
          </Field>
          <div className="flex justify-end">
            <Button type="submit" tone="primary" disabled={create.isPending}>
              Create key
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}

function KeyState({ value }: { value: Key }) {
  if (value.revoked_at) return <Badge>Revoked</Badge>;
  return isPast(value.expires_at) ? (
    <Badge tone="warn">Expired</Badge>
  ) : (
    <Badge tone="good">Active</Badge>
  );
}

export default function ApiKeysPage() {
  const projectId = useProjectId();
  const project = useProject();
  const workspaces = useWorkspaces();
  const canManage = useCan(project.data?.workspace_id, "admin");
  const keys = useQuery({
    queryKey: ["api-keys", projectId],
    enabled: canManage,
    queryFn: () =>
      data(
        api.GET("/api/v1/projects/{project_id}/api-keys", {
          params: { path: { project_id: projectId } },
        }),
      ),
  });
  const revoke = useChange(
    (key_id: string) =>
      data(
        api.DELETE("/api/v1/projects/{project_id}/api-keys/{key_id}", {
          params: { path: { project_id: projectId, key_id } },
        }),
      ),
    { refresh: [["api-keys", projectId]], done: "Key revoked" },
  );
  const columns: Columns<Key> = [
    { header: "Name", accessorKey: "name" },
    {
      header: "Key",
      cell: ({ row }) => <span className="font-mono text-xs">{row.original.prefix}…</span>,
    },
    { header: "Status", cell: ({ row }) => <KeyState value={row.original} /> },
    {
      header: "Last used",
      meta: { number: true },
      cell: ({ row }) => ago(row.original.last_used_at),
    },
    {
      header: "Expires",
      meta: { number: true },
      cell: ({ row }) => (row.original.expires_at ? dateTime(row.original.expires_at) : "Never"),
    },
    {
      id: "actions",
      header: "",
      meta: { number: true },
      cell: ({ row: { original: k } }) =>
        !k.revoked_at && (
          <Confirm
            title={`Revoke ${k.name}?`}
            description="Applications that use this key stop working at once. This cannot be undone."
            action="Revoke key"
            onConfirm={() => revoke.mutateAsync(k.id)}
            trigger={
              <Button tone="danger" size="small">
                Revoke
              </Button>
            }
          />
        ),
    },
  ];
  return (
    <>
      <PageHeader title="API keys" description="For the SDK, the command line and CI.">
        {canManage && <CreateKey projectId={projectId} />}
      </PageHeader>
      {project.isPending || workspaces.isPending ? (
        <Skeleton className="h-48" />
      ) : !canManage ? (
        <Empty title="Only owners and admins can manage API keys" />
      ) : (
        <Loaded query={keys}>
          {(list) => (
            <Panel flush>
              <DataTable
                label="API keys"
                rows={list}
                columns={columns}
                rowKey={(k) => k.id}
                empty={
                  <Empty title="No API keys yet">Create one to connect your application.</Empty>
                }
              />
            </Panel>
          )}
        </Loaded>
      )}
    </>
  );
}

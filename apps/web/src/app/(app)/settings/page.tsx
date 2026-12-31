"use client";

import { useQuery } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Confirm } from "@/components/confirm";
import { type Columns, DataTable, Pager } from "@/components/data-table";
import { Loaded } from "@/components/loaded";
import { Button, Field, Input, Select } from "@/components/ui/controls";
import { Dialog } from "@/components/ui/dialog";
import { Empty, PageHeader, Panel } from "@/components/ui/display";
import { type Schemas, api, data } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { useCan, useChange, useList, useUrlState, useWorkspaces } from "@/lib/hooks";

type Workspace = Schemas["WorkspaceOut"];
type Role = Schemas["MemberIn"]["role"];
const ROLES: Record<Role, string> = {
  owner: "Owner",
  admin: "Admin",
  member: "Member",
  viewer: "Viewer (reads only)",
};
const right = { number: true };
const at = (workspace: Workspace) => ({ path: { workspace_id: workspace.id } });

/** The values of a submitted form, as trimmed text. */
function read(event: FormEvent<HTMLFormElement>): Record<string, string> {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  return Object.fromEntries([...form].map(([name, value]) => [name, String(value).trim()]));
}

function General({ workspace }: { workspace: Workspace }) {
  const isAdmin = useCan(workspace.id, "admin");
  const save = useChange(
    (body: Schemas["WorkspacePatch"]) =>
      data(api.PATCH("/api/v1/workspaces/{workspace_id}", { params: at(workspace), body })),
    { refresh: [["workspaces"]], done: "Settings saved" },
  );
  return (
    <Panel title="General">
      <form
        className="grid items-start gap-4 grid-cols-1 sm:grid-cols-2"
        onSubmit={(event) => {
          const form = read(event);
          save.mutate({ name: form.name, trace_retention_days: Number(form.days) });
        }}
      >
        <Field label="Name">
          {(ids) => (
            <Input
              {...ids}
              name="name"
              defaultValue={workspace.name}
              required
              maxLength={200}
              disabled={!isAdmin}
            />
          )}
        </Field>
        <Field label="Keep traces for, in days" hint="Older traces are deleted for good.">
          {(ids) => (
            <Input
              {...ids}
              name="days"
              type="number"
              min={1}
              max={3650}
              required
              defaultValue={workspace.trace_retention_days}
              disabled={!isAdmin}
            />
          )}
        </Field>
        {isAdmin && (
          <div>
            <Button type="submit" tone="primary" disabled={save.isPending}>
              Save
            </Button>
          </div>
        )}
      </form>
    </Panel>
  );
}

function Members({ workspace }: { workspace: Workspace }) {
  const isAdmin = useCan(workspace.id, "admin");
  const key = ["members", workspace.id];
  const members = useQuery({
    queryKey: key,
    queryFn: () =>
      data(api.GET("/api/v1/workspaces/{workspace_id}/members", { params: at(workspace) })),
  });
  const [round, setRound] = useState(0);
  const add = useChange(
    (body: Schemas["MemberIn"]) =>
      data(api.POST("/api/v1/workspaces/{workspace_id}/members", { params: at(workspace), body })),
    { refresh: [key], done: "Member added", onDone: () => setRound((n) => n + 1) },
  );
  const member = (member_id: string) => ({ path: { workspace_id: workspace.id, member_id } });
  const change = useChange(
    ({ id, role }: { id: string; role: Role }) =>
      data(
        api.PATCH("/api/v1/workspaces/{workspace_id}/members/{member_id}", {
          params: member(id),
          body: { role },
        }),
      ),
    { refresh: [key, ["workspaces"]], done: "Role changed" },
  );
  const remove = useChange(
    (id: string) =>
      data(
        api.DELETE("/api/v1/workspaces/{workspace_id}/members/{member_id}", { params: member(id) }),
      ),
    { refresh: [key, ["workspaces"]], done: "Member removed" },
  );
  const roles = Object.entries(ROLES).map(([value, label]) => (
    <option key={value} value={value}>
      {label}
    </option>
  ));
  const columns: Columns<Schemas["MemberOut"]> = [
    {
      header: "Person",
      cell: ({ row: { original: m } }) => (
        <>
          <p className="font-medium">{m.name}</p>
          <p className="text-xs text-soft">{m.email}</p>
        </>
      ),
    },
    {
      header: "Role",
      cell: ({ row: { original: m } }) =>
        isAdmin ? (
          <Select
            aria-label={`Role of ${m.name}`}
            className="w-44"
            value={m.role}
            disabled={change.isPending}
            onChange={(e) => change.mutate({ id: m.user_id, role: e.target.value as Role })}
          >
            {roles}
          </Select>
        ) : (
          ROLES[m.role as Role]
        ),
    },
    {
      id: "actions",
      header: "",
      meta: right,
      cell: ({ row: { original: m } }) =>
        isAdmin && (
          <Confirm
            title={`Remove ${m.name}?`}
            description="They lose access to every project of this workspace."
            action="Remove member"
            onConfirm={() => remove.mutateAsync(m.user_id)}
            trigger={
              <Button tone="ghost" size="icon" aria-label={`Remove ${m.name}`}>
                <Trash2 />
              </Button>
            }
          />
        ),
    },
  ];
  return (
    <Panel title="Members" flush>
      <Loaded query={members}>
        {(list) => (
          <DataTable
            label="Members"
            rows={list}
            columns={columns}
            rowKey={(m) => m.user_id}
            empty={null}
          />
        )}
      </Loaded>
      {isAdmin && (
        <form
          key={round}
          className="flex flex-wrap items-end gap-3 border-t p-4"
          onSubmit={(event) => {
            const form = read(event);
            add.mutate({ email: form.email ?? "", role: form.role as Role });
          }}
        >
          <Field label="Email" hint="The person needs an account." className="min-w-52 flex-1">
            {(ids) => <Input {...ids} name="email" type="email" required />}
          </Field>
          <Field label="Role" className="self-start">
            {(ids) => (
              <Select {...ids} name="role" defaultValue="member" className="w-44">
                {roles}
              </Select>
            )}
          </Field>
          <Button type="submit" className="mt-6 self-start" disabled={add.isPending}>
            Add member
          </Button>
        </form>
      )}
    </Panel>
  );
}

function Prices({ workspace }: { workspace: Workspace }) {
  const isAdmin = useCan(workspace.id, "admin");
  const key = ["models", workspace.id];
  const models = useQuery({
    queryKey: key,
    queryFn: () =>
      data(api.GET("/api/v1/workspaces/{workspace_id}/models", { params: at(workspace) })),
  });
  const [round, setRound] = useState(0);
  const save = useChange(
    (body: Schemas["ModelIn"]) =>
      data(api.PUT("/api/v1/workspaces/{workspace_id}/models", { params: at(workspace), body })),
    { refresh: [key], done: "Price saved", onDone: () => setRound((n) => n + 1) },
  );
  const remove = useChange(
    (model_id: string) =>
      data(
        api.DELETE("/api/v1/workspaces/{workspace_id}/models/{model_id}", {
          params: { path: { workspace_id: workspace.id, model_id } },
        }),
      ),
    { refresh: [key], done: "Price removed" },
  );
  const price = (value: number | null) => (value === null ? "–" : `$${value}`);
  const columns: Columns<Schemas["ModelOut"]> = [
    { header: "Model", accessorFn: (m) => `${m.provider} / ${m.name}` },
    {
      header: "Input, per million tokens",
      meta: right,
      cell: ({ row }) => price(row.original.input_usd_per_million),
    },
    {
      header: "Output, per million tokens",
      meta: right,
      cell: ({ row }) => price(row.original.output_usd_per_million),
    },
    {
      header: "Source",
      cell: ({ row: { original: m } }) => (
        <>
          <p className="max-w-xs break-words">{m.price_source ?? "–"}</p>
          {m.price_checked_at && (
            <p className="text-xs text-soft">Checked {dateTime(m.price_checked_at)}</p>
          )}
        </>
      ),
    },
    {
      id: "actions",
      header: "",
      meta: right,
      cell: ({ row: { original: m } }) =>
        isAdmin && (
          <Confirm
            title={`Remove the price of ${m.name}?`}
            description="New calls to this model will have an unknown cost. Past costs stay."
            action="Remove price"
            onConfirm={() => remove.mutateAsync(m.id)}
            trigger={
              <Button tone="ghost" size="icon" aria-label={`Remove the price of ${m.name}`}>
                <Trash2 />
              </Button>
            }
          />
        ),
    },
  ];
  return (
    <Panel title="Model prices" flush>
      <p className="px-4 pb-3 text-sm text-soft">
        No prices are built in. Copy them from your provider. They apply to traces received from now
        on.
      </p>
      <Loaded query={models}>
        {(list) => (
          <DataTable
            label="Model prices"
            rows={list}
            columns={columns}
            rowKey={(m) => m.id}
            empty={
              <Empty title="No prices yet">Costs are shown as unknown until you add one.</Empty>
            }
          />
        )}
      </Loaded>
      {isAdmin && (
        <form
          key={round}
          className="grid gap-3 border-t p-4 sm:grid-cols-2 lg:grid-cols-3"
          onSubmit={(event) => {
            const form = read(event);
            save.mutate({
              provider: form.provider ?? "",
              name: form.name ?? "",
              input_usd_per_million: form.input ?? "",
              output_usd_per_million: form.output || null,
              price_source: form.source ?? "",
            });
          }}
        >
          <Field label="Provider">
            {(ids) => <Input {...ids} name="provider" required maxLength={50} />}
          </Field>
          <Field label="Model" hint="As your application reports it.">
            {(ids) => <Input {...ids} name="name" required maxLength={200} />}
          </Field>
          <Field label="Source" hint="Such as the address of the price list.">
            {(ids) => <Input {...ids} name="source" required maxLength={2000} />}
          </Field>
          <Field label="Input, USD per million tokens">
            {(ids) => <Input {...ids} name="input" type="number" min={0} step="any" required />}
          </Field>
          <Field label="Output, USD per million tokens">
            {(ids) => <Input {...ids} name="output" type="number" min={0} step="any" />}
          </Field>
          <div className="self-end">
            <Button type="submit" disabled={save.isPending}>
              Save price
            </Button>
          </div>
        </form>
      )}
    </Panel>
  );
}

function Limits({ workspace }: { workspace: Workspace }) {
  const isAdmin = useCan(workspace.id, "admin");
  const key = ["limits", workspace.id];
  const limits = useQuery({
    queryKey: key,
    queryFn: () =>
      data(api.GET("/api/v1/workspaces/{workspace_id}/provider-limits", { params: at(workspace) })),
  });
  const save = useChange(
    ({ provider, most }: { provider: string; most: number }) =>
      data(
        api.PUT("/api/v1/workspaces/{workspace_id}/provider-limits/{provider}", {
          params: { path: { workspace_id: workspace.id, provider } },
          body: { max_concurrency: most },
        }),
      ),
    { refresh: [key], done: "Limit saved" },
  );
  return (
    <Panel title="Calls at the same time">
      <p className="mb-3 text-sm text-soft">
        How many calls an evaluation makes to a provider at once. Lower it if you are rate limited.
      </p>
      <Loaded query={limits}>
        {(list) => (
          <ul className="mb-4 space-y-1 text-sm">
            {list.map((p) => (
              <li key={p.provider} className="flex max-w-xs justify-between">
                {p.provider} <span className="tabular-nums">{p.max_concurrency}</span>
              </li>
            ))}
            {!list.length && <li className="text-soft">Every provider uses the default.</li>}
          </ul>
        )}
      </Loaded>
      {isAdmin && (
        <form
          className="flex flex-wrap items-end gap-3"
          onSubmit={(event) => {
            const form = read(event);
            save.mutate({ provider: form.provider ?? "", most: Number(form.most) });
          }}
        >
          <Field label="Provider">
            {(ids) => (
              <Select {...ids} name="provider" className="w-40">
                {["anthropic", "openai", "gemini", "ollama"].map((p) => (
                  <option key={p}>{p}</option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Most calls at once">
            {(ids) => (
              <Input
                {...ids}
                name="most"
                type="number"
                min={1}
                max={256}
                required
                className="w-36"
              />
            )}
          </Field>
          <Button type="submit" disabled={save.isPending}>
            Save limit
          </Button>
        </form>
      )}
    </Panel>
  );
}

const auditColumns: Columns<Schemas["AuditEventOut"]> = [
  { header: "What", accessorKey: "action" },
  { header: "Who", cell: ({ row }) => row.original.actor_email ?? "System" },
  {
    header: "On",
    cell: ({ row: { original: e } }) => (
      <>
        {e.target_type} <span className="font-mono text-xs text-soft">{e.target_id}</span>
      </>
    ),
  },
  { header: "When", meta: right, cell: ({ row }) => dateTime(row.original.created_at) },
];
const LIMIT = 25;

function Audit({ workspace }: { workspace: Workspace }) {
  const [offset, setOffset] = useState(0);
  const events = useList(["audit", workspace.id, offset], () =>
    data(
      api.GET("/api/v1/workspaces/{workspace_id}/audit-events", {
        params: { ...at(workspace), query: { limit: LIMIT, offset } },
      }),
    ),
  );
  return (
    <Panel title="Audit log" flush>
      <Loaded query={events}>
        {(page) => (
          <>
            <DataTable
              label="Audit log"
              rows={page.items}
              columns={auditColumns}
              rowKey={(e) => e.id}
              empty={<Empty title="Nothing recorded yet" />}
            />
            <Pager offset={offset} limit={LIMIT} total={page.total} onChange={setOffset} />
          </>
        )}
      </Loaded>
    </Panel>
  );
}

function NewWorkspace({ onDone }: { onDone: (id: string) => void }) {
  const [open, setOpen] = useState(false);
  const create = useChange(
    (body: Schemas["WorkspaceIn"]) => data(api.POST("/api/v1/workspaces", { body })),
    {
      refresh: [["workspaces"]],
      done: "Workspace created",
      onDone: (w) => {
        setOpen(false);
        onDone(w.id);
      },
    },
  );
  return (
    <Dialog
      title="New workspace"
      open={open}
      onOpenChange={setOpen}
      trigger={
        <Button>
          <Plus />
          New workspace
        </Button>
      }
    >
      <form
        className="space-y-4"
        onSubmit={(event) => create.mutate({ name: read(event).name ?? "" })}
      >
        <Field label="Name">
          {(ids) => <Input {...ids} name="name" required maxLength={200} />}
        </Field>
        <div className="flex justify-end">
          <Button type="submit" tone="primary" disabled={create.isPending}>
            Create workspace
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

export default function SettingsPage() {
  const workspaces = useWorkspaces();
  const [get, set] = useUrlState();
  return (
    <Loaded query={workspaces} skeleton="h-96">
      {(list) => {
        const chosen = list.find((w) => w.id === get("workspace")) ?? list[0];
        if (!chosen) return <Empty title="You are not in a workspace" />;
        const isAdmin = ["owner", "admin"].includes(chosen.role);
        return (
          <>
            <PageHeader title="Workspace settings">
              <Select
                aria-label="Workspace"
                className="w-52"
                value={chosen.id}
                onChange={(e) => set({ workspace: e.target.value })}
              >
                {list.map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.name}
                  </option>
                ))}
              </Select>
              <NewWorkspace onDone={(id) => set({ workspace: id })} />
            </PageHeader>
            <div key={chosen.id} className="max-w-4xl space-y-5">
              <General workspace={chosen} />
              <Members workspace={chosen} />
              <Prices workspace={chosen} />
              <Limits workspace={chosen} />
              {isAdmin && <Audit workspace={chosen} />}
            </div>
          </>
        );
      }}
    </Loaded>
  );
}

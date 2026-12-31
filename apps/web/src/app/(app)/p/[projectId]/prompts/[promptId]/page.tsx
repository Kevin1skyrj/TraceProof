"use client";

import { useQuery } from "@tanstack/react-query";
import { GitCompareArrows, PencilLine, RotateCcw } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { type FormEvent, useState } from "react";
import { CopyButton } from "@/components/json-view";
import { Loaded } from "@/components/loaded";
import { Button, Field, Input, Textarea } from "@/components/ui/controls";
import { Dialog } from "@/components/ui/dialog";
import { Code, PageHeader, Panel } from "@/components/ui/display";
import { type Schemas, api, data } from "@/lib/api";
import { cn } from "@/lib/cn";
import { dateTime } from "@/lib/format";
import { useCanWrite, useChange, useProjectId, useUrlState } from "@/lib/hooks";

type Version = Schemas["PromptVersionOut"];

function VersionForm({
  promptId,
  from,
  onDone,
}: {
  promptId: string;
  from: Version;
  onDone: () => void;
}) {
  const save = useChange(
    (body: Schemas["PromptVersionIn"]) =>
      data(
        api.POST("/api/v1/prompts/{prompt_id}/versions", {
          params: { path: { prompt_id: promptId } },
          body,
        }),
      ),
    { refresh: [["prompt", promptId], ["prompts"]], done: "Version saved", onDone },
  );
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    save.mutate({ content: String(form.get("content")), note: String(form.get("note")) });
  };
  return (
    <form onSubmit={submit} className="space-y-4">
      <Field label="Template">
        {(ids) => (
          <Textarea {...ids} name="content" rows={14} defaultValue={from.content} required />
        )}
      </Field>
      <Field label="What changed">{(ids) => <Input {...ids} name="note" maxLength={2000} />}</Field>
      <div className="flex justify-end">
        <Button type="submit" tone="primary" disabled={save.isPending}>
          Save version
        </Button>
      </div>
    </form>
  );
}

function Preview({ promptId, version }: { promptId: string; version: Version }) {
  const [rendered, setRendered] = useState<string | null>(null);
  const render = useChange(
    (variables: Record<string, unknown>) =>
      data(
        api.POST("/api/v1/prompts/{prompt_id}/render", {
          params: { path: { prompt_id: promptId }, query: { version: version.version } },
          body: { variables },
        }),
      ),
    { refresh: [], onDone: (r) => setRendered(r.text) },
  );
  return (
    <Panel title="Preview">
      <form
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          render.mutate(Object.fromEntries(new FormData(event.currentTarget)));
        }}
      >
        {version.variables.map((name) => (
          <Field key={name} label={name}>
            {(ids) => <Textarea {...ids} name={name} rows={2} className="font-sans" />}
          </Field>
        ))}
        {!version.variables.length && (
          <p className="text-sm text-soft">This version has no variables.</p>
        )}
        <Button type="submit" disabled={render.isPending}>
          Render
        </Button>
      </form>
      {rendered !== null && (
        <div className="mt-3" aria-live="polite">
          <Code>{rendered}</Code>
        </div>
      )}
    </Panel>
  );
}

export default function PromptPage() {
  const { promptId } = useParams<{ promptId: string }>();
  const projectId = useProjectId();
  const canWrite = useCanWrite();
  const [get, set] = useUrlState();
  const [editing, setEditing] = useState(false);
  const versions = useQuery({
    queryKey: ["prompt", promptId],
    queryFn: () =>
      data(
        api.GET("/api/v1/prompts/{prompt_id}/versions", {
          params: { path: { prompt_id: promptId } },
        }),
      ),
  });
  const prompts = useQuery({
    queryKey: ["prompts", projectId, "names"],
    queryFn: () =>
      data(
        api.GET("/api/v1/prompts", { params: { query: { project_id: projectId, limit: 100 } } }),
      ),
  });
  const restore = useChange(
    (version: number) =>
      data(
        api.POST("/api/v1/prompts/{prompt_id}/restore", {
          params: { path: { prompt_id: promptId }, query: { version } },
        }),
      ),
    {
      refresh: [["prompt", promptId], ["prompts"]],
      onDone: () => set({ version: null }),
      done: "Restored as a new version",
    },
  );
  const prompt = prompts.data?.items.find((p) => p.id === promptId);
  return (
    <Loaded query={versions} skeleton="h-96">
      {(list) => {
        const newest = list[0];
        const chosen = list.find((v) => String(v.version) === get("version")) ?? newest;
        if (!newest || !chosen) return null;
        const other = chosen === newest ? list[1] : newest;
        const [older, newer] =
          other && other.version < chosen.version ? [other, chosen] : [chosen, other];
        return (
          <>
            <PageHeader title={prompt?.name ?? "Prompt"} description={prompt?.description}>
              {newer && older && (
                <Button asChild>
                  <Link
                    href={`/p/${projectId}/prompts/${promptId}/compare?a=${older.version}&b=${newer.version}`}
                  >
                    <GitCompareArrows />
                    Compare versions
                  </Link>
                </Button>
              )}
              {canWrite && chosen !== newest && (
                <Button disabled={restore.isPending} onClick={() => restore.mutate(chosen.version)}>
                  <RotateCcw />
                  Restore version {chosen.version}
                </Button>
              )}
              {canWrite && (
                <Dialog
                  wide
                  title={`New version, from version ${chosen.version}`}
                  open={editing}
                  onOpenChange={setEditing}
                  trigger={
                    <Button tone="primary">
                      <PencilLine />
                      New version
                    </Button>
                  }
                >
                  <VersionForm
                    promptId={promptId}
                    from={chosen}
                    onDone={() => {
                      setEditing(false);
                      set({ version: null });
                    }}
                  />
                </Dialog>
              )}
            </PageHeader>
            <div className="grid items-start gap-5 grid-cols-1 lg:grid-cols-[15rem_minmax(0,1fr)]">
              <Panel title="Versions" flush>
                <ul className="pb-2">
                  {list.map((v) => (
                    <li key={v.id}>
                      <button
                        type="button"
                        aria-current={v === chosen}
                        onClick={() => set({ version: String(v.version) })}
                        className={cn(
                          "w-full px-4 py-2 text-left text-sm",
                          v === chosen ? "bg-accent-wash" : "hover:bg-sunken",
                        )}
                      >
                        <span className="font-medium">Version {v.version}</span>
                        {v.note && <span className="block text-soft">{v.note}</span>}
                        <span className="block text-xs text-soft">{dateTime(v.created_at)}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </Panel>
              <div className="space-y-5">
                <Panel
                  title={`Version ${chosen.version}`}
                  action={<CopyButton text={chosen.content} />}
                >
                  <Code>{chosen.content}</Code>
                </Panel>
                <Preview key={chosen.id} promptId={promptId} version={chosen} />
              </div>
            </div>
          </>
        );
      }}
    </Loaded>
  );
}

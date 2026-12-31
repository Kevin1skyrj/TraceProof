"use client";

import { Upload } from "lucide-react";
import { useParams } from "next/navigation";
import { type FormEvent, useState } from "react";
import { type Columns, DataTable, Pager } from "@/components/data-table";
import { JsonView } from "@/components/json-view";
import { Loaded } from "@/components/loaded";
import { Button, Field, Input, Select } from "@/components/ui/controls";
import { Dialog } from "@/components/ui/dialog";
import { Badge, Empty, PageHeader, Panel, Stat, Stats } from "@/components/ui/display";
import { type Schemas, api, data } from "@/lib/api";
import { count, dateTime } from "@/lib/format";
import { useCanWrite, useChange, useList, useUrlState } from "@/lib/hooks";
import { parseExamples } from "@/lib/jsonl";

type Example = Schemas["DatasetDetail"]["examples"][number];
const LIMIT = 50;

function VersionForm({ datasetId, onDone }: { datasetId: string; onDone: () => void }) {
  const add = useChange(
    async ({ file, note }: { file: File; note: string }) =>
      data(
        api.POST("/api/v1/datasets/{dataset_id}/versions", {
          params: { path: { dataset_id: datasetId } },
          body: { examples: parseExamples(await file.text()), note },
        }),
      ),
    { refresh: [["dataset", datasetId], ["datasets"]], done: "Version added", onDone },
  );
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    add.mutate({ file: form.get("file") as File, note: String(form.get("note")) });
  };
  return (
    <form onSubmit={submit} className="space-y-4">
      <Field label="JSONL file" hint="The complete set of examples, not only the changed ones.">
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
      <Field label="What changed">{(ids) => <Input {...ids} name="note" maxLength={2000} />}</Field>
      <div className="flex justify-end">
        <Button type="submit" tone="primary" disabled={add.isPending}>
          Add version
        </Button>
      </div>
    </form>
  );
}

const columns = (open: (example: Example) => void): Columns<Example> => [
  {
    header: "Id",
    cell: ({ row: { original: e } }) => (
      <button
        type="button"
        onClick={() => open(e)}
        className="text-left font-mono text-xs underline-offset-2 hover:underline"
      >
        {e.id}
      </button>
    ),
  },
  {
    header: "Input",
    cell: ({ row }) => <p className="line-clamp-2 max-w-xl">{row.original.query}</p>,
  },
  { header: "Category", cell: ({ row }) => row.original.category },
  { header: "Difficulty", cell: ({ row }) => row.original.difficulty },
  {
    header: "Split",
    cell: ({ row }) => <Badge>{row.original.split === "dev" ? "dev" : "held out"}</Badge>,
  },
  { header: "Origin", cell: ({ row }) => row.original.provenance },
];

export default function DatasetPage() {
  const { datasetId } = useParams<{ datasetId: string }>();
  const canWrite = useCanWrite();
  const [get, set] = useUrlState();
  const [adding, setAdding] = useState(false);
  const [shown, setShown] = useState<Example | null>(null);
  const version = Number(get("version")) || undefined;
  const offset = Number(get("offset")) || 0;
  const dataset = useList(["dataset", datasetId, version, offset], () =>
    data(
      api.GET("/api/v1/datasets/{dataset_id}", {
        params: { path: { dataset_id: datasetId }, query: { version, limit: LIMIT, offset } },
      }),
    ),
  );
  return (
    <Loaded query={dataset} skeleton="h-96">
      {(d) => {
        const chosen = d.versions.find((v) => v.version === version) ?? d.versions[0];
        return (
          <>
            <PageHeader title={d.name} description={d.description}>
              <Select
                aria-label="Version"
                className="w-36"
                value={chosen?.version}
                onChange={(e) => set({ version: e.target.value, offset: null })}
              >
                {d.versions.map((v) => (
                  <option key={v.id} value={v.version}>
                    Version {v.version}
                  </option>
                ))}
              </Select>
              {canWrite && (
                <Dialog
                  title="Add a version"
                  description="Earlier versions stay as they are, so past experiments remain comparable."
                  open={adding}
                  onOpenChange={setAdding}
                  trigger={
                    <Button>
                      <Upload />
                      Add version
                    </Button>
                  }
                >
                  <VersionForm
                    datasetId={datasetId}
                    onDone={() => {
                      setAdding(false);
                      set({ version: null, offset: null });
                    }}
                  />
                </Dialog>
              )}
            </PageHeader>
            {chosen && (
              <Stats>
                <Stat label="Examples" value={count(chosen.example_count)} />
                <Stat label="Version" value={chosen.version} note={chosen.note || undefined} />
                <Stat
                  label="Added"
                  value={<span className="text-sm">{dateTime(chosen.created_at)}</span>}
                />
                <Stat
                  label="Content hash"
                  value={
                    <span className="font-mono text-sm" title={chosen.content_hash}>
                      {chosen.content_hash.slice(0, 12)}
                    </span>
                  }
                />
              </Stats>
            )}
            <Panel flush className="mt-5">
              <DataTable
                label="Examples"
                rows={d.examples}
                columns={columns(setShown)}
                rowKey={(e) => e.id}
                empty={<Empty title="This version has no examples" />}
              />
              <Pager
                offset={offset}
                limit={LIMIT}
                total={d.total}
                onChange={(next) => set({ offset: next ? String(next) : null })}
              />
            </Panel>
            <Dialog
              wide
              title={shown?.id ?? ""}
              open={shown !== null}
              onOpenChange={(open) => !open && setShown(null)}
            >
              {shown && (
                <div className="space-y-4">
                  <JsonView title="Input" value={shown.query} />
                  <JsonView title="Expected" value={shown.expected} />
                  {Object.keys(shown.context ?? {}).length > 0 && (
                    <JsonView title="Context" value={shown.context} />
                  )}
                  {!!shown.criteria?.length && (
                    <JsonView title="Evaluators that matter" value={shown.criteria} />
                  )}
                </div>
              )}
            </Dialog>
          </>
        );
      }}
    </Loaded>
  );
}

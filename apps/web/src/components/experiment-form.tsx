"use client";

import { useQuery } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";
import { type Schemas, api, data } from "@/lib/api";
import { configFields, readConfig } from "@/lib/evaluator-config";
import { useChange, useProjectId } from "@/lib/hooks";
import { type Chosen, EvaluatorPicker } from "./evaluator-picker";
import { Loaded } from "./loaded";
import { Button, Field, Input, Select } from "./ui/controls";
import { Empty } from "./ui/display";

type Experiment = Schemas["ExperimentDetail"];
/** The API sends the frozen configuration as plain JSON. */
export interface Config {
  target: {
    kind: "llm" | "recorded";
    provider?: string;
    model?: string;
    temperature?: number | null;
    max_output_tokens?: number;
    refusal_marker?: string | null;
  };
  evaluators: { name: string; version: string; config: Record<string, unknown> }[];
  retrieval: {
    method: "none" | "keyword" | "vector" | "hybrid";
    chunk_size: number | null;
    top_k: number | null;
  };
  source: string;
}

export function targetOf(config: Record<string, unknown>): string {
  const { target } = config as unknown as Config;
  return target.kind === "llm" ? `${target.provider} / ${target.model}` : "Recorded outputs";
}

const typed = (value: unknown): string =>
  Array.isArray(value) && value.every((v) => typeof v === "string")
    ? value.join("\n")
    : value === null || value === undefined
      ? ""
      : typeof value === "object"
        ? JSON.stringify(value)
        : String(value);

function earlier(config: Config | undefined): Chosen {
  return Object.fromEntries(
    (config?.evaluators ?? []).map((e) => [
      e.name,
      Object.fromEntries(Object.entries(e.config).map(([k, v]) => [k, typed(v)])),
    ]),
  );
}

export function ExperimentForm({
  from,
  onDone,
}: {
  /** An experiment to start from. Its own settings can no longer change. */
  from?: Experiment;
  onDone: (experiment: Schemas["ExperimentOut"]) => void;
}) {
  const projectId = useProjectId();
  const config = from?.config as unknown as Config | undefined;
  const [kind, setKind] = useState<"llm" | "recorded">(config?.target.kind ?? "recorded");
  const [chosen, setChosen] = useState<Chosen>(() => earlier(config));
  const [promptId, setPromptId] = useState(from?.prompt_id ?? "");
  const list = { params: { query: { project_id: projectId, limit: 100 } } };
  const options = useQuery({
    queryKey: ["experiment-options", projectId],
    queryFn: async () => {
      const [datasets, prompts, evaluators] = await Promise.all([
        data(api.GET("/api/v1/datasets", list)),
        data(api.GET("/api/v1/prompts", list)),
        data(api.GET("/api/v1/evaluators", { params: { query: { project_id: projectId } } })),
      ]);
      return { datasets: datasets.items, prompts: prompts.items, evaluators };
    },
  });
  const versions = useQuery({
    queryKey: ["prompt", promptId],
    enabled: !!promptId,
    queryFn: () =>
      data(
        api.GET("/api/v1/prompts/{prompt_id}/versions", {
          params: { path: { prompt_id: promptId } },
        }),
      ),
  });
  const create = useChange(
    (body: Schemas["ExperimentIn"]) => data(api.POST("/api/v1/experiments", { body })),
    { refresh: [["experiments"]], done: "Experiment created", onDone },
  );
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const value = (name: string) => String(form.get(name) ?? "").trim();
    const number = (name: string) => (value(name) ? Number(value(name)) : null);
    try {
      const evaluators = Object.entries(chosen).map(([name, values]) => {
        const kind_ = options.data?.evaluators.find((e) => e.name === name);
        try {
          return { name, config: readConfig(configFields(kind_?.config_schema ?? {}), values) };
        } catch (problem) {
          throw new Error(`${name}: ${(problem as Error).message}`);
        }
      });
      if (!evaluators.length) throw new Error("Choose at least one evaluator");
      create.mutate({
        project_id: projectId,
        name: value("name"),
        dataset_version_id: value("dataset"),
        prompt_version_id: kind === "llm" ? value("prompt_version") : null,
        target:
          kind === "llm"
            ? {
                kind,
                provider: value("provider"),
                model: value("model"),
                temperature: number("temperature"),
                max_output_tokens: number("max_output_tokens") ?? 1_024,
                refusal_marker: value("refusal_marker") || null,
              }
            : { kind },
        evaluators,
        retrieval: {
          method: value("method") as Config["retrieval"]["method"],
          chunk_size: number("chunk_size"),
          top_k: number("top_k"),
        },
        source: value("source"),
        notes: {},
      });
    } catch (problem) {
      toast.error((problem as Error).message);
    }
  };
  return (
    <Loaded query={options}>
      {({ datasets, prompts, evaluators }) =>
        !datasets.length ? (
          <Empty title="Import a dataset first">An experiment runs against its examples.</Empty>
        ) : (
          <form onSubmit={submit} className="space-y-4">
            <div className="grid gap-4 grid-cols-1 sm:grid-cols-2">
              <Field label="Name">
                {(ids) => (
                  <Input
                    {...ids}
                    name="name"
                    required
                    maxLength={200}
                    defaultValue={from && `${from.name} (copy)`}
                  />
                )}
              </Field>
              <Field label="Dataset">
                {(ids) => (
                  <Select {...ids} name="dataset" defaultValue={from?.dataset_version_id}>
                    {datasets.flatMap((d) =>
                      d.versions.map((v) => (
                        <option key={v.id} value={v.id}>
                          {d.name}, version {v.version}
                        </option>
                      )),
                    )}
                  </Select>
                )}
              </Field>
              <Field label="Answers come from">
                {(ids) => (
                  <Select
                    {...ids}
                    value={kind}
                    onChange={(e) => setKind(e.target.value as "llm" | "recorded")}
                  >
                    <option value="recorded">My application, uploaded with each run</option>
                    <option value="llm">A model, called with a prompt</option>
                  </Select>
                )}
              </Field>
              <Field label="Measured on" hint="Shown in reports, such as synthetic data.">
                {(ids) => (
                  <Input
                    {...ids}
                    name="source"
                    required
                    maxLength={200}
                    defaultValue={config?.source}
                  />
                )}
              </Field>
            </div>
            {kind === "llm" && (
              <fieldset className="grid gap-4 rounded-md border p-3 sm:grid-cols-2">
                <legend className="px-1 text-sm font-medium">Model and prompt</legend>
                <Field label="Prompt">
                  {(ids) => (
                    <Select
                      {...ids}
                      required
                      value={promptId}
                      onChange={(e) => setPromptId(e.target.value)}
                    >
                      <option value="">Choose a prompt</option>
                      {prompts.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Field label="Prompt version">
                  {(ids) => (
                    <Select
                      {...ids}
                      // Mounted again once the versions are known, so that the default applies.
                      key={versions.data ? promptId : "loading"}
                      name="prompt_version"
                      required
                      disabled={!versions.data}
                      defaultValue={from?.prompt_version_id ?? undefined}
                    >
                      {versions.data?.map((v) => (
                        <option key={v.id} value={v.id}>
                          Version {v.version} {v.note && `(${v.note})`}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Field label="Provider">
                  {(ids) => (
                    <Select {...ids} name="provider" defaultValue={config?.target.provider}>
                      <option value="offline">offline (no model, for demos)</option>
                      {["anthropic", "openai", "gemini", "ollama"].map((p) => (
                        <option key={p}>{p}</option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Field label="Model" hint="For the offline provider: extractive">
                  {(ids) => (
                    <Input {...ids} name="model" required defaultValue={config?.target.model} />
                  )}
                </Field>
                <Field label="Temperature" hint="Some models do not accept one.">
                  {(ids) => (
                    <Input
                      {...ids}
                      name="temperature"
                      type="number"
                      min={0}
                      max={2}
                      step="any"
                      placeholder="The model's default"
                      defaultValue={config?.target.temperature ?? undefined}
                    />
                  )}
                </Field>
                <Field label="Longest answer, in tokens">
                  {(ids) => (
                    <Input
                      {...ids}
                      name="max_output_tokens"
                      type="number"
                      min={1}
                      max={128000}
                      defaultValue={config?.target.max_output_tokens ?? 1024}
                    />
                  )}
                </Field>
                <Field
                  label="Refusal marker"
                  hint="An answer with this text counts as a refusal."
                  className="sm:col-span-2"
                >
                  {(ids) => (
                    <Input
                      {...ids}
                      name="refusal_marker"
                      defaultValue={config?.target.refusal_marker ?? undefined}
                    />
                  )}
                </Field>
              </fieldset>
            )}
            <fieldset className="grid gap-4 rounded-md border p-3 sm:grid-cols-3">
              <legend className="px-1 text-sm font-medium">
                Retrieval used (for your records)
              </legend>
              <Field label="Method">
                {(ids) => (
                  <Select {...ids} name="method" defaultValue={config?.retrieval.method}>
                    {["none", "keyword", "vector", "hybrid"].map((v) => (
                      <option key={v}>{v}</option>
                    ))}
                  </Select>
                )}
              </Field>
              <Field label="Chunk size">
                {(ids) => (
                  <Input
                    {...ids}
                    name="chunk_size"
                    type="number"
                    min={1}
                    defaultValue={config?.retrieval.chunk_size ?? undefined}
                  />
                )}
              </Field>
              <Field label="Top K">
                {(ids) => (
                  <Input
                    {...ids}
                    name="top_k"
                    type="number"
                    min={1}
                    defaultValue={config?.retrieval.top_k ?? undefined}
                  />
                )}
              </Field>
            </fieldset>
            <EvaluatorPicker evaluators={evaluators} chosen={chosen} onChange={setChosen} />
            <div className="flex justify-end">
              <Button type="submit" tone="primary" disabled={create.isPending}>
                Create experiment
              </Button>
            </div>
          </form>
        )
      }
    </Loaded>
  );
}

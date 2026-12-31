"use client";

import { useQuery } from "@tanstack/react-query";
import { Ban, Copy, GitCompareArrows, Play } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { type FormEvent, type ReactNode, useState } from "react";
import { Answer, Results } from "@/components/case-results";
import { Pager } from "@/components/data-table";
import { type Config, ExperimentForm, targetOf } from "@/components/experiment-form";
import { Loaded } from "@/components/loaded";
import { Button, Field, Input, Select } from "@/components/ui/controls";
import { Dialog } from "@/components/ui/dialog";
import { Badge, Code, Empty, PageHeader, Panel, State } from "@/components/ui/display";
import { type Schemas, api, data } from "@/lib/api";
import { cn } from "@/lib/cn";
import { count, dateTime, duration, text } from "@/lib/format";
import { useCanWrite, useChange, useList, useProjectId, useUrlState } from "@/lib/hooks";
import { isActive, isFinished, pollWhile, runKey } from "@/lib/jobs";

type Experiment = Schemas["ExperimentDetail"];
type Run = Schemas["RunOut"];
type Outputs = NonNullable<Schemas["RunIn"]["outputs"]>;
const LIMIT = 25;
const OUTCOMES = {
  FAILED: "With a failure",
  ERROR: "With an evaluator error",
  UNAVAILABLE: "With something not measured",
  PASSED: "With a pass",
} as const;

function useStart(experiment: Experiment, onDone: () => void) {
  return useChange(
    (outputs: Outputs | null) =>
      data(
        api.POST("/api/v1/experiments/{experiment_id}/run", {
          params: { path: { experiment_id: experiment.id } },
          body: { outputs },
        }),
      ),
    {
      refresh: [["experiment", experiment.id], ["experiments"]],
      done: "Run started",
      onDone,
    },
  );
}

/** Outputs of the user's own application, as a file. */
function UploadRun({ experiment, onStarted }: { experiment: Experiment; onStarted: () => void }) {
  const [open, setOpen] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const start = useStart(experiment, () => {
    setOpen(false);
    onStarted();
  });
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const file = new FormData(event.currentTarget).get("file") as File;
    setProblem(null);
    try {
      start.mutate(JSON.parse(await file.text()) as Outputs);
    } catch {
      setProblem("The file is not valid JSON");
    }
  };
  return (
    <Dialog
      title="Run with recorded outputs"
      description="Upload what your application answered for each example."
      open={open}
      onOpenChange={setOpen}
      trigger={
        <Button tone="primary">
          <Play />
          Start a run
        </Button>
      }
    >
      <form onSubmit={submit} className="space-y-4">
        <Field label="JSON file" hint="An object from example id to output.">
          {(ids) => (
            <Input
              {...ids}
              name="file"
              type="file"
              accept=".json"
              required
              className="h-auto py-1.5"
            />
          )}
        </Field>
        <Code>{'{"example-1": {"output": "The answer", "latency_ms": 420}}'}</Code>
        {problem && (
          <p role="alert" className="text-sm text-bad">
            {problem}
          </p>
        )}
        <div>
          <p className="mb-1 text-sm">Or run your application from the command line:</p>
          <Code>{`traceproof experiments run ${experiment.id} --target my_app:answer`}</Code>
        </div>
        <div className="flex justify-end">
          <Button type="submit" tone="primary" disabled={start.isPending}>
            Start run
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function ModelRun({ experiment, onStarted }: { experiment: Experiment; onStarted: () => void }) {
  const start = useStart(experiment, onStarted);
  return (
    <Button tone="primary" disabled={start.isPending} onClick={() => start.mutate(null)}>
      <Play />
      Start a run
    </Button>
  );
}

function Configuration({ experiment }: { experiment: Experiment }) {
  const projectId = useProjectId();
  const config = experiment.config as unknown as Config;
  const { target, retrieval } = config;
  const link = "text-accent underline underline-offset-2";
  const facts: [string, ReactNode][] = [
    [
      "Dataset",
      <Link
        key="d"
        className={link}
        href={`/p/${projectId}/datasets/${experiment.dataset_id}?version=${experiment.dataset_version}`}
      >
        {experiment.dataset_name}, version {experiment.dataset_version}
      </Link>,
    ],
    ["Answers from", targetOf(experiment.config)],
    ["Measured on", config.source],
  ];
  if (experiment.prompt_id) {
    facts.push([
      "Prompt",
      <Link
        key="p"
        className={link}
        href={`/p/${projectId}/prompts/${experiment.prompt_id}?version=${experiment.prompt_version}`}
      >
        {experiment.prompt_name}, version {experiment.prompt_version}
      </Link>,
    ]);
  }
  if (target.kind === "llm") {
    facts.push(
      ["Temperature", target.temperature ?? "The model's default"],
      ["Longest answer", `${count(target.max_output_tokens)} tokens`],
    );
  }
  if (retrieval.method !== "none") {
    facts.push([
      "Retrieval",
      [
        retrieval.method,
        retrieval.chunk_size && `chunks of ${retrieval.chunk_size}`,
        retrieval.top_k && `top ${retrieval.top_k}`,
      ]
        .filter(Boolean)
        .join(", "),
    ]);
  }
  return (
    <Panel title="Configuration">
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        {facts.map(([name, value]) => (
          <div key={name} className="contents">
            <dt className="text-soft">{name}</dt>
            <dd className="min-w-0 break-words">{value}</dd>
          </div>
        ))}
      </dl>
      <h3 className="mt-4 mb-1 text-xs font-medium text-soft">Evaluators</h3>
      <ul className="space-y-1 text-sm">
        {config.evaluators.map((e) => (
          <li key={e.name}>
            {e.name} <span className="text-xs text-soft">version {e.version}</span>
            {Object.keys(e.config).length > 0 && (
              <span className="block font-mono text-xs break-words text-soft">
                {text(e.config)}
              </span>
            )}
          </li>
        ))}
      </ul>
    </Panel>
  );
}

function RunProgress({ run, experimentId }: { run: Run; experimentId: string }) {
  const canWrite = useCanWrite();
  const { job } = run;
  const cancel = useChange(
    () =>
      data(
        api.POST("/api/v1/evaluations/{job_id}/cancel", { params: { path: { job_id: job.id } } }),
      ),
    { refresh: [["experiment", experimentId]], done: "The run is being cancelled" },
  );
  const took =
    job.started_at && job.finished_at
      ? duration(Date.parse(job.finished_at) - Date.parse(job.started_at))
      : null;
  return (
    <div className="space-y-2 px-4 pb-3">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <State value={job.status} />
        <span>
          {count(job.completed_items)} of {count(job.total_items)} evaluated
          {job.failed_items > 0 && `, ${count(job.failed_items)} could not be`}
        </span>
        <span className="text-soft">
          {dateTime(run.created_at)}
          {took && `, took ${took}`}
        </span>
        {isActive(job) && canWrite && (
          <Button
            size="small"
            className="ml-auto"
            disabled={job.cancel_requested || cancel.isPending}
            onClick={() => cancel.mutate(undefined)}
          >
            <Ban />
            {job.cancel_requested ? "Cancelling" : "Cancel"}
          </Button>
        )}
      </div>
      {isActive(job) && (
        <progress
          aria-label="Evaluated examples"
          className="h-1.5 w-full accent-(--accent)"
          max={job.total_items}
          value={job.completed_items + job.failed_items}
        />
      )}
      {job.error && <p className="text-sm break-words text-bad">{job.error}</p>}
    </div>
  );
}

function Cases({ run }: { run: Run }) {
  const [get, set] = useUrlState();
  const wanted = get("outcome");
  const outcome = wanted && wanted in OUTCOMES ? (wanted as keyof typeof OUTCOMES) : undefined;
  const offset = Number(get("offset")) || 0;
  // Asked for again whenever the job has moved on.
  const progress = `${run.job.status}/${run.job.completed_items}/${run.job.failed_items}`;
  const cases = useList(["cases", run.job.id, outcome, offset, progress], () =>
    data(
      api.GET("/api/v1/evaluations/{job_id}/cases", {
        params: { path: { job_id: run.job.id }, query: { outcome, limit: LIMIT, offset } },
      }),
    ),
  );
  return (
    <>
      <div className="flex items-center gap-2 border-t px-4 py-2">
        <Select
          aria-label="Which cases"
          className="w-60"
          value={outcome ?? ""}
          onChange={(e) => set({ outcome: e.target.value, offset: null })}
        >
          <option value="">All cases</option>
          {Object.entries(OUTCOMES).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </Select>
      </div>
      <Loaded query={cases}>
        {(page) =>
          page.items.length ? (
            <>
              <ul className="divide-y border-t">
                {page.items.map((c) => (
                  <li key={c.example_id}>
                    <details className="px-4 py-2">
                      <summary className="cursor-pointer text-sm">
                        <span className="inline-flex w-[calc(100%-1.25rem)] flex-wrap items-center gap-2 align-top">
                          <span className="font-mono text-xs text-soft">{c.example_id}</span>
                          <span className="min-w-40 flex-1 truncate">{c.query}</span>
                          <Verdicts results={c.results} />
                        </span>
                      </summary>
                      <div className="mt-3 grid gap-4 pb-2 pl-4 lg:grid-cols-2">
                        <div className="space-y-3">
                          <div>
                            <h3 className="mb-1 text-xs font-medium text-soft">Input</h3>
                            <Code>{c.query}</Code>
                          </div>
                          <div>
                            <h3 className="mb-1 text-xs font-medium text-soft">Answer</h3>
                            <Answer value={c} />
                          </div>
                        </div>
                        <div>
                          <h3 className="mb-1 text-xs font-medium text-soft">Verdicts</h3>
                          <Results results={c.results} />
                        </div>
                      </div>
                    </details>
                  </li>
                ))}
              </ul>
              <Pager
                offset={offset}
                limit={LIMIT}
                total={page.total}
                onChange={(next) => set({ offset: next ? String(next) : null })}
              />
            </>
          ) : (
            <Empty title={isActive(run.job) ? "No case is done yet" : "No case matches"} />
          )
        }
      </Loaded>
    </>
  );
}

function Verdicts({ results }: { results: Schemas["ResultOut"][] }) {
  const failed = results.filter((r) => r.outcome === "FAILED").map((r) => r.evaluator);
  const broken = results.filter((r) => r.outcome === "ERROR").map((r) => r.evaluator);
  if (!results.length) return <Badge>Not evaluated yet</Badge>;
  if (failed.length) return <Badge tone="bad">Failed: {failed.join(", ")}</Badge>;
  if (broken.length) return <Badge tone="warn">Error: {broken.join(", ")}</Badge>;
  return <State value={results.some((r) => r.outcome === "PASSED") ? "PASSED" : "UNAVAILABLE"} />;
}

export default function ExperimentPage() {
  const { experimentId } = useParams<{ experimentId: string }>();
  const projectId = useProjectId();
  const router = useRouter();
  const canWrite = useCanWrite();
  const [get, set] = useUrlState();
  const experiment = useQuery({
    queryKey: ["experiment", experimentId],
    queryFn: () =>
      data(
        api.GET("/api/v1/experiments/{experiment_id}", {
          params: { path: { experiment_id: experimentId } },
        }),
      ),
    refetchInterval: ({ state }) => pollWhile(!!state.data?.runs.some((r) => isActive(r.job))),
  });
  const showNewest = () => set({ run: null, outcome: null, offset: null });
  return (
    <Loaded query={experiment} skeleton="h-96">
      {(e) => {
        const runs = [...e.runs].sort((a, b) => b.run_number - a.run_number);
        const chosen = runs.find((r) => String(r.run_number) === get("run")) ?? runs[0];
        const recorded = (e.config as unknown as Config).target.kind === "recorded";
        return (
          <>
            <PageHeader title={e.name} description={`Created ${dateTime(e.created_at)}`}>
              {chosen && isFinished(chosen.job) && (
                <Button asChild>
                  <Link href={`/p/${projectId}/compare?candidate=${runKey(e.id, chosen.id)}`}>
                    <GitCompareArrows />
                    Compare
                  </Link>
                </Button>
              )}
              {canWrite && (
                <Dialog
                  wide
                  title="New experiment from this one"
                  description="Change what you want to test and leave the rest."
                  trigger={
                    <Button>
                      <Copy />
                      Duplicate
                    </Button>
                  }
                >
                  <ExperimentForm
                    from={e}
                    onDone={(made) => router.push(`/p/${projectId}/experiments/${made.id}`)}
                  />
                </Dialog>
              )}
              {canWrite &&
                (recorded ? (
                  <UploadRun experiment={e} onStarted={showNewest} />
                ) : (
                  <ModelRun experiment={e} onStarted={showNewest} />
                ))}
            </PageHeader>
            <div className="grid items-start gap-5 grid-cols-1 xl:grid-cols-[minmax(0,1fr)_20rem]">
              {chosen ? (
                <Panel title={`Run #${chosen.run_number}`} flush>
                  <RunProgress run={chosen} experimentId={e.id} />
                  <Cases key={chosen.id} run={chosen} />
                </Panel>
              ) : (
                <Panel>
                  <Empty title="Not run yet">Start a run to see how each example does.</Empty>
                </Panel>
              )}
              <div className="space-y-5">
                {runs.length > 1 && (
                  <Panel title="Runs" flush>
                    <ul className="max-h-72 overflow-y-auto pb-2">
                      {runs.map((r) => (
                        <li key={r.id}>
                          <button
                            type="button"
                            aria-current={r === chosen}
                            onClick={() =>
                              set({ run: String(r.run_number), outcome: null, offset: null })
                            }
                            className={cn(
                              "flex w-full items-center gap-2 px-4 py-1.5 text-left text-sm",
                              r === chosen ? "bg-accent-wash" : "hover:bg-sunken",
                            )}
                          >
                            <span className="font-medium">#{r.run_number}</span>
                            <span className="flex-1 text-xs text-soft">
                              {dateTime(r.created_at)}
                            </span>
                            <State value={r.job.status} />
                          </button>
                        </li>
                      ))}
                    </ul>
                  </Panel>
                )}
                <Configuration experiment={e} />
              </div>
            </div>
          </>
        );
      }}
    </Loaded>
  );
}

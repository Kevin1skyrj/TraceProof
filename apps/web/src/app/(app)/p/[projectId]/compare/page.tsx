"use client";

import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ComparisonView } from "@/components/comparison";
import { GateEditor, type Gates, readGates } from "@/components/gate-editor";
import { Loaded } from "@/components/loaded";
import { Button, Select } from "@/components/ui/controls";
import { Dialog } from "@/components/ui/dialog";
import { Empty, PageHeader, Panel } from "@/components/ui/display";
import { type Schemas, api, data } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { useCanWrite, useChange, useProjectId, useUrlState } from "@/lib/hooks";
import { isFinished, parseRunKey, runKey } from "@/lib/jobs";

function RunPicker({
  label,
  value,
  experiments,
  onChange,
}: {
  label: string;
  value: string | null;
  experiments: Schemas["ExperimentListed"][];
  onChange: (value: string | null) => void;
}) {
  const { experimentId, runId } = parseRunKey(value);
  const detail = useQuery({
    queryKey: ["experiment", experimentId],
    enabled: !!experimentId,
    queryFn: () =>
      data(
        api.GET("/api/v1/experiments/{experiment_id}", {
          params: { path: { experiment_id: experimentId ?? "" } },
        }),
      ),
  });
  const finished = detail.data?.runs.filter((r) => isFinished(r.job)) ?? [];
  // An experiment outside the first page can still be named by a link.
  const known = experiments.some((e) => e.id === experimentId);
  return (
    <fieldset className="grid gap-2 grid-cols-1 sm:grid-cols-[2fr_1fr]">
      <legend className="mb-1 text-sm font-medium">{label}</legend>
      <Select
        aria-label={`${label}: experiment`}
        value={experimentId ?? ""}
        onChange={(e) => {
          const next = experiments.find((x) => x.id === e.target.value);
          const latest = next?.latest_run;
          onChange(
            next ? runKey(next.id, latest && isFinished(latest.job) ? latest.id : "") : null,
          );
        }}
      >
        <option value="">Choose an experiment</option>
        {!known && detail.data && <option value={detail.data.id}>{detail.data.name}</option>}
        {experiments.map((e) => (
          <option key={e.id} value={e.id}>
            {e.name}
          </option>
        ))}
      </Select>
      <Select
        aria-label={`${label}: run`}
        value={runId ?? ""}
        disabled={!finished.length}
        onChange={(e) => onChange(runKey(experimentId ?? "", e.target.value))}
      >
        <option value="">{experimentId && !finished.length ? "No finished run" : "Run"}</option>
        {finished.map((r) => (
          <option key={r.id} value={r.id}>
            #{r.run_number}, {dateTime(r.created_at)}
          </option>
        ))}
      </Select>
    </fieldset>
  );
}

function SaveReport({
  baseline,
  candidate,
  evaluators,
}: {
  baseline: string;
  candidate: string;
  evaluators: string[];
}) {
  const projectId = useProjectId();
  const router = useRouter();
  const [gates, setGates] = useState<Gates>([{ name: "max_regressions", limit: "0" }]);
  const save = useChange(
    () =>
      data(
        api.POST("/api/v1/experiments/compare", {
          body: {
            baseline_run_id: baseline,
            candidate_run_id: candidate,
            thresholds: readGates(gates),
            save: true,
          },
        }),
      ),
    {
      refresh: [["reports"]],
      done: "Report saved",
      onDone: (r) => router.push(`/p/${projectId}/reports/${r.report_id}`),
    },
  );
  return (
    <Dialog
      title="Check gates and save a report"
      description="A gate on something that was not measured fails."
      trigger={<Button tone="primary">Save as report</Button>}
    >
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate(undefined);
        }}
      >
        <GateEditor gates={gates} evaluators={evaluators} onChange={setGates} />
        <div className="flex justify-end">
          <Button type="submit" tone="primary" disabled={save.isPending}>
            Save report
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

export default function ComparePage() {
  const projectId = useProjectId();
  const canWrite = useCanWrite();
  const [get, set] = useUrlState();
  const baseline = parseRunKey(get("baseline")).runId;
  const candidate = parseRunKey(get("candidate")).runId;
  const experiments = useQuery({
    queryKey: ["experiments", projectId, "names"],
    queryFn: () =>
      data(
        api.GET("/api/v1/experiments", {
          params: { query: { project_id: projectId, limit: 100 } },
        }),
      ),
  });
  const outcome = useQuery({
    queryKey: ["comparison", baseline, candidate],
    enabled: !!baseline && !!candidate && baseline !== candidate,
    staleTime: Infinity, // finished runs never change
    queryFn: () =>
      data(
        api.POST("/api/v1/experiments/compare", {
          body: {
            baseline_run_id: baseline ?? "",
            candidate_run_id: candidate ?? "",
            thresholds: {},
            save: false,
          },
        }),
      ),
  });
  return (
    <>
      <PageHeader title="Compare runs" description="What got better and worse, case by case.">
        {canWrite && baseline && candidate && outcome.data && (
          <SaveReport
            baseline={baseline}
            candidate={candidate}
            evaluators={outcome.data.comparison.candidate.evaluators.map((e) => e.name)}
          />
        )}
      </PageHeader>
      <Loaded query={experiments} skeleton="h-24">
        {(page) => (
          <Panel className="mb-5">
            <div className="grid gap-4 grid-cols-1 lg:grid-cols-2">
              {(["baseline", "candidate"] as const).map((side) => (
                <RunPicker
                  key={side}
                  label={side === "baseline" ? "Baseline" : "Candidate"}
                  value={get(side)}
                  experiments={page.items}
                  onChange={(value) => set({ [side]: value })}
                />
              ))}
            </div>
          </Panel>
        )}
      </Loaded>
      {!baseline || !candidate ? (
        <Empty title="Choose two finished runs">
          They must use the same dataset version and the same evaluator versions.
        </Empty>
      ) : baseline === candidate ? (
        <Empty title="Choose two different runs" />
      ) : (
        <Loaded query={outcome} skeleton="h-96">
          {(o) => <ComparisonView outcome={o} />}
        </Loaded>
      )}
    </>
  );
}

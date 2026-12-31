import type { Schemas } from "./api";

type Job = Pick<Schemas["JobOut"], "status">;

export const isActive = (job: Job | undefined | null): boolean =>
  job?.status === "QUEUED" || job?.status === "RUNNING";

/** Whether a run has results that can be compared. */
export const isFinished = (job: Job | undefined | null): boolean =>
  job?.status === "COMPLETED" || job?.status === "PARTIALLY_COMPLETED";

/** How often to ask again, for TanStack Query. Stops once nothing can change. */
export const pollWhile = (active: boolean): number | false => (active ? 2_000 : false);

/** Names a run in the address bar, together with its experiment. */
export const runKey = (experimentId: string, runId: string) => `${experimentId}.${runId}`;

export function parseRunKey(value: string | null): { experimentId?: string; runId?: string } {
  const [experimentId, runId] = (value ?? "").split(".");
  return { experimentId: experimentId || undefined, runId: runId || undefined };
}

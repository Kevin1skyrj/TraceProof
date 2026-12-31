import type { Schemas } from "@/lib/api";
import { count, duration, score, usd } from "@/lib/format";
import { JsonView } from "./json-view";
import { Code, State } from "./ui/display";

type Result = Omit<Schemas["ResultOut"], "example_id"> | Schemas["EvaluationResult"];

/** Every verdict on one answer, with the reasons behind it. */
export function Results({ results }: { results: Result[] }) {
  return (
    <ul className="divide-y rounded-md border">
      {results.map((r) => (
        <li key={r.evaluator} className="px-3 py-2 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium">{r.evaluator}</span>
            <State value={r.outcome} />
            <span className="ml-auto text-xs text-soft tabular-nums">
              Score {score(r.score)}, needs {score(r.threshold)}
            </span>
          </div>
          <p className="mt-0.5 break-words text-soft">{r.explanation}</p>
          {r.error && <p className="mt-0.5 break-words text-bad">{r.error}</p>}
          {!!r.evidence?.length && (
            <details className="mt-1">
              <summary className="cursor-pointer text-xs text-soft">Evidence</summary>
              <JsonView title={`Version ${r.evaluator_version}`} value={r.evidence} />
            </details>
          )}
        </li>
      ))}
    </ul>
  );
}

type Case = Pick<
  Schemas["CaseOut"],
  "output" | "error" | "latency_ms" | "input_tokens" | "output_tokens" | "cost_usd"
>;

export function Answer({ value }: { value: Case }) {
  return (
    <div className="space-y-1.5">
      {value.error && <Code className="bg-bad-wash text-bad">{value.error}</Code>}
      {(value.output || !value.error) && <Code>{value.output || "(empty answer)"}</Code>}
      <p className="text-xs text-soft">
        {duration(value.latency_ms)}, {count(value.input_tokens)} tokens in,{" "}
        {count(value.output_tokens)} out,{" "}
        {value.cost_usd === null || value.cost_usd === undefined
          ? "cost unknown"
          : `${usd(value.cost_usd)} estimated`}
      </p>
    </div>
  );
}

"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useParams } from "next/navigation";
import { type FormEvent, type ReactNode, useState } from "react";
import { JsonView } from "@/components/json-view";
import { Loaded } from "@/components/loaded";
import { Button, Field, Select, Textarea } from "@/components/ui/controls";
import { Badge, Code, Empty, PageHeader, Panel, Stat, Stats, State } from "@/components/ui/display";
import { KIND_COLORS, Waterfall } from "@/components/waterfall";
import { type Schemas, api, data } from "@/lib/api";
import { count, dateTime, duration, percent, score, text, usd } from "@/lib/format";
import { useCanWrite, useChange, useProjectId, useUrlState } from "@/lib/hooks";
import { type Span, selfTimeByKind } from "@/lib/spans";

type Trace = Schemas["TraceDetail"];

interface RetrievedDocument {
  id?: unknown;
  text?: unknown;
  score?: unknown;
}

/** Retrieval steps that returned a list of documents get a readable view. */
function documentsOf(span: Span): RetrievedDocument[] | null {
  if (span.kind !== "retrieval" && span.kind !== "rerank") return null;
  const output = span.output as { documents?: unknown } | unknown[] | null;
  const list = Array.isArray(output) ? output : output?.documents;
  const usable = Array.isArray(list) && list.every((d) => d !== null && typeof d === "object");
  return usable ? (list as RetrievedDocument[]) : null;
}

function Documents({ documents }: { documents: RetrievedDocument[] }) {
  return (
    <div>
      <h3 className="mb-1 text-xs font-medium text-soft">
        Retrieved documents ({documents.length})
      </h3>
      <ol className="divide-y rounded-md border">
        {documents.map((d, i) => (
          <li key={i} className="px-3 py-2 text-sm">
            <div className="flex justify-between gap-2">
              <span className="font-mono text-xs">{text(d.id) || `#${i + 1}`}</span>
              {typeof d.score === "number" && (
                <span className="text-xs text-soft tabular-nums">Score {d.score.toFixed(3)}</span>
              )}
            </div>
            <p className="mt-0.5 break-words">{text(d.text)}</p>
          </li>
        ))}
      </ol>
    </div>
  );
}

function Facts({ facts }: { facts: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
      {facts.map(([name, value]) => (
        <div key={name} className="contents">
          <dt className="text-soft">{name}</dt>
          <dd className="min-w-0 break-words">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function SpanPanel({ span }: { span: Span }) {
  const documents = documentsOf(span);
  const parameters = Object.entries(span.model_parameters);
  const calls = span.kind === "llm" || span.kind === "embedding";
  const facts: [string, ReactNode][] = [
    ["Duration", duration(span.latency_ms)],
    ["Started", dateTime(span.started_at)],
  ];
  if (calls) {
    facts.push(
      ["Model", [span.provider, span.model].filter(Boolean).join(" / ") || "Not reported"],
      ["Tokens in / out", `${count(span.input_tokens)} / ${count(span.output_tokens)}`],
      [
        "Estimated cost",
        span.estimated_cost_usd === null ? "Unknown" : usd(span.estimated_cost_usd),
      ],
      ["First token", duration(span.time_to_first_token_ms)],
    );
  }
  if (span.prompt_version) facts.push(["Prompt version", span.prompt_version]);
  parameters.forEach(([name, value]) => facts.push([name, text(value)]));
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="font-semibold break-words">{span.name}</h2>
        <Badge>{span.kind}</Badge>
        <State value={span.status} />
      </div>
      {span.status === "error" && (
        <div>
          <h3 className="mb-1 text-xs font-medium text-soft">{span.error_type ?? "Error"}</h3>
          <Code className="bg-bad-wash text-bad">
            {span.error_message ?? "No message recorded"}
          </Code>
        </div>
      )}
      <Facts facts={facts} />
      <JsonView title={span.kind === "tool" ? "Arguments" : "Input"} value={span.input} />
      {documents ? (
        <Documents documents={documents} />
      ) : (
        <JsonView title={span.kind === "tool" ? "Result" : "Output"} value={span.output} />
      )}
      {Object.keys(span.attributes).length > 0 && (
        <JsonView title="Attributes" value={span.attributes} />
      )}
    </div>
  );
}

function TimeByKind({ spans }: { spans: Span[] }) {
  const parts = selfTimeByKind(spans).filter((p) => p.ms > 0);
  const total = parts.reduce((sum, p) => sum + p.ms, 0);
  return (
    <Panel title="Where the time went">
      <div className="flex h-2 gap-0.5 overflow-hidden rounded-full" aria-hidden>
        {parts.map((p) => (
          <div
            key={p.kind}
            style={{ width: `${(p.ms / total) * 100}%`, background: KIND_COLORS[p.kind] }}
          />
        ))}
      </div>
      <ul className="mt-3 space-y-1 text-sm">
        {parts.map((p) => (
          <li key={p.kind} className="flex items-center gap-2">
            <span
              aria-hidden
              className="size-2.5 rounded-[2px]"
              style={{ background: KIND_COLORS[p.kind] }}
            />
            <span className="flex-1">{p.kind}</span>
            <span className="text-soft tabular-nums">{percent(p.ms, total)}</span>
            <span className="w-20 text-right tabular-nums">{duration(p.ms)}</span>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-xs text-soft">Time inside a step that none of its substeps used.</p>
    </Panel>
  );
}

function Verdicts({ rows }: { rows: Schemas["TraceEvaluation"][] }) {
  return (
    <ul className="divide-y">
      {rows.map((r) => (
        <li key={`${r.job_id}/${r.evaluator}`} className="py-2 text-sm first:pt-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium">{r.evaluator}</span>
            <State value={r.outcome} />
            <span className="ml-auto tabular-nums">{score(r.score)}</span>
          </div>
          <p className="mt-0.5 break-words text-soft">{r.explanation}</p>
          <p className="mt-0.5 text-xs text-soft">
            {r.experiment} #{r.run_number}, example {r.example_id}
          </p>
        </li>
      ))}
    </ul>
  );
}

function Evaluations({ trace }: { trace: Trace }) {
  const results = useQuery({
    queryKey: ["trace-evaluations", trace.id],
    queryFn: () =>
      data(
        api.GET("/api/v1/traces/{trace_id}/evaluations", {
          params: { path: { trace_id: trace.id } },
        }),
      ),
  });
  return (
    <Panel title="Evaluation results">
      <Loaded query={results} skeleton="h-16">
        {(rows) => {
          const measured = rows.filter((r) => r.outcome !== "UNAVAILABLE");
          const others = rows.filter((r) => r.outcome === "UNAVAILABLE");
          if (!rows.length) {
            return (
              <Empty title="Not evaluated">
                Results appear when an experiment&apos;s outputs name this trace.
              </Empty>
            );
          }
          return (
            <>
              <Verdicts rows={measured} />
              {others.length > 0 && (
                <details className="mt-2">
                  <summary className="cursor-pointer text-sm text-soft">
                    {count(others.length)} not measured
                  </summary>
                  <Verdicts rows={others} />
                </details>
              )}
            </>
          );
        }}
      </Loaded>
    </Panel>
  );
}

function Feedback({ trace }: { trace: Trace }) {
  const projectId = useProjectId();
  const canWrite = useCanWrite();
  const key = ["feedback", projectId, "trace", trace.id];
  const notes = useQuery({
    queryKey: key,
    queryFn: () =>
      data(
        api.GET("/api/v1/feedback", {
          params: { query: { project_id: projectId, trace_id: trace.id } },
        }),
      ),
  });
  const [round, setRound] = useState(0);
  const add = useChange(
    (body: Schemas["FeedbackIn"]) =>
      data(api.POST("/api/v1/feedback", { params: { query: { project_id: projectId } }, body })),
    {
      refresh: [["feedback", projectId]],
      done: "Feedback saved",
      onDone: () => setRound((n) => n + 1),
    },
  );
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const label = String(form.get("label"));
    add.mutate({
      trace_id: trace.id,
      label,
      score: label === "correct" ? 1 : label === "incorrect" ? 0 : 0.5,
      comment: String(form.get("comment")),
    });
  };
  return (
    <Panel title="Human feedback">
      <Loaded query={notes} skeleton="h-16">
        {(page) => (
          <ul className="mb-3 space-y-2 text-sm">
            {page.items.map((f) => (
              <li key={f.id}>
                <Badge>{f.label}</Badge> {f.comment}
                <p className="text-xs text-soft">
                  {f.author ?? "Sent by the application"}, {dateTime(f.created_at)}
                </p>
              </li>
            ))}
          </ul>
        )}
      </Loaded>
      {canWrite && (
        <form key={round} onSubmit={submit} className="space-y-3">
          <Field label="Verdict">
            {(ids) => (
              <Select {...ids} name="label">
                <option value="correct">Correct</option>
                <option value="partly correct">Partly correct</option>
                <option value="incorrect">Incorrect</option>
              </Select>
            )}
          </Field>
          <Field label="Comment">
            {(ids) => <Textarea {...ids} name="comment" rows={2} className="font-sans" />}
          </Field>
          <Button type="submit" disabled={add.isPending}>
            Save feedback
          </Button>
        </form>
      )}
    </Panel>
  );
}

export default function TracePage() {
  const { projectId, traceId } = useParams<{ projectId: string; traceId: string }>();
  const [get, set] = useUrlState();
  const params = { params: { path: { trace_id: traceId } } };
  const trace = useQuery({
    queryKey: ["trace", traceId],
    queryFn: () => data(api.GET("/api/v1/traces/{trace_id}", params)),
  });
  const spans = useQuery({
    queryKey: ["spans", traceId],
    queryFn: () => data(api.GET("/api/v1/traces/{trace_id}/spans", params)),
  });
  return (
    <Loaded query={trace} skeleton="h-96">
      {(t) => (
        <>
          <PageHeader
            title={
              <span className="flex flex-wrap items-center gap-2">
                {t.name} <State value={t.status} />
              </span>
            }
            description={
              <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <span className="font-mono text-xs">{t.external_id}</span>
                {t.user_identifier && <span>User {t.user_identifier}</span>}
                {t.session_id && (
                  <Link
                    href={`/p/${projectId}/traces?session=${t.session_id}`}
                    className="text-accent underline underline-offset-2"
                  >
                    Whole session
                  </Link>
                )}
                {t.tags.map((tag) => (
                  <Badge key={tag}>{tag}</Badge>
                ))}
              </span>
            }
          />
          <Stats>
            <Stat label="Latency" value={duration(t.latency_ms)} />
            <Stat label="Input tokens" value={count(t.input_tokens)} />
            <Stat label="Output tokens" value={count(t.output_tokens)} />
            <Stat
              label="Estimated cost"
              value={t.estimated_cost_usd === null ? "Unknown" : usd(t.estimated_cost_usd)}
            />
            <Stat label="Spans" value={spans.data ? count(spans.data.length) : "–"} />
            <Stat
              label="Started"
              value={<span className="text-sm">{dateTime(t.started_at)}</span>}
            />
          </Stats>
          <Loaded query={spans} skeleton="mt-5 h-96">
            {(list) => {
              const root = list.find((s) => s.parent_external_id === null) ?? list[0];
              const chosen = list.find((s) => s.external_id === get("span")) ?? root;
              if (!chosen) return <Empty title="This trace has no spans" />;
              return (
                <div className="mt-5 grid items-start gap-5 grid-cols-1 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)] xl:grid-rows-[auto_1fr]">
                  <Panel title="Timeline" flush>
                    <Waterfall
                      spans={list}
                      selected={chosen.external_id}
                      onSelect={(span) => set({ span })}
                    />
                  </Panel>
                  {/* Beside the timeline, or right below it on a small screen. */}
                  <Panel className="xl:col-start-2 xl:row-span-2 xl:row-start-1">
                    <SpanPanel key={chosen.id} span={chosen} />
                  </Panel>
                  <div className="grid items-start gap-5 grid-cols-1 md:grid-cols-2">
                    <TimeByKind spans={list} />
                    <Evaluations trace={t} />
                    <Feedback trace={t} />
                    {Object.keys(t.attributes).length > 0 && (
                      <Panel title="Metadata">
                        <JsonView title="Sent with the trace" value={t.attributes} />
                      </Panel>
                    )}
                  </div>
                </div>
              );
            }}
          </Loaded>
        </>
      )}
    </Loaded>
  );
}

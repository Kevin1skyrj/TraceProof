"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Loaded } from "@/components/loaded";
import { Input, Select } from "@/components/ui/controls";
import { Badge, Empty, PageHeader, Panel } from "@/components/ui/display";
import { type Schemas, api, data } from "@/lib/api";
import { configFields } from "@/lib/evaluator-config";
import { dateTime, text } from "@/lib/format";
import { useProjectId } from "@/lib/hooks";

type Evaluator = Schemas["EvaluatorOut"];
const CATEGORIES: Record<Evaluator["category"], [title: string, about: string]> = {
  deterministic: ["Deterministic", "Rules that give the same answer every time, at no cost."],
  semantic: ["Semantic", "Compare meaning with embeddings."],
  rag: ["Retrieval", "Check what was retrieved and cited."],
  agent: ["Agent", "Check which tools were called, and how."],
  judge: ["LLM judge", "A model scores against a rubric. Confirm with other evaluators or people."],
};

function Details({ evaluator: e }: { evaluator: Evaluator }) {
  return (
    <details className="px-4 py-3">
      <summary className="cursor-pointer text-sm">
        <span className="font-medium">{e.name}</span>{" "}
        <span className="text-xs text-soft">version {e.version}</span>{" "}
        {e.calls_model && <Badge>Calls a model</Badge>}{" "}
        {e.first_used_at && <Badge tone="accent">Used in this project</Badge>}
        <span className="mt-0.5 block pl-4 text-soft">{e.description.split("\n\n")[0]}</span>
      </summary>
      <div className="mt-2 space-y-3 pl-4 text-sm">
        {e.description.includes("\n\n") && (
          <p className="whitespace-pre-line text-soft">
            {e.description.split("\n\n").slice(1).join("\n\n")}
          </p>
        )}
        <table className="text-sm">
          <caption className="sr-only">Settings of {e.name}</caption>
          <thead className="text-xs text-soft">
            <tr>
              {["Setting", "Type", "Default"].map((h) => (
                <th key={h} scope="col" className="pr-8 pb-1 text-left font-medium">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {configFields(e.config_schema).map((f) => (
              <tr key={f.name}>
                <th scope="row" className="pr-8 text-left font-mono text-xs font-normal">
                  {f.name}
                </th>
                <td className="pr-8">{f.choices?.join(", ") ?? f.type}</td>
                <td>{f.required ? "Required" : text(f.initial) || "None"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {e.first_used_at && (
          <p className="text-xs text-soft">First used here {dateTime(e.first_used_at)}</p>
        )}
      </div>
    </details>
  );
}

export default function EvaluatorsPage() {
  const projectId = useProjectId();
  const [search, setSearch] = useState("");
  const [use, setUse] = useState("all");
  const evaluators = useQuery({
    queryKey: ["evaluators", projectId],
    queryFn: () =>
      data(api.GET("/api/v1/evaluators", { params: { query: { project_id: projectId } } })),
  });
  const wanted = (e: Evaluator) =>
    `${e.name.replaceAll("_", " ")} ${e.name} ${e.description}`
      .toLowerCase()
      .includes(search.toLowerCase()) &&
    (use === "all" || (use === "used" ? !!e.first_used_at : !e.calls_model));
  return (
    <>
      <PageHeader title="Evaluators" description="What an experiment can measure.">
        <Input
          type="search"
          aria-label="Search evaluators"
          placeholder="Search evaluators"
          className="w-52"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <Select
          aria-label="Show"
          className="w-44"
          value={use}
          onChange={(e) => setUse(e.target.value)}
        >
          <option value="all">All evaluators</option>
          <option value="used">Used in this project</option>
          <option value="free">Without model calls</option>
        </Select>
      </PageHeader>
      <Loaded query={evaluators} skeleton="h-96">
        {(list) => {
          const matching = list.filter(wanted);
          if (!matching.length) return <Empty title="No evaluator matches" />;
          return (
            <div className="space-y-5">
              {Object.entries(CATEGORIES).map(([category, [title, about]]) => {
                const members = matching.filter((e) => e.category === category);
                return (
                  members.length > 0 && (
                    <Panel key={category} title={title} flush>
                      <p className="px-4 pb-2 text-sm text-soft">{about}</p>
                      <div className="divide-y border-t">
                        {members.map((e) => (
                          <Details key={e.name} evaluator={e} />
                        ))}
                      </div>
                    </Panel>
                  )
                );
              })}
            </div>
          );
        }}
      </Loaded>
    </>
  );
}

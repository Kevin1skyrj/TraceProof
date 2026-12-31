"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useParams } from "next/navigation";
import { Loaded } from "@/components/loaded";
import { Button, Select } from "@/components/ui/controls";
import { PageHeader, Panel } from "@/components/ui/display";
import { api, data } from "@/lib/api";
import { cn } from "@/lib/cn";
import { type DiffLine, diffLines } from "@/lib/diff";
import { count, plural } from "@/lib/format";
import { useProjectId, useUrlState } from "@/lib/hooks";

const MARKS: Record<DiffLine["kind"], [sign: string, spoken: string, style: string]> = {
  same: [" ", "", ""],
  removed: ["−", "Removed: ", "bg-bad-wash"],
  added: ["+", "Added: ", "bg-good-wash"],
};

export default function ComparePromptsPage() {
  const { promptId } = useParams<{ promptId: string }>();
  const projectId = useProjectId();
  const [get, set] = useUrlState();
  const versions = useQuery({
    queryKey: ["prompt", promptId],
    queryFn: () =>
      data(
        api.GET("/api/v1/prompts/{prompt_id}/versions", {
          params: { path: { prompt_id: promptId } },
        }),
      ),
  });
  return (
    <Loaded query={versions} skeleton="h-96">
      {(list) => {
        const pick = (name: string, fallback: number) =>
          list.find((v) => String(v.version) === get(name)) ?? list[fallback] ?? list[0];
        const before = pick("a", 1);
        const after = pick("b", 0);
        if (!before || !after) return null;
        const lines = diffLines(before.content, after.content);
        const tally = (kind: DiffLine["kind"]) => lines.filter((l) => l.kind === kind).length;
        const select = (name: string, label: string, value: number) => (
          <Select
            aria-label={label}
            className="w-36"
            value={value}
            onChange={(e) => set({ [name]: e.target.value })}
          >
            {list.map((v) => (
              <option key={v.id} value={v.version}>
                Version {v.version}
              </option>
            ))}
          </Select>
        );
        return (
          <>
            <PageHeader title="Compare prompt versions">
              {select("a", "Before", before.version)}
              <span className="text-soft">to</span>
              {select("b", "After", after.version)}
              <Button asChild>
                <Link href={`/p/${projectId}/prompts/${promptId}`}>Back to the prompt</Link>
              </Button>
            </PageHeader>
            <Panel
              title={`${plural(tally("added"), "line")} added, ${count(tally("removed"))} removed`}
              flush
            >
              <div className="overflow-x-auto pb-2 font-mono text-xs" tabIndex={0}>
                {lines.map((line, i) => {
                  const [sign, spoken, style] = MARKS[line.kind];
                  return (
                    <div key={i} className={cn("flex px-4 py-0.5", style)}>
                      <span className="w-5 shrink-0 text-soft select-none" aria-hidden>
                        {sign}
                      </span>
                      <span className="break-words whitespace-pre-wrap">
                        {spoken && <span className="sr-only">{spoken}</span>}
                        {line.text || " "}
                      </span>
                    </div>
                  );
                })}
              </div>
            </Panel>
          </>
        );
      }}
    </Loaded>
  );
}

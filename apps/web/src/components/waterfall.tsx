"use client";

import { ChevronDown, ChevronRight, CircleAlert } from "lucide-react";
import { useMemo, useState } from "react";
import { cn } from "@/lib/cn";
import { duration } from "@/lib/format";
import { type Span, spanRows } from "@/lib/spans";

/** One hue per kind, everywhere. */
export const KIND_COLORS: Record<string, string> = {
  llm: "var(--series-1)",
  tool: "var(--series-2)",
  retrieval: "var(--series-3)",
  rerank: "var(--series-4)",
  embedding: "var(--series-7)",
  chain: "var(--line-strong)",
  other: "var(--line-strong)",
};

export function Waterfall({
  spans,
  selected,
  onSelect,
}: {
  spans: Span[];
  selected: string;
  onSelect: (id: string) => void;
}) {
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(new Set());
  const rows = useMemo(() => spanRows(spans, collapsed), [spans, collapsed]);
  const toggle = (id: string) => {
    const next = new Set(collapsed);
    if (!next.delete(id)) next.add(id);
    setCollapsed(next);
  };
  return (
    <ul className="text-sm" aria-label="Spans">
      {rows.map(({ span, depth, children, left, width }) => {
        const active = span.external_id === selected;
        const open = !collapsed.has(span.external_id);
        return (
          <li
            key={span.id}
            className={cn(
              "flex items-center border-b last:border-0",
              active ? "bg-accent-wash" : "hover:bg-sunken/60",
            )}
          >
            <div className="flex w-5 shrink-0" style={{ marginLeft: 8 + depth * 14 }}>
              {children > 0 && (
                <button
                  type="button"
                  aria-expanded={open}
                  aria-label={`${open ? "Collapse" : "Expand"} ${span.name}`}
                  onClick={() => toggle(span.external_id)}
                  className="rounded text-soft hover:text-ink"
                >
                  {open ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
                </button>
              )}
            </div>
            <button
              type="button"
              aria-pressed={active}
              onClick={() => onSelect(span.external_id)}
              className="grid min-w-0 flex-1 grid-cols-[minmax(0,2fr)_minmax(0,3fr)_4.5rem] items-center gap-3 py-1.5 pr-3 text-left"
            >
              <span className="flex min-w-0 items-center gap-1.5">
                <span className="truncate" title={span.name}>
                  {span.name}
                </span>
                {span.status === "error" && (
                  <CircleAlert className="size-3.5 shrink-0 text-bad" aria-label="Failed" />
                )}
              </span>
              <span className="relative h-3" aria-hidden>
                <span
                  className="absolute inset-y-0.5 min-w-[3px] rounded-[2px]"
                  style={{
                    left: `${Math.min(left, 99)}%`,
                    width: `${width}%`,
                    background: KIND_COLORS[span.kind],
                  }}
                />
              </span>
              <span className="text-right text-xs text-soft tabular-nums">
                {duration(span.latency_ms)}
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

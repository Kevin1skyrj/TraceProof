"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { Search, X } from "lucide-react";
import { type FormEvent } from "react";
import { type Columns, CellLink, DataTable } from "@/components/data-table";
import { Failure } from "@/components/loaded";
import { RangeSelect } from "@/components/range-select";
import { Button, Input, Select } from "@/components/ui/controls";
import { Badge, Empty, PageHeader, Panel, Skeleton, State } from "@/components/ui/display";
import { type Schemas, api, data } from "@/lib/api";
import { count, dateTime, duration, usd } from "@/lib/format";
import { useProjectId, useRange, useUrlState } from "@/lib/hooks";
import { windowOf } from "@/lib/ranges";

type Trace = Schemas["TraceOut"];
const SORTS = {
  "-started_at": "Newest first",
  started_at: "Oldest first",
  "-latency_ms": "Slowest first",
  latency_ms: "Fastest first",
} as const;
type Sort = keyof typeof SORTS;

function columns(projectId: string): Columns<Trace> {
  return [
    {
      header: "Name",
      cell: ({ row: { original: t } }) => (
        <CellLink href={`/p/${projectId}/traces/${t.id}`}>{t.name}</CellLink>
      ),
    },
    { header: "Status", cell: ({ row }) => <State value={row.original.status} /> },
    {
      header: "Tags",
      cell: ({ row }) => (
        <span className="flex flex-wrap gap-1">
          {row.original.tags.map((tag) => (
            <Badge key={tag}>{tag}</Badge>
          ))}
        </span>
      ),
    },
    { header: "User", cell: ({ row }) => row.original.user_identifier ?? "–" },
    {
      header: "Latency",
      meta: { number: true },
      cell: ({ row }) => duration(row.original.latency_ms),
    },
    {
      header: "Tokens in / out",
      meta: { number: true },
      cell: ({ row: { original: t } }) => `${count(t.input_tokens)} / ${count(t.output_tokens)}`,
    },
    {
      header: "Est. cost",
      meta: { number: true },
      cell: ({ row }) => usd(row.original.estimated_cost_usd),
    },
    {
      header: "Started",
      meta: { number: true },
      cell: ({ row }) => dateTime(row.original.started_at),
    },
  ];
}

export default function TracesPage() {
  const projectId = useProjectId();
  const [range] = useRange();
  const [get, set] = useUrlState();
  const wanted = get("sort");
  const sort: Sort = wanted && wanted in SORTS ? (wanted as Sort) : "-started_at";
  const status = get("status");
  const session = get("session");
  const filters = {
    sort,
    q: get("q") ?? undefined,
    tag: get("tag") ?? undefined,
    status: status === "ok" || status === "error" ? (status as "ok" | "error") : undefined,
    session_id: session ?? undefined,
    min_latency_ms: Number(get("slower")) || undefined,
  };
  const traces = useInfiniteQuery({
    queryKey: ["traces", projectId, range, filters],
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) =>
      data(
        api.GET("/api/v1/traces", {
          params: {
            query: {
              project_id: projectId,
              ...filters,
              // A session is shown whole, whenever it took place.
              started_after: session ? undefined : windowOf(range).start,
              cursor: pageParam,
            },
          },
        }),
      ),
    getNextPageParam: (page) => page.next_cursor ?? undefined,
    placeholderData: (previous) => previous,
  });
  const search = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    set({
      q: String(form.get("q")).trim(),
      tag: String(form.get("tag")).trim(),
      slower: String(form.get("slower")),
    });
  };
  const filtered = Object.entries(filters).some(([name, value]) => name !== "sort" && value);
  const rows = traces.data?.pages.flatMap((p) => p.items);
  return (
    <>
      <PageHeader title="Traces" description="Every recorded run of your application." />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        {!session && <RangeSelect />}
        <Select
          aria-label="Status"
          className="w-32"
          value={filters.status ?? ""}
          onChange={(e) => set({ status: e.target.value })}
        >
          <option value="">Any status</option>
          <option value="ok">OK</option>
          <option value="error">Error</option>
        </Select>
        <Select
          aria-label="Order"
          className="w-36"
          value={sort}
          onChange={(e) => set({ sort: e.target.value })}
        >
          {Object.entries(SORTS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </Select>
        <form
          onSubmit={search}
          // Remounted when the address changes, so that the fields follow it.
          key={`${filters.q}|${filters.tag}|${filters.min_latency_ms}`}
          className="flex flex-wrap gap-2"
        >
          <Input
            name="q"
            aria-label="Name or trace id"
            placeholder="Name or trace id"
            defaultValue={filters.q}
            className="w-44"
          />
          <Input
            name="tag"
            aria-label="Tag"
            placeholder="Tag"
            defaultValue={filters.tag}
            className="w-28"
          />
          <Input
            name="slower"
            type="number"
            min={0}
            aria-label="Slower than, in milliseconds"
            placeholder="Slower than (ms)"
            defaultValue={filters.min_latency_ms}
            className="w-36"
          />
          <Button type="submit">
            <Search />
            Search
          </Button>
        </form>
        {filtered && (
          <Button
            tone="ghost"
            onClick={() => set({ q: null, tag: null, slower: null, status: null, session: null })}
          >
            <X />
            Clear filters
          </Button>
        )}
      </div>
      {session && <p className="mb-3 text-sm text-soft">Showing all traces of one session.</p>}
      {traces.error && !rows ? (
        <Failure error={traces.error} retry={() => void traces.refetch()} />
      ) : !rows ? (
        <Skeleton className="h-64" />
      ) : (
        <Panel flush className={traces.isPlaceholderData ? "opacity-60" : undefined}>
          <DataTable
            label="Traces"
            rows={rows}
            columns={columns(projectId)}
            rowKey={(t) => t.id}
            empty={
              <Empty title={filtered ? "No trace matches these filters" : "No traces yet"}>
                {filtered
                  ? "Clear a filter or choose a longer period."
                  : "Traces appear here as soon as the SDK sends them."}
              </Empty>
            }
          />
          {traces.hasNextPage && (
            <div className="border-t p-2 text-center">
              <Button
                tone="ghost"
                disabled={traces.isFetchingNextPage}
                onClick={() => void traces.fetchNextPage()}
              >
                {traces.isFetchingNextPage ? "Loading" : "Load more"}
              </Button>
            </div>
          )}
        </Panel>
      )}
    </>
  );
}

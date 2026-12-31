"use client";

import type { UseQueryResult } from "@tanstack/react-query";
import { AlertTriangle } from "lucide-react";
import type { ReactNode } from "react";
import { ApiFailure } from "@/lib/api";
import { cn } from "@/lib/cn";
import { Button } from "./ui/controls";
import { Skeleton } from "./ui/display";

export function Failure({ error, retry }: { error: Error; retry?: () => void }) {
  const requestId = error instanceof ApiFailure ? error.requestId : null;
  return (
    <div role="alert" className="flex items-start gap-3 rounded-lg border bg-surface p-4">
      <AlertTriangle className="mt-0.5 size-4 shrink-0 text-bad" aria-hidden />
      <div className="min-w-0">
        <p className="font-medium">This could not be loaded</p>
        <p className="text-sm break-words text-soft">{error.message}</p>
        {requestId && <p className="mt-1 font-mono text-xs text-soft">Request {requestId}</p>}
        {retry && (
          <Button size="small" className="mt-3" onClick={retry}>
            Try again
          </Button>
        )}
      </div>
    </div>
  );
}

/** Shows a query's loading and error states. A reload keeps the old content on screen. */
export function Loaded<T>({
  query,
  children,
  skeleton = "h-48",
}: {
  query: UseQueryResult<T, Error>;
  children: (data: T) => ReactNode;
  skeleton?: string;
}) {
  if (query.data !== undefined) {
    return (
      <div
        aria-busy={query.isPlaceholderData}
        className={cn("transition-opacity", query.isPlaceholderData && "opacity-60")}
      >
        {children(query.data)}
      </div>
    );
  }
  if (query.error) return <Failure error={query.error} retry={() => void query.refetch()} />;
  return (
    <div role="status">
      <span className="sr-only">Loading</span>
      <Skeleton className={cn("w-full", skeleton)} />
    </div>
  );
}

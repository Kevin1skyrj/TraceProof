"use client";

import {
  type QueryKey,
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useParams, useSearchParams } from "next/navigation";
import { useCallback } from "react";
import { toast } from "sonner";
import { api, data } from "./api";
import { type RangeKey, isRange } from "./ranges";

/** State kept in the address bar, so that a view can be shared and survives a reload. */
export function useUrlState(): [
  (name: string) => string | null,
  (changes: Record<string, string | null>) => void,
] {
  const params = useSearchParams();
  const set = useCallback((changes: Record<string, string | null>) => {
    // From the address bar, not from `params`: those lag behind when two changes follow quickly,
    // and the second would undo the first. Next.js keeps `useSearchParams` in step with this.
    const next = new URLSearchParams(window.location.search);
    for (const [name, value] of Object.entries(changes)) {
      if (value) next.set(name, value);
      else next.delete(name);
    }
    const query = next.toString();
    window.history.replaceState(null, "", query ? `?${query}` : window.location.pathname);
  }, []);
  return [useCallback((name) => params.get(name), [params]), set];
}

export function useRange(): [RangeKey, (range: RangeKey) => void] {
  const [get, set] = useUrlState();
  const value = get("range");
  return [isRange(value) ? value : "7d", (range) => set({ range })];
}

export function useProjectId(): string {
  return useParams<{ projectId: string }>().projectId;
}

export function useProject() {
  const project_id = useProjectId();
  return useQuery({
    queryKey: ["project", project_id],
    queryFn: () =>
      data(api.GET("/api/v1/projects/{project_id}", { params: { path: { project_id } } })),
  });
}

export function useWorkspaces() {
  return useQuery({
    queryKey: ["workspaces"],
    queryFn: () => data(api.GET("/api/v1/workspaces")),
  });
}

/** Whether the caller's role in a workspace is at least `role`. The API decides in the end. */
export function useCan(workspaceId: string | undefined, role: "member" | "admin"): boolean {
  const found = useWorkspaces().data?.find((w) => w.id === workspaceId)?.role;
  if (!found) return false;
  return role === "admin" ? ["owner", "admin"].includes(found) : found !== "viewer";
}

export function useCanWrite(): boolean {
  return useCan(useProject().data?.workspace_id, "member");
}

/** A list whose previous page stays visible while the next one loads. */
export function useList<T>(queryKey: QueryKey, queryFn: () => Promise<T>) {
  return useQuery({ queryKey, queryFn, placeholderData: keepPreviousData });
}

/** A change that refreshes what it affects and reports the outcome. */
export function useChange<Input, Output>(
  change: (input: Input) => Promise<Output>,
  options: { refresh: QueryKey[]; done?: string; onDone?: (output: Output) => void },
) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: change,
    onSuccess: async (output) => {
      await Promise.all(options.refresh.map((queryKey) => client.invalidateQueries({ queryKey })));
      if (options.done) toast.success(options.done);
      options.onDone?.(output);
    },
    onError: (error: Error) => toast.error(error.message),
  });
}

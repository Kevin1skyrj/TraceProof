"use client";

import type { ReactNode } from "react";
import { Failure } from "@/components/loaded";
import { useProject } from "@/lib/hooks";

/** One answer for every page of a project that does not exist or belongs to others. */
export default function ProjectLayout({ children }: { children: ReactNode }) {
  const project = useProject();
  if (project.error && !project.data) {
    return <Failure error={project.error} retry={() => void project.refetch()} />;
  }
  return children;
}

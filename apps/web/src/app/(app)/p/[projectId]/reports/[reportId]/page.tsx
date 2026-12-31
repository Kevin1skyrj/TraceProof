"use client";

import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { useParams } from "next/navigation";
import { ComparisonView } from "@/components/comparison";
import { Loaded } from "@/components/loaded";
import { Button } from "@/components/ui/controls";
import { PageHeader, State } from "@/components/ui/display";
import { api, data } from "@/lib/api";

const FORMATS = { html: "HTML", markdown: "Markdown", json: "JSON", junit: "JUnit" };

export default function ReportPage() {
  const { reportId } = useParams<{ reportId: string }>();
  const report = useQuery({
    queryKey: ["report", reportId],
    staleTime: Infinity, // a saved report never changes
    queryFn: () =>
      data(
        api.GET("/api/v1/regression-reports/{report_id}", {
          params: { path: { report_id: reportId } },
        }),
      ),
  });
  return (
    <Loaded query={report} skeleton="h-96">
      {(r) => (
        <>
          <PageHeader
            title={
              <span className="flex flex-wrap items-center gap-2">
                Regression report <State value={r.passed ? "PASSED" : "FAILED"} />
              </span>
            }
          >
            <span className="inline-flex items-center gap-1.5 text-sm text-soft">
              <Download className="size-4" aria-hidden />
              Download
            </span>
            {Object.entries(FORMATS).map(([format, label]) => (
              <Button key={format} asChild size="small">
                <a
                  href={`/api/v1/regression-reports/${reportId}/download?format=${format}`}
                  download
                >
                  {label}
                </a>
              </Button>
            ))}
          </PageHeader>
          <ComparisonView outcome={r} />
        </>
      )}
    </Loaded>
  );
}

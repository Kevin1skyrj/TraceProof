"use client";

import { Failure } from "@/components/loaded";

export default function PageError({ error, reset }: { error: Error; reset: () => void }) {
  return <Failure error={error} retry={reset} />;
}

import type { Metadata } from "next";
import type { ReactNode } from "react";
import { Providers } from "@/components/providers";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "TraceProof", template: "%s · TraceProof" },
  description: "Evaluation and observability for LLM applications",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    // The theme script sets a class before React starts, so the two can differ here.
    <html lang="en" suppressHydrationWarning>
      <body>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}

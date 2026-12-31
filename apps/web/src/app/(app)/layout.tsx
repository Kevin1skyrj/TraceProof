import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import type { ReactNode } from "react";
import { Shell } from "@/components/shell";
import { REFRESH } from "@/server/session";

/** Saves signed-out visitors a round trip. The API checks every request for itself. */
export default async function AppLayout({ children }: { children: ReactNode }) {
  if (!(await cookies()).has(REFRESH)) redirect("/login");
  return <Shell>{children}</Shell>;
}

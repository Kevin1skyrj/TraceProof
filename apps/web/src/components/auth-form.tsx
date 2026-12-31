"use client";

import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { type FormEvent, useState } from "react";
import { toFailure } from "@/lib/api";
import { safeNext } from "@/lib/navigation";
import { Button, Field, Input } from "./ui/controls";

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const register = mode === "register";
  const router = useRouter();
  const client = useQueryClient();
  const next = safeNext(useSearchParams().get("next"));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    setBusy(true);
    setError(null);
    try {
      const response = await fetch(`/api/session/${mode}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(values),
      });
      if (!response.ok) {
        throw toFailure(response.status, await response.json().catch(() => undefined));
      }
      client.clear();
      router.push(next);
      router.refresh();
    } catch (problem) {
      setError((problem as Error).message);
      setBusy(false);
    }
  }

  return (
    <main className="grid min-h-dvh place-items-center p-4">
      <div className="w-full max-w-sm">
        <p className="mb-6 text-lg font-semibold">TraceProof</p>
        <h1 className="mb-4 text-base font-medium">{register ? "Create an account" : "Sign in"}</h1>
        <form onSubmit={submit} className="space-y-4">
          {register && (
            <Field label="Name">
              {(ids) => <Input {...ids} name="name" autoComplete="name" required maxLength={200} />}
            </Field>
          )}
          <Field label="Email">
            {(ids) => <Input {...ids} name="email" type="email" autoComplete="email" required />}
          </Field>
          <Field label="Password" hint={register ? "At least 12 characters" : undefined}>
            {(ids) => (
              <Input
                {...ids}
                name="password"
                type="password"
                autoComplete={register ? "new-password" : "current-password"}
                minLength={register ? 12 : undefined}
                required
              />
            )}
          </Field>
          {error && (
            <p role="alert" className="text-sm text-bad">
              {error}
            </p>
          )}
          <Button type="submit" tone="primary" className="w-full" disabled={busy}>
            {register ? "Create account" : "Sign in"}
          </Button>
        </form>
        <p className="mt-4 text-sm text-soft">
          {register ? "Already have an account? " : "New here? "}
          <Link
            href={register ? "/login" : "/register"}
            className="text-accent underline underline-offset-2"
          >
            {register ? "Sign in" : "Create an account"}
          </Link>
        </p>
      </div>
    </main>
  );
}

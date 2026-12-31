import createClient from "openapi-fetch";
import type { components, paths } from "./api-types";

export type Schemas = components["schemas"];

export class ApiFailure extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly requestId: string | null,
  ) {
    super(message);
  }
}

interface ErrorBody {
  error?: {
    code?: string;
    message?: string;
    request_id?: string | null;
    details?: { loc: (string | number)[]; message: string }[] | null;
  };
}

/** Turns an error response into a message that a person can act on. */
export function toFailure(status: number, body: unknown): ApiFailure {
  const error = (body as ErrorBody | undefined)?.error;
  const details = Array.isArray(error?.details) ? error.details : [];
  const explained = details
    .map((d) => `${d.loc.filter((part) => part !== "body").join(".")}: ${d.message}`)
    .join("; ");
  return new ApiFailure(
    status,
    error?.code ?? "unknown",
    explained || error?.message || `The server answered with status ${status}`,
    error?.request_id ?? null,
  );
}

const client = createClient<paths>({
  baseUrl: typeof window === "undefined" ? "http://localhost" : window.location.origin,
});

client.use({
  async onResponse({ response }) {
    if (response.ok) return undefined;
    if (response.status === 401 && typeof window !== "undefined") {
      const next = encodeURIComponent(window.location.pathname + window.location.search);
      // A full load on purpose: it drops everything that was loaded for the ended session.
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination
      window.location.assign(`/login?next=${next}`);
    }
    throw toFailure(response.status, await response.json().catch(() => undefined));
  },
});

export const api = client;

/** The data of a call that has succeeded: failures throw before this point. */
export async function data<T>(call: Promise<{ data?: T }>): Promise<T> {
  return (await call).data as T;
}

import { cookies, headers } from "next/headers";
import { type RefreshResult, createRefresher } from "./refresh";

/**
 * Tokens live in httpOnly cookies and never reach the browser's JavaScript, so a script
 * injected into a page cannot steal them.
 */
export const ACCESS = "tp_access";
export const REFRESH = "tp_refresh";
const REFRESH_DAYS = 14;

export interface Tokens {
  access_token: string;
  refresh_token: string;
  expires_in: number;
}

export function apiUrl(path: string): string {
  const base = process.env.TRACEPROOF_API_URL ?? "http://localhost:8000";
  return `${base.replace(/\/$/, "")}/api/v1${path}`;
}

/** The API limits attempts by address, so it has to know the browser's. */
export function forwardedFor(address: string | null): Record<string, string> {
  return address ? { "X-Forwarded-For": address } : {};
}

export async function saveTokens(tokens: Tokens): Promise<void> {
  const jar = await cookies();
  const shared = {
    httpOnly: true,
    sameSite: "lax",
    path: "/",
    // Plain HTTP is for local use, where browsers would drop a secure cookie.
    secure: process.env.TRACEPROOF_INSECURE_COOKIES !== "true",
  } as const;
  jar.set(ACCESS, tokens.access_token, { ...shared, maxAge: tokens.expires_in });
  jar.set(REFRESH, tokens.refresh_token, { ...shared, maxAge: REFRESH_DAYS * 86_400 });
}

export async function clearTokens(): Promise<void> {
  const jar = await cookies();
  jar.delete(ACCESS);
  jar.delete(REFRESH);
}

const refresher = createRefresher<Tokens>(
  async (token, address): Promise<RefreshResult<Tokens>> => {
    const response = await fetch(apiUrl("/auth/refresh"), {
      method: "POST",
      headers: { "Content-Type": "application/json", ...forwardedFor(address) },
      body: JSON.stringify({ refresh_token: token }),
      cache: "no-store",
    });
    if (response.ok) return { state: "renewed", tokens: (await response.json()) as Tokens };
    // An outage must not sign people out, so only a clear refusal ends the session.
    return { state: response.status === 401 ? "ended" : "unavailable" };
  },
);

/** The access token to use, renewed when it is missing or `stale`. */
export async function accessToken(stale?: string): Promise<RefreshResult<string>> {
  const jar = await cookies();
  const current = jar.get(ACCESS)?.value;
  if (current && current !== stale) return { state: "renewed", tokens: current };
  const refresh = jar.get(REFRESH)?.value;
  if (!refresh) return { state: "ended" };
  const result = await refresher(refresh, (await headers()).get("x-forwarded-for"));
  if (result.state === "renewed") {
    await saveTokens(result.tokens);
    return { state: "renewed", tokens: result.tokens.access_token };
  }
  if (result.state === "ended") await clearTokens();
  return result;
}

/**
 * Rejects requests that another site makes with this site's cookies. Browsers send
 * `Sec-Fetch-Site` with every request, and older ones send at least `Origin`.
 */
export function isSameOrigin(headers: Headers): boolean {
  const site = headers.get("sec-fetch-site");
  if (site) return site === "same-origin" || site === "none";
  const origin = headers.get("origin");
  if (!origin) return true; // not a browser, so there are no ambient cookies to abuse
  try {
    return new URL(origin).host === (headers.get("x-forwarded-host") ?? headers.get("host"));
  } catch {
    return false;
  }
}

export function failure(status: number, code: string, message: string): Response {
  return Response.json({ error: { code, message, details: null, request_id: null } }, { status });
}

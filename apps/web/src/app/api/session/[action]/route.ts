import { cookies } from "next/headers";
import { readBody } from "@/server/body";
import { failure, isSameOrigin } from "@/server/origin";
import {
  REFRESH,
  type Tokens,
  apiUrl,
  clearTokens,
  forwardedFor,
  saveTokens,
} from "@/server/session";

type Context = { params: Promise<{ action: string }> };

function send(path: string, body: BodyInit, request: Request): Promise<Response> {
  return fetch(apiUrl(path), {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...forwardedFor(request.headers.get("x-forwarded-for")),
    },
    body,
    cache: "no-store",
  });
}

export async function POST(request: Request, { params }: Context): Promise<Response> {
  const { action } = await params;
  if (!isSameOrigin(request.headers)) return failure(403, "forbidden", "Cross-site request");
  try {
    if (action === "logout") {
      const token = (await cookies()).get(REFRESH)?.value;
      await clearTokens();
      if (token) await send("/auth/logout", JSON.stringify({ refresh_token: token }), request);
      return new Response(null, { status: 204 });
    }
    if (action !== "login" && action !== "register") {
      return failure(404, "not_found", "Not found");
    }
    const body = await readBody(request, 10_000);
    if (!body) return failure(413, "payload_too_large", "The request is too large");
    const answer = await send(`/auth/${action}`, body, request);
    if (!answer.ok) return new Response(answer.body, { status: answer.status });
    await saveTokens((await answer.json()) as Tokens);
    return new Response(null, { status: 204 });
  } catch {
    return failure(502, "api_unreachable", "The TraceProof API cannot be reached");
  }
}

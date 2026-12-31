import { MAX_BODY, readBody } from "@/server/body";
import { failure, isSameOrigin } from "@/server/origin";
import { accessToken, apiUrl } from "@/server/session";

type Context = { params: Promise<{ path: string[] }> };
const PASSED_ON = ["content-type", "content-disposition", "x-request-id", "retry-after"];

/** Forwards a request to the API with the caller's access token. */
async function forward(request: Request, { params }: Context): Promise<Response> {
  if (request.method !== "GET" && !isSameOrigin(request.headers)) {
    return failure(403, "forbidden", "Cross-site request");
  }
  const { path } = await params;
  // Dot segments would lead out of /api/v1 once the address is put together.
  if (path.some((part) => part === "." || part === "..")) {
    return failure(404, "not_found", "Not found");
  }
  // Tokens are only handed out through /api/session, which keeps them in cookies.
  if (path[0] === "auth" && path[1] !== "me") return failure(404, "not_found", "Not found");
  const target = apiUrl(`/${path.map(encodeURIComponent).join("/")}${new URL(request.url).search}`);
  const contentType = request.headers.get("content-type");
  let body: Uint8Array<ArrayBuffer> | undefined;
  const send = (token: string) =>
    fetch(target, {
      method: request.method,
      headers: {
        Authorization: `Bearer ${token}`,
        ...(contentType ? { "Content-Type": contentType } : {}),
      },
      body,
      cache: "no-store",
    });
  try {
    let token = await accessToken();
    if (token.state === "renewed" && request.method !== "GET") {
      // Read into memory, because the request may have to be sent twice.
      const read = await readBody(request, MAX_BODY);
      if (!read) return failure(413, "payload_too_large", "The request is too large");
      body = read;
    }
    let answer = token.state === "renewed" ? await send(token.tokens) : null;
    if (answer?.status === 401 && token.state === "renewed") {
      token = await accessToken(token.tokens);
      if (token.state === "renewed") answer = await send(token.tokens);
    }
    if (token.state === "unavailable" || (!answer && token.state !== "ended")) {
      return failure(502, "api_unreachable", "The TraceProof API cannot be reached");
    }
    if (!answer) return failure(401, "unauthorized", "Your session has ended");
    const headers = new Headers({ "Cache-Control": "no-store" });
    for (const name of PASSED_ON) {
      const value = answer.headers.get(name);
      if (value) headers.set(name, value);
    }
    return new Response(answer.status === 204 ? null : answer.body, {
      status: answer.status,
      headers,
    });
  } catch {
    return failure(502, "api_unreachable", "The TraceProof API cannot be reached");
  }
}

export { forward as DELETE, forward as GET, forward as PATCH, forward as POST, forward as PUT };
